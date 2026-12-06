"""end_named.py -- ends ONLY the pids Chris named, and only if each is still the kind of process we expect (a stale pid may have been reused).
Usage: python end_named.py PID [PID ...]   Prints one line per pid. Children of a named pid are ended too (they are the stuck git helpers)."""
import sys, time
import psutil

EXPECT = ("scribe.py", "book_miner.py", "editions.py", "generate.py", "git", "git-remote-https", "git-remote-http")

for a in sys.argv[1:]:
    pid = int(a)
    try:
        p = psutil.Process(pid)
        name = p.name().lower()
        cmd = " ".join(p.cmdline()).lower()
    except psutil.NoSuchProcess:
        print(pid, "already gone")
        continue
    if not any(e in cmd or e in name for e in EXPECT):
        print(pid, "NOT ended: now %s (pid reused?)" % name)
        continue
    try:
        kids = p.children(recursive=True)
        p.terminate()
        for k in kids:
            k.terminate()
        gone, alive = psutil.wait_procs([p] + kids, timeout=10)
        print(pid, "ended" if p in gone else "still alive after 10 s", name)
    except Exception as e:
        print(pid, "error", type(e).__name__)
