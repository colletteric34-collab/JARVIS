"""JARVIS Daily Briefing — upgraded with Stage 5 systems."""
from __future__ import annotations
import logging, time
from datetime import datetime

from backend.ai_router import ai
from backend.memory.store import memory
from backend.integrations.n8n import n8n
from backend.agents.manager import agent_manager

log = logging.getLogger("jarvis.briefing")


async def generate_briefing() -> str:
    sections = []

    # n8n health
    try:
        health = await n8n.get_health()
        if health.get("connected"):
            n8n_text = f"n8n: {health['active_workflows']} active workflows, {health['recent_failures']} recent failures"
            if health["recent_failures"] > 0:
                n8n_text += " ⚠️"
            sections.append(n8n_text)
    except Exception:
        sections.append("n8n: Unable to connect")

    # Agent status
    statuses = agent_manager.get_all_status()
    working = [a for a in statuses if a["status"] == "working"]
    errors = [a for a in statuses if a["status"] == "error"]
    agent_text = f"Agents: {len(statuses)} loaded"
    if working:
        agent_text += f", {len(working)} working"
    if errors:
        agent_text += f", {len(errors)} errors ⚠️"
    sections.append(agent_text)

    # Recent tasks
    tasks = memory.get_tasks(limit=5)
    if tasks:
        completed = [t for t in tasks if t["status"] == "completed"]
        pending = [t for t in tasks if t["status"] == "pending"]
        sections.append(f"Tasks: {len(completed)} completed, {len(pending)} pending (last 5)")

    # Pending approvals
    from backend.security.permissions import permissions
    pending_approvals = permissions.get_pending()
    if pending_approvals:
        sections.append(f"⚠️ {len(pending_approvals)} actions waiting for your approval")

    # Memory count
    mems = memory.get_memories(limit=1000)
    sections.append(f"Memory: {len(mems)} items stored")

    # AI status
    try:
        ai_status = ai.get_status()
        active = ai_status.get("active", "")
        if active and active in ai_status.get("providers", {}):
            sections.append(f"AI: {ai_status['providers'][active]['name']} active")
        else:
            sections.append("AI: No provider active")
    except Exception:
        sections.append("AI: Status unavailable")

    # --- Stage 5 additions ---

    # Watchdog / component health
    try:
        from backend.watchdog.monitor import watchdog
        wd_status = watchdog.get_status()
        healthy = wd_status.get("healthy_count", 0)
        total = wd_status.get("total_count", 0)
        icon = "✅" if healthy == total else "⚠️"
        sections.append(f"System Health: {healthy}/{total} components healthy {icon}")
    except Exception:
        pass

    # Recent events summary
    try:
        from backend.events.store import event_store
        summary = event_store.get_recent_summary(hours=24)
        total_events = summary.get("total", 0)
        by_sev = summary.get("by_severity", {})
        errors = by_sev.get("error", 0) + by_sev.get("critical", 0)
        event_text = f"Events (24h): {total_events} total"
        if errors > 0:
            event_text += f", {errors} errors ⚠️"
        sections.append(event_text)
    except Exception:
        pass

    # Scheduled jobs
    try:
        from backend.automations.persistent_scheduler import scheduler
        jobs = scheduler.list_jobs(status="active")
        if jobs:
            next_job = min(jobs, key=lambda j: j.next_run)
            from datetime import datetime as dt
            next_time = dt.fromtimestamp(next_job.next_run).strftime("%I:%M %p")
            sections.append(f"Schedules: {len(jobs)} active, next: {next_job.name} at {next_time}")
    except Exception:
        pass

    # Proactive recommendations
    try:
        from backend.intelligence.engine import proactive_engine
        recs = proactive_engine.get_recommendations()
        if recs:
            high = [r for r in recs if r["priority"] in ("high", "critical")]
            sections.append(f"Recommendations: {len(recs)} active ({len(high)} high priority)")
    except Exception:
        pass

    # Calendar
    try:
        from backend.integrations.calendar_email import calendar_email
        today_events = calendar_email.get_today_events()
        if today_events:
            sections.append(f"Calendar: {len(today_events)} events today")
            for e in today_events[:3]:
                sections.append(f"  📅 {e.get('start', '')[11:16]} {e.get('title', 'Untitled')}")
    except Exception:
        pass

    # Email
    try:
        from backend.integrations.calendar_email import calendar_email
        unread = calendar_email.get_unread_count()
        if unread > 0:
            sections.append(f"Email: {unread} unread")
    except Exception:
        pass

    now = datetime.now().strftime("%A, %B %d, %Y at %I:%M %p")
    header = f"📋 JARVIS Daily Briefing — {now}"

    briefing = header + "\n\n" + "\n".join(f"• {s}" for s in sections)

    # Ask AI for a summary/recommendation
    try:
        summary = await ai.complete(
            messages=[{"role": "user", "content": f"Given this system status, give me a one-paragraph summary and top priority:\n\n{briefing}"}],
            system="You are JARVIS. Be concise and actionable. One paragraph max.",
            max_tokens=300,
        )
        briefing += f"\n\n💡 {summary}"
    except Exception:
        pass

    memory.save_memory("briefing", briefing, {"date": now})
    return briefing


async def send_briefing_to_telegram():
    from backend.integrations.telegram import telegram
    if not telegram.configured:
        return
    briefing = await generate_briefing()
    await telegram.send_alert("Daily Briefing", briefing)
