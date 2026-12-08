# JARVIS V2 Report
**Date:** 2026-12-05  
**Baseline:** 33/33 tests passing (V1)

## What Changed

### 1. Authentication & Security (Priority 2)
- `backend/security/auth.py` — PBKDF2 password hashing, rate limiting (5 attempts/5min lockout), 7-day sessions
- Login page served at `/` for unauthenticated users, Iron Man themed
- Cookie-based sessions (`jarvis_session`, httponly, samesite=strict)
- First visit sets password (setup mode)
- REST endpoints: `/api/auth/login`, `/api/auth/status`, `/api/auth/logout`
- WebSocket auth check on connect
- All sensitive API endpoints protected with `Depends(require_auth)`

### 2. Tool Execution Framework (Priority 1)
- `backend/tools/executor.py` — 9 tools with allowlisted execution
- **Tools:** read_file, write_file, list_files, run_command, search_web, n8n_workflows, n8n_executions, save_memory, search_memory
- Per-agent tool permissions (developer gets run_command, researcher gets search_web, etc.)
- Safe path validation: only ~/JARVIS, ~/Desktop, ~/Documents, ~/Downloads
- Safe command allowlist: ls, cat, grep, git, curl, python3, node, etc.
- Blocked: sudo, rm -rf /, shutdown, killall, etc.
- Destructive tools require permission approval
- Dry-run mode for testing
- Auto-backup before file writes
- All executions logged to action_log
- REST: `/api/tools/execute`, `/api/tools`
- WebSocket: `execute_tool` action

### 3. Slash Commands
- `/help`, `/status`, `/agents`, `/tasks`, `/memory`, `/search`, `/briefing`
- `/approvals`, `/yes`, `/no` — approval management
- `/tools` — list available tools
- Works in dashboard chat AND Telegram

### 4. Qdrant Semantic Memory (Priority 4)
- `backend/memory/qdrant.py` — vector search with SQLite fallback
- Dual-write: every `save_memory()` writes SQLite + Qdrant
- `search_memories()` tries Qdrant first, falls back to SQLite LIKE
- Supports sentence-transformers (all-MiniLM-L6-v2) or hash-based fallback
- Collection: `jarvis_memories`, 384-dim cosine similarity
- Graceful degradation: if Qdrant is down, everything still works

### 5. Scheduled Daily Briefings (Priority 5)
- `backend/automations/scheduler.py` — macOS launchd integration
- Installs `com.jarvis.briefing` plist for daily execution
- Standalone `scripts/send_briefing.py` runs without the server
- Configurable time (default 8:00 AM)
- Sends briefing via Telegram
- REST: `GET/POST/DELETE /api/schedule`

### 6. Smart Auto-Routing Enhancement
- Chat input defaults to AUTO-ROUTE
- Telegram messages also use smart_delegate
- "Thinking" indicator sent before AI responds

### 7. Main.py Rewrite
- Auth middleware on all sensitive endpoints
- Tool execution API
- Schedule management API
- Slash command handler
- Login page with Iron Man theming
- WebSocket auth enforcement

## Files Created
- `backend/security/auth.py`
- `backend/tools/__init__.py`
- `backend/tools/executor.py`
- `backend/memory/qdrant.py`
- `backend/automations/scheduler.py`

## Files Modified
- `backend/main.py` — full rewrite with auth, tools, commands, schedule
- `backend/memory/store.py` — Qdrant dual-write + semantic search fallback

## Not Yet Done (Future Priorities)
- Voice improvements (P6): self-voice suppression, format conversion
- Dashboard upgrades (P7): streaming chat, tool execution history panel
- Agent coordination (P8): multi-agent task chains
- Full regression test suite expansion
- Qdrant backfill of existing memories

## Architecture
```
Browser → Login Page (if no session)
       → Dashboard (if authenticated)
       → WebSocket (auth check on connect)
           → Slash commands (/help, /status, etc.)
           → Smart delegate → Agent → Tool executor
           → Voice → Whisper → Agent → TTS
       → REST API (Depends(require_auth))
           → /api/tools/execute
           → /api/schedule
           → /api/auth/*

Telegram → Smart delegate → Agent → Response
        → Slash commands work here too

launchd → send_briefing.py → Telegram (daily at configured time)

Memory: SQLite (always) + Qdrant (when available, semantic search)
```
