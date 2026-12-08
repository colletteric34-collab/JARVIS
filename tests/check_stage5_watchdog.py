"""JARVIS V5.0 Stage 5 — Phase 2: System Watchdog Tests"""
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

def run_async(coro):
    return asyncio.run(coro)

print("=" * 60)
print("JARVIS V5.0 — STAGE 5 PHASE 2: SYSTEM WATCHDOG TESTS")
print("=" * 60)

from backend.events.store import EventStore, Event
from backend.watchdog.monitor import (
    Watchdog, ComponentStatus, ComponentState,
    MAX_CONSECUTIVE_FAILURES, ALERT_COOLDOWN, CHECK_INTERVAL,
    watchdog as global_watchdog, register_default_checks,
)

# Use a temp DB for event store
db_file = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
db_path = db_file.name
db_file.close()

from backend.events.store import event_store
event_store.init(db_path)

# ============================================================
print("\n[1] ComponentState")

cs = ComponentState(name="test")
test("Default status is unknown", cs.status == ComponentStatus.UNKNOWN)
test("Default failure_count is 0", cs.failure_count == 0)
test("to_dict works", "name" in cs.to_dict() and cs.to_dict()["name"] == "test")

# ============================================================
print("\n[2] ComponentStatus Enum")

test("HEALTHY exists", ComponentStatus.HEALTHY == "healthy")
test("DEGRADED exists", ComponentStatus.DEGRADED == "degraded")
test("DOWN exists", ComponentStatus.DOWN == "down")
test("UNKNOWN exists", ComponentStatus.UNKNOWN == "unknown")

# ============================================================
print("\n[3] Watchdog Registration")

wd = Watchdog()

async def healthy_check():
    return True, "OK"

async def failing_check():
    return False, "Service down"

wd.register("healthy_svc", healthy_check, interval=30)
wd.register("failing_svc", failing_check, interval=30)

test("Two components registered", len(wd._components) == 2)
test("Component state created", wd._components["healthy_svc"].name == "healthy_svc")

# ============================================================
print("\n[4] Health Check — Healthy Component")

async def test_healthy():
    state = await wd.check_component("healthy_svc")
    test("Healthy status", state.status == ComponentStatus.HEALTHY)
    test("Last check updated", state.last_check > 0)
    test("Last healthy updated", state.last_healthy > 0)
    test("No failures", state.consecutive_failures == 0)
    test("Total checks incremented", state.total_checks == 1)
    test("Uptime started", state.uptime_start > 0)

run_async(test_healthy())

# ============================================================
print("\n[5] Health Check — Failing Component")

async def test_failing():
    state = await wd.check_component("failing_svc")
    test("Down status", state.status == ComponentStatus.DOWN)
    test("Failure count incremented", state.failure_count == 1)
    test("Consecutive failures", state.consecutive_failures == 1)
    test("Error message set", state.error_message == "Service down")
    test("Last failure updated", state.last_failure > 0)

run_async(test_failing())

# ============================================================
print("\n[6] Health Check — Recovery Detection")

async def test_recovery():
    # First fail
    await wd.check_component("failing_svc")
    # Now make it healthy
    async def now_healthy():
        return True, "Recovered"
    wd._checks["failing_svc"] = now_healthy
    state = await wd.check_component("failing_svc")
    test("Recovered to healthy", state.status == ComponentStatus.HEALTHY)
    test("Consecutive failures reset", state.consecutive_failures == 0)
    test("Uptime restarted", state.uptime_start > 0)

    # Check recovery event was emitted
    events = event_store.query(event_type="watchdog.recovery", source="watchdog.failing_svc")
    test("Recovery event emitted", len(events) >= 1)

run_async(test_recovery())

# ============================================================
print("\n[7] Health Check — Failure Event Generation")

async def test_failure_events():
    wd2 = Watchdog()
    async def always_fail():
        return False, "Broken"
    wd2.register("broken_svc", always_fail)

    before = event_store.count(event_type="watchdog.failure")
    await wd2.check_component("broken_svc")
    after = event_store.count(event_type="watchdog.failure")
    test("Failure event emitted", after > before)

run_async(test_failure_events())

# ============================================================
print("\n[8] Health Check — Timeout Handling")

async def test_timeout():
    wd3 = Watchdog()
    async def slow_check():
        await asyncio.sleep(30)
        return True, "Slow"
    wd3.register("slow_svc", slow_check)
    state = await wd3.check_component("slow_svc")
    test("Timeout detected as failure", state.status == ComponentStatus.DOWN)
    test("Timeout error message", "timed out" in state.error_message.lower())

run_async(test_timeout())

# ============================================================
print("\n[9] Health Check — Exception Handling")

async def test_exception():
    wd4 = Watchdog()
    async def crash_check():
        raise RuntimeError("Unexpected crash")
    wd4.register("crash_svc", crash_check)
    state = await wd4.check_component("crash_svc")
    test("Exception caught as failure", state.status == ComponentStatus.DOWN)
    test("Exception message captured", "crash" in state.error_message.lower())

run_async(test_exception())

# ============================================================
print("\n[10] Cooldown — No Duplicate Alerts")

async def test_cooldown():
    wd5 = Watchdog()
    async def fail():
        return False, "Still broken"
    wd5.register("cooldown_svc", fail)

    before = event_store.count(event_type="watchdog.failure")
    await wd5.check_component("cooldown_svc")
    mid = event_store.count(event_type="watchdog.failure")
    test("First failure emits event", mid > before)

    # Second check within cooldown
    await wd5.check_component("cooldown_svc")
    after = event_store.count(event_type="watchdog.failure")
    test("Second check within cooldown suppressed", after == mid)

run_async(test_cooldown())

# ============================================================
print("\n[11] Check All Components")

async def test_check_all():
    wd6 = Watchdog()
    async def ok():
        return True, "OK"
    wd6.register("svc_a", ok)
    wd6.register("svc_b", ok)
    results = await wd6.check_all()
    test("All components checked", len(results) == 2)
    test("All healthy", all(s.status == ComponentStatus.HEALTHY for s in results.values()))

run_async(test_check_all())

# ============================================================
print("\n[12] Watchdog Status API")

wd7 = Watchdog()
async def ok():
    return True, "OK"
wd7.register("test_svc", ok)

status = wd7.get_status()
test("Status has running", "running" in status)
test("Status has components", "components" in status)
test("Status has healthy_count", "healthy_count" in status)
test("Status has total_count", status["total_count"] == 1)

# ============================================================
print("\n[13] Get Component")

test("Get existing component", wd7.get_component("test_svc") is not None)
test("Get nonexistent returns None", wd7.get_component("nonexistent") is None)

# ============================================================
print("\n[14] Unregister Component")

wd7.unregister("test_svc")
test("Component removed", "test_svc" not in wd7._components)
test("Check removed", "test_svc" not in wd7._checks)

# ============================================================
print("\n[15] Failure History")

async def test_failure_history():
    wd8 = Watchdog()
    async def fail():
        return False, "Broken"
    async def ok():
        return True, "OK"
    wd8.register("fail_svc", fail)
    wd8.register("ok_svc", ok)
    await wd8.check_all()
    history = wd8.get_failure_history()
    test("Failure history has failed component", len(history) >= 1)
    test("Failure history has correct component", any(h["name"] == "fail_svc" for h in history))

run_async(test_failure_history())

# ============================================================
print("\n[16] Default Checks Registration")

register_default_checks()
test("Default checks registered", len(global_watchdog._checks) >= 5)
test("Backend check registered", "backend" in global_watchdog._checks)
test("SQLite check registered", "sqlite" in global_watchdog._checks)
test("n8n check registered", "n8n" in global_watchdog._checks)

# ============================================================
print("\n[17] Constants")

test("MAX_CONSECUTIVE_FAILURES is 10", MAX_CONSECUTIVE_FAILURES == 10)
test("ALERT_COOLDOWN is 300", ALERT_COOLDOWN == 300)
test("CHECK_INTERVAL is 60", CHECK_INTERVAL == 60)

# Cleanup
event_store.close()
os.unlink(db_path)

# ============================================================
print(f"\n{'=' * 60}")
print(f"Results: {passed} passed, {failed} failed out of {passed + failed}")
if failed == 0:
    print("🎉 ALL STAGE 5 PHASE 2 WATCHDOG TESTS PASSED")
else:
    print(f"⚠️  {failed} test(s) need attention")
print("=" * 60)
