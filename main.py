"""在 Discord 等候 LLM 回覆時顯示輸入狀態；另提供 show_typing 給主動發訊的插件呼叫。"""

import asyncio
from weakref import WeakKeyDictionary

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent
from astrbot.api.star import Context, Star
from astrbot.core.platform.sources.discord.discord_platform_event import (
    DiscordPlatformEvent,
)


_MISSING = object()
_PROACTIVE_HARD_CAP = 10.0


class DiscordTypingPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.enabled = config.get("enabled", True)
        self.interval_seconds = self._read_seconds(config, "interval_seconds", 8)
        self.max_seconds = self._read_seconds(config, "max_seconds", 120)
        self.proactive_enabled = config.get("proactive_enabled", True) is True
        self.proactive_min = self._read_float(config, "proactive_min_seconds", 1.5)
        self.proactive_max = self._read_float(config, "proactive_max_seconds", 4.0)
        if self.proactive_max < self.proactive_min:
            logger.warning("[Discord 正在輸入] proactive_max_seconds 小於下限，改用下限")
            self.proactive_max = self.proactive_min
        self.proactive_chars_per_second = self._read_float(config, "proactive_chars_per_second", 15.0, upper=200)
        # 卸載時喚醒還在等的主動訊息，讓它立刻送出。
        self._stopping = asyncio.Event()
        # 保留同一事件已啟動的紀錄，事件釋放時自動清除。
        self._tasks = WeakKeyDictionary()
        self._patches = {}
        self._once_tasks = set()
        self._active = False

    @staticmethod
    def _read_seconds(config, key, default):
        value = config.get(key, default)
        if type(value) is int and value > 0:
            return value
        logger.warning("[Discord 正在輸入] %s 須為正整數，採用預設值 %s", key, default)
        return default

    @staticmethod
    def _read_float(config, key, default, upper=_PROACTIVE_HARD_CAP):
        value = config.get(key, default)
        if type(value) in (int, float) and 0 < value <= upper:
            return float(value)
        logger.warning("[Discord 正在輸入] %s 須大於 0、不超過 %s，採用預設值 %s", key, upper, default)
        return default

    def _proactive_delay(self, content):
        """依文字長度決定先顯示幾秒；沒有文字（純圖片、語音檔）就不等。"""
        if not isinstance(content, str) or not content.strip():
            return 0.0
        seconds = len(content.strip()) / self.proactive_chars_per_second
        return min(self.proactive_max, max(self.proactive_min, seconds))

    async def show_typing(self, umo, text):
        """給其他插件呼叫：主動訊息送出前先顯示「正在輸入」並等一小段。

        請在發送前的最後檢查（時窗、閘門預約）與送達逾時之前呼叫。非 Discord、
        沒有文字、插件停用或失敗時立即返回，不丟例外。
        """
        if not (self.enabled and self.proactive_enabled) or self._stopping.is_set():
            return
        delay = self._proactive_delay(text)
        if delay <= 0:
            return
        work = asyncio.ensure_future(self._type_then_wait(umo, delay))
        stop = asyncio.ensure_future(self._stopping.wait())
        try:
            # 總上限：觸發 2 秒＋等待秒數＋1 秒緩衝；卸載時立刻放行。
            await asyncio.wait({work, stop}, timeout=delay + 3, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in (work, stop):
                if not task.done():
                    task.cancel()

    async def _type_then_wait(self, umo, delay):
        try:
            async with asyncio.timeout(2):
                channel = await self._channel_for_umo(umo)
                if channel is None:
                    return
                await channel.trigger_typing()
        except Exception:
            logger.warning("[Discord 正在輸入] 主動訊息前觸發失敗，照常送出", exc_info=True)
            return
        logger.info('[Discord 正在輸入] 主動訊息前顯示 %.1f 秒（%s）', delay, umo.split(':', 1)[0])
        await asyncio.sleep(delay)

    async def _channel_for_umo(self, umo):
        parts = umo.split(":", 2) if isinstance(umo, str) else ()
        if len(parts) != 3:
            return None
        platform_id, _kind, session_id = parts
        manager = getattr(getattr(self, "context", None), "platform_manager", None)
        platform = next((p for p in getattr(manager, "platform_insts", ()) if p.meta().id == platform_id), None)
        if platform is None or platform.meta().name != "discord":
            return None
        client = platform.client
        channel_id = int(session_id.rsplit("_", 1)[-1])
        return client.get_channel(channel_id) or await client.fetch_channel(channel_id)

    async def initialize(self):
        if self._active or not self.enabled:
            return
        if DiscordPlatformEvent.send_typing is not AstrMessageEvent.send_typing:
            logger.info("[Discord 正在輸入] Discord 已提供輸入狀態方法，插件讓位")
            return

        async def send_typing(event):
            try:
                if self._active and event not in self._tasks:
                    self._tasks[event] = asyncio.create_task(self._refresh_typing(event))
            except Exception:
                logger.warning("[Discord 正在輸入] 啟動背景任務失敗", exc_info=True)

        async def stop_typing(event):
            try:
                task = self._tasks.get(event)
                if task is not None:
                    task.cancel()
            except Exception:
                logger.warning("[Discord 正在輸入] 取消背景任務失敗", exc_info=True)

        original_send = DiscordPlatformEvent.send

        async def send(event, message):
            await original_send(event, message)
            try:
                # 分段回覆：前一段送出會清掉輸入提示，後面還有段落就再觸發一次。
                if self._active and event in self._tasks and self._has_more_segments(event, message):
                    task = asyncio.create_task(self._trigger_once(event))
                    self._once_tasks.add(task)
                    task.add_done_callback(self._once_tasks.discard)
            except Exception:
                logger.warning("[Discord 正在輸入] 分段間觸發失敗", exc_info=True)

        for name, method in (
            ("send_typing", send_typing),
            ("stop_typing", stop_typing),
            ("send", send),
        ):
            original = vars(DiscordPlatformEvent).get(name, _MISSING)
            setattr(DiscordPlatformEvent, name, method)
            self._patches[(DiscordPlatformEvent, name)] = (original, method)

        self._active = True

    @staticmethod
    def _has_more_segments(event, message):
        """送出的是 LLM 結果的其中一段，且後面還有段落。"""
        result = event.get_result()
        chain = getattr(result, "chain", None)
        sent = getattr(message, "chain", None)
        if not chain or not sent:
            return False
        last = sent[-1]
        for index, comp in enumerate(chain):
            if comp is last:
                return index < len(chain) - 1
        return False

    @staticmethod
    async def _get_channel(event):
        # 比照 Discord 回覆用的查找順序，失敗時由本插件記 warning。
        channel_id = int(event.session_id)
        channel = event.client.get_channel(channel_id)
        if channel is None:
            channel = await event.client.fetch_channel(channel_id)
        if channel is None:
            logger.warning("[Discord 正在輸入] 找不到頻道 %s", channel_id)
        return channel

    async def _trigger_once(self, event):
        try:
            channel = await self._get_channel(event)
            if channel is not None:
                await channel.trigger_typing()
        except Exception:
            logger.warning("[Discord 正在輸入] 分段間觸發失敗", exc_info=True)

    async def _refresh_typing(self, event):
        try:
            async with asyncio.timeout(self.max_seconds):
                try:
                    channel = await self._get_channel(event)
                    if channel is None:
                        return

                    while True:
                        await channel.trigger_typing()
                        await asyncio.sleep(self.interval_seconds)
                except Exception:
                    logger.warning("[Discord 正在輸入] 更新輸入狀態失敗", exc_info=True)
        except TimeoutError:
            # 達到設定上限時結束背景任務。
            pass

    async def terminate(self):
        self._active = False
        self._stopping.set()
        for (owner, name), (original, method) in self._patches.items():
            if vars(owner).get(name) is not method:
                continue
            if original is _MISSING:
                delattr(owner, name)
            else:
                setattr(owner, name, original)
        self._patches.clear()

        tasks = tuple(task for task in self._tasks.values() if not task.done())
        tasks += tuple(task for task in self._once_tasks if not task.done())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()
