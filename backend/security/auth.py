from __future__ import annotations
import hashlib, hmac, logging, os, secrets, sqlite3, time
from pathlib import Path
from typing import Optional

from backend.config import cfg

log = logging.getLogger("jarvis.auth")

AUTH_FILE = cfg.base_dir / "database" / "auth.json"
RATE_DB_PATH = cfg.base_dir / "database" / "rate_limit.db"
SESSION_DURATION = 86400 * 7  # 7 days
MAX_LOGIN_ATTEMPTS = 5
LOCKOUT_DURATION = 300  # 5 minutes
CSRF_TOKEN_LENGTH = 32


class AuthManager:
    def __init__(self):
        self._sessions: dict[str, dict] = {}
        self._password_hash: str = ""
        self._setup_complete = False
        self._rate_db: sqlite3.Connection | None = None

    def init(self):
        import json
        if AUTH_FILE.exists():
            try:
                data = json.loads(AUTH_FILE.read_text())
                self._password_hash = data.get("password_hash", "")
                self._setup_complete = bool(self._password_hash)
            except Exception:
                pass
        if not self._setup_complete:
            log.info("Auth not configured — first login will set the password")
        self._init_rate_db()

    def _init_rate_db(self):
        try:
            RATE_DB_PATH.parent.mkdir(exist_ok=True)
            self._rate_db = sqlite3.connect(str(RATE_DB_PATH), check_same_thread=False)
            self._rate_db.execute("""
                CREATE TABLE IF NOT EXISTS login_attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ip TEXT NOT NULL,
                    timestamp REAL NOT NULL
                )
            """)
            self._rate_db.execute("CREATE INDEX IF NOT EXISTS idx_attempts_ip ON login_attempts(ip)")
            self._rate_db.commit()
        except Exception as e:
            log.warning(f"Rate limit DB init failed: {e}")

    @property
    def needs_setup(self) -> bool:
        return not self._setup_complete

    def _hash_password(self, password: str, salt: str = "") -> str:
        if not salt:
            salt = secrets.token_hex(16)
        h = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000)
        return f"{salt}:{h.hex()}"

    def _verify_password(self, password: str, stored: str) -> bool:
        if ":" not in stored:
            return False
        salt, _ = stored.split(":", 1)
        return hmac.compare_digest(self._hash_password(password, salt), stored)

    def _check_rate_limit(self, ip: str) -> bool:
        if not self._rate_db:
            return True
        now = time.time()
        cutoff = now - LOCKOUT_DURATION
        try:
            self._rate_db.execute("DELETE FROM login_attempts WHERE timestamp < ?", (cutoff,))
            self._rate_db.commit()
            row = self._rate_db.execute(
                "SELECT COUNT(*) FROM login_attempts WHERE ip=? AND timestamp>=?",
                (ip, cutoff),
            ).fetchone()
            return row[0] < MAX_LOGIN_ATTEMPTS
        except Exception:
            return True

    def _record_attempt(self, ip: str):
        if not self._rate_db:
            return
        try:
            self._rate_db.execute(
                "INSERT INTO login_attempts (ip, timestamp) VALUES (?,?)",
                (ip, time.time()),
            )
            self._rate_db.commit()
        except Exception:
            pass

    def cleanup_rate_limits(self):
        if not self._rate_db:
            return
        cutoff = time.time() - LOCKOUT_DURATION
        try:
            self._rate_db.execute("DELETE FROM login_attempts WHERE timestamp < ?", (cutoff,))
            self._rate_db.commit()
        except Exception:
            pass

    def setup_password(self, password: str) -> bool:
        if self._setup_complete:
            return False
        if len(password) < 6:
            return False
        import json
        self._password_hash = self._hash_password(password)
        self._setup_complete = True
        AUTH_FILE.parent.mkdir(exist_ok=True)
        AUTH_FILE.write_text(json.dumps({"password_hash": self._password_hash}))
        AUTH_FILE.chmod(0o600)
        log.info("Password set successfully")
        return True

    def login(self, password: str, ip: str = "local") -> Optional[str]:
        if not self._check_rate_limit(ip):
            log.warning(f"Login rate limited for {ip}")
            return None

        if self.needs_setup:
            if self.setup_password(password):
                return self._create_session(ip)
            return None

        if not self._verify_password(password, self._password_hash):
            self._record_attempt(ip)
            log.warning(f"Failed login from {ip}")
            return None

        return self._create_session(ip)

    def _create_session(self, ip: str) -> str:
        token = secrets.token_urlsafe(48)
        csrf_token = secrets.token_hex(CSRF_TOKEN_LENGTH)
        self._sessions[token] = {
            "created": time.time(),
            "ip": ip,
            "expires": time.time() + SESSION_DURATION,
            "csrf_token": csrf_token,
        }
        return token

    def validate_session(self, token: str) -> bool:
        if not token or token not in self._sessions:
            return False
        session = self._sessions[token]
        if time.time() > session["expires"]:
            del self._sessions[token]
            return False
        return True

    def get_csrf_token(self, session_token: str) -> str | None:
        s = self._sessions.get(session_token)
        if not s:
            return None
        return s.get("csrf_token")

    def validate_csrf(self, session_token: str, csrf_token: str) -> bool:
        if not session_token or not csrf_token:
            return False
        s = self._sessions.get(session_token)
        if not s:
            return False
        return hmac.compare_digest(s.get("csrf_token", ""), csrf_token)

    def logout(self, token: str):
        self._sessions.pop(token, None)

    def change_password(self, old_password: str, new_password: str) -> bool:
        if not self._verify_password(old_password, self._password_hash):
            return False
        if len(new_password) < 6:
            return False
        import json
        self._password_hash = self._hash_password(new_password)
        AUTH_FILE.write_text(json.dumps({"password_hash": self._password_hash}))
        AUTH_FILE.chmod(0o600)
        self._sessions.clear()
        return True


auth = AuthManager()
