# J.A.R.V.I.S. — Voice & Live Desktop AI Assistant

A cross-platform voice and screen-aware desktop AI assistant built with Python, PyQt6, Gemini Live API, and pluggable local/cloud speech and LLM providers. JARVIS watches your live screen when active, drives desktop apps and browsers directly with a dedicated agent mouse pointer, and stays compact in an always-on-top Floating Orb or full HUD dashboard.

---

## Key Features

### 1. Floating Orb & Dashboard UI
- **Floating Mascot Orb** ([`gui/floating_orb.py`](gui/floating_orb.py)): Always-on-top frosted-glass pill bar with animated mascot, live streaming chat drawer (`You` & `JARVIS` bubbles), mic mute toggle, right-click quick menu, and **LIVE SCREEN** indicator.
- **Full HUD Window** ([`gui/window.py`](gui/window.py), [`gui/hud.py`](gui/hud.py), [`gui/look.py`](gui/look.py)): Arc Core centrepiece, live conversation stream, drawers (`SETUP`, `CONTROLS`, `LOOK`, `PLUGINS`, `MEMORY`, `PRACTICE`, `SCREEN`), tray integration, and customizable themes ([`gui/theme.py`](gui/theme.py)).
- **Dedicated Skydive Agent Pointer** ([`gui/agent_border.py`](gui/agent_border.py)): Compact dark agent mouse cursor and click-ripple overlay showing every pointer action on screen without intrusive screen borders.

### 2. Live Screen Awareness & Direct GUI Control
- **Continuous Screen Sharing** ([`actions/screen_processor.py`](actions/screen_processor.py)): Shares live multi-monitor desktop frames while JARVIS is active so visual questions, UI targets, and file/code actions work immediately.
- **Desktop & Accessibility Control** ([`actions/computer_control.py`](actions/computer_control.py), [`actions/screen_agent.py`](actions/screen_agent.py), [`core/screenview.py`](core/screenview.py), [`core/screenact.py`](core/screenact.py)):
  - Combines OS accessibility trees (Windows UIA, macOS AX, Linux AT-SPI) with low-latency JPEG Gemini Vision targeting (`screen_click`, `double_click`, `right_click`, `smart_type`, `clear_field`, `scroll`, `hotkey`), closed-loop focus/screen verification, and browser URL-bar protection.
  - **Code Editor Writing (`editor_write`)**: Automatically focuses VS Code / active code editors, switches to an existing open file tab or creates a new tab cleanly, writes multi-line code cleanly via clipboard/keystrokes, and saves.
  - **Desktop Screen Recording (`screen_record`)**: Captures 1–15s MP4 clips directly to Desktop.
- **App Launching** ([`actions/open_app.py`](actions/open_app.py)): Launches installed apps directly via system catalogs, URI schemes, or Start Menu / Spotlight search using the agent pointer.

### 3. File Management & Instant File Opening
- **File Controller** ([`actions/file_controller.py`](actions/file_controller.py)):
  - **`open`**: Locates files or folders across `Downloads`, `Desktop`, `Documents`, workspace, `Pictures`, `Videos`, and `Home` (exact or stem/token match) and opens them directly in the default OS application without disturbing browser or editor tabs.
  - **`list`, `read`, `write`, `create_file`, `create_folder`, `move`, `copy`, `rename`, `find`, `largest`, `disk_usage`, `organize_desktop`, `info`**: Safe home-scoped operations with recoverable Trash deletion (`send2trash`) and undo support ([`core/undo.py`](core/undo.py)).
- **Document & Media Reading** ([`actions/file_processor.py`](actions/file_processor.py)): Parses PDFs (`pdfplumber` / `PyPDF2`), `.docx`, `.pptx`, spreadsheets, and images.

### 4. Browser Control & Multi-Source Web Search
- **Browser Automation** ([`actions/browser_control.py`](actions/browser_control.py)): Supports **Ego Lite** (default), Google Chrome, Microsoft Edge, Firefox, Brave, Opera, and Vivaldi via Playwright and native UI controls (`go_to`, `search`, `new_tab`, `switch_tab`, `close_tab`, `close_other_tabs`, `smart_click`, `smart_type`, `get_text`, `scroll`, `screenshot`).
- **Multi-Source Web Search** ([`actions/web_search.py`](actions/web_search.py)): Supports `search`, `news`, `research`, and `skydive` multi-source lookups.
- **Media Playback** ([`actions/video_player.py`](actions/video_player.py), [`actions/youtube_video.py`](actions/youtube_video.py)): Opens YouTube songs and videos directly in the browser by default (`where='browser'`), and plays local files or direct media URLs in the HUD (`yt-dlp` & transcript summaries).

### 5. English Practice Studio
- **Practice Mode** ([`gui/practice_view.py`](gui/practice_view.py), [`core/practice.py`](core/practice.py), [`plugins/practice_mode.py`](plugins/practice_mode.py)): Dedicated full-screen English speaking & fluency coaching view with drill categories, difficulty levels, coach modes, live polish/review cards, and mistake tracking.

### 6. Hybrid Long-Term Memory, MCP Client, Local Providers & Live Hot-Reload
- **SQLite + FTS5 Hybrid Memory** ([`memory/memory_manager.py`](memory/memory_manager.py)): Persistent SQLite store (`memory/long_term.db`, ignored by Git) with Porter-stemmed FTS5 full-text search, recall-frequency weighting, and automatic migration from `long_term.json`.
- **MCP Client Integration** ([`core/mcp_client.py`](core/mcp_client.py), [`actions/mcp_client.py`](actions/mcp_client.py)): Pure-Python Model Context Protocol client supporting both `stdio` subprocess servers and Streamable HTTP (`application/json` / SSE) configured in `config/mcp_servers.json`.
- **Gemini Fallback & Quota Distribution** ([`core/gemini.py`](core/gemini.py)): Timeout-guarded calls with an automatic fallback ladder across Live throwaway sessions and REST models, plus multi-key rotation support.
- **Bring Your Own Engine** ([`providers/`](providers/)): Swap Gemini Live for local or hosted components (`stt_whisper.py`, `llm_openai.py` for OpenAI/Groq/DeepSeek/OpenRouter/Ollama/LM Studio, `tts_piper.py`, `tts_elevenlabs.py`, `tts_system.py`).
- **Automatic Live Hot-Reload** ([`core/hot_reload.py`](core/hot_reload.py), [`core/launch_event.py`](core/launch_event.py)): Watches Python files across runtime packages (`actions`, `core`, `gui`, `memory`, `plugins`, `providers`) and [`core/prompt.txt`](core/prompt.txt) and seamlessly relaunches JARVIS on valid edits.
- **Remote Phone Dashboard** ([`dashboard/server.py`](dashboard/server.py)): Optional FastAPI local dashboard for mobile control.

---

## Requirements & Installation

- **Python**: `3.11` to `3.13` (checked by [`setup.py`](setup.py))
- **OS**: Windows (primary, UIA + global hotkeys), macOS, or Linux

### Quick Setup

```bash
git clone https://github.com/Muthu-mnm/JARVIS-Nexus.git
cd JARVIS-Nexus
python setup.py
```

`setup.py` automatically:
1. Installs platform-filtered dependencies from [`requirements.txt`](requirements.txt).
2. Installs Playwright `chromium` and `firefox` binaries.
3. Verifies required avatar assets (`core/face_model.obj`).

### Running JARVIS

```bash
python main.py
```

> Configure your Gemini API key (or custom STT / LLM / TTS providers) in the app UI under **SETUP / CONTROLS** (persisted in `config/api_keys.json` via `memory/config_manager.py`).

---

## Keyboard Shortcuts

| Shortcut | Action |
|---|---|
| `Ctrl+Alt+J` | Launch JARVIS / Show or Hide the Floating Orb |
| `Ctrl+Space` | Hold for Push-to-Talk ([`core/hotkey.py`](core/hotkey.py); global on Windows, in-window on macOS/Linux) |
| `Esc` | Interrupt JARVIS mid-response |

---

## Project Structure

```text
JARVIS/
├── main.py                  # Async voice/live session loop, tool routing, startup & reload
├── ui.py                    # JarvisUI bridge & thread-safe PyQt signal façade
├── setup.py                 # Cross-platform dependency & Playwright setup
├── requirements.txt         # Python & OS-specific dependencies
├── AGENTS.md                # Coding & threading rules for contributors/agents
├── actions/                 # Built-in tools auto-discovered by core/action_loader.py
│   ├── browser_control.py   # Browser navigation, tab control, Playwright & UIA control
│   ├── computer_control.py  # Mouse, keyboard, screen_click, double_click, editor_write, screen_record
│   ├── computer_settings.py # System settings, volume, brightness, File Explorer shortcut
│   ├── dev_agent.py         # Coding agent for workspace edits
│   ├── file_controller.py   # Local file open, list, read, write, search & Trash ops
│   ├── file_processor.py    # Document/PDF/Office text extraction
│   ├── mcp_client.py        # External MCP tool/resource caller
│   ├── open_app.py          # App launcher via catalog, URI scheme, or Start/Spotlight search
│   ├── screen_agent.py      # Accessibility tree read, click, double_click, right_click
│   ├── screen_processor.py  # Live screen capture & vision inspection
│   ├── web_search.py        # Web, news, research & skydive search
│   ├── window_control.py    # Window focus, tile, snap, minimize/maximize
│   └── ...                  # Reminders, routines, weather, background tasks, video/YouTube
├── core/                    # Core runtime (gemini, mcp_client, screenview, screenact, hot_reload, hotkey, tts, stt, practice)
├── gui/                     # PyQt6 UI (floating_orb, agent_border, window, hud, practice_view, widgets, theme)
├── providers/               # Pluggable STT, LLM & TTS backends
├── plugins/                 # Drop-in user plugins (e.g. practice_mode.py, opensky.py, gmail_summary.py)
├── dashboard/               # FastAPI remote phone dashboard server & static frontend
├── memory/                  # Config & SQLite/FTS5 long-term memory managers
├── agents/                  # Subagent profiles (general.md, researcher.md)
└── tools/                   # Verification & regression suites (test_quick_commands, test_desktop_verification, test_memory_sqlite, test_mcp_client)
```

---

## Development & Verification

Before committing changes, run the standard project checks:

```bash
python -m py_compile main.py ui.py actions/*.py core/*.py gui/*.py memory/*.py
python -m unittest tools.test_quick_commands tools.test_desktop_verification tools.test_memory_sqlite tools.test_mcp_client -v
python -m core.code_checks
```

See [`AGENTS.md`](AGENTS.md) for strict Qt threading rules (never create or touch `PyQt6` widgets from worker threads; route updates through `player` methods on `JarvisUI`).
