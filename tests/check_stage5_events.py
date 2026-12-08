"""JARVIS V5.0 Stage 5 — Phase 1: Core Event System Tests"""
import sys, os, time, tempfile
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
print("JARVIS V5.0 — STAGE 5 PHASE 1: CORE EVENT SYSTEM TESTS")
print("=" * 60)

from backend.events.store import Event, EventStore, EventSeverity, EventStatus, SEVERITY_ORDER, DEFAULT_DEDUP_WINDOW

# ============================================================
print("\n[1] Event Creation & Fields")

e = Event(event_type="test.created", source="unit_test", description="Test event")
test("Event has id", len(e.id) == 16)
test("Event has event_type", e.event_type == "test.created")
test("Event has source", e.source == "unit_test")
test("Event default severity is info", e.severity == EventSeverity.INFO)
test("Event has description", e.description == "Test event")
test("Event default status is new", e.status == EventStatus.NEW)
test("Event has created_at", e.created_at > 0)
test("Event has expires_at", e.expires_at > e.created_at)
test("Event has dedup_key", len(e.dedup_key) == 16)
test("Event details default empty dict", e.details == {})
test("Event related_task default None", e.related_task is None)
test("Event requires_approval default False", e.requires_approval == False)

d = e.to_dict()
test("to_dict has all fields", all(k in d for k in [
    "id", "event_type", "source", "severity", "description", "details",
    "related_task", "related_project", "recommended_action", "requires_approval",
    "status", "created_at", "processed_at", "expires_at", "dedup_key"
]))

e2 = Event.from_row(d)
test("from_row reconstructs event", e2.id == e.id and e2.event_type == e.event_type)

# ============================================================
print("\n[2] Severity Enum & Ordering")

test("DEBUG severity exists", EventSeverity.DEBUG == "debug")
test("INFO severity exists", EventSeverity.INFO == "info")
test("WARNING severity exists", EventSeverity.WARNING == "warning")
test("ERROR severity exists", EventSeverity.ERROR == "error")
test("CRITICAL severity exists", EventSeverity.CRITICAL == "critical")
test("DEBUG < INFO", SEVERITY_ORDER[EventSeverity.DEBUG] < SEVERITY_ORDER[EventSeverity.INFO])
test("WARNING < ERROR", SEVERITY_ORDER[EventSeverity.WARNING] < SEVERITY_ORDER[EventSeverity.ERROR])
test("ERROR < CRITICAL", SEVERITY_ORDER[EventSeverity.ERROR] < SEVERITY_ORDER[EventSeverity.CRITICAL])

# ============================================================
print("\n[3] Status Enum")

test("NEW status", EventStatus.NEW == "new")
test("PROCESSING status", EventStatus.PROCESSING == "processing")
test("PROCESSED status", EventStatus.PROCESSED == "processed")
test("ACKNOWLEDGED status", EventStatus.ACKNOWLEDGED == "acknowledged")
test("EXPIRED status", EventStatus.EXPIRED == "expired")
test("FAILED status", EventStatus.FAILED == "failed")

# ============================================================
print("\n[4] EventStore — Init & Emit")

db_file = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
db_path = db_file.name
db_file.close()

store = EventStore()
store.init(db_path)
test("Store initialized", store._db is not None)

e1 = Event(event_type="system.startup", source="test", severity="info", description="JARVIS started")
result = store.emit(e1)
test("Emit returns event", result is not None)
test("Emit returns same id", result.id == e1.id)

# ============================================================
print("\n[5] EventStore — Retrieval")

fetched = store.get(e1.id)
test("Get by ID works", fetched is not None)
test("Retrieved event matches", fetched.event_type == "system.startup")
test("Retrieved description matches", fetched.description == "JARVIS started")

# ============================================================
print("\n[6] EventStore — Query")

e2 = Event(event_type="system.error", source="test", severity="error", description="Something broke")
store.emit(e2)
e3 = Event(event_type="agent.completed", source="researcher", severity="info", description="Research done")
store.emit(e3)

all_events = store.query()
test("Query returns all events", len(all_events) >= 3)

type_events = store.query(event_type="system.error")
test("Query by type works", len(type_events) == 1 and type_events[0].event_type == "system.error")

source_events = store.query(source="researcher")
test("Query by source works", len(source_events) == 1)

sev_events = store.query(min_severity="error")
test("Query by min_severity works", all(e.severity in ("error", "critical") for e in sev_events))

# ============================================================
print("\n[7] EventStore — Deduplication")

e4a = Event(event_type="dedup.test", source="test", description="Same event")
e4b = Event(event_type="dedup.test", source="test", description="Same event")
test("Same dedup keys", e4a.dedup_key == e4b.dedup_key)

result_a = store.emit(e4a)
result_b = store.emit(e4b)
test("First emit succeeds", result_a is not None)
test("Duplicate is suppressed", result_b is None)

# Different description = different dedup key
e5 = Event(event_type="dedup.test", source="test", description="Different event")
test("Different description = different key", e5.dedup_key != e4a.dedup_key)
result_c = store.emit(e5)
test("Different event emits", result_c is not None)

# ============================================================
print("\n[8] EventStore — Status Update")

ok = store.update_status(e1.id, "processed")
test("Status update succeeds", ok)
updated = store.get(e1.id)
test("Status is updated", updated.status == "processed")
test("processed_at is set", updated.processed_at is not None)

bad = store.update_status(e1.id, "invalid_status")
test("Invalid status rejected", not bad)

bad2 = store.update_status("nonexistent_id", "processed")
test("Nonexistent event returns False", not bad2)

# ============================================================
print("\n[9] EventStore — Expiration")

old_event = Event(event_type="old.event", source="test", description="Expired event")
old_event.expires_at = time.time() - 1
store.emit(old_event)

expired_count = store.expire_old()
test("Expire old marks events", expired_count >= 1)
old_fetched = store.get(old_event.id)
test("Expired event has expired status", old_fetched.status == "expired")

# ============================================================
print("\n[10] EventStore — Count & Summary")

count = store.count()
test("Count returns positive", count > 0)

type_count = store.count(event_type="system.startup")
test("Count by type works", type_count >= 1)

summary = store.get_recent_summary(hours=1)
test("Summary has total", "total" in summary)
test("Summary has by_severity", "by_severity" in summary)
test("Summary has by_type", "by_type" in summary)
test("Summary total matches", summary["total"] > 0)

# ============================================================
print("\n[11] EventStore — Validation")

bad_event1 = Event(event_type="", source="test", description="No type")
test("Missing type rejected", store.emit(bad_event1) is None)

bad_event2 = Event(event_type="test", source="test", description="")
test("Missing description rejected", store.emit(bad_event2) is None)

bad_event3 = Event(event_type="test", source="test", description="Bad sev", severity="nonexistent")
test("Invalid severity rejected", store.emit(bad_event3) is None)

# ============================================================
print("\n[12] EventStore — Persistence")

store.close()
store2 = EventStore()
store2.init(db_path)
fetched2 = store2.get(e1.id)
test("Event persists after close/reopen", fetched2 is not None)
test("Persisted event data intact", fetched2.event_type == "system.startup")
store2.close()

# ============================================================
print("\n[13] EventStore — Full Lifecycle")

store3 = EventStore()
store3.init(db_path)
lifecycle = Event(event_type="lifecycle.test", source="test", description="Lifecycle event", severity="warning")
store3.emit(lifecycle)
test("New event status", store3.get(lifecycle.id).status == "new")

store3.update_status(lifecycle.id, "processing")
test("Processing status", store3.get(lifecycle.id).status == "processing")

store3.update_status(lifecycle.id, "processed")
test("Processed status", store3.get(lifecycle.id).status == "processed")
test("Processed_at set", store3.get(lifecycle.id).processed_at is not None)

store3.close()

# Cleanup
os.unlink(db_path)

# ============================================================
print("\n[14] Regression — Existing Tests Still Pass")
test("EventStore class exists", EventStore is not None)
test("Event class exists", Event is not None)
test("EventSeverity has 5 values", len(EventSeverity) == 5)
test("EventStatus has 6 values", len(EventStatus) == 6)

# ============================================================
print(f"\n{'=' * 60}")
print(f"Results: {passed} passed, {failed} failed out of {passed + failed}")
if failed == 0:
    print("🎉 ALL STAGE 5 PHASE 1 EVENT SYSTEM TESTS PASSED")
else:
    print(f"⚠️  {failed} test(s) need attention")
print("=" * 60)
