from __future__ import annotations
import logging, time
from typing import AsyncIterator

from backend.agents.base import Agent, AgentResponse
from backend.agents.specialists import ALL_AGENTS
from backend.agents.intent import analyze_intent, create_task_plan, Intent, KEYWORD_ROUTING
from backend.agents.orchestrator import Task as OrcTask, TaskStatus, orchestrator
from backend.memory.store import memory

log = logging.getLogger("jarvis.agents")

MAX_DELEGATION_DEPTH = 3
MAX_AGENT_CALLS_PER_REQUEST = 5


class AgentManager:
    def __init__(self):
        self.agents: dict[str, Agent] = {}
        self._active_requests: int = 0

    def init(self):
        for name, cls in ALL_AGENTS.items():
            self.agents[name] = cls()
            log.info(f"Agent loaded: {name} — {cls.role}")

    def get(self, name: str) -> Agent | None:
        return self.agents.get(name)

    def _keyword_route(self, task: str) -> str:
        task_lower = task.lower()
        scores: dict[str, int] = {}
        for agent_name, keywords in KEYWORD_ROUTING.items():
            scores[agent_name] = sum(w for kw, w in keywords if kw in task_lower)
        best = max(scores, key=scores.get)
        return best if scores[best] > 0 else "jarvis"

    async def analyze(self, task: str, context: list[dict] | None = None) -> Intent:
        return await analyze_intent(task, context)

    async def delegate(self, agent_name: str, task: str, context: str = "") -> str:
        agent = self.agents.get(agent_name)
        if not agent:
            return f"Unknown agent: {agent_name}"
        return await agent.run(task, context)

    async def delegate_structured(self, agent_name: str, task: str, context: str = "") -> AgentResponse:
        agent = self.agents.get(agent_name)
        if not agent:
            return AgentResponse(agent=agent_name, status="failed", errors=[f"Unknown agent: {agent_name}"])
        return await agent.run_structured(task, context)

    async def smart_delegate(self, task: str, context: str = "") -> tuple[str, str]:
        try:
            intent = await analyze_intent(task)
            agent_name = intent.primary_agent
            log.info(f"Intent: {intent.intent} → {agent_name} (confidence={intent.confidence:.0%}, {intent.elapsed_ms}ms)")
        except Exception as e:
            log.warning(f"Intent analysis failed: {e}")
            agent_name = self._keyword_route(task)

        result = await self.delegate(agent_name, task, context)
        return agent_name, result

    async def smart_delegate_stream(self, task: str, context: str = "") -> tuple[str, AsyncIterator[str]]:
        try:
            intent = await analyze_intent(task)
            agent_name = intent.primary_agent
            log.info(f"Intent: {intent.intent} → {agent_name} (confidence={intent.confidence:.0%}, {intent.elapsed_ms}ms)")
        except Exception as e:
            log.warning(f"Intent analysis failed: {e}")
            agent_name = self._keyword_route(task)
        return agent_name, self.delegate_stream(agent_name, task)

    async def delegate_stream(self, agent_name: str, task: str, context: str = "") -> AsyncIterator[str]:
        agent = self.agents.get(agent_name)
        if not agent:
            yield f"Unknown agent: {agent_name}"
            return
        async for chunk in agent.run_stream(task, context):
            yield chunk

    async def coordinate(self, task: str, intent: Intent) -> tuple[str, str]:
        """Multi-agent coordination with parallel execution for independent tasks."""
        if not intent.needs_multiple or not intent.agents_needed:
            return await self.smart_delegate(task)

        agents_needed = [a for a in intent.agents_needed if a in self.agents][:MAX_AGENT_CALLS_PER_REQUEST]
        if not agents_needed:
            return await self.smart_delegate(task)

        plan = await create_task_plan(task, intent)
        if len(plan) <= 1:
            return await self.smart_delegate(task)

        # Build orchestrator tasks from the plan
        orc_tasks: list[OrcTask] = []
        for i, step in enumerate(plan):
            agent = step.agent if step.agent in self.agents else "jarvis"
            deps = [orc_tasks[d].id for d in step.depends_on if d < len(orc_tasks)]
            orc_tasks.append(OrcTask(
                agent=agent,
                description=step.description,
                depends_on=deps,
            ))

        # Execute with parallel support
        progress_log: list[dict] = []

        async def on_progress(t: OrcTask):
            progress_log.append(t.to_dict())

        try:
            completed_tasks = await orchestrator.execute_plan(
                orc_tasks,
                delegate_fn=self.delegate,
                on_progress=on_progress,
                known_agents=set(self.agents.keys()),
            )
        except ValueError as e:
            log.error(f"Plan validation failed: {e}")
            return await self.smart_delegate(task)

        # Synthesize results through JARVIS coordinator
        success_parts = []
        failed_parts = []
        for t in completed_tasks:
            if t.status == TaskStatus.COMPLETED and t.result:
                success_parts.append(f"### {t.agent} ({t.id}):\n{t.result[:600]}")
            elif t.status in {TaskStatus.FAILED, TaskStatus.TIMED_OUT}:
                failed_parts.append(f"{t.agent}: {t.error or 'unknown error'}")

        if not success_parts:
            return "jarvis", "All subtasks failed. " + "; ".join(failed_parts)

        synthesis_prompt = f"""Synthesize these agent results into one clear response for the user.

User's original request: {task}

Agent results:
{chr(10).join(success_parts)}"""

        if failed_parts:
            synthesis_prompt += f"\n\nNote: Some steps failed: {'; '.join(failed_parts)}"

        final = await self.delegate("jarvis", synthesis_prompt)
        return "jarvis", final

    def get_all_status(self) -> list[dict]:
        return [a.get_status() for a in self.agents.values()]

    def get_active_tasks(self) -> list[dict]:
        return [
            a.get_status() for a in self.agents.values()
            if a.status == "working"
        ]


agent_manager = AgentManager()
