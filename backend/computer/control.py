from __future__ import annotations
import shlex, subprocess, os, logging
from pathlib import Path

from backend.security.permissions import permissions
from backend.memory.store import memory

log = logging.getLogger("jarvis.computer")

APPROVED_APPS = {
    "Safari", "Google Chrome", "Finder", "Terminal", "Notes",
    "TextEdit", "Calculator", "Calendar", "Preview", "Music",
}

SAFE_DIRS = {
    Path.home() / "Desktop",
    Path.home() / "Documents",
    Path.home() / "Downloads",
    Path.home() / "JARVIS",
}

ALLOWED_EXECUTABLES = {
    "ls", "cat", "head", "tail", "wc", "grep", "find", "file",
    "date", "whoami", "hostname", "uname", "uptime", "df", "du",
    "git", "echo", "pwd", "which", "env",
}

BLOCKED_GIT_SUBCOMMANDS = {
    "push", "reset", "checkout", "rm", "commit", "rebase",
    "merge", "clean", "stash",
}

BLOCKED_ARGUMENTS = {"--force", "-f", "--hard", "--no-verify", "-rf", "-fr"}

CREDENTIAL_PATTERNS = {".env", ".pem", ".key", ".secret", ".credentials"}


def _is_credential_file(p: Path) -> bool:
    name = p.name.lower()
    if name.startswith(".env"):
        return True
    if p.suffix.lower() in CREDENTIAL_PATTERNS:
        return True
    if "auth" in name and p.suffix.lower() == ".json":
        return True
    return False


def _validate_computer_command(cmd: str) -> tuple[bool, str, list[str]]:
    try:
        args = shlex.split(cmd)
    except ValueError as e:
        return False, f"Invalid command syntax: {e}", []
    if not args:
        return False, "Empty command", []

    executable = os.path.basename(args[0])
    if executable not in ALLOWED_EXECUTABLES:
        return False, f"Executable '{executable}' not in allowlist", []

    if executable == "git" and len(args) > 1:
        subcommand = args[1]
        if subcommand in BLOCKED_GIT_SUBCOMMANDS:
            return False, f"git {subcommand} is blocked", []

    for arg in args[1:]:
        if arg in BLOCKED_ARGUMENTS:
            return False, f"Argument '{arg}' is blocked", []

    for c in cmd:
        if c in "|;&`$()><\n\r":
            return False, f"Shell metacharacter '{c}' not allowed", []

    return True, "ok", args


class ComputerControl:
    async def open_app(self, app_name: str) -> dict:
        if app_name not in APPROVED_APPS:
            return {"success": False, "error": f"App '{app_name}' not in approved list"}
        perm = permissions.check("computer", "open_app", {"app": app_name})
        if perm.get("needs_approval"):
            return {
                "success": False,
                "needs_approval": True,
                "approval_id": perm["approval_id"],
                "error": perm["reason"],
            }
        if not perm["allowed"]:
            return {"success": False, "error": perm["reason"]}
        try:
            subprocess.run(["open", "-a", app_name], check=True, timeout=10)
            memory.log_action("computer", "opened_app", {"app": app_name})
            return {"success": True, "app": app_name}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def open_app_approved(self, app_name: str, approval_id: str) -> dict:
        if app_name not in APPROVED_APPS:
            return {"success": False, "error": f"App '{app_name}' not in approved list"}
        ok, reason = permissions.consume(approval_id, "computer", "open_app", {"app": app_name})
        if not ok:
            return {"success": False, "error": reason}
        try:
            subprocess.run(["open", "-a", app_name], check=True, timeout=10)
            memory.log_action("computer", "opened_app", {"app": app_name})
            return {"success": True, "app": app_name}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def run_command(self, cmd: str, approval_id: str | None = None, timeout: int = 30) -> dict:
        valid, reason, args = _validate_computer_command(cmd)
        if not valid:
            return {"success": False, "error": reason}

        if approval_id:
            ok, consume_reason = permissions.consume(
                approval_id, "computer", "run_command", {"cmd": cmd}
            )
            if not ok:
                return {"success": False, "error": consume_reason}
        else:
            perm = permissions.check("computer", "run_command", {"cmd": cmd})
            if perm.get("needs_approval"):
                return {
                    "success": False,
                    "needs_approval": True,
                    "approval_id": perm["approval_id"],
                    "error": perm["reason"],
                }
            if not perm["allowed"]:
                return {"success": False, "error": perm["reason"]}

        memory.log_action("computer", "run_command", {"cmd": cmd})
        try:
            result = subprocess.run(
                args, capture_output=True, text=True, timeout=timeout,
                cwd=str(Path.home() / "JARVIS"),
                env={"PATH": os.environ.get("PATH", ""), "HOME": str(Path.home())},
            )
            return {
                "success": result.returncode == 0,
                "stdout": result.stdout[-2000:],
                "stderr": result.stderr[-1000:],
                "returncode": result.returncode,
            }
        except subprocess.TimeoutExpired:
            return {"success": False, "error": "Command timed out"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def list_files(self, path: str) -> dict:
        p = Path(path).expanduser().resolve()
        if not any(p == safe or safe in p.parents for safe in SAFE_DIRS):
            return {"success": False, "error": "Path not in approved directories"}
        try:
            items = []
            for item in sorted(p.iterdir()):
                items.append({
                    "name": item.name,
                    "type": "dir" if item.is_dir() else "file",
                    "size": item.stat().st_size if item.is_file() else 0,
                })
            return {"success": True, "path": str(p), "items": items}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def read_file(self, path: str, max_bytes: int = 50_000) -> dict:
        p = Path(path).expanduser().resolve()
        if not any(p == safe or safe in p.parents for safe in SAFE_DIRS):
            return {"success": False, "error": "Path not in approved directories"}
        if _is_credential_file(p):
            return {"success": False, "error": "Cannot read credential files"}
        try:
            content = p.read_text()[:max_bytes]
            return {"success": True, "path": str(p), "content": content}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def screenshot(self) -> dict:
        out = Path.home() / "JARVIS" / "logs" / "screenshot.png"
        try:
            subprocess.run(["screencapture", "-x", str(out)], check=True, timeout=10)
            memory.log_action("computer", "screenshot", {"path": str(out)})
            return {"success": True, "path": str(out)}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def open_url(self, url: str, approval_id: str | None = None) -> dict:
        if not url.startswith(("http://", "https://")):
            return {"success": False, "error": "Only http/https URLs allowed"}
        if approval_id:
            ok, reason = permissions.consume(approval_id, "computer", "open_url", {"url": url})
            if not ok:
                return {"success": False, "error": reason}
        else:
            perm = permissions.check("computer", "open_url", {"url": url})
            if perm.get("needs_approval"):
                return {
                    "success": False,
                    "needs_approval": True,
                    "approval_id": perm["approval_id"],
                    "error": perm["reason"],
                }
            if not perm["allowed"]:
                return {"success": False, "error": perm["reason"]}
        try:
            subprocess.run(["open", url], check=True, timeout=10)
            memory.log_action("computer", "opened_url", {"url": url})
            return {"success": True, "url": url}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def get_active_app(self) -> dict:
        script = 'tell application "System Events" to get name of first application process whose frontmost is true'
        try:
            result = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True, text=True, timeout=5,
            )
            if result.returncode == 0:
                app_name = result.stdout.strip()
                return {"success": True, "app": app_name}
            return {"success": False, "error": result.stderr.strip()}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def get_window_info(self) -> dict:
        script = '''
tell application "System Events"
    set frontApp to first application process whose frontmost is true
    set appName to name of frontApp
    set windowNames to {}
    try
        set windowNames to name of every window of frontApp
    end try
    return appName & "|" & (windowNames as text)
end tell'''
        try:
            result = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True, text=True, timeout=5,
            )
            if result.returncode == 0:
                parts = result.stdout.strip().split("|", 1)
                app = parts[0] if parts else "Unknown"
                windows = parts[1] if len(parts) > 1 else ""
                return {
                    "success": True,
                    "app": app,
                    "windows": [w.strip() for w in windows.split(",") if w.strip()],
                }
            return {"success": False, "error": result.stderr.strip()}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def screenshot(self, approval_id: str | None = None) -> dict:
        if approval_id:
            ok, reason = permissions.consume(approval_id, "computer", "screenshot", {})
            if not ok:
                return {"success": False, "error": reason}
        else:
            perm = permissions.check("computer", "screenshot", {})
            if perm.get("needs_approval"):
                return {
                    "success": False,
                    "needs_approval": True,
                    "approval_id": perm["approval_id"],
                    "error": perm["reason"],
                }
            if not perm["allowed"]:
                return {"success": False, "error": perm["reason"]}

        out = Path.home() / "JARVIS" / "logs" / "screenshot.png"
        try:
            subprocess.run(["screencapture", "-x", str(out)], check=True, timeout=10)
            # Verify the screenshot was captured
            if not out.exists() or out.stat().st_size < 100:
                return {"success": False, "error": "Screenshot capture failed: file missing or empty"}
            memory.log_action("computer", "screenshot", {"path": str(out), "size": out.stat().st_size})
            return {"success": True, "path": str(out), "size": out.stat().st_size, "verified": True}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def get_system_info(self) -> dict:
        try:
            uptime = subprocess.run(["uptime"], capture_output=True, text=True, timeout=5).stdout.strip()
            disk = subprocess.run(["df", "-h", "/"], capture_output=True, text=True, timeout=5).stdout
            mem = subprocess.run(
                ["vm_stat"], capture_output=True, text=True, timeout=5
            ).stdout[:500]
            return {"uptime": uptime, "disk": disk, "memory": mem}
        except Exception as e:
            return {"error": str(e)}

    async def get_status(self) -> dict:
        active_app = await self.get_active_app()
        sys_info = self.get_system_info()
        return {
            "active_app": active_app.get("app", "Unknown"),
            "system": sys_info,
            "approved_apps": sorted(APPROVED_APPS),
            "safe_dirs": [str(d) for d in sorted(SAFE_DIRS)],
        }


computer = ComputerControl()
