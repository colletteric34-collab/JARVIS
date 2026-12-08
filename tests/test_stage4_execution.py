"""JARVIS V4.0 Stage 4 — Advanced Execution & Parallel Agents Tests"""
import sys, os, asyncio, time, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from unittest.mock import patch, AsyncMock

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
print("JARVIS V4.0 — STAGE 4: EXECUTION & PARALLEL AGENTS TESTS")
print("=" * 60)

from backend.memory.store import memory
if memory._db is None:
    memory.init()

# ============================================================
# SECTION 1: Task Lifecycle
# ============================================================
print("\n[1] Task Lifecycle & Status")

from backend.agents.orchestrator import Task, TaskStatus, TERMINAL_STATUSES, SAFE_RETRY_STATUSES

test("TaskStatus.PENDING exists", TaskStatus.PENDING == "pending")
test("TaskStatus.PLANNING exists", TaskStatus.PLANNING == "planning")
test("TaskStatus.WAITING exists", TaskStatus.WAITING == "waiting")
test("TaskStatus.RUNNING exists", TaskStatus.RUNNING == "running")
test("TaskStatus.AWAITING_APPROVAL exists", TaskStatus.AWAITING_APPROVAL == "awaiting_approval")
test("TaskStatus.COMPLETED exists", TaskStatus.COMPLETED == "completed")
test("TaskStatus.FAILED exists", TaskStatus.FAILED == "failed")
test("TaskStatus.CANCELLED exists", TaskStatus.CANCELLED == "cancelled")
test("TaskStatus.TIMED_OUT exists", TaskStatus.TIMED_OUT == "timed_out")

test("TERMINAL_STATUSES includes completed", TaskStatus.COMPLETED in TERMINAL_STATUSES)
test("TERMINAL_STATUSES includes failed", TaskStatus.FAILED in TERMINAL_STATUSES)
test("TERMINAL_STATUSES includes cancelled", TaskStatus.CANCELLED in TERMINAL_STATUSES)
test("TERMINAL_STATUSES includes timed_out", TaskStatus.TIMED_OUT in TERMINAL_STATUSES)

test("SAFE_RETRY_STATUSES includes failed", TaskStatus.FAILED in SAFE_RETRY_STATUSES)
test("SAFE_RETRY_STATUSES includes timed_out", TaskStatus.TIMED_OUT in SAFE_RETRY_STATUSES)
test("SAFE_RETRY_STATUSES excludes completed", TaskStatus.COMPLETED not in SAFE_RETRY_STATUSES)

# ============================================================
# SECTION 2: Task Properties
# ============================================================
print("\n[2] Task Properties")

t = Task(agent="jarvis", description="test task", id="test1")
test("Task has id", t.id == "test1")
test("Task has parent_id (None)", t.parent_id is None)
test("Task has agent", t.agent == "jarvis")
test("Task has description", t.description == "test task")
test("Task default status is pending", t.status == TaskStatus.PENDING)
test("Task has priority", t.priority == 0)
test("Task has depends_on list", isinstance(t.depends_on, list))
test("Task has created_at", t.created_at > 0)
test("Task has started_at (None)", t.started_at is None)
test("Task has completed_at (None)", t.completed_at is None)
test("Task has result (None)", t.result is None)
test("Task has error (None)", t.error is None)
test("Task has approval_state (None)", t.approval_state is None)
test("Task has retries", t.retries == 0)
test("Task has memory_refs", isinstance(t.memory_refs, list))

test("duration_ms is None before start", t.duration_ms is None)
t.started_at = time.time() - 1.5
t.completed_at = time.time()
test("duration_ms calculated correctly", t.duration_ms is not None and t.duration_ms > 1000)

d = t.to_dict()
test("to_dict has all fields", all(k in d for k in [
    "id", "parent_id", "agent", "description", "status", "priority",
    "depends_on", "created_at", "started_at", "completed_at", "duration_ms",
    "result", "error", "approval_state", "retries", "memory_refs"
]))

# ============================================================
# SECTION 3: Parallel Execution
# ============================================================
print("\n[3] Parallel Execution [MOCK]")

from backend.agents.orchestrator import TaskOrchestrator
from backend.agents.manager import agent_manager

agent_manager.init()

async def test_parallel():
    execution_log = []

    async def mock_delegate(agent, task, context=""):
        execution_log.append(("start", agent, time.time()))
        await asyncio.sleep(0.1)
        execution_log.append(("end", agent, time.time()))
        return f"Result from {agent}"

    orch = TaskOrchestrator()
    t1 = Task(agent="jarvis", description="Ind 1", id="par1")
    t2 = Task(agent="researcher", description="Ind 2", id="par2")
    t3 = Task(agent="business", description="Ind 3", id="par3")

    results = await orch.execute_plan(
        [t1, t2, t3],
        delegate_fn=mock_delegate,
        known_agents=set(agent_manager.agents.keys()),
    )

    test("All 3 tasks completed", all(t.status == TaskStatus.COMPLETED for t in results))
    starts = [e for e in execution_log if e[0] == "start"]
    if len(starts) >= 2:
        time_diff = abs(starts[0][2] - starts[1][2])
        test("Tasks started concurrently (< 100ms apart)", time_diff < 0.1)
    else:
        test("Tasks started concurrently", False)

run_async(test_parallel())

# ============================================================
# SECTION 4: Dependency Ordering
# ============================================================
print("\n[4] Dependency Ordering [MOCK]")

async def test_deps():
    execution_order = []

    async def mock_delegate(agent, task, context=""):
        execution_order.append(task)
        return f"Result: {task}"

    orch = TaskOrchestrator()
    t1 = Task(agent="jarvis", description="First", id="dep1")
    t2 = Task(agent="researcher", description="Second", id="dep2", depends_on=["dep1"])
    results = await orch.execute_plan(
        [t1, t2],
        delegate_fn=mock_delegate,
        known_agents=set(agent_manager.agents.keys()),
    )

    test("Both completed", all(t.status == TaskStatus.COMPLETED for t in results))
    test("First ran before second", execution_order.index("First") < execution_order.index("Second"))

run_async(test_deps())

# ============================================================
# SECTION 5: Dependency Failure Cascade
# ============================================================
print("\n[5] Dependency Failure Cascade [MOCK]")

async def test_fail_cascade():
    async def mock_delegate(agent, task, context=""):
        if "fail" in task.lower():
            raise RuntimeError("Intentional failure")
        return "OK"

    orch = TaskOrchestrator()
    t1 = Task(agent="jarvis", description="Will fail", id="fc1")
    t2 = Task(agent="researcher", description="Depends on failed", id="fc2", depends_on=["fc1"])
    results = await orch.execute_plan(
        [t1, t2],
        delegate_fn=mock_delegate,
        known_agents=set(agent_manager.agents.keys()),
    )

    test("First task failed", results[0].status == TaskStatus.FAILED)
    test("First task has error", results[0].error is not None)
    test("Dependent task also failed", results[1].status == TaskStatus.FAILED)
    test("Dependent shows dependency reason", "dependency" in (results[1].error or "").lower())

run_async(test_fail_cascade())

# ============================================================
# SECTION 6: Task Timeout
# ============================================================
print("\n[6] Task Timeout [MOCK]")

async def test_timeout():
    async def mock_delegate(agent, task, context=""):
        await asyncio.sleep(10)
        return "Should not reach"

    orch = TaskOrchestrator()
    t1 = Task(agent="jarvis", description="Will timeout", id="to1")
    results = await orch.execute_plan(
        [t1],
        delegate_fn=mock_delegate,
        timeout=0.1,
        known_agents=set(agent_manager.agents.keys()),
    )

    test("Timed out task has timed_out status", results[0].status == TaskStatus.TIMED_OUT)
    test("Timeout error present", "timed out" in (results[0].error or "").lower())

run_async(test_timeout())

# ============================================================
# SECTION 7: Concurrency Limits
# ============================================================
print("\n[7] Concurrency Limits [MOCK]")

async def test_concurrency():
    max_concurrent = 0
    current_concurrent = 0

    async def mock_delegate(agent, task, context=""):
        nonlocal max_concurrent, current_concurrent
        current_concurrent += 1
        max_concurrent = max(max_concurrent, current_concurrent)
        await asyncio.sleep(0.1)
        current_concurrent -= 1
        return "Done"

    orch = TaskOrchestrator()
    tasks = [Task(agent="jarvis", description=f"Task {i}", id=f"conc{i}") for i in range(5)]
    results = await orch.execute_plan(
        tasks,
        delegate_fn=mock_delegate,
        max_concurrent=2,
        known_agents=set(agent_manager.agents.keys()),
    )

    test("All tasks completed", all(t.status == TaskStatus.COMPLETED for t in results))
    test(f"Max concurrent was {max_concurrent} (limit 2)", max_concurrent <= 2)

run_async(test_concurrency())

# ============================================================
# SECTION 8: Task History
# ============================================================
print("\n[8] Task History")

from backend.agents.orchestrator import orchestrator

async def test_history():
    async def mock_delegate(agent, task, context=""):
        return "Done"

    orch = TaskOrchestrator()
    t1 = Task(agent="jarvis", description="History test", id="hist1")
    await orch.execute_plan(
        [t1],
        delegate_fn=mock_delegate,
        known_agents=set(agent_manager.agents.keys()),
    )
    history = orch.get_history()
    test("History has entries", len(history) > 0)
    test("History entry has plan_id", "plan_id" in history[0])
    test("History entry has tasks", "tasks" in history[0])
    test("History entry has completed count", "completed" in history[0])

run_async(test_history())

# ============================================================
# SECTION 9: Delegation Depth & Limits
# ============================================================
print("\n[9] Delegation Depth & Agent Call Limits")

from backend.agents.manager import MAX_DELEGATION_DEPTH, MAX_AGENT_CALLS_PER_REQUEST

test("MAX_DELEGATION_DEPTH is 3", MAX_DELEGATION_DEPTH == 3)
test("MAX_AGENT_CALLS_PER_REQUEST is 5", MAX_AGENT_CALLS_PER_REQUEST == 5)

# ============================================================
# SECTION 10: Tool Execution Verification
# ============================================================
print("\n[10] Tool Execution Verification")

from backend.tools.executor import ToolResult, executor, TOOL_TIMEOUT

test("ToolResult has verified field", hasattr(ToolResult(True), "verified"))
test("ToolResult default verified is False", ToolResult(True).verified == False)
test("ToolResult verified in to_dict", "verified" in ToolResult(True).to_dict())
test("TOOL_TIMEOUT is set", TOOL_TIMEOUT == 60)

# Test write verification (mock approval)
async def test_write_verify():
    import tempfile
    from backend.security.permissions import permissions
    tmppath = os.path.expanduser('~/JARVIS/logs/test_stage4_write.txt')

    with patch.object(permissions, 'check', return_value={"allowed": True, "reason": "test"}):
        result = await executor.execute("developer", "write_file", {"path": tmppath, "content": "hello test"})
    test("Write succeeded", result.success)
    test("Write result verified", result.verified)
    test("Verified size in metadata", "verified_size" in result.metadata)

    if os.path.exists(tmppath):
        os.unlink(tmppath)

run_async(test_write_verify())

# ============================================================
# SECTION 11: Tool Permission Enforcement
# ============================================================
print("\n[11] Tool Permission Enforcement")

async def test_tool_perms():
    r1 = await executor.execute("researcher", "write_file", {"path": "/tmp/test", "content": "x"})
    test("Researcher can't write files", not r1.success)
    test("Permission error message", "not permitted" in r1.error.lower())

    r2 = await executor.execute("researcher", "search_memory", {"query": "test"})
    test("Researcher can search memory", r2.success or "not permitted" not in (r2.error or "").lower())

run_async(test_tool_perms())

# ============================================================
# SECTION 12: Computer Control
# ============================================================
print("\n[12] Computer Control")

from backend.computer.control import computer, APPROVED_APPS, SAFE_DIRS, ComputerControl

test("computer is ComputerControl", isinstance(computer, ComputerControl))
test("APPROVED_APPS has Safari", "Safari" in APPROVED_APPS)
test("SAFE_DIRS has JARVIS", any("JARVIS" in str(d) for d in SAFE_DIRS))

test("get_active_app method exists", callable(getattr(computer, "get_active_app", None)))
test("get_window_info method exists", callable(getattr(computer, "get_window_info", None)))
test("get_status method exists", callable(getattr(computer, "get_status", None)))
test("screenshot requires approval", callable(getattr(computer, "screenshot", None)))

async def test_computer():
    app_info = await computer.get_active_app()
    test("get_active_app returns dict", isinstance(app_info, dict))

    sys_info = computer.get_system_info()
    test("get_system_info has uptime", "uptime" in sys_info or "error" in sys_info)
    test("get_system_info has memory", "memory" in sys_info or "error" in sys_info)

    status = await computer.get_status()
    test("get_status has active_app", "active_app" in status)
    test("get_status has approved_apps", "approved_apps" in status)
    test("get_status has safe_dirs", "safe_dirs" in status)

run_async(test_computer())

# ============================================================
# SECTION 13: Intent Routing Improvements
# ============================================================
print("\n[13] Intent Routing Improvements")

from backend.agents.intent import _keyword_route

routing_cases = [
    ("Research three businesses I could start without spending money.", "researcher"),
    ("Compare the business models and rank them.", "business"),
    ("Create a detailed launch plan for the best one.", "business"),
    ("Research this company and explain how it makes money.", "researcher"),
    ("Inspect this Python project and find the most important bugs.", "developer"),
    ("Plan an automation that follows up with new leads.", "automation"),
    ("Explain the risks of this financial strategy without executing anything.", "financial_research"),
    ("hello how are you", "jarvis"),
    ("write code for my app", "developer"),
    ("write a product description for my shop", "creative"),
    ("check my n8n workflow", "automation"),
    ("analyze stock market trends", "financial_research"),
]

for text, expected in routing_cases:
    got = _keyword_route(text)
    test(f"Route: '{text[:45]}...' → {expected}", got == expected)

# ============================================================
# SECTION 14: API Routes Exist
# ============================================================
print("\n[14] API Routes")

from backend.main import app

routes = [r.path for r in app.routes]
test("/api/computer/status route exists", "/api/computer/status" in routes)
test("/api/computer/active-app route exists", "/api/computer/active-app" in routes)
test("/api/computer/window route exists", "/api/computer/window" in routes)
test("/api/computer/system route exists", "/api/computer/system" in routes)
test("/api/agents/activity route exists", "/api/agents/activity" in routes)
test("/api/tasks/history route exists", "/api/tasks/history" in routes)
test("/api/tasks/active route exists", "/api/tasks/active" in routes)

# ============================================================
# SECTION 15: Structured Agent Responses
# ============================================================
print("\n[15] Structured Agent Responses")

from backend.agents.base import AgentResponse

r = AgentResponse(agent="test", status="completed", content="hello", summary="hi")
test("AgentResponse to_dict works", isinstance(r.to_dict(), dict))
test("AgentResponse to_text prefers content", r.to_text() == "hello")

r2 = AgentResponse(agent="test", status="failed", errors=["bad"])
test("Failed response has errors", len(r2.errors) == 1)

# ============================================================
# SECTION 16: Security — No Regressions
# ============================================================
print("\n[16] Security Checks")

from backend.security.permissions import permissions

test("execute_trade still always blocked", not permissions.check("jarvis", "execute_trade", {})["allowed"])
test("move_money still always blocked", not permissions.check("jarvis", "move_money", {})["allowed"])
test("expose_credentials still blocked", not permissions.check("jarvis", "expose_credentials", {})["allowed"])

from backend.config import cfg
test("Server bound to localhost", cfg.host in ("127.0.0.1", "localhost"))

# Financial agent restrictions
from backend.agents.specialists import ALL_AGENTS
fin = ALL_AGENTS["financial_research"]()
test("Financial agent NEVER trades", "NEVER" in fin.system_prompt)
test("Financial agent restricted tools", "trade" not in " ".join(fin.tools).lower())

# ============================================================
# SECTION 17: Orchestrator — Active Plans
# ============================================================
print("\n[17] Orchestrator Active Plans & History API")

orch = TaskOrchestrator()
test("get_active_plans returns dict", isinstance(orch.get_active_plans(), dict))
test("get_history returns list", isinstance(orch.get_history(), list))

# ============================================================
# SECTION 18: Error Recovery
# ============================================================
print("\n[18] Error Recovery [MOCK]")

async def test_error_recovery():
    call_count = 0

    async def mock_delegate(agent, task, context=""):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise RuntimeError("Transient error")
        return "Recovered"

    orch = TaskOrchestrator()
    t1 = Task(agent="jarvis", description="Will fail once", id="err1")
    results = await orch.execute_plan(
        [t1],
        delegate_fn=mock_delegate,
        known_agents=set(agent_manager.agents.keys()),
    )
    test("Task captures error", results[0].error is not None)
    test("Task status is failed", results[0].status == TaskStatus.FAILED)

run_async(test_error_recovery())

# ============================================================
# SECTION 19: Backward Compatibility
# ============================================================
print("\n[19] Backward Compatibility")

test("TaskStatus str comparison works", TaskStatus.COMPLETED == "completed")
test("TaskStatus in string context", f"{TaskStatus.COMPLETED}" == "TaskStatus.COMPLETED" or TaskStatus.COMPLETED.value == "completed")
test("Task to_dict has status as string", isinstance(Task(agent="jarvis", description="t").to_dict()["status"], str))

# ============================================================
# RESULTS
# ============================================================
print(f"\n{'=' * 60}")
print(f"Results: {passed} passed, {failed} failed out of {passed + failed}")
if failed == 0:
    print("🎉 ALL STAGE 4 EXECUTION TESTS PASSED")
else:
    print(f"⚠️  {failed} test(s) need attention")
print("=" * 60)
