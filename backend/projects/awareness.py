"""JARVIS Project Awareness — aggregates data from memory, tasks, events, and schedules."""
from __future__ import annotations
import logging, time
from dataclasses import dataclass, field

log = logging.getLogger("jarvis.projects")


@dataclass
class ProjectSummary:
    name: str
    memories: list[dict] = field(default_factory=list)
    tasks: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    schedules: list[dict] = field(default_factory=list)
    stats: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "memory_count": len(self.memories),
            "task_count": len(self.tasks),
            "event_count": len(self.events),
            "schedule_count": len(self.schedules),
            "stats": self.stats,
            "recent_memories": self.memories[:10],
            "recent_tasks": self.tasks[:10],
            "recent_events": self.events[:10],
            "active_schedules": self.schedules,
        }


class ProjectAwareness:
    def __init__(self):
        self._memory = None
        self._event_store = None
        self._scheduler = None
        self._orchestrator = None

    def init(self, memory=None, event_store=None, scheduler=None, orchestrator=None):
        self._memory = memory
        self._event_store = event_store
        self._scheduler = scheduler
        self._orchestrator = orchestrator

    def get_memory_summary(self, project: str | None = None, limit: int = 50) -> list[dict]:
        if not self._memory or self._memory._db is None:
            return []
        try:
            q = "SELECT category, content, metadata, created_at FROM memories ORDER BY created_at DESC LIMIT ?"
            params = [limit]
            if project:
                q = "SELECT category, content, metadata, created_at FROM memories WHERE category=? ORDER BY created_at DESC LIMIT ?"
                params = [project, limit]
            rows = self._memory._db.execute(q, params).fetchall()
            return [{"category": r[0], "content": r[1], "metadata": r[2], "timestamp": r[3]} for r in rows]
        except Exception as e:
            log.error(f"Memory query error: {e}")
            return []

    def get_task_summary(self) -> dict:
        if not self._orchestrator:
            return {"total": 0, "by_status": {}, "recent": []}
        try:
            history = self._orchestrator.task_history if hasattr(self._orchestrator, 'task_history') else []
            by_status: dict[str, int] = {}
            for t in history:
                s = t.get("status", "unknown") if isinstance(t, dict) else getattr(t, "status", "unknown")
                by_status[s] = by_status.get(s, 0) + 1
            recent = history[-10:] if history else []
            recent_dicts = []
            for t in recent:
                if isinstance(t, dict):
                    recent_dicts.append(t)
                elif hasattr(t, "to_dict"):
                    recent_dicts.append(t.to_dict())
            return {"total": len(history), "by_status": by_status, "recent": recent_dicts}
        except Exception as e:
            log.error(f"Task query error: {e}")
            return {"total": 0, "by_status": {}, "recent": []}

    def get_event_summary(self, hours: int = 24) -> dict:
        if not self._event_store or self._event_store._db is None:
            return {"total": 0, "by_severity": {}, "by_type": {}}
        try:
            return self._event_store.get_recent_summary(hours=hours)
        except Exception as e:
            log.error(f"Event query error: {e}")
            return {"total": 0, "by_severity": {}, "by_type": {}}

    def get_schedule_summary(self) -> dict:
        if not self._scheduler or self._scheduler._db is None:
            return {"total": 0, "active": [], "upcoming": []}
        try:
            from backend.automations.persistent_scheduler import JobStatus
            all_jobs = self._scheduler.list_jobs()
            active = [j.to_dict() for j in all_jobs if j.status == JobStatus.ACTIVE]
            now = time.time()
            upcoming = sorted(
                [j for j in active if j.get("next_run", 0) > now],
                key=lambda j: j.get("next_run", 0)
            )[:5]
            return {"total": len(all_jobs), "active": active, "upcoming": upcoming}
        except Exception as e:
            log.error(f"Schedule query error: {e}")
            return {"total": 0, "active": [], "upcoming": []}

    def get_system_overview(self) -> dict:
        return {
            "memory": self.get_memory_summary(limit=20),
            "tasks": self.get_task_summary(),
            "events": self.get_event_summary(hours=24),
            "schedules": self.get_schedule_summary(),
            "generated_at": time.time(),
        }

    def get_project_summary(self, project: str) -> ProjectSummary:
        summary = ProjectSummary(name=project)
        summary.memories = self.get_memory_summary(project=project)
        summary.tasks = self.get_task_summary().get("recent", [])
        summary.events = list(self.get_event_summary(hours=24).get("by_type", {}).items())
        summary.schedules = self.get_schedule_summary().get("active", [])
        summary.stats = {
            "memory_count": len(summary.memories),
            "task_count": self.get_task_summary().get("total", 0),
            "event_count": self.get_event_summary(hours=24).get("total", 0),
            "schedule_count": self.get_schedule_summary().get("total", 0),
        }
        return summary

    def search_context(self, query: str, limit: int = 20) -> list[dict]:
        results = []
        if self._memory and self._memory._db:
            try:
                rows = self._memory._db.execute(
                    "SELECT category, content, metadata, created_at FROM memories WHERE content LIKE ? ORDER BY created_at DESC LIMIT ?",
                    (f"%{query}%", limit),
                ).fetchall()
                for r in rows:
                    results.append({"source": "memory", "category": r[0], "content": r[1], "metadata": r[2], "timestamp": r[3]})
            except Exception:
                pass

        if self._event_store and self._event_store._db:
            try:
                rows = self._event_store._db.execute(
                    "SELECT id, event_type, description, created_at FROM events WHERE description LIKE ? ORDER BY created_at DESC LIMIT ?",
                    (f"%{query}%", limit),
                ).fetchall()
                for r in rows:
                    results.append({"source": "event", "id": r[0], "type": r[1], "description": r[2], "timestamp": r[3]})
            except Exception:
                pass

        return results


project_awareness = ProjectAwareness()
