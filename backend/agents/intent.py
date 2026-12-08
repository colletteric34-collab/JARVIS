"""Semantic intent understanding for JARVIS agent routing.

Replaces keyword matching with LLM-based intent classification.
Falls back to keyword routing if the AI provider is unavailable.
"""
from __future__ import annotations
import json, logging, time
from dataclasses import dataclass, field

from backend.ai_router import ai
from backend.memory.store import memory

log = logging.getLogger("jarvis.intent")

AGENT_CAPABILITIES = {
    "jarvis": {
        "description": "General assistant, coordinator, handles simple questions, greetings, and meta-requests",
        "examples": ["hello", "what can you do", "how are you", "summarize this", "remind me about"],
    },
    "researcher": {
        "description": "Research, investigation, information gathering, comparisons, finding facts",
        "examples": ["research this company", "find out about", "compare these options", "what is the best"],
    },
    "business": {
        "description": "Business strategy, revenue analysis, pricing, growth plans, market evaluation",
        "examples": ["evaluate this business model", "how can I make money with", "pricing strategy", "startup costs"],
    },
    "developer": {
        "description": "Programming, debugging, code review, technical architecture, building features",
        "examples": ["write code for", "fix this bug", "build a script", "debug this error", "review the code"],
    },
    "automation": {
        "description": "n8n workflows, automation systems, scheduling, triggers, workflow monitoring",
        "examples": ["create a workflow", "check my automations", "set up a trigger", "why did this workflow fail"],
    },
    "financial_research": {
        "description": "Financial research, market analysis, investment research, risk assessment (READ-ONLY, never trades)",
        "examples": ["analyze this stock", "what are the risks of", "research crypto market", "financial comparison"],
    },
    "creative": {
        "description": "Content creation, copywriting, branding, marketing, design concepts, product descriptions",
        "examples": ["write a product description", "social media caption", "marketing email", "brand voice"],
    },
}

ROUTING_PROMPT = """You are JARVIS's intent classifier. Given a user request, determine:

1. **primary_agent**: Which specialist agent should handle this (one of: jarvis, researcher, business, developer, automation, financial_research, creative)
2. **intent**: Brief description of what the user wants (1 sentence)
3. **needs_multiple**: Whether this requires multiple agents working together (true/false)
4. **agents_needed**: If needs_multiple, list all agents needed in execution order
5. **needs_clarification**: Whether the request is too vague to act on (true/false)
6. **needs_approval**: Whether this involves a destructive or external action (true/false)
7. **complexity**: "simple" (direct answer), "moderate" (research + answer), or "complex" (multi-step plan)

Agent capabilities:
{capabilities}

Respond with ONLY valid JSON, no markdown fences."""

PLAN_PROMPT = """You are JARVIS's task planner. Given a user request and its analyzed intent, break it into concrete subtasks.

User request: {request}
Intent: {intent}
Agents needed: {agents}

Create a task plan as a JSON array. Each task has:
- "agent": which agent handles it
- "description": clear instruction for that agent
- "depends_on": array of task indices this depends on (0-indexed)

Rules:
- Independent tasks should NOT depend on each other (they can run in parallel)
- Keep it minimal — don't over-plan simple requests
- For simple requests, return a single task

Respond with ONLY a valid JSON array, no markdown fences."""


@dataclass
class Intent:
    primary_agent: str = "jarvis"
    intent: str = ""
    needs_multiple: bool = False
    agents_needed: list[str] = field(default_factory=list)
    needs_clarification: bool = False
    needs_approval: bool = False
    complexity: str = "simple"
    confidence: float = 0.0
    elapsed_ms: int = 0


@dataclass
class TaskStep:
    agent: str
    description: str
    depends_on: list[int] = field(default_factory=list)


KEYWORD_ROUTING: dict[str, list[tuple[str, int]]] = {
    "researcher": [
        ("research", 3), ("find out", 2), ("look up", 2), ("search for", 2),
        ("investigate", 3), ("discover", 2), ("what is", 1), ("who is", 1),
        ("how does", 1), ("explain how", 1),
    ],
    "business": [
        ("business model", 4), ("revenue", 3), ("pricing", 3), ("profit", 3),
        ("sales", 2), ("strategy", 2), ("growth", 2), ("startup", 3),
        ("monetize", 3), ("launch plan", 4), ("business", 2), ("rank them", 2),
        ("compare the business", 4), ("evaluate", 2), ("cost", 1),
    ],
    "developer": [
        ("code", 3), ("build", 2), ("debug", 3), ("fix", 2), ("implement", 3),
        ("deploy", 2), ("script", 2), ("api", 2), ("programming", 3),
        ("refactor", 3), ("bug", 3), ("inspect", 2), ("python project", 4),
        ("review code", 3), ("function", 1), ("class", 1),
    ],
    "automation": [
        ("n8n", 4), ("workflow", 3), ("automate", 3), ("cron", 3),
        ("schedule", 2), ("trigger", 2), ("automation", 3),
        ("follow up", 2), ("leads", 2),
    ],
    "financial_research": [
        ("stock", 3), ("trading", 2), ("invest", 3), ("portfolio", 3),
        ("crypto", 3), ("financial strategy", 5), ("financial risk", 5),
        ("financial", 2), ("market analysis", 3), ("risk", 2), ("finance", 2),
    ],
    "creative": [
        ("write a product description", 5), ("social media post", 4),
        ("caption", 3), ("email draft", 4), ("branding", 3),
        ("marketing", 2), ("copy", 2), ("content", 2), ("slogan", 3),
        ("tagline", 3), ("ad", 2),
    ],
}


def _keyword_route(text: str) -> str:
    text_lower = text.lower()
    scores: dict[str, int] = {}
    for agent_name, keywords in KEYWORD_ROUTING.items():
        scores[agent_name] = sum(w for kw, w in keywords if kw in text_lower)
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else "jarvis"


async def analyze_intent(text: str, conversation_context: list[dict] | None = None) -> Intent:
    t0 = time.time()

    capabilities_text = "\n".join(
        f"- {name}: {info['description']}"
        for name, info in AGENT_CAPABILITIES.items()
    )

    system = ROUTING_PROMPT.format(capabilities=capabilities_text)
    messages = []
    if conversation_context:
        messages.extend(conversation_context[-4:])
    messages.append({"role": "user", "content": text})

    try:
        raw = None
        for provider in ("local", "claude"):
            try:
                raw = await ai.complete(
                    messages=messages,
                    system=system,
                    max_tokens=300,
                    temperature=0.1,
                    provider=provider,
                )
                if raw and raw.strip():
                    break
            except Exception:
                continue
        if not raw or not raw.strip():
            raise ValueError("No provider returned a response")
        data = json.loads(raw.strip().removeprefix("```json").removesuffix("```").strip())
        intent = Intent(
            primary_agent=data.get("primary_agent", "jarvis"),
            intent=data.get("intent", text[:100]),
            needs_multiple=data.get("needs_multiple", False),
            agents_needed=data.get("agents_needed", []),
            needs_clarification=data.get("needs_clarification", False),
            needs_approval=data.get("needs_approval", False),
            complexity=data.get("complexity", "simple"),
            confidence=0.9,
            elapsed_ms=int((time.time() - t0) * 1000),
        )
        if intent.primary_agent not in AGENT_CAPABILITIES:
            intent.primary_agent = _keyword_route(text)
            intent.confidence = 0.5
        return intent
    except Exception as e:
        log.warning(f"Intent analysis failed, using keyword fallback: {e}")
        return Intent(
            primary_agent=_keyword_route(text),
            intent=text[:100],
            confidence=0.3,
            elapsed_ms=int((time.time() - t0) * 1000),
        )


async def create_task_plan(text: str, intent: Intent) -> list[TaskStep]:
    if intent.complexity == "simple" or not intent.needs_multiple:
        return [TaskStep(agent=intent.primary_agent, description=text)]

    agents = intent.agents_needed or [intent.primary_agent]
    try:
        raw = None
        plan_system = PLAN_PROMPT.format(
            request=text,
            intent=intent.intent,
            agents=", ".join(agents),
        )
        for provider in ("local", "claude"):
            try:
                raw = await ai.complete(
                    messages=[{"role": "user", "content": text}],
                    system=plan_system,
                    max_tokens=500,
                    temperature=0.2,
                    provider=provider,
                )
                if raw and raw.strip():
                    break
            except Exception:
                continue
        if not raw or not raw.strip():
            raise ValueError("No provider returned a response")
        data = json.loads(raw.strip().removeprefix("```json").removesuffix("```").strip())
        steps = []
        for item in data:
            agent = item.get("agent", "jarvis")
            if agent not in AGENT_CAPABILITIES:
                agent = "jarvis"
            steps.append(TaskStep(
                agent=agent,
                description=item.get("description", ""),
                depends_on=item.get("depends_on", []),
            ))
        return steps if steps else [TaskStep(agent=intent.primary_agent, description=text)]
    except Exception as e:
        log.warning(f"Task planning failed: {e}")
        return [TaskStep(agent=intent.primary_agent, description=text)]
