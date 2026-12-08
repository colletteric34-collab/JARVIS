"""JARVIS File Monitor — watches directories for changes and emits events."""
from __future__ import annotations
import asyncio, hashlib, logging, os, time
from dataclasses import dataclass, field
from pathlib import Path

from backend.events.store import event_store, Event, EventSeverity

log = logging.getLogger("jarvis.file_monitor")

DEFAULT_POLL_INTERVAL = 30
MAX_FILES_PER_DIR = 1000


@dataclass
class FileState:
    path: str
    mtime: float
    size: int
    hash: str = ""


@dataclass
class WatchedDirectory:
    path: str
    patterns: list[str] = field(default_factory=lambda: ["*"])
    recursive: bool = False
    enabled: bool = True
    last_scan: float = 0


class FileMonitor:
    def __init__(self):
        self._watches: dict[str, WatchedDirectory] = {}
        self._file_states: dict[str, FileState] = {}
        self._running = False
        self._task: asyncio.Task | None = None
        self._poll_interval = DEFAULT_POLL_INTERVAL
        self._change_callbacks: list[callable] = []

    def add_watch(self, path: str, patterns: list[str] | None = None,
                  recursive: bool = False) -> bool:
        path = str(Path(path).resolve())
        if not os.path.isdir(path):
            log.warning(f"Cannot watch non-existent directory: {path}")
            return False
        self._watches[path] = WatchedDirectory(
            path=path,
            patterns=patterns or ["*"],
            recursive=recursive,
        )
        log.info(f"Watching: {path}")
        return True

    def remove_watch(self, path: str) -> bool:
        path = str(Path(path).resolve())
        if path in self._watches:
            del self._watches[path]
            keys_to_remove = [k for k in self._file_states if k.startswith(path)]
            for k in keys_to_remove:
                del self._file_states[k]
            return True
        return False

    def on_change(self, callback: callable):
        self._change_callbacks.append(callback)

    def _matches_patterns(self, filename: str, patterns: list[str]) -> bool:
        if "*" in patterns:
            return True
        import fnmatch
        return any(fnmatch.fnmatch(filename, p) for p in patterns)

    def _scan_directory(self, watch: WatchedDirectory) -> dict[str, FileState]:
        files: dict[str, FileState] = {}
        count = 0
        try:
            if watch.recursive:
                for root, dirs, filenames in os.walk(watch.path):
                    dirs[:] = [d for d in dirs if not d.startswith('.')]
                    for fname in filenames:
                        if count >= MAX_FILES_PER_DIR:
                            break
                        if self._matches_patterns(fname, watch.patterns):
                            fpath = os.path.join(root, fname)
                            try:
                                stat = os.stat(fpath)
                                files[fpath] = FileState(path=fpath, mtime=stat.st_mtime, size=stat.st_size)
                                count += 1
                            except OSError:
                                pass
            else:
                for fname in os.listdir(watch.path):
                    if count >= MAX_FILES_PER_DIR:
                        break
                    if self._matches_patterns(fname, watch.patterns):
                        fpath = os.path.join(watch.path, fname)
                        if os.path.isfile(fpath):
                            try:
                                stat = os.stat(fpath)
                                files[fpath] = FileState(path=fpath, mtime=stat.st_mtime, size=stat.st_size)
                                count += 1
                            except OSError:
                                pass
        except OSError as e:
            log.error(f"Error scanning {watch.path}: {e}")
        return files

    def scan(self) -> list[dict]:
        changes = []
        for watch in self._watches.values():
            if not watch.enabled:
                continue
            current = self._scan_directory(watch)
            prev_keys = {k for k in self._file_states if k.startswith(watch.path)}

            for fpath, state in current.items():
                old = self._file_states.get(fpath)
                if old is None:
                    if watch.last_scan > 0:
                        change = {"type": "created", "path": fpath, "size": state.size}
                        changes.append(change)
                        self._emit_change("created", fpath, state)
                elif old.mtime != state.mtime or old.size != state.size:
                    change = {"type": "modified", "path": fpath, "old_size": old.size, "new_size": state.size}
                    changes.append(change)
                    self._emit_change("modified", fpath, state)
                self._file_states[fpath] = state
                prev_keys.discard(fpath)

            for deleted_path in prev_keys:
                if deleted_path.startswith(watch.path):
                    change = {"type": "deleted", "path": deleted_path}
                    changes.append(change)
                    self._emit_change("deleted", deleted_path, None)
                    del self._file_states[deleted_path]

            watch.last_scan = time.time()

        for cb in self._change_callbacks:
            try:
                cb(changes)
            except Exception as e:
                log.error(f"Change callback error: {e}")

        return changes

    def _emit_change(self, change_type: str, path: str, state: FileState | None):
        severity = EventSeverity.INFO
        if change_type == "deleted":
            severity = EventSeverity.WARNING
        event_store.emit(Event(
            event_type=f"file.{change_type}",
            source="file_monitor",
            severity=severity,
            description=f"File {change_type}: {path}",
            details={
                "path": path,
                "change_type": change_type,
                "size": state.size if state else 0,
                "mtime": state.mtime if state else 0,
            },
        ))

    async def run(self):
        self._running = True
        log.info(f"File monitor started, watching {len(self._watches)} directories")
        # Initial scan to establish baseline (no events on first scan)
        for watch in self._watches.values():
            current = self._scan_directory(watch)
            for fpath, state in current.items():
                self._file_states[fpath] = state
            watch.last_scan = time.time()

        while self._running:
            await asyncio.sleep(self._poll_interval)
            try:
                self.scan()
            except Exception as e:
                log.error(f"File monitor scan error: {e}")

    def start(self):
        if not self._running and self._watches:
            self._task = asyncio.create_task(self.run())

    def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()
            self._task = None

    def get_status(self) -> dict:
        return {
            "running": self._running,
            "watches": {p: {"patterns": w.patterns, "recursive": w.recursive, "enabled": w.enabled, "last_scan": w.last_scan}
                       for p, w in self._watches.items()},
            "tracked_files": len(self._file_states),
            "poll_interval": self._poll_interval,
        }

    def get_watched_files(self, watch_path: str | None = None) -> list[dict]:
        files = []
        for fpath, state in self._file_states.items():
            if watch_path and not fpath.startswith(watch_path):
                continue
            files.append({"path": fpath, "mtime": state.mtime, "size": state.size})
        return files


file_monitor = FileMonitor()
