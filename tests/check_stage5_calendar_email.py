"""JARVIS V5.0 Stage 5 — Phase 8: Calendar/Email Read-Only Tests"""
import sys, os, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

passed = failed = 0

def test(name, condition):
    global passed, failed
    if condition:
        passed += 1
        print(f"  ✅ {name}")
    else:
        failed += 1
        print(f"  ❌ {name}")

print("=" * 60)
print("JARVIS V5.0 — STAGE 5 PHASE 8: CALENDAR/EMAIL TESTS")
print("=" * 60)

from backend.integrations.calendar_email import (
    CalendarEmailProvider, CalendarEvent, EmailSummary, calendar_email,
)
from datetime import datetime

# ============================================================
print("\n[1] CalendarEvent Dataclass")

ce = CalendarEvent(id="1", title="Meeting", start="2026-12-07T10:00:00", end="2026-12-07T11:00:00")
test("Has id", ce.id == "1")
test("Has title", ce.title == "Meeting")
d = ce.to_dict()
test("to_dict works", "title" in d)

# ============================================================
print("\n[2] EmailSummary Dataclass")

es = EmailSummary(id="m1", subject="Hello", sender="alice@test.com", unread=True)
test("Has subject", es.subject == "Hello")
test("Is unread", es.unread)
d = es.to_dict()
test("to_dict works", "subject" in d)

# ============================================================
print("\n[3] Calendar Update")

provider = CalendarEmailProvider()
count = provider.update_calendar([
    {"id": "1", "title": "Standup", "start": datetime.now().strftime("%Y-%m-%dT09:00:00"), "end": datetime.now().strftime("%Y-%m-%dT09:15:00")},
    {"id": "2", "title": "Lunch", "start": datetime.now().strftime("%Y-%m-%dT12:00:00"), "end": datetime.now().strftime("%Y-%m-%dT13:00:00")},
    {"id": "3", "summary": "Review", "start": "2026-12-08T14:00:00", "end": "2026-12-08T15:00:00"},
])
test("3 events cached", count == 3)
test("Last fetch set", provider._calendar_last_fetch > 0)

# ============================================================
print("\n[4] Get Upcoming Events")

upcoming = provider.get_upcoming_events(limit=2)
test("Limit works", len(upcoming) == 2)
test("Has title", "title" in upcoming[0])

# ============================================================
print("\n[5] Get Today Events")

today = provider.get_today_events()
test("Today events found", len(today) >= 2)

# ============================================================
print("\n[6] Email Update")

count = provider.update_email([
    {"id": "m1", "subject": "Welcome", "sender": "admin@test.com", "unread": True, "date": "2026-12-07"},
    {"id": "m2", "subject": "Invoice", "from": "billing@test.com", "unread": True, "date": "2026-12-07"},
    {"id": "m3", "subject": "Newsletter", "sender": "news@test.com", "unread": False, "date": "2026-12-06"},
])
test("3 emails cached", count == 3)

# ============================================================
print("\n[7] Get Recent Emails")

recent = provider.get_recent_emails(limit=2)
test("Limit works", len(recent) == 2)
test("Has subject", "subject" in recent[0])

# ============================================================
print("\n[8] Get Unread Emails")

unread = provider.get_unread_emails()
test("2 unread emails", len(unread) == 2)
test("All unread", all(e["unread"] for e in unread))

# ============================================================
print("\n[9] Unread Count")

test("Unread count is 2", provider.get_unread_count() == 2)

# ============================================================
print("\n[10] Cache Staleness")

test("Fresh cache not stale", not provider.is_cache_stale())
provider._calendar_last_fetch = time.time() - 600
test("Old calendar cache is stale", provider.is_cache_stale("calendar"))
provider._calendar_last_fetch = time.time()

# ============================================================
print("\n[11] Context Summary")

summary = provider.get_context_summary()
test("Has calendar", "calendar" in summary)
test("Has email", "email" in summary)
test("Calendar has upcoming_count", summary["calendar"]["upcoming_count"] == 3)
test("Email has unread_count", summary["email"]["unread_count"] == 2)
test("Calendar has events", len(summary["calendar"]["events"]) >= 1)
test("Email has recent", len(summary["email"]["recent"]) >= 1)

# ============================================================
print("\n[12] Status")

status = provider.get_status()
test("Has calendar_events", status["calendar_events"] == 3)
test("Has email_cached", status["email_cached"] == 3)
test("Has unread_emails", status["unread_emails"] == 2)
test("Has cache_ttl", status["cache_ttl"] == 300)

# ============================================================
print("\n[13] Clear Cache")

provider.clear_cache("calendar")
test("Calendar cleared", len(provider._calendar_cache) == 0)
test("Email still cached", len(provider._email_cache) == 3)

provider.clear_cache("email")
test("Email cleared", len(provider._email_cache) == 0)

# ============================================================
print("\n[14] Empty Provider")

empty = CalendarEmailProvider()
test("Empty upcoming", empty.get_upcoming_events() == [])
test("Empty today", empty.get_today_events() == [])
test("Empty emails", empty.get_recent_emails() == [])
test("Empty unread", empty.get_unread_emails() == [])
test("Empty unread count", empty.get_unread_count() == 0)

# ============================================================
print("\n[15] Global Singleton")

test("calendar_email exists", calendar_email is not None)
test("Is CalendarEmailProvider", isinstance(calendar_email, CalendarEmailProvider))

# ============================================================
print(f"\n{'=' * 60}")
print(f"Results: {passed} passed, {failed} failed out of {passed + failed}")
if failed == 0:
    print("🎉 ALL STAGE 5 PHASE 8 CALENDAR/EMAIL TESTS PASSED")
else:
    print(f"⚠️  {failed} test(s) need attention")
print("=" * 60)
