"""JARVIS V5.0 Stage 5 — Phase 5: Proactive Intelligence Tests"""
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
print("JARVIS V5.0 — STAGE 5 PHASE 5: PROACTIVE INTELLIGENCE TESTS")
print("=" * 60)

from backend.events.store import EventStore, Event, EventSeverity
from backend.intelligence.engine import (
    ProactiveEngine, Recommendation, RecommendationType, RecommendationPriority,
    proactive_engine as global_engine,
)

# Setup
db_evt = tempfile.NamedTemporaryFile(suffix=".db", delete=False); db_evt_path = db_evt.name; db_evt.close()
from backend.events.store import event_store
event_store.init(db_evt_path)

# ============================================================
print("\n[1] Recommendation Creation")

r = Recommendation(title="Test rec", description="A test", rec_type="action", priority="medium")
test("Has id", len(r.id) == 12)
test("Has title", r.title == "Test rec")
test("Has type", r.rec_type == "action")
test("Has priority", r.priority == "medium")
test("Not dismissed", not r.dismissed)
test("Not acted on", not r.acted_on)
test("Has created_at", r.created_at > 0)

d = r.to_dict()
test("to_dict has fields", all(k in d for k in ["id", "type", "priority", "title", "description"]))

# ============================================================
print("\n[2] Enums")

test("ACTION type", RecommendationType.ACTION == "action")
test("WARNING type", RecommendationType.WARNING == "warning")
test("OPTIMIZATION type", RecommendationType.OPTIMIZATION == "optimization")
test("INFO type", RecommendationType.INFO == "info")
test("LOW priority", RecommendationPriority.LOW == "low")
test("MEDIUM priority", RecommendationPriority.MEDIUM == "medium")
test("HIGH priority", RecommendationPriority.HIGH == "high")
test("CRITICAL priority", RecommendationPriority.CRITICAL == "critical")

# ============================================================
print("\n[3] Engine Init")

engine = ProactiveEngine()
engine.init()
test("Engine initialized", engine._analyzers is not None)
test("Has default analyzers", len(engine._analyzers) >= 4)

# ============================================================
print("\n[4] Add Recommendation")

r1 = Recommendation(title="Fix database", rec_type="action", priority="high", source="test")
added = engine.add_recommendation(r1)
test("Recommendation added", added.id == r1.id)
test("Active count is 1", engine.get_active_count() == 1)

# Duplicate prevention
r2 = Recommendation(title="Fix database", rec_type="action", priority="high", source="test")
added2 = engine.add_recommendation(r2)
test("Duplicate returns existing", added2.id == r1.id)
test("Still 1 active", engine.get_active_count() == 1)

# ============================================================
print("\n[5] Get Recommendations")

r3 = Recommendation(title="Optimize queries", rec_type="optimization", priority="low", source="test")
engine.add_recommendation(r3)

recs = engine.get_recommendations()
test("Gets all active", len(recs) == 2)
test("Sorted by priority (high first)", recs[0]["priority"] == "high")

# ============================================================
print("\n[6] Dismiss Recommendation")

test("Dismiss works", engine.dismiss_recommendation(r3.id))
recs = engine.get_recommendations()
test("Dismissed not shown", len(recs) == 1)

recs_all = engine.get_recommendations(include_dismissed=True)
test("Include dismissed shows all", len(recs_all) == 2)

test("Dismiss nonexistent returns False", not engine.dismiss_recommendation("nonexistent"))

# ============================================================
print("\n[7] Act On Recommendation")

test("Act on works", engine.act_on_recommendation(r1.id))
test("Active count decremented", engine.get_active_count() == 0)
test("Act on nonexistent returns False", not engine.act_on_recommendation("nonexistent"))

# ============================================================
print("\n[8] High Priority Event Generation")

engine2 = ProactiveEngine()
engine2.init()
before = event_store.count(event_type="intelligence.recommendation")
engine2.add_recommendation(Recommendation(
    title="Critical issue", priority="critical", rec_type="warning", source="test"
))
after = event_store.count(event_type="intelligence.recommendation")
test("Critical rec generates event", after > before)

# ============================================================
print("\n[9] Custom Analyzer")

engine3 = ProactiveEngine()
engine3.init()

def custom_analyzer():
    return [Recommendation(title="Custom finding", rec_type="info", priority="low", source="custom")]

engine3.register_analyzer(custom_analyzer)
test("Custom analyzer registered", len(engine3._analyzers) == 5)

async def test_custom_analyze():
    new = await engine3.analyze()
    test("Custom analyzer produced recommendation", any(r.title == "Custom finding" for r in new))

run_async(test_custom_analyze())

# ============================================================
print("\n[10] Error Pattern Analyzer")

# Create a mock awareness with many errors
class MockAwareness:
    def get_event_summary(self, hours=24):
        return {"total": 10, "by_severity": {"error": 3, "critical": 3}, "by_type": {}}
    def get_memory_summary(self, limit=1000):
        return []
    def get_schedule_summary(self):
        return {"total": 0, "active": [], "upcoming": []}

engine4 = ProactiveEngine()
engine4.init(awareness=MockAwareness())

async def test_error_patterns():
    recs = await engine4.analyze()
    titles = [r.title for r in recs]
    test("Error pattern detected", "High error rate detected" in titles)

run_async(test_error_patterns())

# ============================================================
print("\n[11] Schedule Health Analyzer")

class MockAwareness2:
    def get_event_summary(self, hours=24):
        return {"total": 0, "by_severity": {}, "by_type": {}}
    def get_memory_summary(self, limit=1000):
        return []
    def get_schedule_summary(self):
        return {"total": 1, "active": [
            {"name": "broken_job", "last_run": time.time() - 100, "failure_count": 5}
        ], "upcoming": []}

engine5 = ProactiveEngine()
engine5.init(awareness=MockAwareness2())

async def test_schedule_health():
    recs = await engine5.analyze()
    titles = [r.title for r in recs]
    test("Failing schedule detected", any("broken_job" in t for t in titles))

run_async(test_schedule_health())

# ============================================================
print("\n[12] Engine Status")

status = engine.get_status()
test("Status has last_analysis", "last_analysis" in status)
test("Status has analyzer_count", status["analyzer_count"] >= 4)
test("Status has total_recommendations", "total_recommendations" in status)
test("Status has active_recommendations", "active_recommendations" in status)

# ============================================================
print("\n[13] Analyze Updates Timestamp")

async def test_analysis_timestamp():
    engine6 = ProactiveEngine()
    engine6.init()
    test("No analysis yet", engine6._last_analysis == 0)
    await engine6.analyze()
    test("Analysis timestamp set", engine6._last_analysis > 0)

run_async(test_analysis_timestamp())

# ============================================================
print("\n[14] Global Singleton")

test("Global engine exists", global_engine is not None)
test("Global engine is ProactiveEngine", isinstance(global_engine, ProactiveEngine))

# Cleanup
event_store.close()
os.unlink(db_evt_path)

# ============================================================
print(f"\n{'=' * 60}")
print(f"Results: {passed} passed, {failed} failed out of {passed + failed}")
if failed == 0:
    print("🎉 ALL STAGE 5 PHASE 5 INTELLIGENCE TESTS PASSED")
else:
    print(f"⚠️  {failed} test(s) need attention")
print("=" * 60)
