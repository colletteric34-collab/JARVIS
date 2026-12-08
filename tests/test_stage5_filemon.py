"""JARVIS V5.0 Stage 5 — Phase 6: File Monitor Tests"""
import sys, os, time, tempfile, shutil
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

print("=" * 60)
print("JARVIS V5.0 — STAGE 5 PHASE 6: FILE MONITOR TESTS")
print("=" * 60)

from backend.events.store import event_store, EventStore
from backend.watchdog.file_monitor import FileMonitor, FileState, WatchedDirectory, file_monitor as global_fm

# Setup
db = tempfile.NamedTemporaryFile(suffix=".db", delete=False); db_path = db.name; db.close()
event_store.init(db_path)
test_dir = tempfile.mkdtemp()

# ============================================================
print("\n[1] FileState & WatchedDirectory")

fs = FileState(path="/test/file.txt", mtime=1000.0, size=100)
test("FileState has path", fs.path == "/test/file.txt")
test("FileState has mtime", fs.mtime == 1000.0)

wd = WatchedDirectory(path="/test")
test("WatchedDirectory has path", wd.path == "/test")
test("Default patterns", wd.patterns == ["*"])
test("Default not recursive", not wd.recursive)
test("Default enabled", wd.enabled)

# ============================================================
print("\n[2] Add/Remove Watch")

fm = FileMonitor()
test("Add watch succeeds", fm.add_watch(test_dir))
test("Watch stored", test_dir in fm._watches or str(os.path.realpath(test_dir)) in fm._watches)
test("Add nonexistent fails", not fm.add_watch("/nonexistent/path/xyz"))

resolved = str(os.path.realpath(test_dir))
test("Remove watch succeeds", fm.remove_watch(test_dir))
test("Watch removed", resolved not in fm._watches)

# ============================================================
print("\n[3] Pattern Matching")

test("Wildcard matches all", fm._matches_patterns("test.py", ["*"]))
test("Specific pattern matches", fm._matches_patterns("test.py", ["*.py"]))
test("Pattern mismatch", not fm._matches_patterns("test.txt", ["*.py"]))
test("Multiple patterns", fm._matches_patterns("test.txt", ["*.py", "*.txt"]))

# ============================================================
print("\n[4] Directory Scan — Empty")

fm2 = FileMonitor()
fm2.add_watch(test_dir)
changes = fm2.scan()
test("No changes on empty dir", len(changes) == 0)

# ============================================================
print("\n[5] File Creation Detection")

# First scan establishes baseline
fm3 = FileMonitor()
fm3.add_watch(test_dir)
fm3.scan()  # baseline

# Create a file
test_file = os.path.join(test_dir, "new_file.txt")
with open(test_file, "w") as f:
    f.write("hello")

changes = fm3.scan()
test("Created file detected", len(changes) >= 1)
test("Change type is created", any(c["type"] == "created" for c in changes))
test("Correct path", any(test_file in c["path"] for c in changes))

# ============================================================
print("\n[6] File Modification Detection")

time.sleep(0.1)
with open(test_file, "w") as f:
    f.write("hello world updated")

changes = fm3.scan()
test("Modified file detected", len(changes) >= 1)
test("Change type is modified", any(c["type"] == "modified" for c in changes))

# ============================================================
print("\n[7] File Deletion Detection")

os.unlink(test_file)
changes = fm3.scan()
test("Deleted file detected", len(changes) >= 1)
test("Change type is deleted", any(c["type"] == "deleted" for c in changes))

# ============================================================
print("\n[8] Event Generation")

events = event_store.query(event_type="file.created")
test("Created events emitted", len(events) >= 1)

events_mod = event_store.query(event_type="file.modified")
test("Modified events emitted", len(events_mod) >= 1)

events_del = event_store.query(event_type="file.deleted")
test("Deleted events emitted", len(events_del) >= 1)

# ============================================================
print("\n[9] Recursive Watch")

sub_dir = os.path.join(test_dir, "subdir")
os.makedirs(sub_dir, exist_ok=True)

fm4 = FileMonitor()
fm4.add_watch(test_dir, recursive=True)
fm4.scan()  # baseline

sub_file = os.path.join(sub_dir, "nested.txt")
with open(sub_file, "w") as f:
    f.write("nested content")

changes = fm4.scan()
test("Recursive finds nested file", any(sub_file in c.get("path", "") for c in changes))

# ============================================================
print("\n[10] Pattern Filtering")

fm5 = FileMonitor()
fm5.add_watch(test_dir, patterns=["*.py"])
fm5.scan()  # baseline

py_file = os.path.join(test_dir, "script.py")
txt_file = os.path.join(test_dir, "notes.txt")
with open(py_file, "w") as f:
    f.write("print('hi')")
with open(txt_file, "w") as f:
    f.write("note")

changes = fm5.scan()
test("Pattern filter includes .py", any("script.py" in c.get("path", "") for c in changes))
test("Pattern filter excludes .txt", not any("notes.txt" in c.get("path", "") for c in changes))

# ============================================================
print("\n[11] Change Callbacks")

callback_changes = []
def capture_changes(changes):
    callback_changes.extend(changes)

fm6 = FileMonitor()
fm6.add_watch(test_dir)
fm6.on_change(capture_changes)
fm6.scan()  # baseline

cb_file = os.path.join(test_dir, "callback_test.txt")
with open(cb_file, "w") as f:
    f.write("callback")

fm6.scan()
test("Callback received changes", len(callback_changes) >= 1)

# ============================================================
print("\n[12] Status")

status = fm6.get_status()
test("Status has running", "running" in status)
test("Status has watches", "watches" in status)
test("Status has tracked_files", "tracked_files" in status)
test("Status has poll_interval", "poll_interval" in status)

# ============================================================
print("\n[13] Get Watched Files")

files = fm6.get_watched_files()
test("Tracked files returned", len(files) >= 1)
test("Files have path", all("path" in f for f in files))

# ============================================================
print("\n[14] Global Singleton")

test("Global file_monitor exists", global_fm is not None)
test("Is FileMonitor", isinstance(global_fm, FileMonitor))

# Cleanup
event_store.close()
os.unlink(db_path)
shutil.rmtree(test_dir)

# ============================================================
print(f"\n{'=' * 60}")
print(f"Results: {passed} passed, {failed} failed out of {passed + failed}")
if failed == 0:
    print("🎉 ALL STAGE 5 PHASE 6 FILE MONITOR TESTS PASSED")
else:
    print(f"⚠️  {failed} test(s) need attention")
print("=" * 60)
