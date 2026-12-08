"""JARVIS Calendar & Email Read-Only Integration — provides context from Google Calendar and Gmail."""
from __future__ import annotations
import logging, time
from dataclasses import dataclass, field

log = logging.getLogger("jarvis.calendar_email")


@dataclass
class CalendarEvent:
    id: str = ""
    title: str = ""
    start: str = ""
    end: str = ""
    location: str = ""
    description: str = ""
    all_day: bool = False

    def to_dict(self) -> dict:
        return {
            "id": self.id, "title": self.title, "start": self.start,
            "end": self.end, "location": self.location,
            "description": self.description, "all_day": self.all_day,
        }


@dataclass
class EmailSummary:
    id: str = ""
    subject: str = ""
    sender: str = ""
    snippet: str = ""
    date: str = ""
    unread: bool = False
    labels: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "id": self.id, "subject": self.subject, "sender": self.sender,
            "snippet": self.snippet, "date": self.date,
            "unread": self.unread, "labels": self.labels,
        }


class CalendarEmailProvider:
    """Read-only provider for calendar events and email summaries.

    This is an abstraction layer. Actual data fetching happens through
    the existing MCP connectors (Google Calendar, Gmail) when JARVIS
    runs with those connected. This module provides the data structures
    and caching layer.
    """

    def __init__(self):
        self._calendar_cache: list[CalendarEvent] = []
        self._email_cache: list[EmailSummary] = []
        self._calendar_last_fetch: float = 0
        self._email_last_fetch: float = 0
        self._cache_ttl: int = 300  # 5 minutes

    def update_calendar(self, events: list[dict]) -> int:
        self._calendar_cache = []
        for e in events:
            self._calendar_cache.append(CalendarEvent(
                id=e.get("id", ""),
                title=e.get("title", e.get("summary", "")),
                start=e.get("start", ""),
                end=e.get("end", ""),
                location=e.get("location", ""),
                description=e.get("description", ""),
                all_day=e.get("all_day", False),
            ))
        self._calendar_last_fetch = time.time()
        return len(self._calendar_cache)

    def update_email(self, emails: list[dict]) -> int:
        self._email_cache = []
        for e in emails:
            self._email_cache.append(EmailSummary(
                id=e.get("id", ""),
                subject=e.get("subject", ""),
                sender=e.get("sender", e.get("from", "")),
                snippet=e.get("snippet", ""),
                date=e.get("date", ""),
                unread=e.get("unread", False),
                labels=e.get("labels", []),
            ))
        self._email_last_fetch = time.time()
        return len(self._email_cache)

    def get_upcoming_events(self, limit: int = 10) -> list[dict]:
        return [e.to_dict() for e in self._calendar_cache[:limit]]

    def get_today_events(self) -> list[dict]:
        from datetime import datetime
        today = datetime.now().strftime("%Y-%m-%d")
        return [e.to_dict() for e in self._calendar_cache if today in e.start]

    def get_recent_emails(self, limit: int = 10) -> list[dict]:
        return [e.to_dict() for e in self._email_cache[:limit]]

    def get_unread_emails(self) -> list[dict]:
        return [e.to_dict() for e in self._email_cache if e.unread]

    def get_unread_count(self) -> int:
        return sum(1 for e in self._email_cache if e.unread)

    def is_cache_stale(self, cache_type: str = "both") -> bool:
        now = time.time()
        if cache_type in ("calendar", "both"):
            if now - self._calendar_last_fetch > self._cache_ttl:
                return True
        if cache_type in ("email", "both"):
            if now - self._email_last_fetch > self._cache_ttl:
                return True
        return False

    def get_context_summary(self) -> dict:
        return {
            "calendar": {
                "upcoming_count": len(self._calendar_cache),
                "today_count": len(self.get_today_events()),
                "events": self.get_upcoming_events(5),
                "last_fetch": self._calendar_last_fetch,
                "stale": self.is_cache_stale("calendar"),
            },
            "email": {
                "total_cached": len(self._email_cache),
                "unread_count": self.get_unread_count(),
                "recent": self.get_recent_emails(5),
                "last_fetch": self._email_last_fetch,
                "stale": self.is_cache_stale("email"),
            },
        }

    def get_status(self) -> dict:
        return {
            "calendar_events": len(self._calendar_cache),
            "email_cached": len(self._email_cache),
            "unread_emails": self.get_unread_count(),
            "calendar_last_fetch": self._calendar_last_fetch,
            "email_last_fetch": self._email_last_fetch,
            "cache_ttl": self._cache_ttl,
            "calendar_stale": self.is_cache_stale("calendar"),
            "email_stale": self.is_cache_stale("email"),
        }

    def clear_cache(self, cache_type: str = "both"):
        if cache_type in ("calendar", "both"):
            self._calendar_cache.clear()
            self._calendar_last_fetch = 0
        if cache_type in ("email", "both"):
            self._email_cache.clear()
            self._email_last_fetch = 0


calendar_email = CalendarEmailProvider()
