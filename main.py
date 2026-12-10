"""在 Discord 等候 LLM 回覆時顯示輸入狀態。"""

import asyncio
from weakref import WeakKeyDictionary

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent
from astrbot.api.star import Context, Star
from astrbot.core.platform.sources.discord.discord_platform_event import (
    DiscordPlatformEvent,
)


_MISSING = object()


class DiscordTypingPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.enabled = config.get("enabled", True)
        self.interval_seconds = self._read_seconds(config, "interval_seconds", 8)
        self.max_seconds = self._read_seconds(config, "max_seconds", 120)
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
            self._patches[name] = (original, method)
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
        for name, (original, method) in self._patches.items():
            if vars(DiscordPlatformEvent).get(name) is not method:
                continue
            if original is _MISSING:
                delattr(DiscordPlatformEvent, name)
            else:
                setattr(DiscordPlatformEvent, name, original)
        self._patches.clear()

        tasks = tuple(task for task in self._tasks.values() if not task.done())
        tasks += tuple(task for task in self._once_tasks if not task.done())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()
