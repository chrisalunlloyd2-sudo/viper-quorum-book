"""run_suite.py -- the book's full run: tests, edition build + schema check, scribe, optional publish; appends one row to runs.jsonl (shown in the
'runs' edition). Local only. Exit 0 = PASS."""
import json, os, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
NOWIN = 0x08000000


def main():
    t0 = time.time()
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", os.path.join(HERE, "tests")], capture_output=True, text=True, creationflags=NOWIN, cwd=HERE)
    tail = (p.stdout.strip().splitlines() or [""])[-1]
    import re
    passed = int((re.search(r"(\d+) passed", tail) or [0, 0])[1]); failed = int((re.search(r"(\d+) failed", tail) or [0, 0])[1])
    sys.path.insert(0, HERE)
    import editions
    ids = editions.build_all()
    s = subprocess.run([sys.executable, os.path.join(HERE, "scribe.py")] + (["--publish"] if "--publish" in sys.argv else []), capture_output=True, text=True, creationflags=NOWIN)
    ok = p.returncode == 0 and s.returncode == 0
    row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "result": "PASS" if ok else "FAIL", "passed": passed, "failed": failed, "editions": len(ids), "secs": round(time.time() - t0, 1)}
    with open(os.path.join(HERE, "runs.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
    print(json.dumps(row), "|", tail)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
