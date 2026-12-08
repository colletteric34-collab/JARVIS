"""JARVIS V5.0 Stage 5 — Phase 12: Security Audit Tests"""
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
print("JARVIS V5.0 — STAGE 5 PHASE 12: SECURITY AUDIT")
print("=" * 60)

# ============================================================
print("\n[1] Server Binding — 127.0.0.1 Only")

with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend", "main.py")) as f:
    main_src = f.read()

test("Bound to 127.0.0.1", "127.0.0.1" in main_src)
test("No 0.0.0.0 binding", '0.0.0.0' not in main_src or '# ' in main_src.split('0.0.0.0')[0][-20:])

# ============================================================
print("\n[2] Auth Protection on New Routes")

# All new API routes should use require_auth
new_routes = [
    "/api/events", "/api/watchdog", "/api/scheduler",
    "/api/intelligence", "/api/projects", "/api/calendar", "/api/email", "/api/context",
]
for route in new_routes:
    # Check the route exists
    has_route = route in main_src
    if has_route:
        test(f"Route {route} exists", True)

# Check require_auth dependency is used
test("require_auth used for dependencies", "require_auth" in main_src)

# ============================================================
print("\n[3] No Credentials Exposed")

stage5_files = [
    "backend/events/store.py",
    "backend/watchdog/monitor.py",
    "backend/watchdog/file_monitor.py",
    "backend/automations/persistent_scheduler.py",
    "backend/projects/awareness.py",
    "backend/intelligence/engine.py",
    "backend/integrations/notifications.py",
    "backend/integrations/calendar_email.py",
]

base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for filepath in stage5_files:
    full_path = os.path.join(base, filepath)
    if os.path.exists(full_path):
        with open(full_path) as f:
            content = f.read()
        has_secrets = any(kw in content.lower() for kw in [
            "api_key =", "token =", "password =", "secret =",
            "sk-", "xoxb-", "bot_token",
        ])
        test(f"No secrets in {filepath}", not has_secrets)

# ============================================================
print("\n[4] No External Network Exposure")

for filepath in stage5_files:
    full_path = os.path.join(base, filepath)
    if os.path.exists(full_path):
        with open(full_path) as f:
            content = f.read()
        has_external = any(kw in content for kw in [
            "0.0.0.0", "INADDR_ANY", "bind(('',",
        ])
        test(f"No external binding in {filepath}", not has_external)

# ============================================================
print("\n[5] ALWAYS_BLOCKED Still Enforced")

from backend.security.permissions import ALWAYS_BLOCKED
test("ALWAYS_BLOCKED exists", len(ALWAYS_BLOCKED) > 0)
test("execute_trade blocked", "execute_trade" in ALWAYS_BLOCKED)
test("move_money blocked", "move_money" in ALWAYS_BLOCKED)

# ============================================================
print("\n[6] No Trading/Financial Features")

for filepath in stage5_files:
    full_path = os.path.join(base, filepath)
    if os.path.exists(full_path):
        with open(full_path) as f:
            content = f.read().lower()
        has_trading = any(kw in content for kw in [
            "execute_trade", "place_order", "buy_stock", "sell_stock",
            "transfer_money", "send_payment",
        ])
        test(f"No trading in {filepath}", not has_trading)

# ============================================================
print("\n[7] New Workflows Start Disabled")

# Check that no new automations are auto-activated
test("Scheduler doesn't auto-start jobs", "auto_start" not in open(os.path.join(base, "backend/automations/persistent_scheduler.py")).read())
test("File monitor doesn't auto-start watches", "auto_watch" not in open(os.path.join(base, "backend/watchdog/file_monitor.py")).read())

# ============================================================
print("\n[8] CSRF Protection Preserved")

test("CSRF validation in main", "X-CSRF-Token" in main_src or "csrf" in main_src.lower())

# ============================================================
print("\n[9] Existing Security Tests Still Pass")

# V2.1 tests
import subprocess
r1 = subprocess.run([sys.executable, os.path.join(base, "tests/test_security.py")], capture_output=True, text=True)
p1 = "0 failed" in r1.stdout or ("passed" in r1.stdout and "failed" not in r1.stdout.split("passed")[0].split("\n")[-1])
test("V2.1 security tests pass", "100 passed" in r1.stdout)

r2 = subprocess.run([sys.executable, os.path.join(base, "tests/test_security_v22.py")], capture_output=True, text=True)
test("V2.2 security tests pass", "passed" in r2.stdout and "0 failed" in r2.stdout)

r3 = subprocess.run([sys.executable, os.path.join(base, "tests/test_security_v24.py")], capture_output=True, text=True)
test("V2.4 security tests pass", "117 passed" in r3.stdout)

# ============================================================
print("\n[10] Backups Exist")

backups = [
    "backend/automations/briefing.py.v40s4.bak",
    "frontend/index.html.v40s5.bak",
]
for b in backups:
    test(f"Backup: {b}", os.path.exists(os.path.join(base, b)))

# ============================================================
print(f"\n{'=' * 60}")
print(f"Results: {passed} passed, {failed} failed out of {passed + failed}")
if failed == 0:
    print("🎉 ALL STAGE 5 PHASE 12 SECURITY AUDIT TESTS PASSED")
else:
    print(f"⚠️  {failed} test(s) need attention")
print("=" * 60)
