"""JARVIS System Watchdog — monitors component health and generates events."""
from __future__ import annotations
import asyncio, logging, time
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Callable, Awaitable

from backend.events.store import event_store, Event, EventSeverity

log = logging.getLogger("jarvis.watchdog")


class ComponentStatus(StrEnum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    DOWN = "down"
    UNKNOWN = "unknown"


@dataclass
class ComponentState:
    name: str
    status: str = ComponentStatus.UNKNOWN
    last_check: float = 0
    last_healthy: float = 0
    last_failure: float = 0
    failure_count: int = 0
    consecutive_failures: int = 0
    total_checks: int = 0
    uptime_start: float = 0
    error_message: str = ""
    cooldown_until: float = 0

    def to_dict(self) -> dict:
        now = time.time()
        uptime_secs = now - self.uptime_start if self.uptime_start and self.status == ComponentStatus.HEALTHY else 0
        return {
            "name": self.name,
            "status": self.status,
            "last_check": self.last_check,
            "last_healthy": self.last_healthy,
            "last_failure": self.last_failure,
            "failure_count": self.failure_count,
            "consecutive_failures": self.consecutive_failures,
            "total_checks": self.total_checks,
            "uptime_seconds": uptime_secs,
            "error_message": self.error_message,
        }


HealthCheckFn = Callable[[], Awaitable[tuple[bool, str]]]

MAX_CONSECUTIVE_FAILURES = 10
ALERT_COOLDOWN = 300  # 5 min between alerts for same component
CHECK_INTERVAL = 60  # default seconds between checks


class Watchdog:
    def __init__(self):
        self._components: dict[str, ComponentState] = {}
        self._checks: dict[str, HealthCheckFn] = {}
        self._intervals: dict[str, int] = {}
        self._running = False
        self._task: asyncio.Task | None = None

    def register(self, name: str, check_fn: HealthCheckFn, interval: int = CHECK_INTERVAL):
        self._components[name] = ComponentState(name=name)
        self._checks[name] = check_fn
        self._intervals[name] = interval

    def unregister(self, name: str):
        self._components.pop(name, None)
        self._checks.pop(name, None)
        self._intervals.pop(name, None)

    async def check_component(self, name: str) -> ComponentState:
        state = self._components.get(name)
        check_fn = self._checks.get(name)
        if not state or not check_fn:
            return ComponentState(name=name, status=ComponentStatus.UNKNOWN)

        now = time.time()
        state.last_check = now
        state.total_checks += 1

        try:
            healthy, message = await asyncio.wait_for(check_fn(), timeout=15)
        except asyncio.TimeoutError:
            healthy, message = False, "Health check timed out"
        except Exception as e:
            healthy, message = False, str(e)

        prev_status = state.status

        if healthy:
            was_down = prev_status in (ComponentStatus.DOWN, ComponentStatus.DEGRADED)
            state.status = ComponentStatus.HEALTHY
            state.last_healthy = now
            state.error_message = ""
            state.consecutive_failures = 0
            if not state.uptime_start:
                state.uptime_start = now

            if was_down:
                state.uptime_start = now
                self._emit_recovery(name, prev_status)
        else:
            state.status = ComponentStatus.DOWN
            state.last_failure = now
            state.failure_count += 1
            state.consecutive_failures += 1
            state.error_message = message
            state.uptime_start = 0

            if prev_status == ComponentStatus.HEALTHY or (
                state.consecutive_failures <= MAX_CONSECUTIVE_FAILURES
                and now > state.cooldown_until
            ):
                self._emit_failure(name, message, state.consecutive_failures)
                state.cooldown_until = now + ALERT_COOLDOWN

        return state

    def _emit_failure(self, name: str, message: str, consecutive: int):
        severity = EventSeverity.ERROR if consecutive >= 3 else EventSeverity.WARNING
        event_store.emit(Event(
            event_type="watchdog.failure",
            source=f"watchdog.{name}",
            severity=severity,
            description=f"{name} health check failed: {message}",
            details={"component": name, "consecutive_failures": consecutive},
            recommended_action=f"Check {name} service status",
        ))

    def _emit_recovery(self, name: str, prev_status: str):
        event_store.emit(Event(
            event_type="watchdog.recovery",
            source=f"watchdog.{name}",
            severity=EventSeverity.INFO,
            description=f"{name} recovered from {prev_status}",
            details={"component": name, "previous_status": prev_status},
        ))

    async def check_all(self) -> dict[str, ComponentState]:
        for name in list(self._checks.keys()):
            await self.check_component(name)
        return dict(self._components)

    async def run(self):
        self._running = True
        log.info(f"Watchdog started with {len(self._checks)} components")
        while self._running:
            now = time.time()
            for name, state in self._components.items():
                interval = self._intervals.get(name, CHECK_INTERVAL)
                if now - state.last_check >= interval:
                    try:
                        await self.check_component(name)
                    except Exception as e:
                        log.error(f"Watchdog error checking {name}: {e}")
            await asyncio.sleep(5)

    def start(self):
        if not self._running:
            self._task = asyncio.create_task(self.run())

    def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()
            self._task = None

    def get_status(self) -> dict:
        return {
            "running": self._running,
            "components": {n: s.to_dict() for n, s in self._components.items()},
            "healthy_count": sum(1 for s in self._components.values() if s.status == ComponentStatus.HEALTHY),
            "total_count": len(self._components),
        }

    def get_component(self, name: str) -> dict | None:
        state = self._components.get(name)
        return state.to_dict() if state else None

    def get_failure_history(self) -> list[dict]:
        return [
            s.to_dict() for s in self._components.values()
            if s.failure_count > 0
        ]


watchdog = Watchdog()


# -- Built-in health checks --

async def check_backend() -> tuple[bool, str]:
    return True, "Backend running"

async def check_sqlite() -> tuple[bool, str]:
    from backend.memory.store import memory
    try:
        if memory._db is None:
            return False, "SQLite not initialized"
        memory._db.execute("SELECT 1").fetchone()
        return True, "SQLite OK"
    except Exception as e:
        return False, str(e)

async def check_qdrant() -> tuple[bool, str]:
    try:
        from backend.memory.qdrant import is_available
        if is_available():
            return True, "Qdrant available"
        return False, "Qdrant not available"
    except Exception as e:
        return False, str(e)

async def check_lm_studio() -> tuple[bool, str]:
    import httpx
    from backend.config import cfg
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.get(f"{cfg.lm_studio_url}/v1/models")
            if r.status_code == 200:
                return True, "LM Studio responding"
            return False, f"LM Studio status {r.status_code}"
    except Exception as e:
        return False, str(e)

async def check_n8n() -> tuple[bool, str]:
    from backend.integrations.n8n import n8n
    try:
        connected = await n8n.is_connected()
        return connected, "n8n connected" if connected else "n8n not reachable"
    except Exception as e:
        return False, str(e)

async def check_telegram() -> tuple[bool, str]:
    from backend.integrations.telegram import telegram
    if not telegram.configured:
        return False, "Telegram not configured"
    return True, "Telegram configured"

async def check_voice() -> tuple[bool, str]:
    from backend.voice.engine import voice
    if voice._tts_ok:
        return True, "Voice engine ready"
    return False, "Voice engine not available"

async def check_ai_providers() -> tuple[bool, str]:
    from backend.ai_router import ai
    status = ai.get_status()
    active = status.get("active", "none")
    if active != "none":
        return True, f"AI provider: {active}"
    return False, "No AI provider available"


def register_default_checks():
    watchdog.register("backend", check_backend, interval=30)
    watchdog.register("sqlite", check_sqlite, interval=60)
    watchdog.register("qdrant", check_qdrant, interval=120)
    watchdog.register("lm_studio", check_lm_studio, interval=120)
    watchdog.register("n8n", check_n8n, interval=120)
    watchdog.register("telegram", check_telegram, interval=120)
    watchdog.register("voice", check_voice, interval=120)
    watchdog.register("ai_providers", check_ai_providers, interval=60)
