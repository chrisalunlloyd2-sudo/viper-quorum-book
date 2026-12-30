"""run_suite.py -- the book's full run: tests, edition build + schema check, scribe, optional publish; appends one row to runs.jsonl (shown in the
'runs' edition). Local only. Exit 0 = PASS."""
import json, os, subprocess, sys, time, types
HERE = os.path.dirname(os.path.abspath(__file__))
NOWIN = 0x08000000
TIMEOUT_S = float(os.environ.get("SUITE_TIMEOUT_S", "900"))


def _run(argv, **kw):
    """subprocess.run with a hard wall-clock cap so a wedged child can never wedge the parent.

    Evidence 2026-12-29: six run_suite.py processes plus their pytest children sat wedged for
    8-44 h each (pids 36408/69772/46096/89816/35540/80516 and kids) because the old bare
    subprocess.run had no timeout; the leaked load then starved the commit-gate pytest and
    every MSYS fork. Exit 124 mirrors coreutils timeout so callers keep one shape.
    """
    try:
        r = subprocess.run(argv, timeout=TIMEOUT_S, **kw)
        r.timed_out = False
        return r
    except subprocess.TimeoutExpired as e:
        out = e.stdout or ""
        if isinstance(out, bytes):
            out = out.decode("utf-8", "replace")
        return types.SimpleNamespace(returncode=124, stdout=out, stderr=f"timeout after {TIMEOUT_S:.0f}s", timed_out=True)


def main():
    """Main (function)."""
    t0 = time.time()
    p = _run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", os.path.join(HERE, "tests")], capture_output=True, text=True, creationflags=NOWIN, cwd=HERE)
    tail = (p.stdout.strip().splitlines() or [""])[-1]
    import re
    passed = int((re.search(r"(\d+) passed", tail) or [0, 0])[1]); failed = int((re.search(r"(\d+) failed", tail) or [0, 0])[1])
    sys.path.insert(0, HERE)
    import editions
    ids = editions.build_all()
    s = _run([sys.executable, os.path.join(HERE, "scribe.py")] + (["--publish"] if "--publish" in sys.argv else []), capture_output=True, text=True, creationflags=NOWIN)
    ok = p.returncode == 0 and s.returncode == 0
    row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "result": "PASS" if ok else "FAIL", "passed": passed, "failed": failed, "editions": len(ids), "secs": round(time.time() - t0, 1)}
    if getattr(p, "timed_out", False) or getattr(s, "timed_out", False):
        row["timeout_s"] = TIMEOUT_S
        row["timed_out"] = "pytest" if getattr(p, "timed_out", False) else "scribe"
    with open(os.path.join(HERE, "runs.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
    print(json.dumps(row), "|", tail)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
