"""JARVIS V4.0 Stage 3 — Agent Intelligence Tests"""
import sys, os, json, asyncio, time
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
print("JARVIS V4.0 — STAGE 3: AGENT INTELLIGENCE TESTS")
print("=" * 60)

# ============================================================
# SECTION 1: Intent System
# ============================================================
print("\n[1] Intent System — Structure & Dataclasses")

from backend.agents.intent import (
    Intent, TaskStep, AGENT_CAPABILITIES, KEYWORD_ROUTING,
    _keyword_route, analyze_intent, create_task_plan, ROUTING_PROMPT
)

test("Intent dataclass has primary_agent field", hasattr(Intent, "__dataclass_fields__") and "primary_agent" in Intent.__dataclass_fields__)
test("Intent dataclass has confidence field", "confidence" in Intent.__dataclass_fields__)
test("Intent dataclass has complexity field", "complexity" in Intent.__dataclass_fields__)
test("Intent dataclass has needs_multiple field", "needs_multiple" in Intent.__dataclass_fields__)
test("Intent dataclass has needs_approval field", "needs_approval" in Intent.__dataclass_fields__)
test("Intent dataclass has needs_clarification field", "needs_clarification" in Intent.__dataclass_fields__)
test("Intent dataclass has elapsed_ms field", "elapsed_ms" in Intent.__dataclass_fields__)

test("TaskStep dataclass has agent field", hasattr(TaskStep, "__dataclass_fields__") and "agent" in TaskStep.__dataclass_fields__)
test("TaskStep dataclass has description field", "description" in TaskStep.__dataclass_fields__)
test("TaskStep dataclass has depends_on field", "depends_on" in TaskStep.__dataclass_fields__)

test("Default Intent routes to jarvis", Intent().primary_agent == "jarvis")
test("Default Intent confidence is 0", Intent().confidence == 0.0)
test("Default Intent complexity is simple", Intent().complexity == "simple")

# ============================================================
# SECTION 2: Agent Capabilities Map
# ============================================================
print("\n[2] Agent Capabilities Map")

EXPECTED_AGENTS = ["jarvis", "researcher", "business", "developer", "automation", "financial_research", "creative"]
for agent in EXPECTED_AGENTS:
    test(f"AGENT_CAPABILITIES has {agent}", agent in AGENT_CAPABILITIES)
    test(f"{agent} has description", "description" in AGENT_CAPABILITIES.get(agent, {}))
    test(f"{agent} has examples", "examples" in AGENT_CAPABILITIES.get(agent, {}))

test("No unexpected agents in capabilities", set(AGENT_CAPABILITIES.keys()) == set(EXPECTED_AGENTS))

# ============================================================
# SECTION 3: Keyword Routing (Fallback)
# ============================================================
print("\n[3] Keyword Routing Fallback")

test("'research this company' → researcher", _keyword_route("research this company") == "researcher")
test("'write code for my app' → developer", _keyword_route("write code for my app") == "developer")
test("'check my n8n workflow' → automation", _keyword_route("check my n8n workflow") == "automation")
test("'pricing strategy for my shop' → business", _keyword_route("pricing strategy for my shop") == "business")
test("'analyze stock market trends' → financial_research", _keyword_route("analyze stock market trends") == "financial_research")
test("'write a product description' → creative", _keyword_route("write a product description") == "creative")
test("'hello how are you' → jarvis (no match)", _keyword_route("hello how are you") == "jarvis")
test("'what time is it' → jarvis (no match)", _keyword_route("what time is it") == "jarvis")

# ============================================================
# SECTION 4: Routing Prompt Structure
# ============================================================
print("\n[4] Routing Prompt Structure")

test("Routing prompt has {capabilities} placeholder", "{capabilities}" in ROUTING_PROMPT)
test("Routing prompt asks for primary_agent", "primary_agent" in ROUTING_PROMPT)
test("Routing prompt asks for complexity", "complexity" in ROUTING_PROMPT)
test("Routing prompt asks for needs_multiple", "needs_multiple" in ROUTING_PROMPT)
test("Routing prompt asks for needs_approval", "needs_approval" in ROUTING_PROMPT)
test("Routing prompt requests JSON output", "JSON" in ROUTING_PROMPT)

# ============================================================
# SECTION 5: AgentResponse Structure
# ============================================================
print("\n[5] AgentResponse Structure")

from backend.agents.base import AgentResponse

resp = AgentResponse(agent="test")
test("AgentResponse has agent field", resp.agent == "test")
test("AgentResponse default status is completed", resp.status == "completed")
test("AgentResponse has summary field", hasattr(resp, "summary"))
test("AgentResponse has content field", hasattr(resp, "content"))
test("AgentResponse has findings list", isinstance(resp.findings, list))
test("AgentResponse has risks list", isinstance(resp.risks, list))
test("AgentResponse has errors list", isinstance(resp.errors, list))
test("AgentResponse has next_steps list", isinstance(resp.next_steps, list))
test("AgentResponse has elapsed_ms field", hasattr(resp, "elapsed_ms"))

d = resp.to_dict()
test("to_dict returns dict", isinstance(d, dict))
test("to_dict has all fields", "agent" in d and "status" in d and "findings" in d)
test("to_text returns content or summary", resp.to_text() == "")

resp2 = AgentResponse(agent="test", content="hello world", summary="hello")
test("to_text prefers content", resp2.to_text() == "hello world")

# ============================================================
# SECTION 6: Agent Base Class
# ============================================================
print("\n[6] Agent Base Class")

from backend.agents.base import Agent

a = Agent()
test("Agent default name is base", a.name == "base")
test("Agent default status is idle", a.status == "idle")
test("Agent has _history list", isinstance(a._history, list))
test("Agent has _error_count", a._error_count == 0)
test("Agent has _completed_tasks", a._completed_tasks == 0)
test("Agent has _failed_tasks", a._failed_tasks == 0)
test("Agent has _total_time_ms", a._total_time_ms == 0)

status = a.get_status()
test("get_status returns dict", isinstance(status, dict))
test("get_status has name", status["name"] == "base")
test("get_status has completed_tasks", "completed_tasks" in status)
test("get_status has failed_tasks", "failed_tasks" in status)
test("get_status has avg_response_ms", "avg_response_ms" in status)
test("get_status has history_len", "history_len" in status)

test("Agent has run method", callable(getattr(a, "run", None)))
test("Agent has run_structured method", callable(getattr(a, "run_structured", None)))
test("Agent has run_stream method", callable(getattr(a, "run_stream", None)))

# ============================================================
# SECTION 7: Specialist Agents
# ============================================================
print("\n[7] Specialist Agent Definitions")

from backend.agents.specialists import ALL_AGENTS

test("ALL_AGENTS has 7 agents", len(ALL_AGENTS) == 7)

for name in EXPECTED_AGENTS:
    test(f"ALL_AGENTS has {name}", name in ALL_AGENTS)
    cls = ALL_AGENTS[name]
    inst = cls()
    test(f"{name} name matches key", inst.name == name)
    test(f"{name} has non-empty role", len(inst.role) > 10)
    test(f"{name} has substantial system_prompt", len(inst.system_prompt) > 200)
    test(f"{name} has tools list", isinstance(inst.tools, list))

# JARVIS coordinator
jarvis = ALL_AGENTS["jarvis"]()
test("JARVIS knows about specialist agents", "Researcher" in jarvis.system_prompt or "researcher" in jarvis.system_prompt.lower())
test("JARVIS knows Eric's business context", "Molasses" in jarvis.system_prompt or "Printify" in jarvis.system_prompt)
test("JARVIS has no-phone rule", "phone" in jarvis.system_prompt.lower())
test("JARVIS has no-trade rule", "trade" in jarvis.system_prompt.lower() or "credential" in jarvis.system_prompt.lower())

# Financial Research restrictions
fin = ALL_AGENTS["financial_research"]()
test("Financial agent has NEVER trade restriction", "NEVER" in fin.system_prompt and "trade" in fin.system_prompt.lower())
test("Financial agent has NEVER move money restriction", "Move" in fin.system_prompt or "move" in fin.system_prompt.lower())
test("Financial agent has NEVER place order restriction", "order" in fin.system_prompt.lower() or "Place" in fin.system_prompt)

# Creative agent Molasses rule
creative = ALL_AGENTS["creative"]()
test("Creative agent has Molasses-only rule", "Molasses" in creative.system_prompt)
test("Creative agent has roll-out restriction", "roll out" in creative.system_prompt.lower() or "roll out to all" in creative.system_prompt.lower())

# Automation agent workflow rules
auto = ALL_AGENTS["automation"]()
test("Automation agent starts workflows DISABLED", "DISABLED" in auto.system_prompt or "disabled" in auto.system_prompt.lower() or "start" in auto.system_prompt.lower())
test("Automation agent needs approval for modifications", "approval" in auto.system_prompt.lower())

# Developer agent
dev = ALL_AGENTS["developer"]()
test("Developer mentions security", "security" in dev.system_prompt.lower())
test("Developer mentions backup", "back up" in dev.system_prompt.lower() or "backup" in dev.system_prompt.lower())

# ============================================================
# SECTION 8: AgentManager
# ============================================================
print("\n[8] AgentManager")

from backend.agents.manager import AgentManager, agent_manager, MAX_DELEGATION_DEPTH, MAX_AGENT_CALLS_PER_REQUEST

test("MAX_DELEGATION_DEPTH is set", MAX_DELEGATION_DEPTH == 3)
test("MAX_AGENT_CALLS_PER_REQUEST is set", MAX_AGENT_CALLS_PER_REQUEST == 5)

mgr = AgentManager()
mgr.init()

test("AgentManager initializes 7 agents", len(mgr.agents) == 7)
for name in EXPECTED_AGENTS:
    test(f"AgentManager has {name}", name in mgr.agents)

test("get() returns agent", mgr.get("jarvis") is not None)
test("get() returns None for unknown", mgr.get("nonexistent") is None)

test("AgentManager has smart_delegate", callable(getattr(mgr, "smart_delegate", None)))
test("AgentManager has smart_delegate_stream", callable(getattr(mgr, "smart_delegate_stream", None)))
test("AgentManager has delegate_structured", callable(getattr(mgr, "delegate_structured", None)))
test("AgentManager has coordinate", callable(getattr(mgr, "coordinate", None)))
test("AgentManager has analyze", callable(getattr(mgr, "analyze", None)))

test("_keyword_route falls back to jarvis", mgr._keyword_route("hello") == "jarvis")
test("_keyword_route finds developer", mgr._keyword_route("write some code") == "developer")

statuses = mgr.get_all_status()
test("get_all_status returns 7 items", len(statuses) == 7)
test("Each status has name", all("name" in s for s in statuses))
test("Each status has completed_tasks", all("completed_tasks" in s for s in statuses))

active = mgr.get_active_tasks()
test("get_active_tasks returns empty initially", len(active) == 0)

# ============================================================
# SECTION 9: Intent Analysis — Async (with fallback)
# ============================================================
print("\n[9] Intent Analysis (Keyword Fallback)")

# Test that analyze_intent falls back gracefully when LM Studio is unavailable
intent = run_async(analyze_intent("write code for a web scraper"))
test("analyze_intent returns Intent", isinstance(intent, Intent))
test("analyze_intent sets primary_agent", intent.primary_agent in EXPECTED_AGENTS)
test("analyze_intent has elapsed_ms", intent.elapsed_ms >= 0)
test("analyze_intent has confidence", intent.confidence > 0)

intent2 = run_async(analyze_intent("hello how are you"))
test("General greeting routes to jarvis", intent2.primary_agent == "jarvis")

# ============================================================
# SECTION 10: Task Planning (Fallback)
# ============================================================
print("\n[10] Task Planning (Fallback)")

simple_intent = Intent(primary_agent="developer", complexity="simple", needs_multiple=False)
plan = run_async(create_task_plan("write a script", simple_intent))
test("Simple task returns single step", len(plan) == 1)
test("Simple task step has agent", plan[0].agent == "developer")

multi_intent = Intent(
    primary_agent="researcher",
    complexity="complex",
    needs_multiple=True,
    agents_needed=["researcher", "business"],
    intent="research and evaluate a business idea"
)
plan2 = run_async(create_task_plan("research and evaluate selling on etsy", multi_intent))
test("Multi-agent plan returns steps", len(plan2) >= 1)
test("Plan steps have agent field", all(hasattr(s, "agent") for s in plan2))
test("Plan steps have description", all(hasattr(s, "description") for s in plan2))
test("Plan steps have depends_on", all(hasattr(s, "depends_on") for s in plan2))

# ============================================================
# SECTION 11: Security — Agent Boundaries
# ============================================================
print("\n[11] Security — Agent Boundaries")

# Financial agent must never have trade-related tools
fin_tools = ALL_AGENTS["financial_research"]().tools
test("Financial agent has no trade tool", "trade" not in " ".join(fin_tools).lower())
test("Financial agent has no execute tool", "execute" not in " ".join(fin_tools).lower())

# JARVIS prompt includes security rules
jarvis_prompt = ALL_AGENTS["jarvis"]().system_prompt
test("JARVIS prevents credential exposure", "credential" in jarvis_prompt.lower())
test("JARVIS requires approval for destructive actions", "approval" in jarvis_prompt.lower())

# Max delegation depth exists
test("Delegation depth limit exists", MAX_DELEGATION_DEPTH > 0)
test("Agent calls per request limit exists", MAX_AGENT_CALLS_PER_REQUEST > 0)

# ============================================================
# SECTION 12: Backward Compatibility
# ============================================================
print("\n[12] Backward Compatibility")

# The old ROUTING_KEYWORDS dict should still exist in intent module for fallback
test("KEYWORD_ROUTING dict exists", isinstance(KEYWORD_ROUTING, dict))
test("KEYWORD_ROUTING has researcher", "researcher" in KEYWORD_ROUTING)
test("KEYWORD_ROUTING has developer", "developer" in KEYWORD_ROUTING)
test("KEYWORD_ROUTING has automation", "automation" in KEYWORD_ROUTING)

# AgentManager still exposes delegate() for direct calls
test("delegate() method exists", callable(getattr(mgr, "delegate", None)))

# agent_manager singleton exists
test("agent_manager singleton exists", agent_manager is not None)

# ============================================================
# RESULTS
# ============================================================
print(f"\n{'=' * 60}")
print(f"Results: {passed} passed, {failed} failed out of {passed + failed}")
if failed == 0:
    print("🎉 ALL STAGE 3 AGENT INTELLIGENCE TESTS PASSED")
else:
    print(f"⚠️  {failed} test(s) need attention")
print("=" * 60)
