"""JARVIS V5.0 Stage 5 — Phase 11: Integration Tests (A-F)"""
import sys, os, asyncio, time, tempfile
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
print("JARVIS V5.0 — STAGE 5 PHASE 11: INTEGRATION TESTS")
print("=" * 60)

# --- Initialize all stores ---
from backend.memory.store import memory
if memory._db is None:
    memory.init()

from backend.events.store import event_store, Event, EventSeverity, EventStatus
if event_store._db is None:
    db1 = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    event_store.init(db1.name)

from backend.automations.persistent_scheduler import scheduler as persistent_scheduler, ScheduledJob, JobType, JobStatus
if persistent_scheduler._db is None:
    db2 = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    persistent_scheduler.init(db2.name)

from backend.projects.awareness import ProjectAwareness
from backend.intelligence.engine import ProactiveEngine
from backend.watchdog.monitor import Watchdog, ComponentStatus
from backend.watchdog.file_monitor import FileMonitor
from backend.integrations.notifications import NotificationManager, NotificationConfig
from backend.integrations.calendar_email import CalendarEmailProvider

# ============================================================
print("\n[A] Event → Watchdog → Notification Pipeline")

async def test_a():
    # Watchdog detects failure → emits event → notification manager formats it
    wd = Watchdog()
    wd._event_store = event_store

    # Register a failing check
    fail_count = 0
    async def failing_check():
        raise Exception("Connection refused")

    wd.register("test_service", failing_check)

    # Run the check
    await wd.check_component("test_service")
    state = wd._components["test_service"]
    test("A1: Failing check sets DOWN", state.status == ComponentStatus.DOWN)
    test("A2: Failure count incremented", state.failure_count == 1)
    test("A3: Error message captured", "Connection refused" in (state.error_message or ""))

    # Verify watchdog tracked the failure
    test("A4: Failure tracked in state", state.failure_count >= 1)

    # Notification manager can format events
    nm = NotificationManager()
    nm.configure(enabled=True, min_severity="warning")
    evt = Event(event_type="component_failure", source="watchdog", severity=EventSeverity.ERROR,
                description="test_service is DOWN")
    formatted = nm.format_event(evt)
    test("A5: Event formatted for notification", "test_service" in formatted)
    test("A6: Has severity icon", any(c in formatted for c in ["🔴","⚠️","❌","🟡","🔵"]))

asyncio.run(test_a())

# ============================================================
print("\n[B] Scheduler → Event Pipeline")

async def test_b():
    # Schedule a job, execute it, verify event and history
    handler_called = False
    async def test_handler(job):
        nonlocal handler_called
        handler_called = True
        return "done"

    persistent_scheduler.register_handler("test_b_handler", test_handler)

    job = persistent_scheduler.add_job(ScheduledJob(
        name="integration_test_b",
        job_type=JobType.ONE_TIME,
        action="test_b_handler",
        next_run=time.time() - 10,
    ))
    test("B1: Job created", job is not None)

    # Execute
    due = persistent_scheduler.get_due_jobs()
    found_job = [j for j in due if j.name == "integration_test_b"]
    test("B2: Job is due", len(found_job) > 0)

    if found_job:
        await persistent_scheduler.execute_job(found_job[0])
        test("B3: Handler called", handler_called)

        updated = persistent_scheduler.get_job(found_job[0].id)
        test("B4: Job completed", updated.status == JobStatus.COMPLETED)
        test("B5: Run count incremented", updated.run_count == 1)

asyncio.run(test_b())

# ============================================================
print("\n[C] File Monitor → Event Pipeline")

async def test_c():
    fm = FileMonitor()

    with tempfile.TemporaryDirectory() as tmpdir:
        fm.add_watch(tmpdir, patterns=["*.txt"])

        # Initial scan
        changes0 = fm.scan()
        test("C1: Initial scan no changes", len(changes0) == 0)

        # Create a file
        filepath = os.path.join(tmpdir, "test.txt")
        with open(filepath, "w") as f:
            f.write("hello")

        changes1 = fm.scan()
        created = [c for c in changes1 if c.get("type") == "created"]
        test("C2: File creation detected", len(created) >= 1)
        test("C3: Correct file path", any("test.txt" in c.get("path","") for c in created))

        # Modify
        time.sleep(0.1)
        with open(filepath, "w") as f:
            f.write("hello world")

        changes2 = fm.scan()
        modified = [c for c in changes2 if c.get("type") == "modified"]
        test("C4: Modification detected", len(modified) >= 1)

        # Delete
        os.unlink(filepath)
        changes3 = fm.scan()
        deleted = [c for c in changes3 if c.get("type") == "deleted"]
        test("C5: Deletion detected", len(deleted) >= 1)

asyncio.run(test_c())

# ============================================================
print("\n[D] Intelligence → Event Pipeline")

async def test_d():
    engine = ProactiveEngine()
    engine._event_store = event_store

    # Register a custom analyzer that always finds something
    from backend.intelligence.engine import Recommendation, RecommendationType, RecommendationPriority
    def test_analyzer():
        return [Recommendation(
            title="Integration Test Finding",
            description="Test recommendation from integration test",
            rec_type=RecommendationType.WARNING,
            priority=RecommendationPriority.HIGH,
            action="Review the test",
        )]

    engine.register_analyzer(test_analyzer)
    test("D1: Analyzer registered", test_analyzer in engine._analyzers)

    # Run analysis
    await engine.analyze()
    recs = engine.get_recommendations()
    found = any(r["title"] == "Integration Test Finding" for r in recs)
    test("D2: Recommendation generated", found)

    # High priority should emit event
    events = event_store.query(event_type="intelligence.recommendation", limit=10)
    found_evt = any("Integration Test Finding" in getattr(e, "description", "") for e in events)
    test("D3: High priority rec generated event", found_evt)

asyncio.run(test_d())

# ============================================================
print("\n[E] Project Awareness — Cross-System Aggregation")

async def test_e():
    awareness = ProjectAwareness()
    awareness.init(memory, event_store, persistent_scheduler, None)

    # Memory summary
    mem_summary = awareness.get_memory_summary()
    test("E1: Memory summary returns list", isinstance(mem_summary, list))

    # Event summary
    evt_summary = awareness.get_event_summary(hours=24)
    test("E2: Event summary has total", "total" in evt_summary)
    test("E3: Events from earlier tests counted", evt_summary["total"] > 0)

    # Schedule summary
    sched_summary = awareness.get_schedule_summary()
    test("E4: Schedule summary returns dict", isinstance(sched_summary, dict))

    # System overview combines all
    overview = awareness.get_system_overview()
    test("E5: Overview has memory", "memory" in overview)
    test("E6: Overview has events", "events" in overview)
    test("E7: Overview has schedules", "schedules" in overview)

    # Search context
    results = awareness.search_context("integration")
    test("E8: Search returns results", isinstance(results, list))

asyncio.run(test_e())

# ============================================================
print("\n[F] Calendar/Email → Briefing Pipeline")

async def test_f():
    provider = CalendarEmailProvider()
    from datetime import datetime

    # Populate calendar
    provider.update_calendar([
        {"id": "1", "title": "Team Standup", "start": datetime.now().strftime("%Y-%m-%dT09:00:00"),
         "end": datetime.now().strftime("%Y-%m-%dT09:15:00")},
    ])

    # Populate email
    provider.update_email([
        {"id": "m1", "subject": "Urgent: Server Alert", "sender": "ops@co.com", "unread": True},
    ])

    # Context summary
    ctx = provider.get_context_summary()
    test("F1: Calendar in context", ctx["calendar"]["upcoming_count"] == 1)
    test("F2: Email in context", ctx["email"]["unread_count"] == 1)

    # Verify briefing source includes these systems
    import inspect
    from backend.automations.briefing import generate_briefing
    source = inspect.getsource(generate_briefing)
    test("F3: Briefing references calendar", "calendar_email" in source)
    test("F4: Briefing references unread", "get_unread_count" in source)

    # Cache staleness
    test("F5: Fresh cache not stale", not provider.is_cache_stale())
    provider._email_last_fetch = time.time() - 600
    test("F6: Stale email cache detected", provider.is_cache_stale("email"))

asyncio.run(test_f())

# ============================================================
print("\n[G] Stress — Rapid Event Creation")

async def test_g():
    start = time.time()
    for i in range(100):
        event_store.emit(Event(
            event_type="stress_test",
            source="integration",
            severity=EventSeverity.DEBUG,
            description=f"Stress event {i}",
        ))
    elapsed = time.time() - start
    test("G1: 100 events in < 2s", elapsed < 2.0)

    events = event_store.query(event_type="stress_test", limit=200)
    # Some will be deduped, but many should persist
    test("G2: Events persisted", len(events) > 0)

    summary = event_store.get_recent_summary(hours=1)
    test("G3: Summary still works under load", summary["total"] > 0)

asyncio.run(test_g())

# ============================================================
print("\n[H] Cross-Module Import Verification")

test("H1: event_store importable", event_store is not None)
test("H2: Watchdog importable", Watchdog is not None)
test("H3: PersistentScheduler importable", persistent_scheduler is not None)
test("H4: ProjectAwareness importable", ProjectAwareness is not None)
test("H5: ProactiveEngine importable", ProactiveEngine is not None)
test("H6: FileMonitor importable", FileMonitor is not None)
test("H7: NotificationManager importable", NotificationManager is not None)
test("H8: CalendarEmailProvider importable", CalendarEmailProvider is not None)

# ============================================================
print(f"\n{'=' * 60}")
print(f"Results: {passed} passed, {failed} failed out of {passed + failed}")
if failed == 0:
    print("🎉 ALL STAGE 5 PHASE 11 INTEGRATION TESTS PASSED")
else:
    print(f"⚠️  {failed} test(s) need attention")
print("=" * 60)
