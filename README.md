# astrbot_plugin_discord_typing（Discord 正在輸入）

[English](#english) | [繁體中文](#繁體中文)

## English

An [AstrBot](https://github.com/AstrBotDevs/AstrBot) plugin that shows **"Bot is typing…"** in Discord while the bot waits for the LLM, in both server channels and DMs.

### Why
AstrBot's Discord adapter does not implement the typing indicator, so users see nothing while the model is thinking — it feels like the bot ignored them. With this plugin the indicator appears as soon as AstrBot starts waiting for the LLM and is refreshed until AstrBot stops it (or `max_seconds` is reached).

### How it works
- AstrBot calls `send_typing()` / `stop_typing()` on the event while waiting for the LLM. The base class does nothing; this plugin fills in those two methods (and wraps `send()` for segmented replies) on the Discord event class at load time.
- A background task calls `channel.trigger_typing()` right away and then every `interval_seconds` (Discord clears the indicator after ~10 s), up to `max_seconds`.
- **Segmented replies**: sending a message clears Discord's indicator. If the LLM reply is split into several segments, the plugin triggers typing once more after each segment as long as more segments follow.
- **Steps aside automatically**: if a future AstrBot version implements typing in the Discord adapter itself, the plugin detects it and does nothing.
- On unload/disable, the original methods are restored and all background tasks are cancelled.

### Install
AstrBot WebUI → Plugins → Install from repository URL: `https://github.com/emily4027/astrbot_plugin_discord_typing`

Requirements: AstrBot `>=4.29.4,<5`, Python 3.12+ (AstrBot's own requirement), the Discord platform adapter configured and enabled, and an LLM provider. No extra dependencies (`py-cord` ships with AstrBot). Tested on AstrBot v4.29.4 / Python 3.12.

### Configuration
| Key | Default | Meaning |
|---|---|---|
| `enabled` | `true` | Turn the plugin on/off |
| `interval_seconds` | `8` | Re-send interval (positive integer) |
| `max_seconds` | `120` | Stop the periodic re-sending after this many seconds per event (positive integer) |

### Known limitations
- It replaces methods on AstrBot's internal `DiscordPlatformEvent` class. A major refactor of that class in a future AstrBot release may require an update. If anything goes wrong, disabling the plugin in the WebUI restores the original behaviour.
- Messages sent proactively by other plugins (not through the LLM reply flow) do not get a typing indicator.

### Tests
```bash
python -m unittest discover -s tests
```
The tests use fake events and channels, so they run without an AstrBot installation.

## 繁體中文

讓 AstrBot 機器人在 Discord 等模型回覆時，顯示「正在輸入…」的插件，群組頻道與私訊都適用。

### 為什麼
AstrBot 的 Discord 轉接器沒有實作輸入狀態，模型在想的時候畫面什麼都沒有，像是被已讀不回。裝了之後，AstrBot 一開始等模型就出現提示，並持續續發到 AstrBot 叫停（或到 `max_seconds` 上限）。

### 做法
- AstrBot 等候 LLM 時會呼叫事件的 `send_typing()`／`stop_typing()`，基底類別是空的；本插件在載入時替 Discord 事件補上這兩個方法（並包一層 `send()` 處理分段）。
- 背景任務立即呼叫 `channel.trigger_typing()`，之後每 `interval_seconds` 秒續發（Discord 約 10 秒後會清掉提示），最多 `max_seconds` 秒。
- **分段回覆**：送出訊息會清掉提示；回覆分成好幾段時，只要後面還有段落就再觸發一次。
- **自動讓位**：之後的 AstrBot 版本如果自己實作了，插件會偵測到並不作用。
- 停用或卸載時還原原本的方法，並取消所有背景任務。

### 安裝
AstrBot WebUI →「插件」→ 從儲存庫網址安裝：`https://github.com/emily4027/astrbot_plugin_discord_typing`

需求：AstrBot `>=4.29.4,<5`、Python 3.12 以上（AstrBot 本身的需求）、已設定並啟用 Discord 平台與 LLM 提供商；沒有額外依賴（`py-cord` 隨 AstrBot 附帶）。在 AstrBot v4.29.4／Python 3.12 實際使用中。設定說明見上方英文表格（WebUI 裡有中文說明）。

### 已知限制
- 這個插件會替換 AstrBot 內部 `DiscordPlatformEvent` 類別的方法，日後 AstrBot 大改這個類別時可能要跟著更新；出問題時在 WebUI 停用插件就會還原。
- 其他插件主動發的訊息（不經 LLM 回覆流程）不會顯示輸入狀態。

## License
MIT © 2026 emily4027
