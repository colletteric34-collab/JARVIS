from __future__ import annotations
import asyncio, json, logging, time
from pathlib import Path
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Request, Response, Cookie, Depends
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse, HTMLResponse
from starlette.middleware.base import BaseHTTPMiddleware
from pydantic import BaseModel

from backend.config import cfg
from backend.memory.store import memory
from backend.ai_router import ai
from backend.agents.manager import agent_manager
from backend.integrations.n8n import n8n
from backend.security.permissions import permissions
from backend.security.auth import auth
from backend.computer.control import computer
from backend.voice.engine import voice
from backend.integrations.telegram import telegram
from backend.automations.briefing import generate_briefing
from backend.automations.scheduler import install_launchd_job, uninstall_launchd_job, get_schedule
from backend.tools.executor import executor, AGENT_TOOLS, TOOL_META
from backend.agents.orchestrator import orchestrator, Task, TaskStatus
from backend.events.store import event_store, Event, EventSeverity, EventStatus
from backend.watchdog.monitor import watchdog, register_default_checks
from backend.automations.persistent_scheduler import scheduler as persistent_scheduler
from backend.projects.awareness import project_awareness
from backend.intelligence.engine import proactive_engine
from backend.integrations.calendar_email import calendar_email

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(cfg.base_dir / "logs" / "jarvis.log"),
    ],
)
log = logging.getLogger("jarvis")
# Security: httpx logs full request URLs, which include the Telegram bot token.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

ws_clients: set[WebSocket] = set()


@asynccontextmanager
async def lifespan(app: FastAPI):
    cfg.ensure_dirs()
    memory.init()
    ai.init()
    auth.init()
    agent_manager.init()
    event_store.init()
    register_default_checks()
    persistent_scheduler.init()
    project_awareness.init(
        memory=memory, event_store=event_store,
        scheduler=persistent_scheduler, orchestrator=agent_manager.orchestrator if hasattr(agent_manager, 'orchestrator') else None,
    )
    proactive_engine.init(awareness=project_awareness)
    voice_ok = voice.init()
    log.info(f"Voice: {'ready' if voice_ok else 'no microphone'}")
    if telegram.configured:
        asyncio.create_task(telegram.poll(on_telegram_message))
        log.info("Telegram polling started")
    watchdog.start()
    persistent_scheduler.start()
    log.info("JARVIS online.")
    memory.save_memory("system", "JARVIS started", {"event": "startup", "time": time.time()})
    yield
    persistent_scheduler.stop()
    watchdog.stop()
    voice.cleanup()
    telegram.stop()
    event_store.close()
    memory.close()
    log.info("JARVIS shutting down.")


ALLOWED_ORIGINS = {
    f"http://localhost:{cfg.port}",
    f"http://127.0.0.1:{cfg.port}",
}

CSRF_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
CSRF_EXEMPT_PATHS = {"/api/auth/login", "/api/auth/status", "/api/auth/logout", "/login"}


class CSRFMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.method in CSRF_SAFE_METHODS:
            return await call_next(request)
        if request.url.path in CSRF_EXEMPT_PATHS:
            return await call_next(request)
        origin = request.headers.get("origin", "")
        if origin and origin not in ALLOWED_ORIGINS:
            return JSONResponse({"error": "Origin not allowed"}, status_code=403)
        csrf_header = request.headers.get("x-csrf-token", "")
        session_token = request.cookies.get("jarvis_session", "")
        if session_token and not auth.needs_setup:
            if not csrf_header or not auth.validate_csrf(session_token, csrf_header):
                return JSONResponse({"error": "Invalid CSRF token"}, status_code=403)
        return await call_next(request)


app = FastAPI(title="JARVIS", lifespan=lifespan)
app.add_middleware(CSRFMiddleware)
app.mount("/static", StaticFiles(directory=str(cfg.base_dir / "frontend")), name="static")


# --- Auth helpers ---
LOGIN_PAGE = """<!DOCTYPE html>
<html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>JARVIS — Login</title>
<style>
@import url('https://fonts.googleapis.com/css2?family=Rajdhani:wght@400;600&family=Share+Tech+Mono&display=swap');
:root{--bg:#0a0e17;--panel:#111827;--border:#1e3a5f;--accent:#0ea5e9;--text:#e2e8f0;--error:#ef4444}
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:'Rajdhani',sans-serif;background:var(--bg);color:var(--text);min-height:100vh;display:flex;align-items:center;justify-content:center}
.card{background:var(--panel);border:1px solid var(--border);border-radius:12px;padding:40px;width:360px;text-align:center}
.logo{font-family:'Share Tech Mono',monospace;font-size:32px;color:var(--accent);letter-spacing:6px;margin-bottom:8px}
.sub{color:#64748b;font-size:14px;margin-bottom:24px}
input{width:100%;background:var(--bg);border:1px solid var(--border);color:var(--text);padding:12px 16px;border-radius:6px;font-family:inherit;font-size:14px;margin-bottom:12px;outline:none}
input:focus{border-color:var(--accent)}
button{width:100%;background:var(--accent);border:none;color:white;padding:12px;border-radius:6px;cursor:pointer;font-family:inherit;font-size:14px;letter-spacing:1px;text-transform:uppercase}
button:hover{opacity:0.9}
.err{color:var(--error);font-size:13px;margin-top:8px;min-height:20px}
</style></head><body>
<div class="card">
<div class="logo">JARVIS</div>
<div class="sub" id="sub">Set your password to begin</div>
<form onsubmit="return login(event)">
<input type="password" id="pw" placeholder="Password" autocomplete="current-password" autofocus>
<button type="submit">ACCESS</button>
</form>
<div class="err" id="err"></div>
</div>
<script>
async function login(e){
  e.preventDefault();
  const pw=document.getElementById('pw').value;
  if(!pw)return false;
  const r=await fetch('/api/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({password:pw})});
  const d=await r.json();
  if(d.success){try{sessionStorage.setItem('jarvis_csrf',d.csrf_token||'')}catch(e){}location.href='/'}
  else{document.getElementById('err').textContent=d.error||'Access denied'}
  return false;
}
fetch('/api/auth/status').then(r=>r.json()).then(d=>{
  if(!d.needs_setup)document.getElementById('sub').textContent='Enter your password';
});
</script></body></html>"""


def get_session_token(request: Request) -> Optional[str]:
    return request.cookies.get("jarvis_session")


def require_auth(request: Request) -> bool:
    token = get_session_token(request)
    if not token or not auth.validate_session(token):
        raise HTTPException(status_code=401, detail="Authentication required")
    return True


# --- Auth endpoints (no auth needed) ---
@app.get("/login")
async def login_page():
    return HTMLResponse(LOGIN_PAGE)


@app.post("/api/auth/login")
async def api_login(request: Request):
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(400, "Invalid request")
    password = body.get("password", "")
    ip = request.client.host if request.client else "unknown"
    token = auth.login(password, ip)
    if not token:
        return JSONResponse({"success": False, "error": "Invalid password or rate limited"}, status_code=401)
    csrf = auth.get_csrf_token(token)
    response = JSONResponse({"success": True, "csrf_token": csrf})
    response.set_cookie(
        "jarvis_session", token, httponly=True, samesite="strict",
        max_age=86400 * 7, secure=False,  # local only
    )
    return response


@app.get("/api/auth/status")
async def api_auth_status():
    return {"needs_setup": auth.needs_setup}


@app.get("/api/auth/csrf")
async def api_csrf_token(request: Request):
    token = get_session_token(request)
    if not token or not auth.validate_session(token):
        raise HTTPException(401, "Not authenticated")
    return {"csrf_token": auth.get_csrf_token(token)}


@app.post("/api/auth/logout")
async def api_logout(request: Request):
    token = get_session_token(request)
    if token:
        auth.logout(token)
    response = JSONResponse({"success": True})
    response.delete_cookie("jarvis_session")
    return response


# --- Broadcast ---
async def broadcast(msg: dict):
    dead = set()
    for ws in ws_clients:
        try:
            await ws.send_json(msg)
        except Exception:
            dead.add(ws)
    ws_clients -= dead


# --- WebSocket ---
@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    origin = ws.headers.get("origin", "")
    if origin and origin not in ALLOWED_ORIGINS:
        await ws.close(code=4003, reason="Origin not allowed")
        return
    await ws.accept()
    cookies = ws.cookies
    token = cookies.get("jarvis_session", "")
    if not auth.validate_session(token):
        await ws.close(code=4001, reason="Authentication required")
        return
    ws_clients.add(ws)
    try:
        while True:
            data = await ws.receive_json()
            await handle_ws_message(ws, data)
    except WebSocketDisconnect:
        ws_clients.discard(ws)


async def handle_ws_message(ws: WebSocket, data: dict):
    action = data.get("action")
    if action == "chat":
        text = data.get("text", "")
        if not text:
            return

        # Handle slash commands
        if text.startswith("/"):
            result = await handle_command(text)
            await ws.send_json({"type": "chat_response", "agent": "system", "text": result})
            return

        memory.add_message("user", text)
        await ws.send_json({"type": "thinking", "agent": "jarvis"})
        agent_name = data.get("agent")
        stream = data.get("stream", True)

        if stream:
            if agent_name and agent_name != "auto":
                stream_iter = agent_manager.delegate_stream(agent_name, text)
            else:
                agent_name, stream_iter = await agent_manager.smart_delegate_stream(text)
            await ws.send_json({"type": "chat_stream_start", "agent": agent_name})
            full_text = []
            async for chunk in stream_iter:
                full_text.append(chunk)
                await ws.send_json({"type": "chat_stream", "agent": agent_name, "text": chunk})
            result = "".join(full_text)
            await ws.send_json({"type": "chat_stream_end", "agent": agent_name, "text": result})
        else:
            if agent_name and agent_name != "auto":
                result = await agent_manager.delegate(agent_name, text)
            else:
                agent_name, result = await agent_manager.smart_delegate(text)
            await ws.send_json({"type": "chat_response", "agent": agent_name, "text": result})

        memory.add_message("assistant", result, agent_name)
        await broadcast({"type": "activity", "agent": agent_name, "action": "responded"})

    elif action == "get_status":
        await ws.send_json({"type": "status", "data": get_system_status()})

    elif action == "get_agents":
        await ws.send_json({"type": "agents", "data": agent_manager.get_all_status()})

    elif action == "delegate":
        agent_name = data.get("agent", "")
        task = data.get("task", "")
        if agent_name and task:
            await ws.send_json({"type": "thinking", "agent": agent_name})
            result = await agent_manager.delegate(agent_name, task)
            await ws.send_json({"type": "task_result", "agent": agent_name, "result": result})

    elif action == "approve":
        aid = data.get("approval_id", "")
        if aid:
            ok = permissions.approve(str(aid))
            await ws.send_json({"type": "approved" if ok else "error", "id": aid,
                                "error": "" if ok else "Cannot approve (expired or invalid)"})

    elif action == "deny":
        aid = data.get("approval_id", "")
        if aid:
            ok = permissions.deny(str(aid))
            await ws.send_json({"type": "denied" if ok else "error", "id": aid})

    elif action == "get_memories":
        cat = data.get("category")
        mems = memory.get_memories(cat)
        await ws.send_json({"type": "memories", "data": mems})

    elif action == "search_memories":
        q = data.get("query", "")
        mems = memory.search_memories(q)
        await ws.send_json({"type": "memories", "data": mems})

    elif action == "save_memory":
        cat = data.get("category", "general")
        content = data.get("content", "")
        if content:
            mid = memory.save_memory(cat, content)
            await ws.send_json({"type": "memory_saved", "id": mid})

    elif action == "get_conversation":
        agent = data.get("agent", "jarvis")
        msgs = memory.get_conversation(agent)
        await ws.send_json({"type": "conversation", "data": msgs})

    elif action == "set_provider":
        name = data.get("provider", "")
        ok = ai.set_provider(name)
        await ws.send_json({"type": "provider_set", "success": ok, "active": ai.active_provider})

    elif action == "voice_start":
        def on_voice_text(text):
            asyncio.run_coroutine_threadsafe(
                handle_voice_input(ws, text), asyncio.get_event_loop()
            )
        voice.start_listening(on_voice_text)
        await ws.send_json({"type": "voice_status", "listening": True})

    elif action == "voice_stop":
        voice.stop_listening()
        await ws.send_json({"type": "voice_status", "listening": False})

    elif action == "voice_status":
        await ws.send_json({"type": "voice_status", **voice.get_status()})

    elif action == "voice_mute":
        muted = voice.toggle_mute()
        await ws.send_json({"type": "voice_status", **voice.get_status()})
        await broadcast({"type": "voice_state", "state": "muted" if muted else voice.state})

    elif action == "voice_interrupt":
        voice.interrupt()
        await ws.send_json({"type": "voice_status", **voice.get_status()})

    elif action == "voice_set":
        if "speed" in data:
            voice.speed = max(0.5, min(2.0, float(data["speed"])))
        if "voice" in data:
            voice.voice = data["voice"]
        if "wake_word" in data:
            voice.wake_word_enabled = bool(data["wake_word"])
        await ws.send_json({"type": "voice_status", **voice.get_status()})

    elif action == "voice_reset_conversation":
        voice.reset_conversation()
        await ws.send_json({"type": "voice_status", **voice.get_status()})

    elif action == "get_briefing":
        briefing = await generate_briefing()
        await ws.send_json({"type": "briefing", "text": briefing})

    elif action == "execute_tool":
        agent_name = data.get("agent", "jarvis")
        tool_name = data.get("tool", "")
        params = data.get("params", {})
        dry_run = data.get("dry_run", False)
        allowed = AGENT_TOOLS.get(agent_name, [])
        if tool_name not in allowed:
            await ws.send_json({"type": "tool_result", "data": {
                "success": False, "error": f"Tool '{tool_name}' not available to agent '{agent_name}'",
                "tool": tool_name, "output": "", "metadata": {}
            }})
            return
        result = await executor.execute(agent_name, tool_name, params, dry_run=dry_run)
        await ws.send_json({"type": "tool_result", "data": result.to_dict()})

    elif action == "orchestrate":
        tasks_data = data.get("tasks", [])
        if not tasks_data:
            await ws.send_json({"type": "error", "error": "No tasks provided"})
            return
        tasks = []
        for td in tasks_data:
            t = Task(
                agent=td.get("agent", "jarvis"),
                description=td.get("description", ""),
                depends_on=td.get("depends_on", []),
            )
            tasks.append(t)

        async def on_progress(task):
            await ws.send_json({"type": "task_progress", "task": task.to_dict()})

        await ws.send_json({"type": "orchestration_start", "tasks": [t.to_dict() for t in tasks]})
        results = await orchestrator.execute_plan(tasks, on_progress=on_progress)
        await ws.send_json({
            "type": "orchestration_complete",
            "tasks": [t.to_dict() for t in results],
            "summary": f"{sum(1 for t in results if t.status == TaskStatus.COMPLETED)}/{len(results)} tasks completed",
        })

    elif action == "emergency_stop":
        log.warning("EMERGENCY STOP triggered")
        memory.log_action("system", "emergency_stop")
        for a in agent_manager.agents.values():
            a.status = "stopped"
        voice.stop_listening()
        await broadcast({"type": "emergency_stop"})


async def handle_command(text: str) -> str:
    parts = text.strip().split(maxsplit=1)
    cmd = parts[0].lower()
    arg = parts[1] if len(parts) > 1 else ""

    if cmd == "/help":
        return """Available commands:
/help — show this list
/status — system health
/agents — agent status
/tasks — pending and completed tasks
/memory — inspect memory
/search <query> — search memory
/briefing — generate briefing
/approvals — pending approvals
/yes — approve pending action
/no — reject pending action
/tools — list available tools
/dryrun <agent> <tool> — test tool in dry-run mode"""

    elif cmd == "/status":
        s = get_system_status()
        return (f"Status: {s['status']}\n"
                f"AI: {s['ai']['active']}\n"
                f"Agents: {len(s['agents'])} loaded\n"
                f"Memories: {s['memory_count']}\n"
                f"Approvals: {s['pending_approvals']}\n"
                f"Telegram: {'connected' if s['telegram'] else 'off'}\n"
                f"Voice: {'ready' if s['voice']['microphone'] else 'no mic'}")

    elif cmd == "/agents":
        agents = agent_manager.get_all_status()
        return "\n".join(f"[{a['status']}] {a['name']} — {a['role']}" for a in agents)

    elif cmd == "/tasks":
        tasks = memory.get_tasks(limit=20)
        if not tasks:
            return "No tasks recorded."
        return "\n".join(f"[{t['status']}] {t['agent']}: {t['task'][:80]}" for t in tasks)

    elif cmd == "/memory":
        mems = memory.get_memories(limit=10)
        if not mems:
            return "No memories stored."
        return "\n".join(f"[{m['category']}] {m['content'][:100]}" for m in mems)

    elif cmd == "/search":
        if not arg:
            return "Usage: /search <query>"
        results = memory.search_memories(arg)
        if not results:
            return f"No memories matching '{arg}'"
        return "\n".join(f"[{m['category']}] {m['content'][:100]}" for m in results)

    elif cmd == "/briefing":
        return await generate_briefing()

    elif cmd == "/approvals":
        pending = permissions.get_pending()
        if not pending:
            return "No pending approvals."
        lines = []
        for p in pending:
            remaining = max(0, int(p["expires_at"] - time.time()))
            lines.append(f"[{p['id']}] {p['agent']}: {p['tool']} ({remaining}s left)\n  params: {json.dumps(p.get('params', {}))[:200]}")
        return "\n".join(lines)

    elif cmd == "/yes":
        pending = permissions.get_pending()
        if not pending:
            return "Nothing to approve."
        if arg:
            target = [p for p in pending if p["id"] == arg]
            if not target:
                return f"No pending approval with id '{arg}'"
            p = target[0]
        else:
            p = pending[0]
        ok = permissions.approve(p["id"])
        if ok:
            return f"Approved: {p['tool']} from {p['agent']} (id={p['id']})"
        return f"Cannot approve (expired or already handled)"

    elif cmd == "/no":
        pending = permissions.get_pending()
        if not pending:
            return "Nothing to reject."
        if arg:
            target = [p for p in pending if p["id"] == arg]
            if not target:
                return f"No pending approval with id '{arg}'"
            p = target[0]
        else:
            p = pending[0]
        ok = permissions.deny(p["id"])
        if ok:
            return f"Rejected: {p['tool']} from {p['agent']} (id={p['id']})"
        return f"Cannot reject (expired or already handled)"

    elif cmd == "/tools":
        lines = []
        for tool_name, meta in TOOL_META.items():
            agents = ", ".join(meta.get("agents", []))
            d = "⚠️" if meta.get("destructive") else "✓"
            lines.append(f"{d} {tool_name} — agents: [{agents}]")
        return "\n".join(lines)

    return f"Unknown command: {cmd}. Type /help for available commands."


async def handle_voice_input(ws: WebSocket, text: str):
    memory.add_message("user", text, "jarvis")
    await ws.send_json({"type": "voice_input", "text": text})
    await broadcast({"type": "voice_state", "state": "thinking"})
    await broadcast({"type": "activity", "agent": "jarvis", "action": "voice_input"})

    # Build context from conversation history and memory
    conv_messages = voice.get_conversation_messages()
    context_parts = []
    mem_results = memory.search_memories(text, limit=3)
    if mem_results:
        context_parts.append("Relevant memories:\n" + "\n".join(
            f"- {m.get('content', '')[:200]}" for m in mem_results if m.get("score", 0) > 0.4
        ))
    context = "\n".join(context_parts)

    await ws.send_json({"type": "chat_stream_start", "agent": "jarvis"})
    full_text = []
    async for chunk in agent_manager.delegate_stream("jarvis", text, context):
        full_text.append(chunk)
        await ws.send_json({"type": "chat_stream", "agent": "jarvis", "text": chunk})
    result = "".join(full_text)
    await ws.send_json({"type": "chat_stream_end", "agent": "jarvis", "text": result})

    memory.add_message("assistant", result, "jarvis")
    voice.conversation.add_turn("assistant", result)
    await broadcast({"type": "voice_state", "state": "speaking"})
    await voice.speak(result[:500])
    await broadcast({"type": "voice_state", "state": "listening" if voice.listening else "idle"})


async def on_telegram_message(text: str, chat_id: str):
    memory.add_message("user", f"[Telegram] {text}", "jarvis")

    # Handle telegram commands
    if text.startswith("/"):
        result = await handle_command(text)
    else:
        agent_name, result = await agent_manager.smart_delegate(text)

    memory.add_message("assistant", result, "jarvis")
    await telegram.send(f"🤖 {result[:4000]}")
    await broadcast({"type": "activity", "agent": "jarvis", "action": "telegram_response"})


# --- REST API ---
class ChatRequest(BaseModel):
    text: str
    agent: str = "jarvis"


class ToolRequest(BaseModel):
    agent: str = "jarvis"
    tool: str
    params: dict = {}
    dry_run: bool = False


@app.post("/api/chat")
async def api_chat(req: ChatRequest, authorized: bool = Depends(require_auth)):
    memory.add_message("user", req.text)
    if req.agent == "auto":
        agent_name, result = await agent_manager.smart_delegate(req.text)
    else:
        agent_name = req.agent
        result = await agent_manager.delegate(req.agent, req.text)
    memory.add_message("assistant", result, agent_name)
    return {"agent": agent_name, "text": result}


@app.get("/api/status")
async def api_status():
    return get_system_status()


@app.get("/api/agents")
async def api_agents(authorized: bool = Depends(require_auth)):
    return agent_manager.get_all_status()


@app.get("/api/memories")
async def api_memories(category: str | None = None, q: str | None = None, authorized: bool = Depends(require_auth)):
    if q:
        return memory.search_memories(q)
    return memory.get_memories(category)


@app.get("/api/actions")
async def api_actions(agent: str | None = None, authorized: bool = Depends(require_auth)):
    return memory.get_actions(agent)


@app.get("/api/tasks")
async def api_tasks(agent: str | None = None, status: str | None = None, authorized: bool = Depends(require_auth)):
    return memory.get_tasks(agent, status)


@app.get("/api/approvals")
async def api_approvals(authorized: bool = Depends(require_auth)):
    return permissions.get_pending()


@app.post("/api/approve/{aid}")
async def api_approve(aid: str, authorized: bool = Depends(require_auth)):
    return {"success": permissions.approve(aid)}


@app.post("/api/deny/{aid}")
async def api_deny(aid: str, authorized: bool = Depends(require_auth)):
    return {"success": permissions.deny(aid)}


@app.get("/api/n8n/health")
async def api_n8n_health():
    return await n8n.get_health()


@app.get("/api/n8n/workflows")
async def api_n8n_workflows(authorized: bool = Depends(require_auth)):
    return await n8n.get_workflows()


@app.get("/api/system")
async def api_system_info(authorized: bool = Depends(require_auth)):
    return computer.get_system_info()


@app.get("/api/voice")
async def api_voice_status(authorized: bool = Depends(require_auth)):
    return voice.get_status()


@app.get("/api/voice/voices")
async def api_voice_list(authorized: bool = Depends(require_auth)):
    return {"voices": voice.get_available_voices()}


@app.post("/api/voice/test-mic")
async def api_voice_test_mic(authorized: bool = Depends(require_auth)):
    return voice.test_microphone()


@app.post("/api/voice/test-speaker")
async def api_voice_test_speaker(authorized: bool = Depends(require_auth)):
    return await voice.test_speaker()


@app.get("/api/voice/conversation")
async def api_voice_conversation(authorized: bool = Depends(require_auth)):
    return {"messages": voice.get_conversation_messages(), "active": voice.conversation.active}


@app.get("/api/memory")
async def api_memory_list(
    category: str | None = None, limit: int = 50,
    authorized: bool = Depends(require_auth),
):
    return {"memories": memory.get_memories(category=category, limit=limit)}


@app.get("/api/memory/search")
async def api_memory_search(
    q: str = "", limit: int = 20, category: str | None = None,
    authorized: bool = Depends(require_auth),
):
    if not q:
        return {"results": []}
    results = memory.search_memories(q, limit=limit, category=category)
    return {"results": results}


@app.get("/api/memory/stats")
async def api_memory_stats(authorized: bool = Depends(require_auth)):
    return memory.get_memory_stats()


@app.post("/api/memory")
async def api_memory_save(request: Request, authorized: bool = Depends(require_auth)):
    body = await request.json()
    content = body.get("content", "")
    category = body.get("category", "fact")
    importance = body.get("importance", 5)
    if not content:
        return {"success": False, "error": "No content"}
    mid = memory.save_memory(category, content, importance=importance)
    if not mid:
        return {"success": False, "error": "Blocked (may contain credentials)"}
    return {"success": True, "id": mid}


@app.put("/api/memory/{mid}")
async def api_memory_update(mid: str, request: Request, authorized: bool = Depends(require_auth)):
    body = await request.json()
    ok = memory.update_memory(
        mid, content=body.get("content"), category=body.get("category"),
        importance=body.get("importance"),
    )
    return {"success": ok}


@app.delete("/api/memory/{mid}")
async def api_memory_delete(mid: str, authorized: bool = Depends(require_auth)):
    memory.delete_memory(mid)
    return {"success": True}


@app.get("/api/memory/activity")
async def api_memory_activity(limit: int = 50, authorized: bool = Depends(require_auth)):
    rows = memory._db.execute(
        "SELECT mu.*, m.content, m.category FROM memory_usage mu "
        "LEFT JOIN memories m ON mu.memory_id = m.id "
        "ORDER BY mu.timestamp DESC LIMIT ?", (limit,)
    ).fetchall()
    return {"activity": [dict(r) for r in rows]}


@app.post("/api/memory/sync")
async def api_memory_sync(authorized: bool = Depends(require_auth)):
    return memory.sync_to_qdrant()


@app.get("/api/briefing")
async def api_briefing(authorized: bool = Depends(require_auth)):
    return {"text": await generate_briefing()}


@app.post("/api/telegram/send")
async def api_telegram_send(req: ChatRequest, authorized: bool = Depends(require_auth)):
    if not telegram.configured:
        return {"success": False, "error": "Telegram not configured"}
    ok = await telegram.send(req.text)
    return {"success": ok}


@app.post("/api/tools/execute")
async def api_tool_execute(req: ToolRequest, authorized: bool = Depends(require_auth)):
    allowed = AGENT_TOOLS.get(req.agent, [])
    if req.tool not in allowed:
        return {"success": False, "error": f"Tool '{req.tool}' not available to agent '{req.agent}'"}
    result = await executor.execute(req.agent, req.tool, req.params, dry_run=req.dry_run)
    return result.to_dict()


@app.get("/api/tools")
async def api_tools(authorized: bool = Depends(require_auth)):
    return {name: {"destructive": meta.get("destructive", False), "agents": meta.get("agents", [])}
            for name, meta in TOOL_META.items()}


@app.get("/api/schedule")
async def api_schedule(authorized: bool = Depends(require_auth)):
    return get_schedule()


@app.post("/api/schedule")
async def api_set_schedule(request: Request, authorized: bool = Depends(require_auth)):
    body = await request.json()
    hour = int(body.get("hour", 8))
    minute = int(body.get("minute", 0))
    ok = install_launchd_job(hour, minute)
    return {"success": ok, "schedule": get_schedule()}


@app.delete("/api/schedule")
async def api_delete_schedule(authorized: bool = Depends(require_auth)):
    ok = uninstall_launchd_job()
    return {"success": ok}


@app.get("/api/security")
async def api_security_status(authorized: bool = Depends(require_auth)):
    return get_security_status()


# --- Stage 4: Computer Control, Agent Activity, Task Management ---

@app.get("/api/computer/status")
async def api_computer_status(authorized: bool = Depends(require_auth)):
    return await computer.get_status()

@app.get("/api/computer/active-app")
async def api_computer_active_app(authorized: bool = Depends(require_auth)):
    return await computer.get_active_app()

@app.get("/api/computer/window")
async def api_computer_window(authorized: bool = Depends(require_auth)):
    return await computer.get_window_info()

@app.get("/api/computer/system")
async def api_computer_system(authorized: bool = Depends(require_auth)):
    return computer.get_system_info()

@app.get("/api/agents/activity")
async def api_agents_activity(authorized: bool = Depends(require_auth)):
    return {
        "agents": agent_manager.get_all_status(),
        "active_tasks": agent_manager.get_active_tasks(),
    }

@app.get("/api/tasks/history")
async def api_task_history(limit: int = 20, authorized: bool = Depends(require_auth)):
    return {"history": orchestrator.get_history(limit=min(limit, 100))}

@app.get("/api/tasks/active")
async def api_tasks_active(authorized: bool = Depends(require_auth)):
    return {"plans": orchestrator.get_active_plans()}


# -- Calendar/Email API (read-only) --
@app.get("/api/calendar/events")
async def api_calendar_events(limit: int = 10, authorized: bool = Depends(require_auth)):
    return {"events": calendar_email.get_upcoming_events(limit)}

@app.get("/api/calendar/today")
async def api_calendar_today(authorized: bool = Depends(require_auth)):
    return {"events": calendar_email.get_today_events()}

@app.get("/api/email/recent")
async def api_email_recent(limit: int = 10, authorized: bool = Depends(require_auth)):
    return {"emails": calendar_email.get_recent_emails(limit)}

@app.get("/api/email/unread")
async def api_email_unread(authorized: bool = Depends(require_auth)):
    return {"emails": calendar_email.get_unread_emails(), "count": calendar_email.get_unread_count()}

@app.get("/api/context/summary")
async def api_context_summary(authorized: bool = Depends(require_auth)):
    return calendar_email.get_context_summary()

# -- Intelligence API --
@app.get("/api/intelligence/recommendations")
async def api_intelligence_recs(include_dismissed: bool = False, authorized: bool = Depends(require_auth)):
    return {"recommendations": proactive_engine.get_recommendations(include_dismissed=include_dismissed)}

@app.post("/api/intelligence/analyze")
async def api_intelligence_analyze(authorized: bool = Depends(require_auth)):
    new_recs = await proactive_engine.analyze()
    return {"new_recommendations": [r.to_dict() for r in new_recs]}

@app.post("/api/intelligence/recommendations/{rec_id}/dismiss")
async def api_intelligence_dismiss(rec_id: str, authorized: bool = Depends(require_auth)):
    return {"ok": proactive_engine.dismiss_recommendation(rec_id)}

@app.post("/api/intelligence/recommendations/{rec_id}/act")
async def api_intelligence_act(rec_id: str, authorized: bool = Depends(require_auth)):
    return {"ok": proactive_engine.act_on_recommendation(rec_id)}

@app.get("/api/intelligence/status")
async def api_intelligence_status(authorized: bool = Depends(require_auth)):
    return proactive_engine.get_status()

# -- Project Awareness API --
@app.get("/api/projects/overview")
async def api_projects_overview(authorized: bool = Depends(require_auth)):
    return project_awareness.get_system_overview()

@app.get("/api/projects/summary/{project}")
async def api_project_summary(project: str, authorized: bool = Depends(require_auth)):
    return project_awareness.get_project_summary(project).to_dict()

@app.get("/api/projects/search")
async def api_project_search(q: str = "", authorized: bool = Depends(require_auth)):
    return {"results": project_awareness.search_context(q)}

# -- Scheduler API --
@app.get("/api/scheduler/jobs")
async def api_scheduler_jobs(status: str = None, authorized: bool = Depends(require_auth)):
    return {"jobs": [j.to_dict() for j in persistent_scheduler.list_jobs(status=status)]}

@app.get("/api/scheduler/jobs/{job_id}")
async def api_scheduler_job(job_id: str, authorized: bool = Depends(require_auth)):
    j = persistent_scheduler.get_job(job_id)
    if not j:
        raise HTTPException(404, "Job not found")
    return j.to_dict()

@app.post("/api/scheduler/jobs/{job_id}/pause")
async def api_scheduler_pause(job_id: str, authorized: bool = Depends(require_auth)):
    return {"ok": persistent_scheduler.pause_job(job_id)}

@app.post("/api/scheduler/jobs/{job_id}/resume")
async def api_scheduler_resume(job_id: str, authorized: bool = Depends(require_auth)):
    return {"ok": persistent_scheduler.resume_job(job_id)}

@app.post("/api/scheduler/jobs/{job_id}/cancel")
async def api_scheduler_cancel(job_id: str, authorized: bool = Depends(require_auth)):
    return {"ok": persistent_scheduler.cancel_job(job_id)}

@app.get("/api/scheduler/history")
async def api_scheduler_history(job_id: str = None, authorized: bool = Depends(require_auth)):
    return {"history": persistent_scheduler.get_history(job_id=job_id)}

# -- Watchdog API --
@app.get("/api/watchdog/status")
async def api_watchdog_status(authorized: bool = Depends(require_auth)):
    return watchdog.get_status()

@app.get("/api/watchdog/component/{name}")
async def api_watchdog_component(name: str, authorized: bool = Depends(require_auth)):
    c = watchdog.get_component(name)
    if not c:
        raise HTTPException(404, "Component not found")
    return c

@app.post("/api/watchdog/check/{name}")
async def api_watchdog_check(name: str, authorized: bool = Depends(require_auth)):
    state = await watchdog.check_component(name)
    return state.to_dict()

@app.post("/api/watchdog/check-all")
async def api_watchdog_check_all(authorized: bool = Depends(require_auth)):
    results = await watchdog.check_all()
    return {n: s.to_dict() for n, s in results.items()}

@app.get("/api/watchdog/failures")
async def api_watchdog_failures(authorized: bool = Depends(require_auth)):
    return {"failures": watchdog.get_failure_history()}

# -- Events API --
@app.get("/api/events")
async def api_events(
    event_type: str | None = None,
    source: str | None = None,
    severity: str | None = None,
    status: str | None = None,
    min_severity: str | None = None,
    hours: int | None = None,
    limit: int = 50,
    authorized: bool = Depends(require_auth),
):
    since = time.time() - hours * 3600 if hours else None
    events = event_store.query(
        event_type=event_type, source=source, severity=severity,
        status=status, min_severity=min_severity, since=since, limit=limit,
    )
    return {"events": [e.to_dict() for e in events]}

@app.get("/api/events/summary")
async def api_events_summary(hours: int = 24, authorized: bool = Depends(require_auth)):
    return event_store.get_recent_summary(hours)

@app.get("/api/events/{event_id}")
async def api_event_get(event_id: str, authorized: bool = Depends(require_auth)):
    e = event_store.get(event_id)
    if not e:
        raise HTTPException(404, "Event not found")
    return e.to_dict()

@app.put("/api/events/{event_id}/status")
async def api_event_update_status(event_id: str, request: Request, authorized: bool = Depends(require_auth)):
    body = await request.json()
    new_status = body.get("status")
    if not new_status:
        raise HTTPException(400, "Missing status")
    if not event_store.update_status(event_id, new_status):
        raise HTTPException(400, "Invalid status or event not found")
    return {"ok": True}


@app.get("/")
async def serve_dashboard(request: Request):
    token = request.cookies.get("jarvis_session")
    if auth.needs_setup:
        return HTMLResponse(LOGIN_PAGE)
    if token and auth.validate_session(token):
        return FileResponse(str(cfg.base_dir / "frontend" / "index.html"))
    return HTMLResponse(LOGIN_PAGE)


def get_system_status() -> dict:
    from backend.memory.qdrant import is_available as qdrant_available
    return {
        "status": "online",
        "uptime": time.time(),
        "ai": ai.get_status(),
        "agents": agent_manager.get_all_status(),
        "pending_approvals": len(permissions.get_pending()),
        "memory_count": len(memory.get_memories(limit=1000)),
        "voice": voice.get_status(),
        "telegram": telegram.configured,
        "auth": not auth.needs_setup,
        "tools": list(TOOL_META.keys()),
        "briefing_schedule": get_schedule(),
        "security": get_security_status(),
    }


def get_security_status() -> dict:
    from backend.memory.qdrant import is_available as qdrant_available, EMBEDDING_MODEL
    return {
        "auth_configured": not auth.needs_setup,
        "bind_address": f"{cfg.host}:{cfg.port}",
        "localhost_only": cfg.host in ("127.0.0.1", "localhost"),
        "websocket_origin_check": True,
        "csrf_protection": True,
        "approval_expiration_seconds": 300,
        "tool_execution_sandboxed": True,
        "memory_search_mode": "semantic" if qdrant_available() else "sqlite_keyword",
        "embedding_model": EMBEDDING_MODEL if qdrant_available() else None,
        "rate_limit_persistent": True,
        "credential_files_protected": True,
    }


def main():
    import uvicorn
    cfg.ensure_dirs()
    uvicorn.run(
        "backend.main:app",
        host=cfg.host,
        port=cfg.port,
        reload=False,
        log_level="info",
    )


if __name__ == "__main__":
    main()
