"""JARVIS V5.0 Stage 5 — Phase 3: Persistent Scheduler Tests"""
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
print("JARVIS V5.0 — STAGE 5 PHASE 3: PERSISTENT SCHEDULER TESTS")
print("=" * 60)

from backend.events.store import event_store, EventStore
from backend.automations.persistent_scheduler import (
    PersistentScheduler, ScheduledJob, JobType, JobStatus, scheduler as global_scheduler,
)

# Temp DBs
db1 = tempfile.NamedTemporaryFile(suffix=".db", delete=False); db1_path = db1.name; db1.close()
db2 = tempfile.NamedTemporaryFile(suffix=".db", delete=False); db2_path = db2.name; db2.close()

event_store.init(db1_path)

# ============================================================
print("\n[1] ScheduledJob Creation")

j = ScheduledJob(name="test_job", action="test_action", next_run=time.time() + 60)
test("Job has id", len(j.id) == 12)
test("Job has name", j.name == "test_job")
test("Job has action", j.action == "test_action")
test("Job default type is one_time", j.job_type == JobType.ONE_TIME)
test("Job default status is active", j.status == JobStatus.ACTIVE)
test("Job has created_at", j.created_at > 0)
test("to_dict works", "name" in j.to_dict())

d = j.to_dict()
test("to_dict has all fields", all(k in d for k in [
    "id", "name", "job_type", "action", "status", "next_run", "created_at"
]))

# ============================================================
print("\n[2] JobType & JobStatus Enums")

test("ONE_TIME", JobType.ONE_TIME == "one_time")
test("RECURRING", JobType.RECURRING == "recurring")
test("DAILY", JobType.DAILY == "daily")
test("WEEKLY", JobType.WEEKLY == "weekly")
test("ACTIVE", JobStatus.ACTIVE == "active")
test("PAUSED", JobStatus.PAUSED == "paused")
test("COMPLETED", JobStatus.COMPLETED == "completed")
test("FAILED", JobStatus.FAILED == "failed")
test("CANCELLED", JobStatus.CANCELLED == "cancelled")

# ============================================================
print("\n[3] Scheduler Init & Add Job")

sched = PersistentScheduler()
sched.init(db2_path)
test("Scheduler initialized", sched._db is not None)

j1 = ScheduledJob(name="daily_briefing", action="briefing", job_type="daily", hour=8, minute=0, next_run=time.time() + 3600)
result = sched.add_job(j1)
test("Add job returns job", result is not None)
test("Add job returns same id", result.id == j1.id)

# ============================================================
print("\n[4] Get & List Jobs")

fetched = sched.get_job(j1.id)
test("Get job by id", fetched is not None)
test("Get job name matches", fetched.name == "daily_briefing")

j2 = ScheduledJob(name="health_check", action="watchdog", job_type="recurring", interval=300, next_run=time.time() + 300)
sched.add_job(j2)

jobs = sched.list_jobs()
test("List returns all jobs", len(jobs) == 2)

active_jobs = sched.list_jobs(status="active")
test("List by status works", len(active_jobs) == 2)

# ============================================================
print("\n[5] Duplicate Prevention")

j_dup = ScheduledJob(name="daily_briefing", action="briefing", next_run=time.time())
result_dup = sched.add_job(j_dup)
test("Duplicate job rejected", result_dup is None)

# ============================================================
print("\n[6] Validation")

j_no_name = ScheduledJob(name="", action="test", next_run=time.time())
test("Missing name rejected", sched.add_job(j_no_name) is None)

j_no_action = ScheduledJob(name="test", action="", next_run=time.time())
test("Missing action rejected", sched.add_job(j_no_action) is None)

# ============================================================
print("\n[7] Pause / Resume / Cancel")

test("Pause works", sched.pause_job(j1.id))
paused = sched.get_job(j1.id)
test("Status is paused", paused.status == "paused")

test("Resume works", sched.resume_job(j1.id))
resumed = sched.get_job(j1.id)
test("Status is active again", resumed.status == "active")

test("Cancel works", sched.cancel_job(j2.id))
cancelled = sched.get_job(j2.id)
test("Status is cancelled", cancelled.status == "cancelled")

# ============================================================
print("\n[8] Update Job")

test("Update name", sched.update_job(j1.id, name="morning_briefing"))
updated = sched.get_job(j1.id)
test("Name updated", updated.name == "morning_briefing")

test("Update hour/minute", sched.update_job(j1.id, hour=9, minute=30))
updated2 = sched.get_job(j1.id)
test("Hour updated", updated2.hour == 9)
test("Minute updated", updated2.minute == 30)

# ============================================================
print("\n[9] Due Jobs")

j3 = ScheduledJob(name="due_job", action="test_due", next_run=time.time() - 10)
sched.add_job(j3)
due = sched.get_due_jobs()
test("Due jobs found", len(due) >= 1)
test("Due job is correct", any(j.name == "due_job" for j in due))

# ============================================================
print("\n[10] Execute Job — Success")

async def test_execute_success():
    async def success_handler(job):
        return "completed successfully"
    sched.register_handler("test_due", success_handler)
    success, result = await sched.execute_job(j3)
    test("Execution succeeds", success)
    test("Result returned", result == "completed successfully")

    updated = sched.get_job(j3.id)
    test("Run count incremented", updated.run_count == 1)
    test("Last result set", updated.last_result == "completed successfully")
    test("One-time job completed", updated.status == "completed")

run_async(test_execute_success())

# ============================================================
print("\n[11] Execute Job — Failure")

j4 = ScheduledJob(name="failing_job", action="fail_action", next_run=time.time() - 10, max_retries=2)
sched.add_job(j4)

async def test_execute_failure():
    async def fail_handler(job):
        raise RuntimeError("Something went wrong")
    sched.register_handler("fail_action", fail_handler)
    success, result = await sched.execute_job(j4)
    test("Execution fails", not success)
    test("Error returned", "went wrong" in result)

    updated = sched.get_job(j4.id)
    test("Failure count incremented", updated.failure_count == 1)
    test("Still active (retries left)", updated.status == "active")

run_async(test_execute_failure())

# ============================================================
print("\n[12] Execute Job — No Handler")

j5 = ScheduledJob(name="no_handler", action="nonexistent", next_run=time.time())
sched.add_job(j5)

async def test_no_handler():
    success, result = await sched.execute_job(j5)
    test("No handler fails", not success)
    test("Error mentions handler", "handler" in result.lower())

run_async(test_no_handler())

# ============================================================
print("\n[13] Execution History")

history = sched.get_history()
test("History has entries", len(history) >= 1)

j3_history = sched.get_history(job_id=j3.id)
test("Job-specific history", len(j3_history) >= 1)
test("History has status", "status" in j3_history[0])

# ============================================================
print("\n[14] Recurring Job Advancement")

j6 = ScheduledJob(name="recurring_test", action="test_due", job_type="recurring", interval=600, next_run=time.time() - 10)
sched.add_job(j6)

async def test_recurring():
    success, _ = await sched.execute_job(j6)
    test("Recurring executes", success)
    updated = sched.get_job(j6.id)
    test("Next run advanced", updated.next_run > time.time())
    test("Recurring stays active", updated.status == "active")

run_async(test_recurring())

# ============================================================
print("\n[15] Persistence Across Restart")

sched.close()
sched2 = PersistentScheduler()
sched2.init(db2_path)
jobs = sched2.list_jobs()
test("Jobs persist after restart", len(jobs) >= 3)
fetched = sched2.get_job(j1.id)
test("Specific job persists", fetched is not None and fetched.name == "morning_briefing")
sched2.close()

# ============================================================
print("\n[16] Missed Job Detection")

sched3 = PersistentScheduler()
sched3.init(db2_path)
# j4 should be overdue (failure left it active with future next_run via retry)
# Create a job that was due 30 min ago
j_missed = ScheduledJob(name="missed_job", action="missed_action", next_run=time.time() - 1800)
sched3.add_job(j_missed)
missed = sched3.get_missed_jobs()
test("Missed jobs detected", len(missed) >= 1)
test("Missed job correct", any(j.name == "missed_job" for j in missed))
sched3.close()

# ============================================================
print("\n[17] from_row Reconstruction")

row = {
    "id": "test123", "name": "test", "description": "desc",
    "job_type": "daily", "action": "act", "params": '{"key": "val"}',
    "status": "active", "timezone": "America/New_York",
    "next_run": 123.0, "last_run": None, "last_result": None,
    "last_error": None, "created_at": 100.0, "run_count": 5,
    "failure_count": 1, "max_retries": 3,
    "interval_secs": None, "hour": 8, "minute": 30, "day_of_week": None,
}
reconstructed = ScheduledJob.from_row(row)
test("from_row id", reconstructed.id == "test123")
test("from_row params parsed", reconstructed.params == {"key": "val"})
test("from_row hour", reconstructed.hour == 8)
test("from_row run_count", reconstructed.run_count == 5)

# Cleanup
event_store.close()
os.unlink(db1_path)
os.unlink(db2_path)

# ============================================================
print(f"\n{'=' * 60}")
print(f"Results: {passed} passed, {failed} failed out of {passed + failed}")
if failed == 0:
    print("🎉 ALL STAGE 5 PHASE 3 SCHEDULER TESTS PASSED")
else:
    print(f"⚠️  {failed} test(s) need attention")
print("=" * 60)
