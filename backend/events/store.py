"""JARVIS Event System — centralized event creation, storage, and processing."""
from __future__ import annotations
import hashlib, json, logging, sqlite3, time, uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from backend.config import cfg

log = logging.getLogger("jarvis.events")


class EventSeverity(StrEnum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class EventStatus(StrEnum):
    NEW = "new"
    PROCESSING = "processing"
    PROCESSED = "processed"
    ACKNOWLEDGED = "acknowledged"
    EXPIRED = "expired"
    FAILED = "failed"


SEVERITY_ORDER = {
    EventSeverity.DEBUG: 0,
    EventSeverity.INFO: 1,
    EventSeverity.WARNING: 2,
    EventSeverity.ERROR: 3,
    EventSeverity.CRITICAL: 4,
}

DEFAULT_RETENTION_HOURS = 168  # 7 days
DEFAULT_DEDUP_WINDOW = 300  # 5 minutes


@dataclass
class Event:
    id: str = ""
    event_type: str = ""
    source: str = ""
    severity: str = EventSeverity.INFO
    description: str = ""
    details: dict = field(default_factory=dict)
    related_task: str | None = None
    related_project: str | None = None
    recommended_action: str | None = None
    requires_approval: bool = False
    status: str = EventStatus.NEW
    created_at: float = 0
    processed_at: float | None = None
    expires_at: float | None = None
    dedup_key: str | None = None

    def __post_init__(self):
        if not self.id:
            self.id = uuid.uuid4().hex[:16]
        if not self.created_at:
            self.created_at = time.time()
        if not self.expires_at:
            self.expires_at = self.created_at + DEFAULT_RETENTION_HOURS * 3600
        if not self.dedup_key:
            self.dedup_key = hashlib.sha256(
                f"{self.event_type}:{self.source}:{self.description[:100]}".encode()
            ).hexdigest()[:16]

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "event_type": self.event_type,
            "source": self.source,
            "severity": self.severity,
            "description": self.description,
            "details": self.details,
            "related_task": self.related_task,
            "related_project": self.related_project,
            "recommended_action": self.recommended_action,
            "requires_approval": self.requires_approval,
            "status": self.status,
            "created_at": self.created_at,
            "processed_at": self.processed_at,
            "expires_at": self.expires_at,
            "dedup_key": self.dedup_key,
        }

    @classmethod
    def from_row(cls, row: dict) -> Event:
        details = row.get("details", "{}")
        if isinstance(details, str):
            details = json.loads(details)
        return cls(
            id=row["id"],
            event_type=row["event_type"],
            source=row["source"],
            severity=row["severity"],
            description=row["description"],
            details=details,
            related_task=row.get("related_task"),
            related_project=row.get("related_project"),
            recommended_action=row.get("recommended_action"),
            requires_approval=bool(row.get("requires_approval", 0)),
            status=row["status"],
            created_at=row["created_at"],
            processed_at=row.get("processed_at"),
            expires_at=row.get("expires_at"),
            dedup_key=row.get("dedup_key"),
        )


class EventStore:
    def __init__(self):
        self._db: sqlite3.Connection | None = None

    def init(self, db_path: str | None = None):
        path = db_path or str(cfg.db_path)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS events (
                id TEXT PRIMARY KEY,
                event_type TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT '',
                severity TEXT NOT NULL DEFAULT 'info',
                description TEXT NOT NULL DEFAULT '',
                details TEXT DEFAULT '{}',
                related_task TEXT,
                related_project TEXT,
                recommended_action TEXT,
                requires_approval INTEGER DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'new',
                created_at REAL NOT NULL,
                processed_at REAL,
                expires_at REAL,
                dedup_key TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_events_type ON events(event_type);
            CREATE INDEX IF NOT EXISTS idx_events_severity ON events(severity);
            CREATE INDEX IF NOT EXISTS idx_events_status ON events(status);
            CREATE INDEX IF NOT EXISTS idx_events_created ON events(created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_events_dedup ON events(dedup_key);
            CREATE INDEX IF NOT EXISTS idx_events_source ON events(source);
        """)
        self._db.commit()

    def close(self):
        if self._db:
            self._db.close()
            self._db = None

    def emit(self, event: Event) -> Event | None:
        if not self._db:
            log.error("EventStore not initialized")
            return None

        if not event.event_type:
            log.warning("Rejected event: missing event_type")
            return None
        if not event.description:
            log.warning("Rejected event: missing description")
            return None
        if event.severity not in [s.value for s in EventSeverity]:
            log.warning(f"Rejected event: invalid severity '{event.severity}'")
            return None

        # Dedup check
        if event.dedup_key:
            cutoff = time.time() - DEFAULT_DEDUP_WINDOW
            existing = self._db.execute(
                "SELECT id FROM events WHERE dedup_key=? AND created_at > ? AND status != ?",
                (event.dedup_key, cutoff, EventStatus.EXPIRED),
            ).fetchone()
            if existing:
                log.debug(f"Deduplicated event {event.event_type} from {event.source}")
                return None

        self._db.execute(
            """INSERT INTO events (id, event_type, source, severity, description, details,
               related_task, related_project, recommended_action, requires_approval,
               status, created_at, processed_at, expires_at, dedup_key)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                event.id, event.event_type, event.source, event.severity,
                event.description, json.dumps(event.details),
                event.related_task, event.related_project, event.recommended_action,
                int(event.requires_approval), event.status,
                event.created_at, event.processed_at, event.expires_at, event.dedup_key,
            ),
        )
        self._db.commit()
        log.info(f"Event emitted: [{event.severity}] {event.event_type} from {event.source}: {event.description[:80]}")
        return event

    def get(self, event_id: str) -> Event | None:
        if not self._db:
            return None
        row = self._db.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
        return Event.from_row(dict(row)) if row else None

    def query(
        self,
        event_type: str | None = None,
        source: str | None = None,
        severity: str | None = None,
        status: str | None = None,
        min_severity: str | None = None,
        since: float | None = None,
        limit: int = 50,
    ) -> list[Event]:
        if not self._db:
            return []
        q = "SELECT * FROM events WHERE 1=1"
        params: list[Any] = []
        if event_type:
            q += " AND event_type=?"
            params.append(event_type)
        if source:
            q += " AND source=?"
            params.append(source)
        if severity:
            q += " AND severity=?"
            params.append(severity)
        if status:
            q += " AND status=?"
            params.append(status)
        if min_severity:
            allowed = [s.value for s in EventSeverity if SEVERITY_ORDER.get(s, 0) >= SEVERITY_ORDER.get(EventSeverity(min_severity), 0)]
            if allowed:
                q += f" AND severity IN ({','.join('?' * len(allowed))})"
                params.extend(allowed)
        if since:
            q += " AND created_at >= ?"
            params.append(since)
        q += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        rows = self._db.execute(q, params).fetchall()
        return [Event.from_row(dict(r)) for r in rows]

    def update_status(self, event_id: str, status: str) -> bool:
        if not self._db:
            return False
        if status not in [s.value for s in EventStatus]:
            return False
        now = time.time() if status in (EventStatus.PROCESSED, EventStatus.FAILED) else None
        cur = self._db.execute(
            "UPDATE events SET status=?, processed_at=COALESCE(?, processed_at) WHERE id=?",
            (status, now, event_id),
        )
        self._db.commit()
        return cur.rowcount > 0

    def expire_old(self) -> int:
        if not self._db:
            return 0
        now = time.time()
        self._db.execute(
            "UPDATE events SET status=? WHERE expires_at < ? AND status NOT IN (?, ?)",
            (EventStatus.EXPIRED, now, EventStatus.EXPIRED, EventStatus.PROCESSED),
        )
        self._db.commit()
        return self._db.total_changes

    def delete_expired(self, older_than_days: int = 30) -> int:
        if not self._db:
            return 0
        cutoff = time.time() - older_than_days * 86400
        self._db.execute(
            "DELETE FROM events WHERE status=? AND created_at < ?",
            (EventStatus.EXPIRED, cutoff),
        )
        self._db.commit()
        return self._db.total_changes

    def count(self, event_type: str | None = None, status: str | None = None) -> int:
        if not self._db:
            return 0
        q = "SELECT COUNT(*) as c FROM events WHERE 1=1"
        params: list[Any] = []
        if event_type:
            q += " AND event_type=?"
            params.append(event_type)
        if status:
            q += " AND status=?"
            params.append(status)
        return self._db.execute(q, params).fetchone()["c"]

    def get_recent_summary(self, hours: int = 24) -> dict:
        if not self._db:
            return {}
        since = time.time() - hours * 3600
        rows = self._db.execute(
            "SELECT severity, COUNT(*) as c FROM events WHERE created_at >= ? GROUP BY severity",
            (since,),
        ).fetchall()
        by_severity = {r["severity"]: r["c"] for r in rows}
        total = sum(by_severity.values())
        rows2 = self._db.execute(
            "SELECT event_type, COUNT(*) as c FROM events WHERE created_at >= ? GROUP BY event_type ORDER BY c DESC LIMIT 10",
            (since,),
        ).fetchall()
        by_type = {r["event_type"]: r["c"] for r in rows2}
        return {"total": total, "by_severity": by_severity, "by_type": by_type, "hours": hours}


event_store = EventStore()
