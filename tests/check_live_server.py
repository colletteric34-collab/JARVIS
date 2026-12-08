"""JARVIS System Tests — run with: python3 -m tests.check_live_server"""
import asyncio, json, sys, time
import httpx

BASE = "http://localhost:3001"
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


async def run_tests():
    global PASS, FAIL
    print("\n🤖 JARVIS System Test Suite\n" + "=" * 40)

    async with httpx.AsyncClient(timeout=120) as c:

        # 1. Server responds
        print("\n[1] Server")
        try:
            r = await c.get(f"{BASE}/api/status")
            d = r.json()
            test("Server online", d["status"] == "online")
            test("Has agents", len(d["agents"]) == 7, f"got {len(d.get('agents', []))}")
            test("AI active", d["ai"]["active"] in ("local", "claude", "grok"))
            test("Voice mic detected", d["voice"]["microphone"] is True)
        except Exception as e:
            test("Server responds", False, str(e))
            print("\n⛔ Server not running. Start with: ~/JARVIS/start.sh")
            return

        # 2. Dashboard
        print("\n[2] Dashboard")
        r = await c.get(BASE)
        test("Dashboard loads", r.status_code == 200)
        test("Dashboard has content", len(r.text) > 10000, f"only {len(r.text)} bytes")
        test("Has JARVIS title", "JARVIS" in r.text)

        # 3. AI Chat
        print("\n[3] AI Chat")
        r = await c.post(f"{BASE}/api/chat", json={"text": "Say hello", "agent": "jarvis"})
        d = r.json()
        test("Chat returns response", len(d.get("text", "")) > 5, "empty response")
        test("Correct agent", d.get("agent") == "jarvis")

        # 4. All agents
        print("\n[4] Agents")
        r = await c.get(f"{BASE}/api/agents")
        agents = r.json()
        expected = {"jarvis", "researcher", "business", "developer", "automation", "financial_research", "creative"}
        got = {a["name"] for a in agents}
        test("All 7 agents present", got == expected, f"missing: {expected - got}")
        for a in agents:
            test(f"Agent {a['name']} has role", bool(a.get("role")))

        # 5. Memory persistence
        print("\n[5] Memory")
        r = await c.get(f"{BASE}/api/memories")
        mems = r.json()
        test("Memories exist", len(mems) > 0, "no memories")

        # 6. Briefing
        print("\n[6] Briefing")
        r = await c.get(f"{BASE}/api/briefing")
        d = r.json()
        test("Briefing generates", len(d.get("text", "")) > 50)
        test("Has n8n data", "n8n" in d.get("text", "").lower())
        test("Has agent data", "agent" in d.get("text", "").lower())

        # 7. n8n
        print("\n[7] n8n Integration")
        r = await c.get(f"{BASE}/api/n8n/health")
        d = r.json()
        test("n8n connected", d.get("connected") is True)
        test("Has workflows", d.get("total_workflows", 0) > 0)
        r2 = await c.get(f"{BASE}/api/n8n/workflows")
        wfs = r2.json()
        test("Workflow list returns", isinstance(wfs, list) and len(wfs) > 0)

        # 8. Action log
        print("\n[8] Action Logging")
        r = await c.get(f"{BASE}/api/actions")
        actions = r.json()
        test("Actions recorded", len(actions) > 0)

        # 9. Tasks
        print("\n[9] Task Tracking")
        r = await c.get(f"{BASE}/api/tasks")
        tasks = r.json()
        test("Tasks tracked", len(tasks) > 0)

        # 10. Voice status
        print("\n[10] Voice System")
        r = await c.get(f"{BASE}/api/voice")
        d = r.json()
        test("Microphone available", d.get("microphone") is True)
        test("Wake word enabled", d.get("wake_word_enabled") is True)
        test("Not listening by default", d.get("listening") is False)

        # 11. System info
        print("\n[11] System Info")
        r = await c.get(f"{BASE}/api/system")
        d = r.json()
        test("Has uptime", "uptime" in d)

        # 12. Security
        print("\n[12] Security")
        r = await c.get(f"{BASE}/api/approvals")
        test("Approvals endpoint works", r.status_code == 200)

        # 13. Agent delegation
        print("\n[13] Agent Delegation")
        r = await c.post(f"{BASE}/api/chat", json={"text": "What is 2+2?", "agent": "developer"})
        d = r.json()
        test("Developer agent responds", len(d.get("text", "")) > 0)
        test("Correct agent returned", d.get("agent") == "developer")

    # Summary
    print(f"\n{'=' * 40}")
    print(f"Results: {PASS} passed, {FAIL} failed out of {PASS + FAIL}")
    if FAIL == 0:
        print("🎉 ALL TESTS PASSED")
    else:
        print(f"⚠️  {FAIL} test(s) need attention")
    return FAIL == 0


if __name__ == "__main__":
    ok = asyncio.run(run_tests())
    sys.exit(0 if ok else 1)
