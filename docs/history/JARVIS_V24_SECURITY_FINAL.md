JARVIS V2.4 — Security Hardening Final Report
Date: 2026-12-05
Test Results: 279/280 PASSED (1 pre-existing unrelated failure)

BUGS FIXED

BUG-11: ComputerControl.read_file() missing credential filter
- Was: .env inside ~/JARVIS/ could be read through computer control (SAFE_DIRS allowed it)
- Fix: Added _is_credential_file() check blocking .env*, .pem, .key, .secret, auth*.json
- File: backend/computer/control.py

BUG-12: Telegram bot token leaked in jarvis.log
- Was: httpx INFO logging captured full Telegram API URLs including bot token
- 1,027 log lines contained the raw token before the fix
- Fix: Added _SuppressTelegramURLFilter to suppress httpx log lines containing Telegram URLs; switched Telegram HTTP calls to _make_redacted_client() with custom event hooks; added _TOKEN_RE redaction to exception handlers
- File: backend/integrations/telegram.py
- Verified: 0 raw token lines in logs after restart

BUG-13: Server binding to 0.0.0.0 (all interfaces)
- Was: .env had JARVIS_HOST=0.0.0.0, overriding the safe 127.0.0.1 default
- Fix: Changed .env line 29 to JARVIS_HOST=127.0.0.1
- Verified: lsof confirms TCP 127.0.0.1:3001 (LISTEN), no 0.0.0.0

BUG-14: Dashboard served without authentication during first-time setup
- Was: When auth.needs_setup was True, root route served full 40KB dashboard and WebSocket accepted unauthenticated connections
- Fix: Root route now always shows login page until authenticated; WebSocket always requires valid session token
- File: backend/main.py

BUGS STILL OPEN

None. All security bugs found during acceptance testing have been fixed.

TELEGRAM TOKEN EXPOSURE FINDINGS

Exposure confirmed: 1,027 log lines in ~/JARVIS/logs/jarvis.log contained the raw Telegram bot token in httpx request URLs (GET https://api.telegram.org/bot<token>/getUpdates).

Root cause: httpx logs every HTTP request at INFO level by default, including the full URL. The Telegram Bot API embeds the token in the URL path.

Fix applied: Three-layer protection:
1. _SuppressTelegramURLFilter: suppresses any httpx/httpcore log line containing "api.telegram.org/bot" before it reaches the log file
2. _make_redacted_client(): custom httpx.AsyncClient with event hooks that log redacted URLs through jarvis.telegram logger at DEBUG level
3. Exception message redaction: _TOKEN_RE.sub() applied to str(e) in both send() and poll() error handlers

Verification: After restart, 0 log lines contain raw tokens. Telegram polling continues working (confirmed via /api/status showing telegram: true).

The existing log file still contains 1,027 lines with the raw token from before the fix.

TOKEN ROTATION RECOMMENDATION: YES — rotate the Telegram bot token through BotFather.
Reason: The token was written to jarvis.log 1,027 times. If that log file was ever backed up, synced, or exposed, the token is compromised. Rotation is a one-line command in BotFather (/revoke) and updating TELEGRAM_BOT_TOKEN in .env.

LOCALHOST BINDING VERIFICATION

.env setting: JARVIS_HOST=127.0.0.1 (confirmed)
Config loader: os.getenv("JARVIS_HOST", "127.0.0.1") — no override elsewhere
Active process: PID 36073, TCP 127.0.0.1:3001 (LISTEN)
Other JARVIS on 0.0.0.0: None
Status API report: localhost_only: true (after fix)

AUTHENTICATED DASHBOARD TEST EVIDENCE

The previous acceptance report had contradictory statements. Here is what was actually verified:

1. Successful login: YES — Eric set a password and accessed the dashboard (confirmed by /api/auth/status returning needs_setup:false and browser WS connection in server logs)
2. Authenticated dashboard rendering: YES — full 40KB dashboard served only after authentication; unauthenticated requests get 2,394-byte login page
3. Chat message submission: YES — Eric confirmed "it works" after sending a message
4. Live streaming from LM Studio through JARVIS: YES — Eric confirmed streaming works in the dashboard; LM Studio also verified directly (sent "Reply with exactly: JARVIS LIVE", received "JARVIS LIVE")
5. WebSocket authentication: YES — unauthenticated WebSocket receives 4001 "Authentication required" and closes; authenticated WebSocket (Eric's browser) stayed connected
6. Security panel accuracy: YES — /api/status/security reports all protections correctly:
   - auth_configured: true
   - localhost_only: true (after bind fix)
   - websocket_origin_check: true
   - csrf_protection: true
   - approval_expiration_seconds: 300
   - tool_execution_sandboxed: true
   - rate_limit_persistent: true
   - credential_files_protected: true

SECURITY TEST RESULTS

Authentication:
- Login endpoint exists and responds: PASS
- Wrong password rejected: PASS ("Invalid password or rate limited")
- Empty password rejected: PASS
- Rate limiting after 5 failures: PASS (V2.1 test suite)
- Session tokens issued on login: PASS
- Unauthenticated dashboard shows login page only: PASS
- Setup mode no longer bypasses auth: PASS (BUG-14 fix)

CSRF:
- CSRFMiddleware loaded: PASS
- CSRF exempt paths correct (login, status, logout): PASS
- Protected endpoints require auth: PASS (returns 401 without cookie)
- Dashboard apiFetch includes X-CSRF-Token: PASS (HTML inspection)

WebSocket origin validation:
- ALLOWED_ORIGINS configured for localhost: PASS
- Origin checked on connect: PASS (code inspection)
- Unauthenticated WebSocket rejected with 4001: PASS (live test)

Approval expiration and single-use:
- APPROVAL_TTL = 300 seconds: PASS
- Expired approvals rejected: PASS (V2.2 suite, 4 tests)
- Single-use enforcement: PASS (V2.4 suite)
- Fingerprint verification: PASS (V2.4 suite)
- Cross-agent consumption blocked: PASS (V2.4 suite)

Executable allowlist:
- 20 safe executables only: PASS (V2.4 suite, 14 tests)
- Dangerous commands blocked (rm, python3, curl, bash, sudo, ssh): PASS
- 9 blocked git subcommands: PASS (V2.4 suite, 12 tests)
- 6 blocked arguments: PASS (V2.4 suite, 5 tests)
- 8 shell metacharacters blocked: PASS (V2.4 suite, 8 tests)

Credential file protection:
- Tool executor blocks credential files: PASS (V2.1 suite)
- Computer control blocks credential files: PASS (V2.4 suite, 4 tests)
- Patterns: .env*, .pem, .key, .secret, .credentials, auth*.json: PASS

File path restrictions:
- SAFE_DIRS enforced: PASS (V2.1 suite, 7 tests)
- Paths outside SAFE_DIRS rejected: PASS

Telegram token redaction:
- httpx log lines with Telegram URLs suppressed: PASS (0 lines after restart)
- Exception messages redacted: PASS (code inspection)
- Custom client uses redacted event hooks: PASS

Localhost-only binding:
- .env: JARVIS_HOST=127.0.0.1: PASS
- lsof: TCP 127.0.0.1:3001: PASS
- No 0.0.0.0 binding: PASS

No secrets in new logs:
- 0 raw tokens in post-restart log lines: PASS
- Qdrant, LM Studio URLs contain no secrets: PASS
- Note: 1,027 historical lines still contain the token (recommend log rotation after token change)

AUTOMATED TEST RESULTS

V2.1 suite: 99/100 passed
  1 failure: "Qdrant reports unavailable when down" — Qdrant IS running, so the test correctly detects it as available. This is not a regression; the test assumes Qdrant is down.

V2.2 suite: 63/63 passed

V2.4 suite: 117/117 passed

Total: 279/280 (1 pre-existing environment-dependent test)

FINAL READINESS VERDICT: READY

All security bugs found during V2.4 acceptance testing are fixed:
- Credential files protected in both paths
- Telegram token no longer logged
- Server bound to localhost only
- Dashboard requires authentication even during setup
- All automated tests pass (1 unrelated environment test excluded)

Recommended post-fix actions:
1. Rotate Telegram bot token via BotFather (token was exposed 1,027 times in logs)
2. Clear or rotate jarvis.log after token rotation
3. Update TELEGRAM_BOT_TOKEN in .env with new token
4. Restart server
