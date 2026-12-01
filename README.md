# Iris

Iris is a voice-first personal AI assistant for macOS. You say "Hey Iris" and speak naturally, and Iris answers out loud. It can actually operate your Mac: it sends iMessages, manages your calendar and reminders, controls apps, browsers, files, lights and system settings, and can work through multi-step tasks on screen by itself. A floating Electron window shows a Three.js orb that reacts to what Iris is doing (idle, listening, thinking, responding).

> Iris is a personal project built for one Mac. It depends on macOS (AppleScript, Accessibility, `say`, Shortcuts) and expects you to grant several system permissions.

## Architecture

```
 ┌──────────────── Electron app (frontend/) ────────────────┐
 │  React + Vite UI  ·  Three.js orb  ·  mic/voice toggles  │
 └───────────────▲─────────────────────────┬────────────────┘
                 │ WebSocket /ws           │ spawns
                 │ (state, transcript)     ▼
 ┌───────────────┴───────────┐    ┌─────────────────────────────────────┐
 │ server.py  (FastAPI :8000)│◄───│ main.py  — voice loop               │
 │ /ws /state /transcript    │POST│ ears.py   wake word + Whisper STT   │
 │ /status /mute/*           │    │ voice.py  macOS `say` TTS           │
 └───────────────────────────┘    │ brain.py → tool_runtime.py          │
                                  └──────────────┬──────────────────────┘
                                                 │
          ┌──────────────────────┬───────────────┼────────────────────┬──────────────────┐
          ▼                      ▼               ▼                    ▼                  ▼
   llm_client.py          tool_registry.py   memory.py           capabilities/      autonomy/
   DeepSeek / Groq /      ~100 tools the     ChromaDB vector     AppleScript,       planner, executor,
   Claude / Ollama        LLM can call       memory + rules      screen, browser,   verifier, Playwright
   routing                                                       files, messages    browser sessions
                                                 │
                                          oauth_manager.py — Google, Microsoft, Discord, LinkedIn
```

| Layer | Tech | Where |
|---|---|---|
| **Backend API** | FastAPI + Uvicorn on `localhost:8000`. Pushes Iris's state and live transcript to the UI over a WebSocket and handles mic/voice mute. | [server.py](server.py) |
| **Desktop UI** | Electron + React 19 + Vite. Electron starts `server.py` and `main.py` from the repo's `venv`. | [frontend/](frontend/) |
| **Orb** | Three.js sphere with rings, arcs and particles. Color and speed change per state: idle, listening, thinking, responding, alert. | [frontend/src/Orb.jsx](frontend/src/Orb.jsx) |
| **Speech in** | WebRTC VAD finds the end of speech, OpenAI Whisper (`small`, runs locally) transcribes it, and a match on "Hey Iris" / "Iris" wakes it up. | [ears.py](ears.py) |
| **Speech out** | The macOS `say` command (voice "Ava"), sentence by sentence, so you can interrupt it. | [voice.py](voice.py) |
| **LLM routing** | **DeepSeek** (`deepseek-chat`) is the main chat and tool-calling model. **Groq** (`llama-3.3-70b-versatile`) does fast intent classification and is the fallback. **Claude** handles deep reasoning and screen/computer use. **Ollama** is an optional free local model. Each request is routed as *fast*, *balanced* or *deep*. | [llm_client.py](llm_client.py), [intent_classifier.py](intent_classifier.py) |
| **Tools** | About 100 function-calling tools (messages, calendar, files, browser, UI control, system, timers…). | [tool_registry.py](tool_registry.py), [tool_runtime.py](tool_runtime.py) |
| **Memory** | ChromaDB persistent vector store (`iris_memory/`) for long-term memory, plus a list of user rules and a "world model" file (contacts, defaults, about you). | [memory.py](memory.py), [world_model.py](world_model.py) |
| **Mac control** | AppleScript via `osascript` (Messages, Calendar, Reminders, Notes, Contacts, Finder, Chrome, System Settings), the Accessibility API, PyAutoGUI and Apple Vision OCR. | [mac_control.py](mac_control.py), [capabilities/](capabilities/) |
| **Autonomy** | A plan → act → verify loop for multi-step browser and desktop tasks. Uses Playwright/CDP, DOM grounding, a loop breaker and login detection. | [autonomy/](autonomy/) |
| **OAuth** | Local callback server on `localhost:9876`. Tokens are saved to `iris_tokens.json` (git-ignored) and refreshed automatically. | [oauth_manager.py](oauth_manager.py) |

## Features

- **Hands-free voice:** wake word, follow-up conversation without repeating it, barge-in to interrupt, and mic/voice mute from the UI.
- **Messaging:** send and quick-reply to iMessages, read the latest or group chats, summarize conversations, and Discord.
- **Calendar and reminders:** Apple Calendar, Google Calendar and Outlook; add, delete and complete items.
- **Morning briefing:** weather, schedule and context in one spoken summary.
- **Web:** Tavily web search, open URLs, Google and YouTube search, tab control, and running JavaScript or filling forms in Chrome.
- **Screen understanding:** screenshots, OCR, "what's on my screen", and clicking, typing, scrolling, hotkeys and drag by description.
- **Autonomous tasks:** "go to X and do Y" multi-step workflows with verification and auto-login from the Keychain.
- **Files and documents:** find, open, move, copy and delete files; create and edit Word and Excel documents.
- **System control:** volume, dark mode, Do Not Disturb, Bluetooth, media, launching and quitting apps, sleep/restart/shutdown, CPU, memory, storage and network stats.
- **Smart home:** HomeKit lights through Apple Shortcuts.
- **Timers** and adjustable speaking rate.
- **Proactive and aware:** background alerts, screen-event awareness, session tracking and a daily context log.
- **Memory:** remembers facts and rules across sessions.
- **Integrations:** Google, Microsoft, Discord and LinkedIn through OAuth.

## Setup

### Requirements

- macOS on Apple Silicon
- Python 3.10+
- Node.js 18+
- `ffmpeg` (needed by Whisper): `brew install ffmpeg`
- Optional: [Ollama](https://ollama.com) for a free local model

### 1. Clone and install the backend

```bash
git clone <your-repo-url> IrisOS
cd IrisOS
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
playwright install chromium
```

### 2. Configure secrets

```bash
cp .env.example .env
cp iris_world.example.json iris_world.json   # your contacts, defaults, about-you
```

Fill in `.env`. At minimum Iris needs `DEEPSEEK_API_KEY` and `GROQ_API_KEY`. The other keys each turn on one feature:

| Variable | Enables |
|---|---|
| `ANTHROPIC_API_KEY` | Deep reasoning, screen analysis, computer use |
| `TAVILY_API_KEY` | Web search |
| `GOOGLE_CLIENT_ID` / `_SECRET` | Gmail / Google Calendar (OAuth redirect: `http://localhost:9876/callback`) |
| `MICROSOFT_CLIENT_ID` / `_SECRET` | Outlook / Microsoft 365 |
| `DISCORD_*`, `LINKEDIN_*` | Discord and LinkedIn |
| `IRIS_USER_EMAIL`, `GOOGLE_CALENDAR_ID`, `IRIS_APPLE_CALENDARS` | Personal settings |

### 3. Install the frontend

```bash
cd frontend
npm install
```

### 4. Grant macOS permissions

In **System Settings → Privacy & Security**, give your terminal (or the Iris app) these permissions:
**Microphone**, **Accessibility**, **Screen Recording**, **Automation** (Messages, Calendar, Reminders, Chrome, System Events), and **Full Disk Access** (needed to read the Messages database).

### 5. Run

```bash
./start_iris.sh
```

This starts the Vite dev server and Electron, and Electron starts `server.py` and `main.py`. Say **"Hey Iris"**.

To run the parts separately:

```bash
source venv/bin/activate
python server.py          # FastAPI on :8000
python main.py            # voice loop
cd frontend && npm run electron:dev
```

### Building the app

```bash
cd frontend
npm run dist              # → frontend/dist-app/Iris-<version>-arm64.dmg
```

The packaged app looks for the Python backend at `~/Desktop/IrisOS`. Set `IRIS_PATH` to change that.

## Project layout

```
main.py, server.py          entry points (voice loop, API)
brain.py, tool_runtime.py   conversation + tool-calling runtime
llm_client.py               model routing and fallbacks
capabilities/               screen, browser, files, messages, app adapters
autonomy/                   autonomous multi-step task system
frontend/                   Electron + React + Three.js UI
docs/                       design notes and roadmaps
test_*.py, eval_phase0*.py  regression tests and routing evals
nightly_runner.py           overnight capability test run
```

## Tests

```bash
python -m unittest test_routing_regressions test_task_planner test_dom_grounding
python nightly_runner.py --report-only
```
