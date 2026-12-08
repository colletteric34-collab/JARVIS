"""Task orchestration with parallel execution, lifecycle management, and persistent history."""
from __future__ import annotations
import asyncio, logging, time, uuid, json
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Callable, Awaitable

from backend.memory.store import memory

log = logging.getLogger("jarvis.orchestrator")

DEFAULT_TASK_TIMEOUT = 120
MAX_CONCURRENT = 3
MAX_RETRIES = 1


class TaskStatus(str, Enum):
    PENDING = "pending"
    PLANNING = "planning"
    WAITING = "waiting"
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


TERMINAL_STATUSES = {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED, TaskStatus.TIMED_OUT}
SAFE_RETRY_STATUSES = {TaskStatus.FAILED, TaskStatus.TIMED_OUT}


@dataclass
class Task:
    id: str = ""
    parent_id: str | None = None
    agent: str = "jarvis"
    description: str = ""
    status: TaskStatus = TaskStatus.PENDING
    priority: int = 0
    depends_on: list[str] = field(default_factory=list)
    created_at: float = 0.0
    started_at: float | None = None
    completed_at: float | None = None
    result: str | None = None
    error: str | None = None
    approval_state: str | None = None
    retries: int = 0
    memory_refs: list[str] = field(default_factory=list)

    def __post_init__(self):
        if not self.id:
            self.id = uuid.uuid4().hex[:8]
        if not self.created_at:
            self.created_at = time.time()

    @property
    def duration_ms(self) -> int | None:
        if self.started_at and self.completed_at:
            return int((self.completed_at - self.started_at) * 1000)
        return None

    def to_dict(self) -> dict:
        d = {
            "id": self.id,
            "parent_id": self.parent_id,
            "agent": self.agent,
            "description": self.description,
            "status": self.status.value,
            "priority": self.priority,
            "depends_on": self.depends_on,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "duration_ms": self.duration_ms,
            "result": self.result[:300] if self.result else None,
            "error": self.error,
            "approval_state": self.approval_state,
            "retries": self.retries,
            "memory_refs": self.memory_refs,
        }
        return d


def _detect_cycles(tasks: list[Task]) -> list[str]:
    adj: dict[str, list[str]] = {t.id: list(t.depends_on) for t in tasks}
    visited: set[str] = set()
    path: set[str] = set()
    cycle_members: list[str] = []

    def dfs(node: str) -> bool:
        if node in path:
            cycle_members.append(node)
            return True
        if node in visited:
            return False
        visited.add(node)
        path.add(node)
        for dep in adj.get(node, []):
            if dfs(dep):
                return True
        path.discard(node)
        return False

    for t in tasks:
        if dfs(t.id):
            break
    return cycle_members


def _validate_tasks(tasks: list[Task], known_agents: set[str]) -> str | None:
    ids = [t.id for t in tasks]
    if len(ids) != len(set(ids)):
        dupes = [i for i in ids if ids.count(i) > 1]
        return f"Duplicate task IDs: {set(dupes)}"

    all_ids = set(ids)
    for t in tasks:
        missing = [d for d in t.depends_on if d not in all_ids]
        if missing:
            return f"Task '{t.id}' depends on missing tasks: {missing}"

    cycles = _detect_cycles(tasks)
    if cycles:
        return f"Circular dependency detected involving: {cycles}"

    for t in tasks:
        if t.agent not in known_agents:
            return f"Task '{t.id}' references unknown agent: '{t.agent}'"

    return None


class TaskOrchestrator:
    def __init__(self):
        self.plans: dict[str, list[Task]] = {}
        self._cancelled: set[str] = set()
        self._history: list[dict] = []
        self._concurrency_sem: asyncio.Semaphore | None = None

    def _get_sem(self) -> asyncio.Semaphore:
        if self._concurrency_sem is None:
            self._concurrency_sem = asyncio.Semaphore(MAX_CONCURRENT)
        return self._concurrency_sem

    async def execute_plan(
        self,
        tasks: list[Task],
        delegate_fn: Callable[[str, str, str], Awaitable[str]] | None = None,
        on_progress: Callable[[Task], Awaitable[None]] | None = None,
        timeout: float = DEFAULT_TASK_TIMEOUT,
        max_concurrent: int = MAX_CONCURRENT,
        known_agents: set[str] | None = None,
    ) -> list[Task]:
        if known_agents is None:
            from backend.agents.manager import agent_manager
            known_agents = set(agent_manager.agents.keys())

        error = _validate_tasks(tasks, known_agents)
        if error:
            raise ValueError(error)

        if delegate_fn is None:
            from backend.agents.manager import agent_manager
            delegate_fn = agent_manager.delegate

        plan_id = uuid.uuid4().hex[:8]
        self.plans[plan_id] = tasks
        sem = asyncio.Semaphore(max_concurrent)
        completed: dict[str, Task] = {}
        running: set[str] = set()

        try:
            while any(t.status not in TERMINAL_STATUSES for t in tasks):
                if plan_id in self._cancelled:
                    for t in tasks:
                        if t.status not in TERMINAL_STATUSES:
                            t.status = TaskStatus.CANCELLED
                            t.completed_at = time.time()
                    break

                # Mark tasks with failed deps
                for t in tasks:
                    if t.status == TaskStatus.PENDING:
                        failed_deps = [
                            d for d in t.depends_on
                            if d in completed and completed[d].status != TaskStatus.COMPLETED
                        ]
                        if failed_deps:
                            t.status = TaskStatus.FAILED
                            t.error = f"Dependency failed: {failed_deps}"
                            t.completed_at = time.time()
                            completed[t.id] = t
                            if on_progress:
                                await on_progress(t)

                ready = [
                    t for t in tasks
                    if t.status == TaskStatus.PENDING
                    and t.id not in running
                    and all(d in completed for d in t.depends_on)
                    and all(completed[d].status == TaskStatus.COMPLETED for d in t.depends_on)
                ]

                if not ready:
                    if not running:
                        break
                    await asyncio.sleep(0.05)
                    continue

                async def _run_with_sem(task: Task):
                    async with sem:
                        await self._run_task(task, completed, delegate_fn, on_progress, timeout)
                        completed[task.id] = task
                        running.discard(task.id)

                for t in ready:
                    running.add(t.id)
                    asyncio.create_task(_run_with_sem(t))

                await asyncio.sleep(0.05)

        finally:
            self.plans.pop(plan_id, None)
            self._cancelled.discard(plan_id)
            self._save_history(plan_id, tasks)

        return tasks

    def cancel(self, plan_id: str) -> bool:
        if plan_id in self.plans:
            self._cancelled.add(plan_id)
            return True
        return False

    async def _run_task(
        self,
        task: Task,
        completed: dict[str, Task],
        delegate_fn: Callable,
        on_progress: Callable | None,
        timeout: float,
    ):
        task.status = TaskStatus.RUNNING
        task.started_at = time.time()
        if on_progress:
            await on_progress(task)

        context_parts = []
        for dep_id in task.depends_on:
            dep = completed.get(dep_id)
            if dep and dep.result:
                context_parts.append(f"Result from {dep.agent}: {dep.result[:500]}")
        context = "\n".join(context_parts)

        try:
            result = await asyncio.wait_for(
                delegate_fn(task.agent, task.description, context),
                timeout=timeout,
            )
            task.status = TaskStatus.COMPLETED
            task.result = result
        except asyncio.TimeoutError:
            task.status = TaskStatus.TIMED_OUT
            task.error = f"Task timed out after {timeout}s"
            log.error(f"Task {task.id} timed out")
        except asyncio.CancelledError:
            task.status = TaskStatus.CANCELLED
            task.error = "Task was cancelled"
        except Exception as e:
            task.status = TaskStatus.FAILED
            task.error = str(e)
            log.error(f"Task {task.id} failed: {e}")
        finally:
            task.completed_at = time.time()
            if on_progress:
                await on_progress(task)

    def _save_history(self, plan_id: str, tasks: list[Task]):
        entry = {
            "plan_id": plan_id,
            "timestamp": time.time(),
            "tasks": [t.to_dict() for t in tasks],
            "total_tasks": len(tasks),
            "completed": sum(1 for t in tasks if t.status == TaskStatus.COMPLETED),
            "failed": sum(1 for t in tasks if t.status in {TaskStatus.FAILED, TaskStatus.TIMED_OUT}),
        }
        self._history.append(entry)
        if len(self._history) > 100:
            self._history = self._history[-50:]

        # Persist to DB
        try:
            memory.log_action("orchestrator", "plan_completed", {
                "plan_id": plan_id,
                "total": entry["total_tasks"],
                "completed": entry["completed"],
                "failed": entry["failed"],
            })
        except Exception:
            pass

    def get_history(self, limit: int = 20) -> list[dict]:
        return list(reversed(self._history[-limit:]))

    def get_active_plans(self) -> dict[str, list[dict]]:
        return {
            pid: [t.to_dict() for t in tasks]
            for pid, tasks in self.plans.items()
        }


orchestrator = TaskOrchestrator()
