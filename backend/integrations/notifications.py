"""JARVIS Notification System — routes events and recommendations to Telegram."""
from __future__ import annotations
import logging, time
from dataclasses import dataclass, field

from backend.events.store import Event, EventSeverity, SEVERITY_ORDER

log = logging.getLogger("jarvis.notifications")

SEVERITY_ICONS = {
    "debug": "🔍", "info": "ℹ️", "warning": "⚠️", "error": "❌", "critical": "🚨",
}

REC_PRIORITY_ICONS = {
    "low": "💡", "medium": "📋", "high": "⚡", "critical": "🚨",
}


@dataclass
class NotificationConfig:
    enabled: bool = True
    min_severity: str = EventSeverity.WARNING
    notify_recommendations: bool = True
    min_rec_priority: str = "high"
    cooldown: int = 60
    quiet_hours_start: int | None = None  # hour (0-23)
    quiet_hours_end: int | None = None
    event_types_blocked: list[str] = field(default_factory=list)


class NotificationManager:
    def __init__(self):
        self._telegram = None
        self._config = NotificationConfig()
        self._last_sent: dict[str, float] = {}
        self._sent_count: int = 0
        self._suppressed_count: int = 0

    def init(self, telegram=None, config: NotificationConfig | None = None):
        self._telegram = telegram
        if config:
            self._config = config

    def configure(self, **kwargs):
        for k, v in kwargs.items():
            if hasattr(self._config, k):
                setattr(self._config, k, v)

    def should_notify_event(self, event: Event) -> bool:
        if not self._config.enabled:
            return False
        if not self._telegram or not self._telegram.configured:
            return False
        if event.event_type in self._config.event_types_blocked:
            return False
        min_level = SEVERITY_ORDER.get(self._config.min_severity, 0)
        event_level = SEVERITY_ORDER.get(event.severity, 0)
        if event_level < min_level:
            return False
        dedup_key = f"event:{event.event_type}:{event.source}"
        now = time.time()
        last = self._last_sent.get(dedup_key, 0)
        if now - last < self._config.cooldown:
            self._suppressed_count += 1
            return False
        if self._is_quiet_hours():
            self._suppressed_count += 1
            return False
        return True

    def should_notify_recommendation(self, rec: dict) -> bool:
        if not self._config.enabled or not self._config.notify_recommendations:
            return False
        if not self._telegram or not self._telegram.configured:
            return False
        priority_order = {"low": 0, "medium": 1, "high": 2, "critical": 3}
        min_p = priority_order.get(self._config.min_rec_priority, 0)
        rec_p = priority_order.get(rec.get("priority", "low"), 0)
        if rec_p < min_p:
            return False
        if self._is_quiet_hours():
            self._suppressed_count += 1
            return False
        return True

    def _is_quiet_hours(self) -> bool:
        if self._config.quiet_hours_start is None or self._config.quiet_hours_end is None:
            return False
        from datetime import datetime
        from zoneinfo import ZoneInfo
        now = datetime.now(ZoneInfo("America/New_York"))
        hour = now.hour
        start = self._config.quiet_hours_start
        end = self._config.quiet_hours_end
        if start < end:
            return start <= hour < end
        return hour >= start or hour < end

    def format_event(self, event: Event) -> str:
        icon = SEVERITY_ICONS.get(event.severity, "📌")
        lines = [
            f"{icon} <b>{event.severity.upper()}</b>: {event.event_type}",
            f"<i>{event.description}</i>",
            f"Source: {event.source}",
        ]
        if event.recommended_action:
            lines.append(f"💡 {event.recommended_action}")
        return "\n".join(lines)

    def format_recommendation(self, rec: dict) -> str:
        icon = REC_PRIORITY_ICONS.get(rec.get("priority", "low"), "💡")
        lines = [
            f"{icon} <b>Recommendation</b> [{rec.get('priority', 'low').upper()}]",
            f"<b>{rec.get('title', 'Untitled')}</b>",
            f"<i>{rec.get('description', '')}</i>",
        ]
        if rec.get("action"):
            lines.append(f"Action: {rec['action']}")
        return "\n".join(lines)

    async def notify_event(self, event: Event) -> bool:
        if not self.should_notify_event(event):
            return False
        try:
            msg = self.format_event(event)
            sent = await self._telegram.send(msg)
            if sent:
                dedup_key = f"event:{event.event_type}:{event.source}"
                self._last_sent[dedup_key] = time.time()
                self._sent_count += 1
            return sent
        except Exception as e:
            log.error(f"Notification send error: {e}")
            return False

    async def notify_recommendation(self, rec: dict) -> bool:
        if not self.should_notify_recommendation(rec):
            return False
        try:
            msg = self.format_recommendation(rec)
            sent = await self._telegram.send(msg)
            if sent:
                self._sent_count += 1
            return sent
        except Exception as e:
            log.error(f"Recommendation notification error: {e}")
            return False

    def get_status(self) -> dict:
        return {
            "enabled": self._config.enabled,
            "telegram_configured": bool(self._telegram and self._telegram.configured),
            "min_severity": self._config.min_severity,
            "notify_recommendations": self._config.notify_recommendations,
            "min_rec_priority": self._config.min_rec_priority,
            "cooldown": self._config.cooldown,
            "sent_count": self._sent_count,
            "suppressed_count": self._suppressed_count,
            "quiet_hours": f"{self._config.quiet_hours_start}-{self._config.quiet_hours_end}" if self._config.quiet_hours_start is not None else None,
        }


notifications = NotificationManager()
