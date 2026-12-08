from __future__ import annotations
import sqlite3, json, time, hashlib, re, logging
from pathlib import Path
from typing import Any

from backend.config import cfg

log = logging.getLogger("jarvis.memory")

MEMORY_CATEGORIES = {
    "preference", "goal", "project", "decision", "workflow",
    "system", "context", "briefing", "fact", "person",
}

_CREDENTIAL_RE = re.compile(
    r"(api[_-]?key|token|secret|password|private[_-]?key|bearer)\s*[:=]\s*\S+",
    re.IGNORECASE,
)


class MemoryStore:
    """SQLite for structured memories, Qdrant for semantic search."""

    def __init__(self):
        self._db: sqlite3.Connection | None = None

    def init(self):
        cfg.ensure_dirs()
        self._db = sqlite3.connect(str(cfg.db_path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS memories (
                id TEXT PRIMARY KEY,
                category TEXT NOT NULL,
                content TEXT NOT NULL,
                metadata TEXT DEFAULT '{}',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                importance INTEGER DEFAULT 5,
                access_count INTEGER DEFAULT 0,
                last_accessed REAL DEFAULT 0,
                source TEXT DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_mem_cat ON memories(category);

            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                agent TEXT DEFAULT 'jarvis',
                timestamp REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS action_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                agent TEXT NOT NULL,
                action TEXT NOT NULL,
                details TEXT DEFAULT '{}',
                status TEXT DEFAULT 'completed',
                requires_approval INTEGER DEFAULT 0,
                approved INTEGER DEFAULT 0,
                timestamp REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS agent_tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                agent TEXT NOT NULL,
                task TEXT NOT NULL,
                status TEXT DEFAULT 'pending',
                result TEXT DEFAULT '',
                created_at REAL NOT NULL,
                completed_at REAL
            );

            CREATE TABLE IF NOT EXISTS preferences (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS memory_usage (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                memory_id TEXT NOT NULL,
                agent TEXT NOT NULL,
                query TEXT NOT NULL,
                score REAL DEFAULT 0,
                timestamp REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_mu_mid ON memory_usage(memory_id);
        """)
        self._migrate()
        self._db.executescript("""
            CREATE INDEX IF NOT EXISTS idx_mem_importance ON memories(importance DESC);
            CREATE INDEX IF NOT EXISTS idx_mem_updated ON memories(updated_at DESC);
        """)
        self._db.commit()

    def _migrate(self):
        cols = {r[1] for r in self._db.execute("PRAGMA table_info(memories)").fetchall()}
        for col, default in [
            ("importance", "5"), ("access_count", "0"),
            ("last_accessed", "0"), ("source", "''"),
        ]:
            if col not in cols:
                self._db.execute(f"ALTER TABLE memories ADD COLUMN {col} DEFAULT {default}")
                log.info(f"Migrated: added memories.{col}")
        tables = {r[0] for r in self._db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()}
        if "memory_usage" not in tables:
            self._db.execute("""
                CREATE TABLE memory_usage (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    memory_id TEXT NOT NULL,
                    agent TEXT NOT NULL,
                    query TEXT NOT NULL,
                    score REAL DEFAULT 0,
                    timestamp REAL NOT NULL
                )
            """)
            self._db.execute("CREATE INDEX IF NOT EXISTS idx_mu_mid ON memory_usage(memory_id)")
            log.info("Migrated: created memory_usage table")

    def close(self):
        if self._db:
            self._db.close()

    def _mem_id(self, category: str, content: str) -> str:
        return hashlib.sha256(f"{category}:{content[:200]}".encode()).hexdigest()[:16]

    # -- Memories --
    def save_memory(self, category: str, content: str, metadata: dict | None = None,
                    importance: int = 5, source: str = "") -> str:
        if _CREDENTIAL_RE.search(content):
            log.warning("Blocked memory save: content appears to contain credentials")
            return ""
        if category not in MEMORY_CATEGORIES:
            category = "fact"

        now = time.time()
        mid = self._mem_id(category, content)
        meta = metadata or {}

        # Check for duplicates via Qdrant
        try:
            from backend.memory.qdrant import find_duplicates
            dupes = find_duplicates(content, threshold=0.85)
            if dupes:
                existing = dupes[0]
                existing_id = existing["id"]
                if existing_id and existing["score"] > 0.92:
                    self._db.execute(
                        "UPDATE memories SET content=?, metadata=?, updated_at=?, importance=MAX(importance,?) WHERE id=?",
                        (content, json.dumps(meta), now, importance, existing_id),
                    )
                    self._db.commit()
                    from backend.memory.qdrant import upsert_memory
                    upsert_memory(existing_id, category, content, meta)
                    log.info(f"Updated duplicate memory {existing_id} (score={existing['score']:.2f})")
                    return existing_id
        except Exception:
            pass

        self._db.execute(
            "INSERT OR REPLACE INTO memories (id,category,content,metadata,created_at,updated_at,importance,source) VALUES (?,?,?,?,?,?,?,?)",
            (mid, category, content, json.dumps(meta), now, now, importance, source),
        )
        self._db.commit()
        try:
            from backend.memory.qdrant import upsert_memory
            upsert_memory(mid, category, content, meta)
        except Exception:
            pass
        return mid

    def update_memory(self, mid: str, content: str | None = None,
                      category: str | None = None, metadata: dict | None = None,
                      importance: int | None = None) -> bool:
        row = self._db.execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone()
        if not row:
            return False
        now = time.time()
        new_content = content or row["content"]
        new_category = category or row["category"]
        new_meta = metadata if metadata is not None else json.loads(row["metadata"])
        new_importance = importance if importance is not None else row["importance"]

        if _CREDENTIAL_RE.search(new_content):
            log.warning("Blocked memory update: content appears to contain credentials")
            return False

        self._db.execute(
            "UPDATE memories SET content=?, category=?, metadata=?, importance=?, updated_at=? WHERE id=?",
            (new_content, new_category, json.dumps(new_meta), new_importance, now, mid),
        )
        self._db.commit()
        try:
            from backend.memory.qdrant import upsert_memory
            upsert_memory(mid, new_category, new_content, new_meta)
        except Exception:
            pass
        return True

    def get_memories(self, category: str | None = None, limit: int = 50) -> list[dict]:
        if category:
            rows = self._db.execute(
                "SELECT * FROM memories WHERE category=? ORDER BY updated_at DESC LIMIT ?",
                (category, limit),
            ).fetchall()
        else:
            rows = self._db.execute(
                "SELECT * FROM memories ORDER BY updated_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    def search_memories(self, query: str, limit: int = 20, category: str | None = None,
                        agent: str = "jarvis") -> list[dict]:
        try:
            from backend.memory.qdrant import search as qdrant_search, is_available
            if is_available():
                results = qdrant_search(query, limit=limit, category=category)
                if results:
                    for r in results:
                        self._record_usage(r["id"], agent, query, r.get("score", 0))
                        self._bump_access(r["id"])
                    return results
        except Exception:
            pass
        q = "SELECT * FROM memories WHERE content LIKE ?"
        params: list[Any] = [f"%{query}%"]
        if category:
            q += " AND category=?"
            params.append(category)
        q += " ORDER BY importance DESC, updated_at DESC LIMIT ?"
        params.append(limit)
        rows = self._db.execute(q, params).fetchall()
        results = [dict(r) for r in rows]
        for r in results:
            self._record_usage(r["id"], agent, query, 0)
            self._bump_access(r["id"])
        return results

    def _record_usage(self, mid: str, agent: str, query: str, score: float):
        try:
            self._db.execute(
                "INSERT INTO memory_usage (memory_id, agent, query, score, timestamp) VALUES (?,?,?,?,?)",
                (mid, agent, query[:200], score, time.time()),
            )
            self._db.commit()
        except Exception:
            pass

    def _bump_access(self, mid: str):
        try:
            self._db.execute(
                "UPDATE memories SET access_count = access_count + 1, last_accessed = ? WHERE id=?",
                (time.time(), mid),
            )
            self._db.commit()
        except Exception:
            pass

    def get_memory_usage(self, mid: str, limit: int = 20) -> list[dict]:
        rows = self._db.execute(
            "SELECT * FROM memory_usage WHERE memory_id=? ORDER BY timestamp DESC LIMIT ?",
            (mid, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def delete_memory(self, mid: str):
        self._db.execute("DELETE FROM memories WHERE id=?", (mid,))
        self._db.commit()
        try:
            from backend.memory.qdrant import delete_memory as qdrant_delete
            qdrant_delete(mid)
        except Exception:
            pass

    def get_memory_stats(self) -> dict:
        total = self._db.execute("SELECT COUNT(*) as c FROM memories").fetchone()["c"]
        cats = self._db.execute(
            "SELECT category, COUNT(*) as c FROM memories GROUP BY category ORDER BY c DESC"
        ).fetchall()
        recent = self._db.execute(
            "SELECT COUNT(*) as c FROM memories WHERE updated_at > ?",
            (time.time() - 86400,),
        ).fetchone()["c"]
        try:
            from backend.memory.qdrant import get_collection_info
            qdrant_info = get_collection_info()
        except Exception:
            qdrant_info = {"available": False}
        return {
            "total_memories": total,
            "categories": {r["category"]: r["c"] for r in cats},
            "recent_24h": recent,
            "qdrant": qdrant_info,
        }

    def sync_to_qdrant(self) -> dict:
        rows = self._db.execute("SELECT * FROM memories").fetchall()
        synced = 0
        failed = 0
        for r in rows:
            try:
                from backend.memory.qdrant import upsert_memory
                if upsert_memory(r["id"], r["category"], r["content"],
                                 json.loads(r["metadata"] or "{}")):
                    synced += 1
                else:
                    failed += 1
            except Exception:
                failed += 1
        return {"synced": synced, "failed": failed, "total": len(rows)}

    # -- Conversations --
    def add_message(self, role: str, content: str, agent: str = "jarvis"):
        self._db.execute(
            "INSERT INTO conversations (role, content, agent, timestamp) VALUES (?,?,?,?)",
            (role, content, agent, time.time()),
        )
        self._db.commit()

    def get_conversation(self, agent: str = "jarvis", limit: int = 20) -> list[dict]:
        rows = self._db.execute(
            "SELECT * FROM conversations WHERE agent=? ORDER BY timestamp DESC LIMIT ?",
            (agent, limit),
        ).fetchall()
        return [dict(r) for r in reversed(rows)]

    # -- Action Log --
    def log_action(self, agent: str, action: str, details: dict | None = None,
                   requires_approval: bool = False) -> int:
        cur = self._db.execute(
            "INSERT INTO action_log (agent,action,details,status,requires_approval,timestamp) VALUES (?,?,?,?,?,?)",
            (agent, action, json.dumps(details or {}),
             "pending_approval" if requires_approval else "completed",
             int(requires_approval), time.time()),
        )
        self._db.commit()
        return cur.lastrowid

    def approve_action(self, action_id: int):
        self._db.execute(
            "UPDATE action_log SET approved=1, status='approved' WHERE id=?", (action_id,)
        )
        self._db.commit()

    def get_actions(self, agent: str | None = None, limit: int = 50) -> list[dict]:
        if agent:
            rows = self._db.execute(
                "SELECT * FROM action_log WHERE agent=? ORDER BY timestamp DESC LIMIT ?",
                (agent, limit),
            ).fetchall()
        else:
            rows = self._db.execute(
                "SELECT * FROM action_log ORDER BY timestamp DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    def get_pending_approvals(self) -> list[dict]:
        rows = self._db.execute(
            "SELECT * FROM action_log WHERE requires_approval=1 AND approved=0 ORDER BY timestamp DESC"
        ).fetchall()
        return [dict(r) for r in rows]

    # -- Agent Tasks --
    def create_task(self, agent: str, task: str) -> int:
        cur = self._db.execute(
            "INSERT INTO agent_tasks (agent,task,status,created_at) VALUES (?,?,?,?)",
            (agent, task, "pending", time.time()),
        )
        self._db.commit()
        return cur.lastrowid

    def update_task(self, task_id: int, status: str, result: str = ""):
        self._db.execute(
            "UPDATE agent_tasks SET status=?, result=?, completed_at=? WHERE id=?",
            (status, result, time.time() if status in ("completed", "failed") else None, task_id),
        )
        self._db.commit()

    def get_tasks(self, agent: str | None = None, status: str | None = None, limit: int = 50) -> list[dict]:
        q = "SELECT * FROM agent_tasks WHERE 1=1"
        params: list[Any] = []
        if agent:
            q += " AND agent=?"
            params.append(agent)
        if status:
            q += " AND status=?"
            params.append(status)
        q += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        return [dict(r) for r in self._db.execute(q, params).fetchall()]

    # -- Preferences --
    def set_pref(self, key: str, value: Any):
        self._db.execute(
            "INSERT OR REPLACE INTO preferences VALUES (?,?,?)",
            (key, json.dumps(value), time.time()),
        )
        self._db.commit()

    def get_pref(self, key: str, default: Any = None) -> Any:
        row = self._db.execute("SELECT value FROM preferences WHERE key=?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default


memory = MemoryStore()
