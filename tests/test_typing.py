"""以假事件與頻道驗證插件的生命週期及續發行為。"""

import asyncio
from contextlib import contextmanager
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch


class FakeBaseEvent:
    async def send_typing(self):
        pass

    async def stop_typing(self):
        pass


class FakeDiscordEvent(FakeBaseEvent):
    def __init__(self, cached=None, fetched=None):
        self.session_id = "123"
        self.client = SimpleNamespace(
            get_channel=Mock(return_value=cached),
            fetch_channel=AsyncMock(return_value=fetched),
        )
        self.sent = []
        self.result = None

    async def send(self, message):
        self.sent.append(message)

    def get_result(self):
        return self.result


class FakeStar:
    def __init__(self, context):
        self.context = context


class FakeLogger:
    """記下插件寫的日誌，給 expect_logs 檢查。"""

    LEVELS = {"INFO": 20, "WARNING": 30}

    def __init__(self):
        self.records = []

    def info(self, message, *args, **kwargs):
        self.records.append(("INFO", message % args if args else message))

    def warning(self, message, *args, **kwargs):
        self.records.append(("WARNING", message % args if args else message))


LOGGER = FakeLogger()


@contextmanager
def expect_logs(level):
    """區塊內至少要有一筆該等級以上的日誌，否則測試失敗。"""
    start, found = len(LOGGER.records), SimpleNamespace(output=[])
    yield found
    found.output.extend(
        f"{name}:{text}"
        for name, text in LOGGER.records[start:]
        if LOGGER.LEVELS[name] >= LOGGER.LEVELS[level]
    )
    assert found.output, f"沒有 {level} 以上的日誌"


def load_plugin():
    modules = {
        "astrbot.api": SimpleNamespace(
            AstrBotConfig=dict, logger=LOGGER
        ),
        "astrbot.api.event": SimpleNamespace(AstrMessageEvent=FakeBaseEvent),
        "astrbot.api.star": SimpleNamespace(Context=object, Star=FakeStar),
        "astrbot.core.platform.sources.discord.discord_platform_event": SimpleNamespace(
            DiscordPlatformEvent=FakeDiscordEvent
        ),
    }
    path = Path(__file__).resolve().parents[1] / "main.py"
    spec = importlib.util.spec_from_file_location("discord_typing_test_plugin", path)
    module = importlib.util.module_from_spec(spec)
    with patch.dict("sys.modules", modules):
        spec.loader.exec_module(module)
    return module.DiscordTypingPlugin


DiscordTypingPlugin = load_plugin()
ORIGINAL_SEND = FakeDiscordEvent.send


class DiscordTypingTests(unittest.IsolatedAsyncioTestCase):
    async def start_plugin(self, **config):
        plugin = DiscordTypingPlugin(None, config)
        self.addAsyncCleanup(plugin.terminate)
        await plugin.initialize()
        return plugin

    async def test_install_and_restore(self):
        plugin = await self.start_plugin()
        self.assertIsNot(FakeDiscordEvent.send_typing, FakeBaseEvent.send_typing)
        self.assertIsNot(FakeDiscordEvent.stop_typing, FakeBaseEvent.stop_typing)
        await plugin.terminate()
        self.assertNotIn("send_typing", vars(FakeDiscordEvent))
        self.assertNotIn("stop_typing", vars(FakeDiscordEvent))
        self.assertIs(FakeDiscordEvent.send, ORIGINAL_SEND)

    async def test_native_implementation_is_preserved(self):
        native = AsyncMock()
        with patch.object(FakeDiscordEvent, "send_typing", native):
            with expect_logs("INFO") as logs:
                plugin = await self.start_plugin()
            await plugin.terminate()
            self.assertIs(FakeDiscordEvent.send_typing, native)
            self.assertNotIn("stop_typing", vars(FakeDiscordEvent))
        self.assertIn("讓位", logs.output[0])

    async def test_disabled(self):
        await self.start_plugin(enabled=False)
        channel = SimpleNamespace(trigger_typing=AsyncMock())
        event = FakeDiscordEvent(cached=channel)
        await event.send_typing()
        self.assertIs(FakeDiscordEvent.send_typing, FakeBaseEvent.send_typing)
        event.client.get_channel.assert_not_called()
        channel.trigger_typing.assert_not_awaited()

    async def test_cached_channel_triggers_immediately_and_refreshes(self):
        await self.start_plugin(interval_seconds=1)
        calls = asyncio.Queue()
        loop = asyncio.get_running_loop()

        async def trigger():
            calls.put_nowait(loop.time())

        event = FakeDiscordEvent(cached=SimpleNamespace(trigger_typing=trigger))
        start = loop.time()
        await event.send_typing()
        first = await asyncio.wait_for(calls.get(), 0.75)
        second = await asyncio.wait_for(calls.get(), 2)
        self.assertLess(first - start, 0.75)
        self.assertGreaterEqual(second - first, 0.99)
        event.client.get_channel.assert_called_once_with(123)
        event.client.fetch_channel.assert_not_awaited()

    async def test_uncached_channel_uses_fetch(self):
        plugin = await self.start_plugin()
        channel = SimpleNamespace(trigger_typing=AsyncMock())
        event = FakeDiscordEvent(fetched=channel)
        await event.send_typing()
        await asyncio.sleep(0)
        event.client.fetch_channel.assert_awaited_once_with(123)
        channel.trigger_typing.assert_awaited_once()
        self.assertFalse(plugin._tasks[event].done())

    async def test_max_seconds_stops_refresh(self):
        plugin = await self.start_plugin(interval_seconds=2, max_seconds=1)
        channel = SimpleNamespace(trigger_typing=AsyncMock())
        event = FakeDiscordEvent(cached=channel)
        await event.send_typing()
        task = plugin._tasks[event]
        await asyncio.wait_for(asyncio.shield(task), 1.75)
        channel.trigger_typing.assert_awaited_once()
        await event.send_typing()
        self.assertIs(plugin._tasks[event], task)

    async def test_stop_cancels_pending_trigger(self):
        plugin = await self.start_plugin()
        started = asyncio.Event()

        async def trigger():
            started.set()
            await asyncio.Future()

        event = FakeDiscordEvent(cached=SimpleNamespace(trigger_typing=trigger))
        await event.send_typing()
        await asyncio.wait_for(started.wait(), 1)
        await event.stop_typing()
        with self.assertRaises(asyncio.CancelledError):
            await plugin._tasks[event]

    async def test_duplicate_send_uses_same_task(self):
        plugin = await self.start_plugin()
        channel = SimpleNamespace(trigger_typing=AsyncMock())
        event = FakeDiscordEvent(cached=channel)
        await asyncio.gather(event.send_typing(), event.send_typing())
        channel.trigger_typing.assert_awaited_once()
        event.client.get_channel.assert_called_once()
        task = plugin._tasks[event]
        await event.send_typing()
        self.assertIs(plugin._tasks[event], task)

    async def test_missing_channel_warns(self):
        plugin = await self.start_plugin()
        event = FakeDiscordEvent()
        with expect_logs("WARNING") as logs:
            await event.send_typing()
            await plugin._tasks[event]
        self.assertIn("找不到頻道", logs.output[0])

    async def test_fetch_exception_warns(self):
        plugin = await self.start_plugin()
        event = FakeDiscordEvent()
        event.client.fetch_channel.side_effect = PermissionError
        with expect_logs("WARNING") as logs:
            await event.send_typing()
            await plugin._tasks[event]
        self.assertIn("更新輸入狀態失敗", logs.output[0])

    async def test_trigger_exception_warns(self):
        plugin = await self.start_plugin()
        channel = SimpleNamespace(trigger_typing=AsyncMock(side_effect=TimeoutError))
        event = FakeDiscordEvent(cached=channel)
        with expect_logs("WARNING") as logs:
            await event.send_typing()
            await plugin._tasks[event]
        self.assertIn("更新輸入狀態失敗", logs.output[0])

    async def test_terminate_cancels_all_tasks(self):
        plugin = await self.start_plugin()
        channel = SimpleNamespace(trigger_typing=AsyncMock())
        events = [FakeDiscordEvent(cached=channel), FakeDiscordEvent(cached=channel)]
        for event in events:
            await event.send_typing()
        tasks = [plugin._tasks[event] for event in events]
        await plugin.terminate()
        self.assertTrue(all(task.cancelled() for task in tasks))

    async def test_invalid_settings_restore_defaults(self):
        with expect_logs("WARNING") as logs:
            plugin = await self.start_plugin(interval_seconds=0, max_seconds=True)
        self.assertEqual((plugin.interval_seconds, plugin.max_seconds), (8, 120))
        self.assertEqual(len(logs.output), 2)

    async def test_segment_retriggers_only_when_more_follow(self):
        plugin = await self.start_plugin()
        channel = SimpleNamespace(trigger_typing=AsyncMock())
        event = FakeDiscordEvent(cached=channel)
        await event.send_typing()
        await asyncio.sleep(0)
        await event.stop_typing()
        channel.trigger_typing.reset_mock()
        a, b, c = object(), object(), object()
        event.result = SimpleNamespace(chain=[a, b, c])
        await event.send(SimpleNamespace(chain=[a]))
        await asyncio.gather(*plugin._once_tasks)
        channel.trigger_typing.assert_awaited_once()
        await event.send(SimpleNamespace(chain=[c]))
        await asyncio.gather(*plugin._once_tasks)
        channel.trigger_typing.assert_awaited_once()
        self.assertEqual(len(event.sent), 2)

    async def test_segment_skipped_without_llm_typing(self):
        plugin = await self.start_plugin()
        channel = SimpleNamespace(trigger_typing=AsyncMock())
        event = FakeDiscordEvent(cached=channel)
        a, b = object(), object()
        event.result = SimpleNamespace(chain=[a, b])
        await event.send(SimpleNamespace(chain=[a]))
        self.assertEqual(plugin._once_tasks, set())
        channel.trigger_typing.assert_not_awaited()
        self.assertEqual(len(event.sent), 1)


class FakeChannel:
    def __init__(self, fail=False):
        self.calls = 0
        self.fail = fail

    async def trigger_typing(self):
        if self.fail:
            raise RuntimeError("boom")
        self.calls += 1


def fake_context(channel, name="discord", platform_id="mybot"):
    meta = SimpleNamespace(id=platform_id, name=name)
    client = SimpleNamespace(get_channel=Mock(return_value=channel), fetch_channel=AsyncMock(return_value=channel))
    platform = SimpleNamespace(meta=lambda: meta, client=client)
    return SimpleNamespace(platform_manager=SimpleNamespace(platform_insts=[platform]))


class ShowTypingTests(unittest.IsolatedAsyncioTestCase):
    UMO = "mybot:GroupMessage:42"

    async def start_plugin(self, channel, **config):
        config.setdefault("proactive_min_seconds", 0.05)
        config.setdefault("proactive_max_seconds", 0.3)
        config.setdefault("proactive_chars_per_second", 100.0)
        plugin = DiscordTypingPlugin(fake_context(channel, **config.pop("ctx", {})), config)
        self.addAsyncCleanup(plugin.terminate)
        await plugin.initialize()
        return plugin

    async def test_types_then_waits(self):
        channel = FakeChannel()
        plugin = await self.start_plugin(channel)
        loop = asyncio.get_running_loop()
        start = loop.time()
        await plugin.show_typing(self.UMO, "哈囉，今天好熱")
        self.assertGreaterEqual(loop.time() - start, 0.05)
        self.assertEqual(channel.calls, 1)
        plugin.context.platform_manager.platform_insts[0].client.get_channel.assert_called_once_with(42)

    async def test_dm_umo_with_prefix(self):
        channel = FakeChannel()
        plugin = await self.start_plugin(channel)
        await plugin.show_typing("mybot:FriendMessage:abc_77", "嗨")
        plugin.context.platform_manager.platform_insts[0].client.get_channel.assert_called_once_with(77)

    async def test_skips_without_text_or_non_discord(self):
        channel = FakeChannel()
        plugin = await self.start_plugin(channel)
        await plugin.show_typing(self.UMO, "   ")
        await plugin.show_typing(self.UMO, None)
        await plugin.show_typing("別的平台:GroupMessage:42", "嗨")
        await plugin.show_typing("壞掉的umo", "嗨")
        self.assertEqual(channel.calls, 0)

    async def test_other_platform_type_skipped(self):
        channel = FakeChannel()
        plugin = await self.start_plugin(channel, ctx={"name": "telegram"})
        await plugin.show_typing(self.UMO, "嗨")
        self.assertEqual(channel.calls, 0)

    async def test_switch_off_returns_immediately(self):
        channel = FakeChannel()
        plugin = await self.start_plugin(channel, proactive_enabled=False)
        await plugin.show_typing(self.UMO, "嗨")
        plugin2 = await self.start_plugin(channel, enabled=False)
        await plugin2.show_typing(self.UMO, "嗨")
        self.assertEqual(channel.calls, 0)

    async def test_failure_returns_without_raising(self):
        channel = FakeChannel(fail=True)
        plugin = await self.start_plugin(channel)
        with expect_logs("WARNING") as logs:
            await plugin.show_typing(self.UMO, "照樣送")
        self.assertIn("照常送出", logs.output[0])

    async def test_channel_missing_returns(self):
        plugin = await self.start_plugin(None)
        await plugin.show_typing(self.UMO, "嗨")

    async def test_delay_clamped(self):
        plugin = await self.start_plugin(FakeChannel(), proactive_min_seconds=1.5, proactive_max_seconds=4, proactive_chars_per_second=15)
        self.assertEqual(plugin._proactive_delay("短"), 1.5)
        self.assertEqual(plugin._proactive_delay("字" * 45), 3.0)
        self.assertEqual(plugin._proactive_delay("字" * 500), 4.0)

    async def test_terminate_releases_waiters(self):
        channel = FakeChannel()
        plugin = await self.start_plugin(channel, proactive_min_seconds=5, proactive_max_seconds=5)
        task = asyncio.create_task(plugin.show_typing(self.UMO, "等很久"))
        await asyncio.sleep(0.05)
        await plugin.terminate()
        await asyncio.wait_for(task, 0.5)
        await plugin.show_typing(self.UMO, "卸載後")
        self.assertEqual(channel.calls, 1)

    async def test_invalid_proactive_settings(self):
        with expect_logs("WARNING"):
            plugin = await self.start_plugin(FakeChannel(), proactive_min_seconds=0, proactive_max_seconds=99)
        self.assertEqual((plugin.proactive_min, plugin.proactive_max), (1.5, 4.0))

    async def test_terminate_during_lookup_releases(self):
        plugin = await self.start_plugin(FakeChannel())
        started = asyncio.Event()

        async def slow_lookup(umo):
            started.set()
            await asyncio.sleep(10)

        plugin._channel_for_umo = slow_lookup
        task = asyncio.create_task(plugin.show_typing(self.UMO, "查頻道中"))
        await asyncio.wait_for(started.wait(), 1)
        await plugin.terminate()
        await asyncio.wait_for(task, 0.5)

    async def test_hung_trigger_bounded(self):
        class Hung:
            async def trigger_typing(self):
                await asyncio.sleep(10)

        plugin = await self.start_plugin(Hung())
        loop = asyncio.get_running_loop()
        start = loop.time()
        with expect_logs("WARNING"):
            await plugin.show_typing(self.UMO, "卡住")
        self.assertLess(loop.time() - start, 3.5)
