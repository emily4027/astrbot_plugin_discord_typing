<div align="center">

<img src="logo.png" width="128" alt="Discord 正在輸入圖示">

# Discord 正在輸入 Discord Typing

**機器人在想的時候，讓 Discord 顯示「正在輸入」**<br>
Shows "Bot is typing…" in Discord while your AstrBot bot is thinking

[![AstrBot](https://img.shields.io/badge/AstrBot-%E2%89%A54.29.4%2C%20%3C5-4A90D9)](https://github.com/AstrBotDevs/AstrBot)
[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Tested on Discord](https://img.shields.io/badge/tested%20on-Discord-5865F2?logo=discord&logoColor=white)](#platforms)
[![License: MIT](https://img.shields.io/badge/license-MIT-3DA639)](LICENSE)

[English](#english) | [繁體中文](#繁體中文)

</div>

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
| `proactive_enabled` | `true` | Enable `show_typing()` for proactive messages |
| `proactive_min_seconds` | `1.5` | Minimum wait before a proactive message (0–10 s) |
| `proactive_max_seconds` | `4.0` | Maximum wait before a proactive message (0–10 s) |
| `proactive_chars_per_second` | `15` | Typing speed: wait = characters ÷ this, clamped to the min/max |

### Proactive messages (for other plugin authors)
Messages your plugin sends on its own (scheduled posts, DMs) don't go through the LLM reply flow, so they get no indicator. Since 0.2.0 you can opt in: call `show_typing(umo, text)` **before** your last pre-send check and outside any delivery timeout. It shows the indicator and waits a moment based on the text length, then returns. It returns immediately (never raises) for non-Discord sessions, empty text, or when the plugin is disabled or missing.

```python
meta = self.context.get_registered_star("astrbot_plugin_discord_typing")
star = getattr(meta, "star_cls", None) if meta else None
if callable(getattr(star, "show_typing", None)):
    await star.show_typing(umo, text)   # then do your final checks and send
```

### Data & privacy
- Stores **nothing** and reads no message content: it only calls Discord's typing endpoint for the channel the reply goes to. `show_typing()` uses the text only to count its length.
- Logs short status lines and warnings (e.g. platform name, a channel ID it could not find), never message text.

### Platforms
**Discord only** (`support_platforms: [discord]`). On other platforms it does nothing.

### Known limitations
- It replaces methods on AstrBot's internal `DiscordPlatformEvent` class. A major refactor of that class in a future AstrBot release may require an update. If anything goes wrong, disabling the plugin in the WebUI restores the original behaviour.
- Messages sent proactively by other plugins only get the indicator if those plugins call `show_typing()` (see above).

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

### 主動訊息（給其他插件作者）
插件自己主動發的訊息（排程貼文、私訊）不經 LLM 回覆流程，預設不會有提示。0.2.0 起可以選用：在送出前的最後檢查與送達逾時**之前**呼叫 `show_typing(umo, text)`，它會顯示「正在輸入」並依字數等一小段再返回；非 Discord、沒有文字、插件停用或不存在時立即返回，不丟例外。呼叫方式見上方英文範例。

### 資料與隱私
- **不存任何資料**，也不讀訊息內容：只對要回覆的頻道呼叫 Discord 的「正在輸入」。`show_typing()` 只用文字算長度。
- 日誌只記簡短狀態與警告（例：平台名稱、找不到的頻道 ID），不記訊息內容。

### 平台
**只支援 Discord**（`support_platforms: [discord]`），其他平台不作用。

### 已知限制
- 這個插件會替換 AstrBot 內部 `DiscordPlatformEvent` 類別的方法，日後 AstrBot 大改這個類別時可能要跟著更新；出問題時在 WebUI 停用插件就會還原。
- 其他插件主動發的訊息，要那個插件有呼叫 `show_typing()` 才會顯示輸入狀態。

## License
MIT © 2026 emily4027

The plugin icon (`logo.png`) is **not** covered by MIT: character design by ZipZipPipe and 上善無形, redrawn for this plugin, [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) (no commercial use).<br>
圖示 `logo.png` 不在 MIT 範圍：角色造型 ZipZipPipe、上善無形，本插件重新繪製，CC BY-NC-SA 4.0，不能商用。
