"""JARVIS Persistent Scheduler — SQLite-backed scheduling with restart recovery."""
from __future__ import annotations
import asyncio, json, logging, sqlite3, time, uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Callable, Awaitable
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo

from backend.config import cfg
from backend.events.store import event_store, Event, EventSeverity

log = logging.getLogger("jarvis.scheduler")

DEFAULT_TZ = "America/New_York"


class JobType(StrEnum):
    ONE_TIME = "one_time"
    RECURRING = "recurring"
    DAILY = "daily"
    WEEKLY = "weekly"


class JobStatus(StrEnum):
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class ScheduledJob:
    id: str = ""
    name: str = ""
    description: str = ""
    job_type: str = JobType.ONE_TIME
    action: str = ""
    params: dict = field(default_factory=dict)
    status: str = JobStatus.ACTIVE
    timezone: str = DEFAULT_TZ
    next_run: float = 0
    last_run: float | None = None
    last_result: str | None = None
    last_error: str | None = None
    created_at: float = 0
    run_count: int = 0
    failure_count: int = 0
    max_retries: int = 3
    # For recurring: interval in seconds
    interval: int | None = None
    # For daily: hour, minute
    hour: int | None = None
    minute: int | None = None
    # For weekly: day_of_week (0=Monday, 6=Sunday)
    day_of_week: int | None = None

    def __post_init__(self):
        if not self.id:
            self.id = uuid.uuid4().hex[:12]
        if not self.created_at:
            self.created_at = time.time()

    def to_dict(self) -> dict:
        return {
            "id": self.id, "name": self.name, "description": self.description,
            "job_type": self.job_type, "action": self.action, "params": self.params,
            "status": self.status, "timezone": self.timezone,
            "next_run": self.next_run, "last_run": self.last_run,
            "last_result": self.last_result, "last_error": self.last_error,
            "created_at": self.created_at, "run_count": self.run_count,
            "failure_count": self.failure_count, "max_retries": self.max_retries,
            "interval": self.interval, "hour": self.hour, "minute": self.minute,
            "day_of_week": self.day_of_week,
        }

    @classmethod
    def from_row(cls, row: dict) -> ScheduledJob:
        params = row.get("params", "{}")
        if isinstance(params, str):
            params = json.loads(params)
        return cls(
            id=row["id"], name=row["name"], description=row.get("description", ""),
            job_type=row["job_type"], action=row["action"], params=params,
            status=row["status"], timezone=row.get("timezone", DEFAULT_TZ),
            next_run=row["next_run"], last_run=row.get("last_run"),
            last_result=row.get("last_result"), last_error=row.get("last_error"),
            created_at=row["created_at"], run_count=row.get("run_count", 0),
            failure_count=row.get("failure_count", 0), max_retries=row.get("max_retries", 3),
            interval=row.get("interval_secs"), hour=row.get("hour"), minute=row.get("minute"),
            day_of_week=row.get("day_of_week"),
        )


class PersistentScheduler:
    def __init__(self):
        self._db: sqlite3.Connection | None = None
        self._running = False
        self._task: asyncio.Task | None = None
        self._handlers: dict[str, Callable[[ScheduledJob], Awaitable[str]]] = {}

    def init(self, db_path: str | None = None):
        path = db_path or str(cfg.db_path)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS schedules (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT DEFAULT '',
                job_type TEXT NOT NULL,
                action TEXT NOT NULL,
                params TEXT DEFAULT '{}',
                status TEXT NOT NULL DEFAULT 'active',
                timezone TEXT DEFAULT 'America/New_York',
                next_run REAL NOT NULL,
                last_run REAL,
                last_result TEXT,
                last_error TEXT,
                created_at REAL NOT NULL,
                run_count INTEGER DEFAULT 0,
                failure_count INTEGER DEFAULT 0,
                max_retries INTEGER DEFAULT 3,
                interval_secs INTEGER,
                hour INTEGER,
                minute INTEGER,
                day_of_week INTEGER
            );
            CREATE INDEX IF NOT EXISTS idx_sched_status ON schedules(status);
            CREATE INDEX IF NOT EXISTS idx_sched_next ON schedules(next_run);

            CREATE TABLE IF NOT EXISTS schedule_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id TEXT NOT NULL,
                status TEXT NOT NULL,
                result TEXT,
                error TEXT,
                started_at REAL NOT NULL,
                completed_at REAL,
                FOREIGN KEY (job_id) REFERENCES schedules(id)
            );
            CREATE INDEX IF NOT EXISTS idx_sched_hist_job ON schedule_history(job_id);
        """)
        self._db.commit()

    def close(self):
        if self._db:
            self._db.close()
            self._db = None

    def register_handler(self, action: str, handler: Callable[[ScheduledJob], Awaitable[str]]):
        self._handlers[action] = handler

    def add_job(self, job: ScheduledJob) -> ScheduledJob | None:
        if not self._db:
            return None
        if not job.name or not job.action:
            return None

        # Duplicate prevention: same name + same action + active
        existing = self._db.execute(
            "SELECT id FROM schedules WHERE name=? AND action=? AND status=?",
            (job.name, job.action, JobStatus.ACTIVE),
        ).fetchone()
        if existing:
            log.warning(f"Duplicate job: {job.name}/{job.action} already active")
            return None

        self._db.execute(
            """INSERT INTO schedules (id, name, description, job_type, action, params,
               status, timezone, next_run, last_run, last_result, last_error,
               created_at, run_count, failure_count, max_retries,
               interval_secs, hour, minute, day_of_week)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                job.id, job.name, job.description, job.job_type, job.action,
                json.dumps(job.params), job.status, job.timezone, job.next_run,
                job.last_run, job.last_result, job.last_error, job.created_at,
                job.run_count, job.failure_count, job.max_retries,
                job.interval, job.hour, job.minute, job.day_of_week,
            ),
        )
        self._db.commit()
        log.info(f"Job added: {job.name} ({job.job_type}) next_run={job.next_run}")
        return job

    def get_job(self, job_id: str) -> ScheduledJob | None:
        if not self._db:
            return None
        row = self._db.execute("SELECT * FROM schedules WHERE id=?", (job_id,)).fetchone()
        return ScheduledJob.from_row(dict(row)) if row else None

    def list_jobs(self, status: str | None = None, limit: int = 50) -> list[ScheduledJob]:
        if not self._db:
            return []
        q = "SELECT * FROM schedules"
        params: list = []
        if status:
            q += " WHERE status=?"
            params.append(status)
        q += " ORDER BY next_run ASC LIMIT ?"
        params.append(limit)
        return [ScheduledJob.from_row(dict(r)) for r in self._db.execute(q, params).fetchall()]

    def update_job(self, job_id: str, **kwargs) -> bool:
        if not self._db:
            return False
        allowed = {"name", "description", "status", "next_run", "hour", "minute", "day_of_week", "interval", "params"}
        updates = {k: v for k, v in kwargs.items() if k in allowed}
        if not updates:
            return False
        if "params" in updates:
            updates["params"] = json.dumps(updates["params"])
        if "interval" in updates:
            updates["interval_secs"] = updates.pop("interval")
        set_clause = ", ".join(f"{k}=?" for k in updates)
        values = list(updates.values()) + [job_id]
        self._db.execute(f"UPDATE schedules SET {set_clause} WHERE id=?", values)
        self._db.commit()
        return self._db.total_changes > 0

    def pause_job(self, job_id: str) -> bool:
        return self.update_job(job_id, status=JobStatus.PAUSED)

    def resume_job(self, job_id: str) -> bool:
        return self.update_job(job_id, status=JobStatus.ACTIVE)

    def cancel_job(self, job_id: str) -> bool:
        return self.update_job(job_id, status=JobStatus.CANCELLED)

    def get_due_jobs(self) -> list[ScheduledJob]:
        if not self._db:
            return []
        now = time.time()
        rows = self._db.execute(
            "SELECT * FROM schedules WHERE status=? AND next_run <= ? ORDER BY next_run",
            (JobStatus.ACTIVE, now),
        ).fetchall()
        return [ScheduledJob.from_row(dict(r)) for r in rows]

    async def execute_job(self, job: ScheduledJob) -> tuple[bool, str]:
        handler = self._handlers.get(job.action)
        if not handler:
            return False, f"No handler for action '{job.action}'"

        started_at = time.time()
        try:
            result = await asyncio.wait_for(handler(job), timeout=300)
            self._record_execution(job, "completed", result, None, started_at)
            self._advance_schedule(job, success=True, result=result)
            return True, result
        except asyncio.TimeoutError:
            error = "Job execution timed out"
            self._record_execution(job, "failed", None, error, started_at)
            self._advance_schedule(job, success=False, error=error)
            return False, error
        except Exception as e:
            error = str(e)
            self._record_execution(job, "failed", None, error, started_at)
            self._advance_schedule(job, success=False, error=error)
            return False, error

    def _record_execution(self, job: ScheduledJob, status: str, result: str | None, error: str | None, started_at: float):
        if not self._db:
            return
        self._db.execute(
            "INSERT INTO schedule_history (job_id, status, result, error, started_at, completed_at) VALUES (?,?,?,?,?,?)",
            (job.id, status, result, error, started_at, time.time()),
        )
        self._db.commit()

    def _advance_schedule(self, job: ScheduledJob, success: bool, result: str = "", error: str = ""):
        if not self._db:
            return
        now = time.time()
        updates = {
            "last_run": now,
            "run_count": job.run_count + 1,
        }
        if success:
            updates["last_result"] = result
            updates["last_error"] = None
        else:
            updates["last_error"] = error
            updates["failure_count"] = job.failure_count + 1

        if job.job_type == JobType.ONE_TIME:
            updates["status"] = JobStatus.COMPLETED if success else (
                JobStatus.FAILED if job.failure_count + 1 >= job.max_retries else JobStatus.ACTIVE
            )
            if not success and job.failure_count + 1 < job.max_retries:
                updates["next_run"] = now + 60  # retry in 1 min
        elif job.job_type == JobType.RECURRING and job.interval:
            updates["next_run"] = now + job.interval
        elif job.job_type == JobType.DAILY:
            updates["next_run"] = self._next_daily(job)
        elif job.job_type == JobType.WEEKLY:
            updates["next_run"] = self._next_weekly(job)

        set_clause = ", ".join(f"{k}=?" for k in updates)
        values = list(updates.values()) + [job.id]
        self._db.execute(f"UPDATE schedules SET {set_clause} WHERE id=?", values)
        self._db.commit()

    def _next_daily(self, job: ScheduledJob) -> float:
        tz = ZoneInfo(job.timezone)
        now = datetime.now(tz)
        target = now.replace(hour=job.hour or 8, minute=job.minute or 0, second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=1)
        return target.timestamp()

    def _next_weekly(self, job: ScheduledJob) -> float:
        tz = ZoneInfo(job.timezone)
        now = datetime.now(tz)
        target = now.replace(hour=job.hour or 8, minute=job.minute or 0, second=0, microsecond=0)
        dow = job.day_of_week if job.day_of_week is not None else 0
        days_ahead = dow - now.weekday()
        if days_ahead < 0 or (days_ahead == 0 and target <= now):
            days_ahead += 7
        target += timedelta(days=days_ahead)
        return target.timestamp()

    def get_history(self, job_id: str | None = None, limit: int = 50) -> list[dict]:
        if not self._db:
            return []
        if job_id:
            rows = self._db.execute(
                "SELECT * FROM schedule_history WHERE job_id=? ORDER BY started_at DESC LIMIT ?",
                (job_id, limit),
            ).fetchall()
        else:
            rows = self._db.execute(
                "SELECT * FROM schedule_history ORDER BY started_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    def get_missed_jobs(self) -> list[ScheduledJob]:
        """Find jobs that were due while JARVIS was not running."""
        if not self._db:
            return []
        now = time.time()
        grace = 600  # 10 min grace period
        rows = self._db.execute(
            "SELECT * FROM schedules WHERE status=? AND next_run < ? AND next_run > ?",
            (JobStatus.ACTIVE, now - grace, now - 86400),
        ).fetchall()
        return [ScheduledJob.from_row(dict(r)) for r in rows]

    async def run(self):
        self._running = True
        log.info("Persistent scheduler started")

        # Handle missed jobs on startup
        missed = self.get_missed_jobs()
        if missed:
            log.info(f"Found {len(missed)} missed jobs")
            for job in missed:
                event_store.emit(Event(
                    event_type="scheduler.missed",
                    source="scheduler",
                    severity=EventSeverity.WARNING,
                    description=f"Missed scheduled job: {job.name}",
                    details={"job_id": job.id, "scheduled_for": job.next_run},
                ))

        while self._running:
            due = self.get_due_jobs()
            for job in due:
                try:
                    await self.execute_job(job)
                except Exception as e:
                    log.error(f"Scheduler error executing {job.name}: {e}")
            await asyncio.sleep(10)

    def start(self):
        if not self._running:
            self._task = asyncio.create_task(self.run())

    def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()
            self._task = None


scheduler = PersistentScheduler()
