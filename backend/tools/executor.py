from __future__ import annotations
import asyncio, json, logging, os, shlex, time
from pathlib import Path
from typing import Any

from backend.config import cfg
from backend.memory.store import memory
from backend.security.permissions import permissions

log = logging.getLogger("jarvis.tools")

APPROVED_DIRS = {
    Path.home() / "JARVIS",
    Path.home() / "Desktop",
    Path.home() / "Documents",
    Path.home() / "Downloads",
}

SHELL_METACHARACTERS = set("|;&$`(){}[]!#~<>*?\\\n\r")

SAFE_ENV_KEYS = {"PATH", "HOME", "USER", "LANG", "LC_ALL", "TERM", "SHELL", "TMPDIR"}

MAX_OUTPUT = 10_000
COMMAND_TIMEOUT = 30


TOOL_TIMEOUT = 60


class ToolResult:
    def __init__(self, success: bool, output: str = "", error: str = "", tool: str = "",
                 metadata: dict = None, verified: bool = False):
        self.success = success
        self.output = output
        self.error = error
        self.tool = tool
        self.metadata = metadata or {}
        self.verified = verified

    def to_dict(self) -> dict:
        return {
            "success": self.success,
            "output": self.output[:MAX_OUTPUT],
            "error": self.error[:2000],
            "tool": self.tool,
            "metadata": self.metadata,
            "verified": self.verified,
        }


def _is_safe_path(path: str) -> bool:
    if not path:
        return False
    try:
        p = Path(path).expanduser().resolve()
        if p.is_symlink():
            target = p.resolve(strict=True)
            if not any(target == safe or safe in target.parents for safe in APPROVED_DIRS):
                return False
        return any(p == safe or safe in p.parents for safe in APPROVED_DIRS)
    except Exception:
        return False


def _has_shell_metacharacters(s: str) -> bool:
    return bool(SHELL_METACHARACTERS.intersection(s))


def _safe_env() -> dict:
    return {k: v for k, v in os.environ.items() if k in SAFE_ENV_KEYS}


SAFE_COMMANDS = {
    "ls": {"max_args": 10, "allowed_flags": {"-l", "-a", "-la", "-lh", "-R", "-1", "-t", "-S"}},
    "cat": {"max_args": 5, "allowed_flags": {"-n"}},
    "head": {"max_args": 3, "allowed_flags": {"-n"}, "flag_with_value": {"-n"}},
    "tail": {"max_args": 3, "allowed_flags": {"-n"}, "flag_with_value": {"-n"}},
    "wc": {"max_args": 5, "allowed_flags": {"-l", "-w", "-c", "-m"}},
    "grep": {"max_args": 10, "allowed_flags": {"-i", "-r", "-n", "-l", "-c", "-v", "-w", "-E"}, "flag_with_value": set()},
    "find": {"max_args": 10, "allowed_flags": {"-name", "-type", "-maxdepth", "-size"}, "flag_with_value": {"-name", "-type", "-maxdepth", "-size"}},
    "sort": {"max_args": 5, "allowed_flags": {"-n", "-r", "-u", "-k"}, "flag_with_value": {"-k"}},
    "uniq": {"max_args": 3, "allowed_flags": {"-c", "-d", "-u"}},
    "diff": {"max_args": 2, "allowed_flags": {"-u", "-y", "--brief"}},
    "date": {"max_args": 0, "allowed_flags": set()},
    "echo": {"max_args": 10, "allowed_flags": {"-n"}},
    "mkdir": {"max_args": 3, "allowed_flags": {"-p"}},
    "touch": {"max_args": 3, "allowed_flags": set()},
    "git": {"max_args": 10, "allowed_flags": {"status", "log", "diff", "branch", "show", "--oneline", "-n", "--stat", "--name-only"}},
    "jq": {"max_args": 2, "allowed_flags": {"-r", "-c", "-e"}},
}

BLOCKED_GIT_SUBCOMMANDS = {"push", "reset", "checkout", "clean", "rebase", "merge", "commit", "rm", "mv", "init", "remote"}


def _validate_command(cmd_str: str) -> tuple[bool, str, list[str]]:
    if _has_shell_metacharacters(cmd_str):
        return False, "Shell metacharacters not allowed (|, ;, &, $, `, etc.)", []

    try:
        parts = shlex.split(cmd_str)
    except ValueError as e:
        return False, f"Invalid command syntax: {e}", []

    if not parts:
        return False, "Empty command", []

    base = Path(parts[0]).name
    if base not in SAFE_COMMANDS:
        return False, f"Command '{base}' not in allowlist. Allowed: {', '.join(sorted(SAFE_COMMANDS.keys()))}", []

    spec = SAFE_COMMANDS[base]

    if base == "git":
        if len(parts) < 2:
            return False, "git requires a subcommand", []
        subcommand = parts[1]
        if subcommand in BLOCKED_GIT_SUBCOMMANDS:
            return False, f"git {subcommand} is not allowed", []
        if subcommand not in {"status", "log", "diff", "branch", "show", "stash"}:
            return False, f"git {subcommand} is not allowed (read-only git only)", []

    args_only = [p for p in parts[1:] if not p.startswith("-")]
    if len(args_only) > spec["max_args"]:
        return False, f"Too many arguments for {base} (max {spec['max_args']})", []

    for arg in args_only:
        if _has_shell_metacharacters(arg):
            return False, f"Metacharacters in argument: {arg}", []

    return True, "", parts


class ToolExecutor:
    def __init__(self):
        self.dry_run = False

    async def execute(self, agent: str, tool_name: str, params: dict, dry_run: bool = False) -> ToolResult:
        log_entry = {"agent": agent, "tool": tool_name, "params": {k: str(v)[:200] for k, v in params.items()}}

        if tool_name not in TOOL_REGISTRY:
            memory.log_action(agent, f"tool_unknown:{tool_name}", log_entry)
            return ToolResult(False, error=f"Unknown tool: {tool_name}", tool=tool_name)

        # Check agent-tool permissions
        allowed_tools = AGENT_TOOLS.get(agent, [])
        if tool_name not in allowed_tools:
            memory.log_action(agent, f"tool_denied:{tool_name}", log_entry)
            return ToolResult(False, error=f"Agent '{agent}' is not permitted to use '{tool_name}'", tool=tool_name)

        tool_fn = TOOL_REGISTRY[tool_name]
        tool_meta = TOOL_META.get(tool_name, {})

        if tool_meta.get("destructive"):
            perm = permissions.check(agent, tool_name, log_entry)
            if not perm["allowed"]:
                return ToolResult(False, error=perm.get("reason", "Not permitted"), tool=tool_name)

        if dry_run or self.dry_run:
            memory.log_action(agent, f"tool_dryrun:{tool_name}", log_entry)
            return ToolResult(True, output=f"[DRY RUN] Would execute {tool_name} with {params}", tool=tool_name)

        timeout = float(params.pop("_timeout", TOOL_TIMEOUT))
        try:
            start = time.time()
            result = await asyncio.wait_for(tool_fn(params), timeout=timeout)
            elapsed = time.time() - start
            result.tool = tool_name
            result.metadata["elapsed"] = round(elapsed, 2)
            memory.log_action(agent, f"tool_executed:{tool_name}", {
                **log_entry, "success": result.success, "elapsed": elapsed,
                "verified": result.verified,
            })
            return result
        except asyncio.TimeoutError:
            memory.log_action(agent, f"tool_timeout:{tool_name}", {**log_entry, "timeout": timeout})
            return ToolResult(False, error=f"Tool timed out after {timeout}s", tool=tool_name)
        except asyncio.CancelledError:
            memory.log_action(agent, f"tool_cancelled:{tool_name}", log_entry)
            return ToolResult(False, error="Tool execution cancelled", tool=tool_name)
        except Exception as e:
            memory.log_action(agent, f"tool_failed:{tool_name}", {**log_entry, "error": str(e)})
            return ToolResult(False, error=str(e), tool=tool_name)


# --- Tool implementations ---

async def tool_read_file(params: dict) -> ToolResult:
    path = params.get("path", "")
    if not path:
        return ToolResult(False, error="No path provided")
    if not _is_safe_path(path):
        return ToolResult(False, error=f"Path not in approved directories")
    p = Path(path).expanduser().resolve()
    if p.is_symlink():
        return ToolResult(False, error="Symlinks not allowed")
    if not p.exists():
        return ToolResult(False, error=f"File not found: {p.name}")
    if not p.is_file():
        return ToolResult(False, error=f"Not a file: {p.name}")
    if p.stat().st_size > 500_000:
        return ToolResult(False, error=f"File too large: {p.stat().st_size} bytes")
    if p.name.startswith(".env") or p.suffix in (".pem", ".key"):
        return ToolResult(False, error="Cannot read credential files")
    try:
        content = p.read_text(errors="replace")[:MAX_OUTPUT]
        return ToolResult(True, output=content, metadata={"path": str(p), "size": p.stat().st_size})
    except Exception as e:
        return ToolResult(False, error=str(e))


async def tool_write_file(params: dict) -> ToolResult:
    path = params.get("path", "")
    content = params.get("content", "")
    if not path or content is None:
        return ToolResult(False, error="Path and content required")
    if not _is_safe_path(path):
        return ToolResult(False, error=f"Path not in approved directories")
    p = Path(path).expanduser().resolve()
    if p.is_symlink():
        return ToolResult(False, error="Cannot write through symlinks")
    if p.name.startswith(".env") or p.suffix in (".pem", ".key", ".json") and "auth" in p.name.lower():
        return ToolResult(False, error="Cannot write credential files")
    if p.exists():
        backup = p.with_suffix(p.suffix + ".bak")
        try:
            backup.write_text(p.read_text())
        except Exception:
            pass
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
        # Verify the write
        if not p.exists():
            return ToolResult(False, error="Write appeared to succeed but file not found", tool="write_file")
        actual_size = p.stat().st_size
        if actual_size == 0 and len(content) > 0:
            return ToolResult(False, error="Write appeared to succeed but file is empty", tool="write_file")
        return ToolResult(True, output=f"Written {len(content)} bytes to {p.name}",
                         metadata={"path": str(p), "verified_size": actual_size}, verified=True)
    except Exception as e:
        return ToolResult(False, error=str(e))


async def tool_list_files(params: dict) -> ToolResult:
    path = params.get("path", str(cfg.base_dir))
    if not _is_safe_path(path):
        return ToolResult(False, error=f"Path not in approved directories")
    p = Path(path).expanduser().resolve()
    if not p.is_dir():
        return ToolResult(False, error=f"Not a directory")
    try:
        items = []
        for item in sorted(p.iterdir()):
            if item.name.startswith("."):
                continue
            items.append(f"{'d' if item.is_dir() else 'f'} {item.name}" +
                        (f" ({item.stat().st_size}b)" if item.is_file() else ""))
        return ToolResult(True, output="\n".join(items[:200]), metadata={"path": str(p), "count": len(items)})
    except Exception as e:
        return ToolResult(False, error=str(e))


async def tool_run_command(params: dict) -> ToolResult:
    cmd_str = params.get("command", "")
    if not cmd_str:
        return ToolResult(False, error="No command provided")

    valid, error_msg, parts = _validate_command(cmd_str)
    if not valid:
        return ToolResult(False, error=error_msg)

    # Validate path arguments for file-operating commands
    base = Path(parts[0]).name
    if base in {"cat", "head", "tail", "ls", "diff", "touch", "mkdir"}:
        for arg in parts[1:]:
            if not arg.startswith("-") and ("/" in arg or "~" in arg):
                if not _is_safe_path(arg):
                    return ToolResult(False, error=f"Path argument not in approved directories")

    timeout = min(int(params.get("timeout", COMMAND_TIMEOUT)), 60)
    cwd = params.get("cwd", str(cfg.base_dir))
    if not _is_safe_path(cwd):
        cwd = str(cfg.base_dir)

    try:
        proc = await asyncio.create_subprocess_exec(
            *parts,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd,
            env=_safe_env(),
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        return ToolResult(
            success=proc.returncode == 0,
            output=stdout.decode(errors="replace")[:MAX_OUTPUT],
            error=stderr.decode(errors="replace")[:2000],
            metadata={"returncode": proc.returncode, "command": base},
        )
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except Exception:
            pass
        return ToolResult(False, error=f"Command timed out after {timeout}s")
    except Exception as e:
        return ToolResult(False, error=str(e))


async def tool_search_web(params: dict) -> ToolResult:
    query = params.get("query", "")
    if not query:
        return ToolResult(False, error="No query provided")
    if len(query) > 500:
        return ToolResult(False, error="Query too long")
    try:
        import httpx
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.get("http://localhost:8888/search", params={"q": query, "format": "json"})
            if r.status_code == 200:
                data = r.json()
                results = data.get("results", [])[:5]
                output = "\n\n".join(
                    f"**{r.get('title', 'Untitled')}**\n{r.get('url', '')}\n{r.get('content', '')[:300]}"
                    for r in results
                )
                return ToolResult(True, output=output or "No results found", metadata={"count": len(results)})
            return ToolResult(False, error=f"Search failed: {r.status_code}")
    except Exception as e:
        return ToolResult(False, error=f"Search unavailable: {e}")


async def tool_n8n_workflows(params: dict) -> ToolResult:
    from backend.integrations.n8n import n8n
    workflows = await n8n.get_workflows()
    if not workflows:
        return ToolResult(False, error="Could not fetch workflows")
    status_filter = params.get("status")
    if status_filter == "active":
        workflows = [w for w in workflows if w.get("active")]
    elif status_filter == "inactive":
        workflows = [w for w in workflows if not w.get("active")]
    output = "\n".join(
        f"{'[ON]' if w.get('active') else '[OFF]'} {w.get('name', 'Unnamed')} (id: {w.get('id', '?')})"
        for w in workflows[:50]
    )
    return ToolResult(True, output=output, metadata={"count": len(workflows)})


async def tool_n8n_executions(params: dict) -> ToolResult:
    from backend.integrations.n8n import n8n
    status = params.get("status", "error")
    if status not in {"error", "success", "waiting", "running"}:
        return ToolResult(False, error=f"Invalid status filter: {status}")
    limit = min(int(params.get("limit", 10)), 20)
    execs = await n8n.get_executions(limit=limit, status=status)
    if not execs:
        return ToolResult(True, output=f"No {status} executions found")
    output = "\n".join(
        f"{e.get('stoppedAt', '?')} — workflow {e.get('workflowId', '?')} — {e.get('status', '?')}"
        for e in execs
    )
    return ToolResult(True, output=output, metadata={"count": len(execs)})


async def tool_save_memory(params: dict) -> ToolResult:
    category = params.get("category", "general")
    content = params.get("content", "")
    if not content:
        return ToolResult(False, error="No content to save")
    if len(content) > 10_000:
        return ToolResult(False, error="Content too large (max 10KB)")
    importance = min(max(int(params.get("importance", 5)), 1), 10)
    mid = memory.save_memory(category, content, params.get("metadata"),
                             importance=importance, source=params.get("source", ""))
    if not mid:
        return ToolResult(False, error="Memory blocked (may contain credentials)")
    return ToolResult(True, output=f"Memory saved (id: {mid})", metadata={"id": mid, "category": category})


async def tool_search_memory(params: dict) -> ToolResult:
    query = params.get("query", "")
    if not query:
        return ToolResult(False, error="No query provided")
    if len(query) > 500:
        return ToolResult(False, error="Query too long")
    category = params.get("category")
    results = memory.search_memories(query, limit=min(int(params.get("limit", 10)), 20),
                                     category=category)
    if not results:
        return ToolResult(True, output="No memories found")
    output = "\n\n".join(
        f"[{m['category']}] (score: {m.get('score', 0):.0%}) {m['content'][:300]}"
        for m in results
    )
    return ToolResult(True, output=output, metadata={"count": len(results)})


async def tool_update_memory(params: dict) -> ToolResult:
    mid = params.get("id", "")
    if not mid:
        return ToolResult(False, error="No memory id provided")
    ok = memory.update_memory(
        mid,
        content=params.get("content"),
        category=params.get("category"),
        metadata=params.get("metadata"),
        importance=params.get("importance"),
    )
    if not ok:
        return ToolResult(False, error="Memory not found or update blocked")
    return ToolResult(True, output=f"Memory {mid} updated")


async def tool_delete_memory(params: dict) -> ToolResult:
    mid = params.get("id", "")
    if not mid:
        return ToolResult(False, error="No memory id provided")
    memory.delete_memory(mid)
    return ToolResult(True, output=f"Memory {mid} deleted")


async def tool_memory_stats(params: dict) -> ToolResult:
    stats = memory.get_memory_stats()
    output = (
        f"Total memories: {stats['total_memories']}\n"
        f"Categories: {json.dumps(stats['categories'])}\n"
        f"Recent (24h): {stats['recent_24h']}\n"
        f"Qdrant: {json.dumps(stats['qdrant'])}"
    )
    return ToolResult(True, output=output, metadata=stats)


TOOL_REGISTRY = {
    "read_file": tool_read_file,
    "write_file": tool_write_file,
    "list_files": tool_list_files,
    "run_command": tool_run_command,
    "search_web": tool_search_web,
    "n8n_workflows": tool_n8n_workflows,
    "n8n_executions": tool_n8n_executions,
    "save_memory": tool_save_memory,
    "search_memory": tool_search_memory,
    "update_memory": tool_update_memory,
    "delete_memory": tool_delete_memory,
    "memory_stats": tool_memory_stats,
}

TOOL_META = {
    "read_file": {"destructive": False, "agents": ["developer", "jarvis", "automation"]},
    "write_file": {"destructive": True, "agents": ["developer"]},
    "list_files": {"destructive": False, "agents": ["developer", "jarvis", "automation"]},
    "run_command": {"destructive": True, "agents": ["developer"]},
    "search_web": {"destructive": False, "agents": ["researcher", "business", "creative", "jarvis"]},
    "n8n_workflows": {"destructive": False, "agents": ["automation", "jarvis"]},
    "n8n_executions": {"destructive": False, "agents": ["automation", "jarvis"]},
    "save_memory": {"destructive": False, "agents": ["jarvis", "researcher", "business", "creative", "developer", "automation", "financial_research"]},
    "search_memory": {"destructive": False, "agents": ["jarvis", "researcher", "business", "creative", "developer", "automation", "financial_research"]},
    "update_memory": {"destructive": False, "agents": ["jarvis"]},
    "delete_memory": {"destructive": True, "agents": ["jarvis"]},
    "memory_stats": {"destructive": False, "agents": ["jarvis"]},
}

AGENT_TOOLS = {}
for tool_name, meta in TOOL_META.items():
    for agent_name in meta.get("agents", []):
        AGENT_TOOLS.setdefault(agent_name, []).append(tool_name)


executor = ToolExecutor()
