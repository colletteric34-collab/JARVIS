"""JARVIS V5.0 Stage 5 — Phase 10: Dashboard Upgrade Tests"""
import sys, os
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
print("JARVIS V5.0 — STAGE 5 PHASE 10: DASHBOARD UPGRADE TESTS")
print("=" * 60)

dashboard_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend", "index.html")
with open(dashboard_path) as f:
    html = f.read()

# ============================================================
print("\n[1] New Navigation Tabs")

test("Events nav tab", 'data-page="events"' in html)
test("Watchdog nav tab", 'data-page="watchdog"' in html)
test("Scheduler nav tab", 'data-page="scheduler"' in html)
test("Intelligence nav tab", 'data-page="intelligence"' in html)

# ============================================================
print("\n[2] New Page Sections")

test("Events page exists", 'id="page-events"' in html)
test("Watchdog page exists", 'id="page-watchdog"' in html)
test("Scheduler page exists", 'id="page-scheduler"' in html)
test("Intelligence page exists", 'id="page-intelligence"' in html)

# ============================================================
print("\n[3] Events Page Content")

test("Events summary div", 'id="events-summary"' in html)
test("Events list div", 'id="events-list"' in html)
test("Events refresh button", "loadEvents()" in html)

# ============================================================
print("\n[4] Watchdog Page Content")

test("Watchdog status div", 'id="watchdog-status"' in html)
test("Watchdog refresh button", "loadWatchdog()" in html)

# ============================================================
print("\n[5] Scheduler Page Content")

test("Scheduler jobs div", 'id="scheduler-jobs"' in html)
test("Scheduler history div", 'id="scheduler-history"' in html)
test("Scheduler refresh button", "loadScheduler()" in html)

# ============================================================
print("\n[6] Intelligence Page Content")

test("Intelligence status div", 'id="intelligence-status"' in html)
test("Intelligence recs div", 'id="intelligence-recs"' in html)
test("Intelligence analyze button", "loadIntelligence()" in html)

# ============================================================
print("\n[7] JavaScript Functions")

test("loadEvents function", "async function loadEvents()" in html)
test("loadWatchdog function", "async function loadWatchdog()" in html)
test("loadScheduler function", "async function loadScheduler()" in html)
test("loadIntelligence function", "async function loadIntelligence()" in html)

# ============================================================
print("\n[8] API Endpoint References")

test("Events API", "/api/events" in html)
test("Events summary API", "/api/events/summary" in html)
test("Watchdog API", "/api/watchdog/status" in html)
test("Scheduler jobs API", "/api/scheduler/jobs" in html)
test("Scheduler history API", "/api/scheduler/history" in html)
test("Intelligence analyze API", "/api/intelligence/analyze" in html)
test("Intelligence status API", "/api/intelligence/status" in html)
test("Intelligence recs API", "/api/intelligence/recommendations" in html)

# ============================================================
print("\n[9] Existing Tabs Preserved")

test("Command Center preserved", 'data-page="command"' in html)
test("Agents preserved", 'data-page="agents"' in html)
test("Memory preserved", 'data-page="memory"' in html)
test("Automations preserved", 'data-page="automations"' in html)
test("Voice preserved", 'data-page="voice"' in html)
test("Computer preserved", 'data-page="computer"' in html)
test("Agent Activity preserved", 'data-page="agent-activity"' in html)
test("Action Log preserved", 'data-page="activity"' in html)
test("Settings preserved", 'data-page="settings"' in html)

# ============================================================
print("\n[10] Backup Exists")

backup_path = dashboard_path + ".v40s5.bak"
test("V4.0 Stage 5 backup exists", os.path.exists(backup_path))

# ============================================================
print(f"\n{'=' * 60}")
print(f"Results: {passed} passed, {failed} failed out of {passed + failed}")
if failed == 0:
    print("🎉 ALL STAGE 5 PHASE 10 DASHBOARD TESTS PASSED")
else:
    print(f"⚠️  {failed} test(s) need attention")
print("=" * 60)
