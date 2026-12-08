from __future__ import annotations
import logging, plistlib, subprocess
from pathlib import Path

from backend.config import cfg

log = logging.getLogger("jarvis.scheduler")

PLIST_LABEL = "com.jarvis.briefing"
PLIST_PATH = Path.home() / "Library" / "LaunchAgents" / f"{PLIST_LABEL}.plist"
BRIEFING_SCRIPT = cfg.base_dir / "scripts" / "send_briefing.py"


def create_briefing_script():
    """Create the standalone briefing sender script."""
    script_dir = cfg.base_dir / "scripts"
    script_dir.mkdir(exist_ok=True)
    script = script_dir / "send_briefing.py"
    script.write_text(f'''#!/usr/bin/env python3
"""Send JARVIS daily briefing via Telegram. Run by launchd."""
import asyncio, sys, os
sys.path.insert(0, "{cfg.base_dir}")
os.chdir("{cfg.base_dir}")

from dotenv import load_dotenv
load_dotenv("{cfg.base_dir / '.env'}")

async def main():
    from backend.config import cfg
    cfg.ensure_dirs()
    from backend.memory.store import memory
    memory.init()
    from backend.ai_router import ai
    ai.init()
    from backend.agents.manager import agent_manager
    agent_manager.init()
    from backend.automations.briefing import send_briefing_to_telegram
    await send_briefing_to_telegram()
    print("Briefing sent")
    memory.close()

asyncio.run(main())
''')
    script.chmod(0o755)
    return script


def install_launchd_job(hour: int = 8, minute: int = 0) -> bool:
    """Install a launchd job for daily briefing at the given time."""
    create_briefing_script()

    plist = {
        "Label": PLIST_LABEL,
        "ProgramArguments": [
            str(cfg.base_dir / ".venv" / "bin" / "python"),
            str(BRIEFING_SCRIPT),
        ],
        "StartCalendarInterval": {"Hour": hour, "Minute": minute},
        "StandardOutPath": str(cfg.base_dir / "logs" / "briefing.log"),
        "StandardErrorPath": str(cfg.base_dir / "logs" / "briefing-error.log"),
        "WorkingDirectory": str(cfg.base_dir),
        "EnvironmentVariables": {"PATH": "/usr/local/bin:/usr/bin:/bin:/opt/homebrew/bin"},
    }

    try:
        uninstall_launchd_job()
        PLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(PLIST_PATH, "wb") as f:
            plistlib.dump(plist, f)
        subprocess.run(["launchctl", "load", str(PLIST_PATH)], check=True, capture_output=True)
        log.info(f"Briefing scheduled daily at {hour:02d}:{minute:02d}")
        return True
    except Exception as e:
        log.error(f"Failed to install launchd job: {e}")
        return False


def uninstall_launchd_job() -> bool:
    """Remove the launchd briefing job."""
    try:
        if PLIST_PATH.exists():
            subprocess.run(["launchctl", "unload", str(PLIST_PATH)], capture_output=True)
            PLIST_PATH.unlink()
        return True
    except Exception as e:
        log.error(f"Failed to uninstall launchd job: {e}")
        return False


def is_installed() -> bool:
    return PLIST_PATH.exists()


def get_schedule() -> dict:
    if not PLIST_PATH.exists():
        return {"installed": False}
    try:
        with open(PLIST_PATH, "rb") as f:
            plist = plistlib.load(f)
        interval = plist.get("StartCalendarInterval", {})
        return {
            "installed": True,
            "hour": interval.get("Hour", 8),
            "minute": interval.get("Minute", 0),
        }
    except Exception:
        return {"installed": False}
