from __future__ import annotations
import time, logging, json
from typing import Any, AsyncIterator
from dataclasses import dataclass, field, asdict

from backend.ai_router import ai
from backend.memory.store import memory

log = logging.getLogger("jarvis.agents")


@dataclass
class AgentResponse:
    agent: str
    task_id: int | None = None
    status: str = "completed"
    summary: str = ""
    content: str = ""
    findings: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)
    missing_info: list[str] = field(default_factory=list)
    next_steps: list[str] = field(default_factory=list)
    tools_used: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    elapsed_ms: int = 0

    def to_dict(self) -> dict:
        return asdict(self)

    def to_text(self) -> str:
        return self.content or self.summary


class Agent:
    name: str = "base"
    role: str = "Generic agent"
    system_prompt: str = "You are a helpful assistant."
    tools: list[str] = []
    max_history: int = 10

    def __init__(self):
        self.status = "idle"
        self.current_task: str | None = None
        self._history: list[dict] = []
        self._error_count: int = 0
        self._completed_tasks: int = 0
        self._failed_tasks: int = 0
        self._total_time_ms: int = 0

    def _build_messages(self, task: str, context: str = "") -> list[dict]:
        messages = list(self._history[-self.max_history:])
        ctx_parts = []
        if context:
            ctx_parts.append(f"Context:\n{context}")
        relevant = memory.search_memories(task[:100], limit=5, agent=self.name)
        if relevant:
            mem_text = "\n".join(
                f"- [{m['category']}] {m['content'][:200]}"
                for m in relevant if m.get("score", 0) > 0.4
            )
            if mem_text:
                ctx_parts.append(f"Relevant memories:\n{mem_text}")

        user_msg = task
        if ctx_parts:
            user_msg = "\n\n".join(ctx_parts) + f"\n\nTask: {task}"
        messages.append({"role": "user", "content": user_msg})
        return messages

    def _update_history(self, user_msg: str, result: str):
        self._history.append({"role": "user", "content": user_msg})
        self._history.append({"role": "assistant", "content": result})
        if len(self._history) > self.max_history * 2:
            self._history = self._history[-self.max_history:]

    async def run(self, task: str, context: str = "") -> str:
        self.status = "working"
        self.current_task = task
        t0 = time.time()
        task_id = memory.create_task(self.name, task)
        memory.log_action(self.name, "task_started", {"task": task})

        try:
            messages = self._build_messages(task, context)
            result = await ai.complete(messages=messages, system=self.system_prompt)
            elapsed = int((time.time() - t0) * 1000)

            self._update_history(messages[-1]["content"], result)
            memory.update_task(task_id, "completed", result[:500])
            memory.log_action(self.name, "task_completed", {"task": task, "result_preview": result[:200]})
            memory.add_message("user", task, self.name)
            memory.add_message("assistant", result, self.name)

            self.status = "idle"
            self.current_task = None
            self._error_count = 0
            self._completed_tasks += 1
            self._total_time_ms += elapsed
            return result
        except Exception as e:
            self._error_count += 1
            memory.update_task(task_id, "failed", str(e))
            memory.log_action(self.name, "task_failed", {"task": task, "error": str(e)})

            if self._error_count <= 1:
                log.warning(f"Agent {self.name} retrying with fallback")
                try:
                    result = await ai.complete(
                        messages=[{"role": "user", "content": task}],
                        system=self.system_prompt,
                    )
                    self.status = "idle"
                    self.current_task = None
                    return result
                except Exception:
                    pass

            self._failed_tasks += 1
            self.status = "error"
            self.current_task = None
            log.error(f"Agent {self.name} failed: {e}")
            return f"Error: {e}"

    async def run_structured(self, task: str, context: str = "") -> AgentResponse:
        t0 = time.time()
        result_text = await self.run(task, context)
        elapsed = int((time.time() - t0) * 1000)

        return AgentResponse(
            agent=self.name,
            status="completed" if not result_text.startswith("Error:") else "failed",
            summary=result_text[:200],
            content=result_text,
            elapsed_ms=elapsed,
            errors=[result_text[7:]] if result_text.startswith("Error:") else [],
        )

    async def run_stream(self, task: str, context: str = "") -> AsyncIterator[str]:
        self.status = "working"
        self.current_task = task
        t0 = time.time()
        task_id = memory.create_task(self.name, task)
        memory.log_action(self.name, "task_started", {"task": task})

        try:
            messages = self._build_messages(task, context)
            full_result = []
            async for chunk in ai.stream(messages=messages, system=self.system_prompt):
                full_result.append(chunk)
                yield chunk

            result = "".join(full_result)
            elapsed = int((time.time() - t0) * 1000)
            self._update_history(messages[-1]["content"], result)
            memory.update_task(task_id, "completed", result[:500])
            memory.log_action(self.name, "task_completed", {"task": task, "result_preview": result[:200]})
            memory.add_message("user", task, self.name)
            memory.add_message("assistant", result, self.name)

            self.status = "idle"
            self.current_task = None
            self._error_count = 0
            self._completed_tasks += 1
            self._total_time_ms += elapsed
        except Exception as e:
            self._error_count += 1
            self._failed_tasks += 1
            memory.update_task(task_id, "failed", str(e))
            self.status = "error"
            self.current_task = None
            log.error(f"Agent {self.name} stream failed: {e}")
            yield f"Error: {e}"

    def get_status(self) -> dict:
        return {
            "name": self.name,
            "role": self.role,
            "status": self.status,
            "current_task": self.current_task,
            "tools": self.tools,
            "history_len": len(self._history),
            "completed_tasks": self._completed_tasks,
            "failed_tasks": self._failed_tasks,
            "avg_response_ms": self._total_time_ms // max(1, self._completed_tasks),
        }
