"""JARVIS V5.0 Stage 5 — Phase 4: Project Awareness Tests"""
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
print("JARVIS V5.0 — STAGE 5 PHASE 4: PROJECT AWARENESS TESTS")
print("=" * 60)

from backend.events.store import EventStore, Event, EventSeverity
from backend.automations.persistent_scheduler import PersistentScheduler, ScheduledJob
from backend.projects.awareness import ProjectAwareness, ProjectSummary, project_awareness

# Setup temp DBs
db_evt = tempfile.NamedTemporaryFile(suffix=".db", delete=False); db_evt_path = db_evt.name; db_evt.close()
db_sch = tempfile.NamedTemporaryFile(suffix=".db", delete=False); db_sch_path = db_sch.name; db_sch.close()

# Init memory store (uses cfg.db_path)
from backend.memory.store import memory as mem
if mem._db is None:
    mem.init()

# Init event store
evt = EventStore()
evt.init(db_evt_path)

# Init scheduler
sch = PersistentScheduler()
sch.init(db_sch_path)

# ============================================================
print("\n[1] ProjectAwareness Init")

pa = ProjectAwareness()
pa.init(memory=mem, event_store=evt, scheduler=sch)
test("Init succeeds", pa._memory is not None)
test("Event store connected", pa._event_store is not None)
test("Scheduler connected", pa._scheduler is not None)

# ============================================================
print("\n[2] Memory Summary — Empty")

mems = pa.get_memory_summary()
test("Empty memory returns list", isinstance(mems, list))

# ============================================================
print("\n[3] Memory Summary — With Data")

mem.save_memory("system", "system boot completed successfully")
mem.save_memory("user", "user preference dark theme")
mem.save_memory("system", "config loaded with 5 files")

mems = pa.get_memory_summary()
test("Memory summary has entries", len(mems) >= 3)
test("Memory has category", all("category" in m for m in mems))
test("Memory has content", all("content" in m for m in mems))

# ============================================================
print("\n[4] Memory Summary — By Project/Category")

sys_mems = pa.get_memory_summary(project="system")
test("Filter by category", len(sys_mems) >= 2)
test("All system category", all(m["category"] == "system" for m in sys_mems))

# ============================================================
print("\n[5] Event Summary")

evt.emit(Event(event_type="test.event", source="test", severity="info", description="Test event 1"))
evt.emit(Event(event_type="test.event", source="test", severity="warning", description="Test event 2"))
evt.emit(Event(event_type="system.error", source="test", severity="error", description="Error event"))

summary = pa.get_event_summary(hours=1)
test("Event summary has total", summary["total"] >= 3)
test("Event summary has by_severity", "by_severity" in summary)
test("Event summary has by_type", "by_type" in summary)

# ============================================================
print("\n[6] Schedule Summary")

sch.add_job(ScheduledJob(name="daily_brief", action="briefing", job_type="daily", hour=8, next_run=time.time() + 3600))
sch.add_job(ScheduledJob(name="health_chk", action="watchdog", job_type="recurring", interval=300, next_run=time.time() + 300))

sched_summary = pa.get_schedule_summary()
test("Schedule summary has total", sched_summary["total"] >= 2)
test("Schedule has active list", isinstance(sched_summary["active"], list))
test("Schedule has upcoming", isinstance(sched_summary["upcoming"], list))

# ============================================================
print("\n[7] System Overview")

overview = pa.get_system_overview()
test("Overview has memory", "memory" in overview)
test("Overview has tasks", "tasks" in overview)
test("Overview has events", "events" in overview)
test("Overview has schedules", "schedules" in overview)
test("Overview has generated_at", "generated_at" in overview)
test("Generated at is recent", abs(overview["generated_at"] - time.time()) < 5)

# ============================================================
print("\n[8] Task Summary — No Orchestrator")

task_sum = pa.get_task_summary()
test("Task summary without orchestrator", task_sum["total"] == 0)

# ============================================================
print("\n[9] Task Summary — With Mock Orchestrator")

class MockOrchestrator:
    task_history = [
        {"description": "Research AI", "status": "completed"},
        {"description": "Write report", "status": "completed"},
        {"description": "Deploy app", "status": "failed"},
    ]

pa._orchestrator = MockOrchestrator()
task_sum = pa.get_task_summary()
test("Task total correct", task_sum["total"] == 3)
test("By status has completed", task_sum["by_status"].get("completed") == 2)
test("By status has failed", task_sum["by_status"].get("failed") == 1)
test("Recent tasks present", len(task_sum["recent"]) == 3)

# ============================================================
print("\n[10] Project Summary")

summary = pa.get_project_summary("system")
test("ProjectSummary type", isinstance(summary, ProjectSummary))
test("Summary has name", summary.name == "system")
test("Summary has stats", "memory_count" in summary.stats)
test("to_dict works", "name" in summary.to_dict())
test("to_dict has memory_count", summary.to_dict()["memory_count"] >= 2)

# ============================================================
print("\n[11] Search Context")

results = pa.search_context("boot")
test("Search finds memory", len(results) >= 1)
test("Result has source", results[0]["source"] == "memory")

results2 = pa.search_context("Error event")
test("Search finds events", any(r["source"] == "event" for r in results2))

results3 = pa.search_context("xyznonexistent123")
test("No results for nonsense", len(results3) == 0)

# ============================================================
print("\n[12] Graceful Degradation")

pa2 = ProjectAwareness()
pa2.init()  # no stores
test("Memory summary without store", pa2.get_memory_summary() == [])
test("Event summary without store", pa2.get_event_summary()["total"] == 0)
test("Schedule summary without store", pa2.get_schedule_summary()["total"] == 0)
test("Task summary without orchestrator", pa2.get_task_summary()["total"] == 0)
test("Overview without stores", "memory" in pa2.get_system_overview())
test("Search without stores", pa2.search_context("test") == [])

# ============================================================
print("\n[13] Global Singleton")

test("project_awareness exists", project_awareness is not None)
test("project_awareness is ProjectAwareness", isinstance(project_awareness, ProjectAwareness))

# Cleanup
evt.close()
sch.close()
os.unlink(db_evt_path)
os.unlink(db_sch_path)

# ============================================================
print(f"\n{'=' * 60}")
print(f"Results: {passed} passed, {failed} failed out of {passed + failed}")
if failed == 0:
    print("🎉 ALL STAGE 5 PHASE 4 PROJECT AWARENESS TESTS PASSED")
else:
    print(f"⚠️  {failed} test(s) need attention")
print("=" * 60)
