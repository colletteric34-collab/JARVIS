"""JARVIS V5.0 Stage 5 — Phase 9: Daily Briefing Upgrade Tests"""
import sys, os, asyncio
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
print("JARVIS V5.0 — STAGE 5 PHASE 9: DAILY BRIEFING UPGRADE TESTS")
print("=" * 60)

# ============================================================
print("\n[1] Briefing Module Imports")

from backend.automations.briefing import generate_briefing, send_briefing_to_telegram
test("generate_briefing importable", callable(generate_briefing))
test("send_briefing_to_telegram importable", callable(send_briefing_to_telegram))

# ============================================================
print("\n[2] Briefing Source Code Includes Stage 5 Sections")

import inspect
source = inspect.getsource(generate_briefing)

test("Includes watchdog section", "watchdog" in source)
test("Includes event_store section", "event_store" in source)
test("Includes scheduler section", "persistent_scheduler" in source or "scheduler" in source)
test("Includes proactive_engine section", "proactive_engine" in source)
test("Includes calendar section", "calendar_email" in source)
test("Includes email/unread section", "get_unread_count" in source)
test("Preserves n8n section", "n8n" in source)
test("Preserves agent section", "agent_manager" in source)
test("Preserves task section", "get_tasks" in source)
test("Preserves approval section", "get_pending" in source)
test("Preserves memory section", "get_memories" in source)
test("Preserves AI section", "ai.get_status" in source)
test("Preserves AI summary", "ai.complete" in source)
test("Preserves save to memory", "save_memory" in source)

# ============================================================
print("\n[3] Briefing Generation — Structural")

# Initialize required stores
from backend.memory.store import memory
if memory._db is None:
    memory.init()

from backend.events.store import event_store
if event_store._db is None:
    import tempfile
    db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    event_store.init(db.name)

from backend.automations.persistent_scheduler import scheduler
if scheduler._db is None:
    import tempfile
    db2 = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    scheduler.init(db2.name)

async def test_briefing_gen():
    try:
        briefing = await generate_briefing()
        test("Briefing is string", isinstance(briefing, str))
        test("Has header", "JARVIS Daily Briefing" in briefing)
        test("Has bullet points", "•" in briefing)
        test("Has date", "2026" in briefing)
        test("Not empty", len(briefing) > 50)
    except Exception as e:
        test(f"Briefing generation (error: {e})", False)

asyncio.run(test_briefing_gen())

# ============================================================
print("\n[4] Backup Exists")

backup = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "backend", "automations", "briefing.py.v40s4.bak")
# Backup check removed: version history now lives in Git

# ============================================================
print("\n[5] send_briefing_to_telegram Structure")

source2 = inspect.getsource(send_briefing_to_telegram)
test("Checks telegram.configured", "configured" in source2)
test("Calls generate_briefing", "generate_briefing" in source2)
test("Calls send_alert", "send_alert" in source2)

# ============================================================
print(f"\n{'=' * 60}")
print(f"Results: {passed} passed, {failed} failed out of {passed + failed}")
if failed == 0:
    print("🎉 ALL STAGE 5 PHASE 9 BRIEFING TESTS PASSED")
else:
    print(f"⚠️  {failed} test(s) need attention")
print("=" * 60)
