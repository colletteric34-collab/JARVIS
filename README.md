# JARVIS — Personal AI Assistant

A self-hosted AI assistant that runs on a Mac. It routes requests to specialist AI agents, remembers past conversations, connects to n8n automations and Telegram, and requires human approval before any risky action.

> Personal portfolio project, built with AI coding tools (Claude Code) and maintained by me.

## What it does

- **Multi-model AI router**: Claude (primary), Grok, or a local model through LM Studio, with automatic fallback if a provider fails
- **Specialist agents**: an intent classifier routes each request to a developer, automation, research, creative or general agent
- **Memory**: SQLite for structured history, plus optional Qdrant vector search for "what did we talk about…" recall
- **Integrations**: n8n workflows (health and workflow listing), Telegram bot, scheduled daily briefing
- **Safety layer**: allow-list for shell commands, approval queue for destructive actions, hard blocks on trading, money movement and credential exposure
- **Dashboard**: single-page web UI over a FastAPI REST and WebSocket API (75 routes)
- **Voice (optional)**: wake phrase, speech-to-text and text-to-speech

## Architecture

```mermaid
flowchart LR
    U[Browser dashboard] -->|REST + WebSocket| API[FastAPI backend]
    T[Telegram] --> API
    API --> SEC[Security layer<br/>auth · CSRF · rate limit · approvals]
    SEC --> ORC[Agent orchestrator]
    ORC --> INT[Intent classifier]
    ORC --> AG[Specialist agents]
    AG --> R[AI router]
    R --> C[Claude API]
    R --> G[Grok API]
    R --> L[LM Studio · local]
    AG --> TOOLS[Tool executor<br/>allow-listed commands]
    AG --> MEM[(SQLite)]
    AG --> Q[(Qdrant vectors)]
    API --> N8N[n8n workflows]
    API --> SCH[Scheduler · briefings]
```

| Folder | Purpose |
|---|---|
| `backend/main.py` | FastAPI app, routes, WebSocket |
| `backend/agents/` | intent routing, orchestrator, specialists |
| `backend/ai_router.py` | provider selection and fallback |
| `backend/security/` | login, sessions, CSRF, permission rules |
| `backend/memory/` | SQLite store and Qdrant client |
| `backend/integrations/` | n8n, Telegram, notifications |
| `backend/automations/` | scheduler and daily briefing |
| `frontend/index.html` | dashboard |
| `tests/` | automated test suites |

## Setup

Requirements: macOS, Python 3.12, and optionally Docker for Qdrant and n8n.

```bash
git clone <this-repo> JARVIS && cd JARVIS
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.template .env        # then fill in your own keys
./start.sh                   # dashboard at http://127.0.0.1:3001
```

All secrets live in `.env`, which Git never tracks. See `.env.template` for every setting. Leave a key blank to disable that integration.

## Tests

```bash
python -m pytest -q
```

Each suite runs in an isolated temporary folder with no API keys, so tests never touch real data or call external services. Last run: **17 passed, 2 skipped**. The skipped ones are the voice suite, which needs the optional voice libraries, and the live-server check, which runs with `JARVIS_LIVE=1` while JARVIS is running.

## Security notes

- Binds to `127.0.0.1` only by default
- Passwords hashed with PBKDF2-SHA256 (100k iterations); sessions with CSRF tokens; login rate limiting
- HTTP client logging is limited so API tokens never reach log files
- Financial actions (trades, transfers) are blocked outright, not just gated

## Known limitations

- `backend/main.py` is a large single file and should be split into routers
- Most test suites are script-style checks wrapped by pytest. Some only check that the dashboard contains certain elements and are not true behavior tests.
- Voice and computer-control features are macOS-only and were not tested in CI
- No Docker setup for JARVIS itself yet

## Roadmap

- Split routes into FastAPI routers and add unit tests per module
- GitHub Actions CI running the test suite
- Dockerfile and docker-compose with Qdrant
- Short demo video and screenshots
