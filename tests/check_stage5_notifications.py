"""JARVIS V5.0 Stage 5 — Phase 7: Telegram Notifications Tests"""
import sys, os, asyncio, time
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

def run_async(coro):
    return asyncio.run(coro)

print("=" * 60)
print("JARVIS V5.0 — STAGE 5 PHASE 7: TELEGRAM NOTIFICATIONS TESTS")
print("=" * 60)

from backend.events.store import Event, EventSeverity
from backend.integrations.notifications import (
    NotificationManager, NotificationConfig, notifications as global_notifs,
    SEVERITY_ICONS, REC_PRIORITY_ICONS,
)


class MockTelegram:
    def __init__(self, configured=True):
        self.configured = configured
        self.sent_messages = []

    async def send(self, text: str, parse_mode: str = "HTML") -> bool:
        self.sent_messages.append(text)
        return True


# ============================================================
print("\n[1] NotificationConfig Defaults")

cfg = NotificationConfig()
test("Enabled by default", cfg.enabled)
test("Min severity is warning", cfg.min_severity == "warning")
test("Recommendations enabled", cfg.notify_recommendations)
test("Min rec priority is high", cfg.min_rec_priority == "high")
test("Cooldown is 60", cfg.cooldown == 60)
test("No quiet hours by default", cfg.quiet_hours_start is None)

# ============================================================
print("\n[2] NotificationManager Init")

nm = NotificationManager()
tg = MockTelegram()
nm.init(telegram=tg)
test("Telegram connected", nm._telegram is not None)
test("Config set", nm._config.enabled)

# ============================================================
print("\n[3] Configure")

nm.configure(min_severity="error", cooldown=30)
test("Min severity updated", nm._config.min_severity == "error")
test("Cooldown updated", nm._config.cooldown == 30)

nm.configure(min_severity="warning", cooldown=60)  # reset

# ============================================================
print("\n[4] should_notify_event — Severity Filter")

event_info = Event(event_type="test", source="test", severity="info", description="Info event")
event_warn = Event(event_type="test", source="test", severity="warning", description="Warning event")
event_err = Event(event_type="test", source="test", severity="error", description="Error event")
event_crit = Event(event_type="test", source="test", severity="critical", description="Critical event")

test("Info below min (warning)", not nm.should_notify_event(event_info))
test("Warning meets min", nm.should_notify_event(event_warn))
test("Error above min", nm.should_notify_event(event_err))
test("Critical above min", nm.should_notify_event(event_crit))

# ============================================================
print("\n[5] should_notify_event — Disabled")

nm2 = NotificationManager()
nm2.init(telegram=MockTelegram(), config=NotificationConfig(enabled=False))
test("Disabled blocks notification", not nm2.should_notify_event(event_err))

# ============================================================
print("\n[6] should_notify_event — No Telegram")

nm3 = NotificationManager()
nm3.init()
test("No telegram blocks", not nm3.should_notify_event(event_err))

nm4 = NotificationManager()
nm4.init(telegram=MockTelegram(configured=False))
test("Unconfigured telegram blocks", not nm4.should_notify_event(event_err))

# ============================================================
print("\n[7] should_notify_event — Cooldown")

nm5 = NotificationManager()
nm5.init(telegram=MockTelegram(), config=NotificationConfig(cooldown=300))
test("First event passes", nm5.should_notify_event(event_warn))
nm5._last_sent["event:test:test"] = time.time()
test("Duplicate within cooldown suppressed", not nm5.should_notify_event(event_warn))

# ============================================================
print("\n[8] should_notify_event — Blocked Types")

nm6 = NotificationManager()
nm6.init(telegram=MockTelegram(), config=NotificationConfig(event_types_blocked=["file.modified"]))
blocked_event = Event(event_type="file.modified", source="test", severity="warning", description="File changed")
test("Blocked type filtered", not nm6.should_notify_event(blocked_event))

# ============================================================
print("\n[9] should_notify_recommendation")

nm7 = NotificationManager()
nm7.init(telegram=MockTelegram())

rec_low = {"priority": "low", "title": "Low rec"}
rec_high = {"priority": "high", "title": "High rec"}
rec_crit = {"priority": "critical", "title": "Critical rec"}

test("Low rec below min (high)", not nm7.should_notify_recommendation(rec_low))
test("High rec meets min", nm7.should_notify_recommendation(rec_high))
test("Critical above min", nm7.should_notify_recommendation(rec_crit))

# ============================================================
print("\n[10] should_notify_recommendation — Disabled")

nm8 = NotificationManager()
nm8.init(telegram=MockTelegram(), config=NotificationConfig(notify_recommendations=False))
test("Recs disabled blocks", not nm8.should_notify_recommendation(rec_high))

# ============================================================
print("\n[11] Format Event")

formatted = nm.format_event(event_err)
test("Has severity icon", "❌" in formatted)
test("Has severity text", "ERROR" in formatted)
test("Has description", "Error event" in formatted)
test("Has source", "test" in formatted)

event_with_action = Event(event_type="test", source="test", severity="warning", description="Warn",
                          recommended_action="Check logs")
formatted2 = nm.format_event(event_with_action)
test("Has recommended action", "Check logs" in formatted2)

# ============================================================
print("\n[12] Format Recommendation")

rec = {"priority": "high", "title": "Fix DB", "description": "Database slow", "action": "Optimize indexes"}
formatted_rec = nm.format_recommendation(rec)
test("Has priority icon", "⚡" in formatted_rec)
test("Has title", "Fix DB" in formatted_rec)
test("Has description", "Database slow" in formatted_rec)
test("Has action", "Optimize indexes" in formatted_rec)

# ============================================================
print("\n[13] Actual Send — Event")

tg_send = MockTelegram()
nm_send = NotificationManager()
nm_send.init(telegram=tg_send)

async def test_send_event():
    sent = await nm_send.notify_event(event_err)
    test("Event sent", sent)
    test("Telegram received message", len(tg_send.sent_messages) == 1)
    test("Sent count incremented", nm_send._sent_count == 1)
    test("Last sent tracked", len(nm_send._last_sent) == 1)

run_async(test_send_event())

# ============================================================
print("\n[14] Actual Send — Recommendation")

async def test_send_rec():
    sent = await nm_send.notify_recommendation(rec)
    test("Rec sent", sent)
    test("Two messages total", len(tg_send.sent_messages) == 2)

run_async(test_send_rec())

# ============================================================
print("\n[15] Suppressed Not Sent")

async def test_suppressed():
    sent = await nm_send.notify_event(event_info)
    test("Info not sent (below severity)", not sent)

run_async(test_suppressed())

# ============================================================
print("\n[16] Status")

status = nm_send.get_status()
test("Status has enabled", "enabled" in status)
test("Status has telegram_configured", status["telegram_configured"])
test("Status has sent_count", status["sent_count"] >= 2)
test("Status has suppressed_count", "suppressed_count" in status)
test("Status has cooldown", "cooldown" in status)

# ============================================================
print("\n[17] Severity & Priority Icons")

test("All severity icons", len(SEVERITY_ICONS) == 5)
test("All priority icons", len(REC_PRIORITY_ICONS) == 4)

# ============================================================
print("\n[18] Global Singleton")

test("Global notifications exists", global_notifs is not None)
test("Is NotificationManager", isinstance(global_notifs, NotificationManager))

# ============================================================
print(f"\n{'=' * 60}")
print(f"Results: {passed} passed, {failed} failed out of {passed + failed}")
if failed == 0:
    print("🎉 ALL STAGE 5 PHASE 7 NOTIFICATION TESTS PASSED")
else:
    print(f"⚠️  {failed} test(s) need attention")
print("=" * 60)
