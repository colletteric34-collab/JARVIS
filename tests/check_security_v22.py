"""JARVIS V2.2 Security Test Suite — approval hardening, CSRF, WS origin, rate persist."""
import asyncio, json, os, tempfile, time, hashlib, secrets, sqlite3
from pathlib import Path
from unittest.mock import MagicMock, patch, AsyncMock
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

PASS = 0
FAIL = 0


def test(name, condition, detail=""):
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  ✅ {name}")
    else:
        FAIL += 1
        print(f"  ❌ {name} — {detail}")


def run():
    global PASS, FAIL
    print("\n🔒 JARVIS V2.2 Security Test Suite\n" + "=" * 50)

    from backend.config import cfg
    from backend.memory.store import memory as _mem

    # Initialize temp DB for tests
    td = tempfile.mkdtemp()
    _orig_db_path = cfg.db_path
    cfg.db_path = Path(td) / "test_v22.db"
    cfg.db_path.parent.mkdir(exist_ok=True)
    _mem.init()

    # ============================================================
    # SECTION 1: Approval Security
    # ============================================================
    print("\n[1] Approval Parameter Binding")

    from backend.security.permissions import PermissionManager, ALWAYS_BLOCKED, APPROVAL_TTL, _fingerprint

    pm = PermissionManager()

    # Create a destructive action
    result = pm.check("developer", "run_command", {"command": "ls -la"})
    test("Destructive action needs approval", result.get("needs_approval") is True)
    aid = result["approval_id"]
    test("Approval ID is string", isinstance(aid, str))

    # Approve it
    test("Can approve pending", pm.approve(aid))

    # Consume with correct params
    ok, reason = pm.consume(aid, "developer", "run_command", {"command": "ls -la"})
    test("Consume with correct params succeeds", ok, reason)

    # Cannot reuse consumed approval
    ok2, reason2 = pm.consume(aid, "developer", "run_command", {"command": "ls -la"})
    test("Cannot reuse consumed approval", not ok2, reason2)
    test("Reuse reason is 'already used'", "already used" in reason2)

    # Test parameter tampering
    result2 = pm.check("developer", "run_command", {"command": "cat /etc/passwd"})
    aid2 = result2["approval_id"]
    pm.approve(aid2)
    ok3, reason3 = pm.consume(aid2, "developer", "run_command", {"command": "cat /something/else"})
    test("Changed command blocks consume", not ok3)
    test("Reason mentions parameters", "changed" in reason3.lower() or "parameter" in reason3.lower())

    # Test agent mismatch
    result3 = pm.check("developer", "write_file", {"path": "/tmp/x", "content": "y"})
    aid3 = result3["approval_id"]
    pm.approve(aid3)
    ok4, reason4 = pm.consume(aid3, "jarvis", "write_file", {"path": "/tmp/x", "content": "y"})
    test("Agent mismatch blocks consume", not ok4)

    # Test tool mismatch
    result4 = pm.check("developer", "run_command", {"command": "echo hi"})
    aid4 = result4["approval_id"]
    pm.approve(aid4)
    ok5, reason5 = pm.consume(aid4, "developer", "write_file", {"command": "echo hi"})
    test("Tool mismatch blocks consume", not ok5)

    # ============================================================
    # SECTION 2: Approval Expiration
    # ============================================================
    print("\n[2] Approval Expiration")

    pm2 = PermissionManager()
    result = pm2.check("developer", "run_command", {"command": "ls"})
    aid_exp = result["approval_id"]

    # Manually expire it
    pm2._approvals[aid_exp].expires_at = time.time() - 1

    test("Cannot approve expired", not pm2.approve(aid_exp))
    test("Status is expired", pm2._approvals[aid_exp].status == "expired")

    # Fresh one — approve then expire before consume
    result2 = pm2.check("developer", "run_command", {"command": "ls"})
    aid_exp2 = result2["approval_id"]
    pm2.approve(aid_exp2)
    pm2._approvals[aid_exp2].expires_at = time.time() - 1
    ok, reason = pm2.consume(aid_exp2, "developer", "run_command", {"command": "ls"})
    test("Cannot consume expired approval", not ok)
    test("Reason says expired", "expired" in reason.lower())

    # ============================================================
    # SECTION 3: Approval Rejection
    # ============================================================
    print("\n[3] Approval Rejection")

    pm3 = PermissionManager()
    result = pm3.check("developer", "run_command", {"command": "ls"})
    aid_rej = result["approval_id"]
    test("Can deny pending", pm3.deny(aid_rej))
    test("Cannot approve after deny", not pm3.approve(aid_rej))
    ok, reason = pm3.consume(aid_rej, "developer", "run_command", {"command": "ls"})
    test("Cannot consume rejected", not ok)
    test("Reason says rejected", "rejected" in reason.lower())

    # ============================================================
    # SECTION 4: Concurrent Approvals
    # ============================================================
    print("\n[4] Concurrent Approvals")

    pm4 = PermissionManager()
    r1 = pm4.check("developer", "run_command", {"command": "ls"})
    r2 = pm4.check("developer", "run_command", {"command": "cat file"})
    r3 = pm4.check("developer", "write_file", {"path": "/tmp/x", "content": "y"})

    test("Three different approval IDs", len({r1["approval_id"], r2["approval_id"], r3["approval_id"]}) == 3)
    test("Three pending", len(pm4.get_pending()) == 3)

    # Approve only the second one
    pm4.approve(r2["approval_id"])
    ok1, _ = pm4.consume(r2["approval_id"], "developer", "run_command", {"command": "cat file"})
    test("Only approved one consumable", ok1)

    # First one still pending
    a1 = pm4.get_approval(r1["approval_id"])
    test("First still pending", a1.status == "pending")

    # ============================================================
    # SECTION 5: Fingerprint Stability
    # ============================================================
    print("\n[5] Fingerprint Stability")

    fp1 = _fingerprint("dev", "run_command", {"command": "ls -la", "cwd": "/tmp"})
    fp2 = _fingerprint("dev", "run_command", {"command": "ls -la", "cwd": "/tmp"})
    fp3 = _fingerprint("dev", "run_command", {"command": "ls -la", "cwd": "/home"})
    fp4 = _fingerprint("dev", "run_command", {"cwd": "/tmp", "command": "ls -la"})

    test("Same params = same fingerprint", fp1 == fp2)
    test("Different params = different fingerprint", fp1 != fp3)
    test("Key order doesn't matter", fp1 == fp4)

    # ============================================================
    # SECTION 6: CSRF Protection
    # ============================================================
    print("\n[6] CSRF Protection")

    from backend.security.auth import AuthManager

    am = AuthManager()
    am._setup_complete = True
    am._password_hash = am._hash_password("testpass123")
    am._init_rate_db()

    token = am.login("testpass123", "127.0.0.1")
    test("Login returns token", token is not None)

    csrf = am.get_csrf_token(token)
    test("CSRF token exists", csrf is not None)
    test("CSRF token is long", len(csrf) >= 32 if csrf else False)

    test("Valid CSRF accepted", am.validate_csrf(token, csrf))
    test("Wrong CSRF rejected", not am.validate_csrf(token, "wrong_token"))
    test("Empty CSRF rejected", not am.validate_csrf(token, ""))
    test("None session rejected", not am.validate_csrf(None, csrf))
    test("Wrong session rejected", not am.validate_csrf("bad_session", csrf))

    # Different sessions get different CSRF tokens
    token2 = am.login("testpass123", "127.0.0.1")
    csrf2 = am.get_csrf_token(token2)
    test("Different sessions different CSRF", csrf != csrf2)
    test("Cross-session CSRF rejected", not am.validate_csrf(token, csrf2))

    # ============================================================
    # SECTION 7: Persistent Rate Limiting
    # ============================================================
    print("\n[7] Persistent Rate Limiting")

    with tempfile.TemporaryDirectory() as rate_td:
        from backend.security.auth import RATE_DB_PATH, MAX_LOGIN_ATTEMPTS

        # Simulate first server instance
        am1 = AuthManager()
        am1._setup_complete = True
        am1._password_hash = am._password_hash
        am1._rate_db = sqlite3.connect(str(Path(rate_td) / "rate.db"), check_same_thread=False)
        am1._rate_db.execute("""
            CREATE TABLE IF NOT EXISTS login_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ip TEXT NOT NULL,
                timestamp REAL NOT NULL
            )
        """)
        am1._rate_db.execute("CREATE INDEX IF NOT EXISTS idx_attempts_ip ON login_attempts(ip)")
        am1._rate_db.commit()

        # Make 4 failed attempts
        for _ in range(4):
            am1.login("wrong", "10.0.0.1")

        # "Restart" — new instance with same DB
        am2 = AuthManager()
        am2._setup_complete = True
        am2._password_hash = am._password_hash
        am2._rate_db = sqlite3.connect(str(Path(rate_td) / "rate.db"), check_same_thread=False)

        # 5th attempt should still count
        am2.login("wrong", "10.0.0.1")
        result = am2.login("testpass123", "10.0.0.1")
        test("Rate limit survives restart", result is None)

        # Different IP still works
        result2 = am2.login("testpass123", "10.0.0.2")
        test("Different IP not affected across restart", result2 is not None)

        am1._rate_db.close()
        am2._rate_db.close()

    # ============================================================
    # SECTION 8: Cleanup
    # ============================================================
    print("\n[8] Rate Limit Cleanup")

    am_clean = AuthManager()
    am_clean._setup_complete = True
    am_clean._password_hash = am._password_hash
    with tempfile.TemporaryDirectory() as clean_td:
        am_clean._rate_db = sqlite3.connect(str(Path(clean_td) / "rate.db"), check_same_thread=False)
        am_clean._rate_db.execute("""
            CREATE TABLE IF NOT EXISTS login_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ip TEXT NOT NULL,
                timestamp REAL NOT NULL
            )
        """)
        am_clean._rate_db.execute("CREATE INDEX IF NOT EXISTS idx_attempts_ip ON login_attempts(ip)")
        am_clean._rate_db.commit()

        # Insert old attempts
        old_time = time.time() - 600  # 10 minutes ago
        for _ in range(10):
            am_clean._rate_db.execute(
                "INSERT INTO login_attempts (ip, timestamp) VALUES (?,?)",
                ("1.1.1.1", old_time),
            )
        am_clean._rate_db.commit()

        am_clean.cleanup_rate_limits()
        count = am_clean._rate_db.execute("SELECT COUNT(*) FROM login_attempts").fetchone()[0]
        test("Old attempts cleaned up", count == 0)
        am_clean._rate_db.close()

    # ============================================================
    # SECTION 9: WebSocket Origin Validation
    # ============================================================
    print("\n[9] WebSocket Origin Validation")

    from backend.main import ALLOWED_ORIGINS

    test("localhost in allowed origins", f"http://localhost:{cfg.port}" in ALLOWED_ORIGINS)
    test("127.0.0.1 in allowed origins", f"http://127.0.0.1:{cfg.port}" in ALLOWED_ORIGINS)
    test("evil.com not in allowed origins", "http://evil.com" not in ALLOWED_ORIGINS)

    # ============================================================
    # SECTION 10: CSRF Middleware Config
    # ============================================================
    print("\n[10] CSRF Middleware Config")

    from backend.main import CSRF_SAFE_METHODS, CSRF_EXEMPT_PATHS

    test("GET is CSRF-safe", "GET" in CSRF_SAFE_METHODS)
    test("POST is not CSRF-safe", "POST" not in CSRF_SAFE_METHODS)
    test("Login is CSRF-exempt", "/api/auth/login" in CSRF_EXEMPT_PATHS)
    test("Auth status is CSRF-exempt", "/api/auth/status" in CSRF_EXEMPT_PATHS)

    # ============================================================
    # SECTION 11: Always Blocked Actions
    # ============================================================
    print("\n[11] Always Blocked (preserved)")

    pm_bl = PermissionManager()
    for blocked in ALWAYS_BLOCKED:
        result = pm_bl.check("jarvis", blocked)
        test(f"Blocks {blocked}", not result["allowed"])

    # ============================================================
    # SECTION 12: Security Status Endpoint
    # ============================================================
    print("\n[12] Security Status")

    from backend.main import get_security_status

    sec = get_security_status()
    test("Reports localhost binding", sec["localhost_only"] == (cfg.host in ("127.0.0.1", "localhost")))
    test("Reports WS origin check", sec["websocket_origin_check"] is True)
    test("Reports CSRF protection", sec["csrf_protection"] is True)
    test("Reports approval TTL", sec["approval_expiration_seconds"] == 300)
    test("Reports tool sandboxing", sec["tool_execution_sandboxed"] is True)
    test("Reports rate limit persistent", sec["rate_limit_persistent"] is True)
    test("Reports credential protection", sec["credential_files_protected"] is True)
    test("Memory mode is a known value", sec["memory_search_mode"] in ("semantic", "hash_fallback", "sqlite_keyword"))

    # ============================================================
    # SECTION 13: Credential Leakage in Logging
    # ============================================================
    print("\n[13] Credential Leakage Protection")

    import logging
    from io import StringIO

    test_handler = logging.StreamHandler(StringIO())
    test_handler.setLevel(logging.DEBUG)
    root = logging.getLogger()
    root.addHandler(test_handler)

    # Trigger some permission checks with fake params containing secret-like values
    pm_log = PermissionManager()
    pm_log.check("developer", "run_command", {"command": "echo SECRET_TOKEN_12345"})

    log_output = test_handler.stream.getvalue()
    test("Logs don't contain raw params", "SECRET_TOKEN_12345" not in log_output)

    root.removeHandler(test_handler)

    # ============================================================
    # SECTION 14: Backup Credential Exposure
    # ============================================================
    print("\n[14] Backup File Safety")

    from backend.tools.executor import _is_safe_path, tool_read_file

    bak_files = list(Path.home().glob("JARVIS/**/*.bak*"))
    for bf in bak_files:
        content = bf.read_text(errors="replace")[:5000]
        has_secret = any(kw in content for kw in ["ANTHROPIC_API_KEY=sk-", "TELEGRAM_BOT_TOKEN=d", "BEGIN PRIVATE KEY"])
        test(f"Backup {bf.name} has no secrets", not has_secret,
             f"Found secret-like content in {bf.name}")

    # Cleanup
    _mem.close()
    cfg.db_path = _orig_db_path

    # ============================================================
    # Summary
    # ============================================================
    print(f"\n{'=' * 50}")
    print(f"Results: {PASS} passed, {FAIL} failed out of {PASS + FAIL}")
    if FAIL == 0:
        print("🎉 ALL V2.2 SECURITY TESTS PASSED")
    else:
        print(f"⚠️  {FAIL} test(s) need attention")
    return FAIL == 0


if __name__ == "__main__":
    ok = run()
    sys.exit(0 if ok else 1)
