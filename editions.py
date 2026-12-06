"""editions.py -- the book's editions: six live views of the box built from the same read-only state, one JSON file each in docs/editions/.
Schema (validated by validate_edition, used by the test suite and the scribe): {"id","title","summary","generated","blocks":[...]} where a block is
 {"type":"stat","label","value","tone"?}  {"type":"table","title","cols":[..],"rows":[[..]]}  {"type":"spark","label","values":[numbers],"unit"?}
 {"type":"text","text"}   tone is one of good|warn|bad|info.   Everything is plain data: the page escapes it, nothing here is HTML.
Editions: tasks (scheduled tasks), github (PRs + branches), hero (training gate + batches), mining (arena, miner, notes), ram (free-RAM trend + gates),
runs (the suite's own history). No model calls, no GitHub Actions; gh and git are only ever READ."""
import csv, io, json, os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
V = os.environ.get("VIPER_HOME", r"C:\Viper")
OUT = os.path.join(HERE, "docs", "editions")
NOWIN = 0x08000000 if os.name == "nt" else 0
TONES = {"good", "warn", "bad", "info"}
REPOS = [("chrisalunlloyd2-sudo/viper-scripts", None), ("chrisalunlloyd2-sudo/ArchivalMoe", None), ("chrisalunlloyd2-sudo/ViperCli", None),
         ("chrisalunlloyd2-sudo/viper-quorum-book", None)]


def _run(cmd, timeout=25, cwd=None):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=NOWIN, cwd=cwd, encoding="utf-8", errors="replace")
        return p.returncode, p.stdout
    except Exception as e:
        return 1, str(e)


def stat(label, value, tone=None):
    b = {"type": "stat", "label": label, "value": str(value)}
    if tone:
        b["tone"] = tone
    return b


def table(title, cols, rows):
    return {"type": "table", "title": title, "cols": cols, "rows": [[str(c) for c in r] for r in rows][:200]}


def spark(label, values, unit=""):
    return {"type": "spark", "label": label, "values": [float(v) for v in values][-288:], "unit": unit}


def text(t):
    return {"type": "text", "text": t}


def validate_edition(e):
    """Raises ValueError. Used by the suite and before any edition is written."""
    if not isinstance(e, dict) or not re.match(r"^[a-z0-9_-]{1,24}$", str(e.get("id", ""))):
        raise ValueError("edition id")
    for k in ("title", "summary", "generated"):
        if not isinstance(e.get(k), str) or not e[k]:
            raise ValueError("edition %s" % k)
    if not isinstance(e.get("blocks"), list) or not 1 <= len(e["blocks"]) <= 40:
        raise ValueError("blocks 1..40")
    for b in e["blocks"]:
        t = b.get("type")
        if t == "stat":
            ok = isinstance(b.get("label"), str) and isinstance(b.get("value"), str) and b.get("tone", "info") in TONES
        elif t == "table":
            ok = isinstance(b.get("cols"), list) and isinstance(b.get("rows"), list) and all(isinstance(r, list) and len(r) == len(b["cols"]) for r in b["rows"])
        elif t == "spark":
            ok = isinstance(b.get("values"), list) and all(isinstance(v, (int, float)) for v in b["values"])
        elif t == "text":
            ok = isinstance(b.get("text"), str)
        else:
            ok = False
        if not ok:
            raise ValueError("bad block %r" % (t,))
    return True


def _edition(eid, title, summary, blocks):
    e = {"id": eid, "title": title, "summary": summary, "generated": time.strftime("%Y-%m-%dT%H:%M:%S"), "blocks": blocks}
    validate_edition(e)
    return e


# ---------------------------------------------------------------- 1. scheduled tasks
def ed_tasks():
    rc, out = _run(["schtasks", "/query", "/fo", "csv", "/v", "/tn", "\\Viper\\"], 40)
    rows, bad, total = [], 0, 0
    if rc == 0:
        seen = set()
        for r in csv.DictReader(io.StringIO(out)):
            name = (r.get("TaskName") or "").strip()
            if not name.startswith("\\Viper\\") or name in seen:
                continue
            seen.add(name)
            total += 1
            res = (r.get("Last Result") or "").strip()
            failing = res not in ("0", "267009", "267011", "267014")
            bad += failing
            gh = bool(re.search(r"git|gist|gh |copilot|GW-WATCH|push|repo", name + " " + (r.get("Task To Run") or ""), re.I))
            rows.append([name[7:], r.get("Status", ""), res, (r.get("Last Run Time") or "")[:19], (r.get("Next Run Time") or "")[:19], "github" if gh else ""])
    rows.sort(key=lambda r: (r[5] != "github", r[0]))
    return _edition("tasks", "Scheduled tasks", "Every task under \\Viper\\: state, last result, next run. GitHub-related ones first.", [
        stat("tasks", total, "info"), stat("last result not clean", bad, "good" if bad == 0 else "warn"),
        table("All tasks", ["task", "status", "last result", "last run", "next run", "kind"], rows)])


# ---------------------------------------------------------------- 2. github
def ed_github():
    blocks, rows, openprs = [], [], 0
    for repo, _ in REPOS:
        rc, out = _run(["gh", "pr", "list", "--repo", repo, "--state", "all", "--limit", "5", "--json", "number,title,state,updatedAt"], 25)
        try:
            for p in json.loads(out) if rc == 0 else []:
                openprs += p["state"] == "OPEN"
                rows.append([repo.split("/")[1], "#%s" % p["number"], p["state"], p["title"][:70], p["updatedAt"][:16]])
        except Exception:
            rows.append([repo.split("/")[1], "-", "unreadable", "gh did not answer", ""])
    brows = []
    for repo, br in (("viper-scripts", "backup-2026-12-04"),):
        rc, out = _run(["git", "-C", os.path.join(V, "scripts"), "rev-list", "--left-right", "--count", "HEAD...origin/" + br], 20)
        brows.append([repo, br, out.strip().replace("\t", " ahead/behind ") if rc == 0 else "unknown"])
    blocks += [stat("open pull requests", openprs, "info"), table("Recent pull requests", ["repo", "pr", "state", "title", "updated"], rows),
               table("Backup branch vs local", ["repo", "branch", "local ahead / behind"], brows),
               text("Reads only. Pushes to main are never done by the book; backup branches only, by hand.")]
    return _edition("github", "GitHub", "Pull requests and the backup branch across the main repos.", blocks)


# ---------------------------------------------------------------- 3. hero
def ed_hero():
    st = {}
    try:
        st = json.load(open(os.path.join(V, "databases", "aegis", "hero_ramgate.json"), encoding="utf-8"))
    except Exception:
        pass
    out = os.path.join(V, "logs", "hero_batch_gated.out")
    done = []
    try:
        done = [l.strip() for l in open(out, encoding="utf-8", errors="replace") if l.startswith("[gated] done")][-5:]
    except Exception:
        pass
    log = []
    try:
        log = [l.rstrip() for l in open(os.path.join(V, "logs", "hero_ramgate.log"), encoding="utf-8", errors="replace").readlines()[-8:]]
    except Exception:
        pass
    cfg = {}
    try:
        cfg = json.load(open(os.path.join(V, "config", "hero_dtype.json"), encoding="utf-8"))
    except Exception:
        pass
    return _edition("hero", "Hero training", "The RAM gate, the detached batches and what hero decided about its own adapter.", [
        stat("dtype", cfg.get("dtype", "fp32 (default)"), "info"), stat("last launch", st.get("last_launch", "never"), "info"),
        stat("free at launch (MB)", st.get("last_free", "-"), "info"), table("Recent batches", ["result line"], [[d[:300]] for d in done] or [["none yet"]]),
        table("Gate log", ["line"], [[l[:200]] for l in log] or [["empty"]]),
        text("Hero refuses to promote an adapter whose loss slope is worse than +0.002; a refused batch is a correct outcome, not a failure.")])


# ---------------------------------------------------------------- 4. mining
def _count(p):
    try:
        return sum(1 for _ in open(p, encoding="utf-8", errors="replace"))
    except Exception:
        return 0


def ed_mining():
    inbox = os.path.join(HERE, "inbox")
    applied = len([f for f in os.listdir(os.path.join(inbox, "applied"))]) if os.path.isdir(os.path.join(inbox, "applied")) else 0
    rejected = len([f for f in os.listdir(os.path.join(inbox, "rejected")) if f.endswith(".json")]) if os.path.isdir(os.path.join(inbox, "rejected")) else 0
    pending = len([f for f in os.listdir(inbox) if f.endswith(".json")]) if os.path.isdir(inbox) else 0
    try:
        notes = json.load(open(os.path.join(HERE, "docs", "content.json"), encoding="utf-8")).get("notes", {})
    except Exception:
        notes = {}
    bymine = sum(1 for l in notes.values() for n in l if n.get("author") == "miner")
    return _edition("mining", "Mining and the scribe", "Local models writing for the book, and what the deterministic scribe did with it.", [
        stat("arena rows", _count(os.path.join(V, "databases", "mining", "arena.jsonl")), "info"),
        stat("mining daemon rows", _count(os.path.join(V, "databases", "mining", "daemon.jsonl")), "info"),
        stat("proposals waiting", pending, "info"), stat("applied", applied, "good"), stat("rejected", rejected, "warn" if rejected else "good"),
        stat("notes written by the mining pair", bymine, "info"),
        text("A model note is accepted only when every number in it appears in the facts it was written from.")])


# ---------------------------------------------------------------- 5. ram
def ed_ram():
    free = total = None
    try:
        import psutil
        m = psutil.virtual_memory()
        free, total = int(m.available / 1048576), int(m.total / 1048576)
    except Exception:
        pass
    hist_p = os.path.join(HERE, "docs", "editions", "ram_history.jsonl")
    hist = []
    try:
        hist = [json.loads(l) for l in open(hist_p, encoding="utf-8")][-288:]
    except Exception:
        pass
    if free is not None:
        hist.append({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "free": free})
        os.makedirs(os.path.dirname(hist_p), exist_ok=True)
        with open(hist_p, "w", encoding="utf-8") as f:
            f.write("\n".join(json.dumps(h) for h in hist[-288:]) + "\n")
    vals = [h["free"] for h in hist] or [0]
    def tone(need):
        return "good" if (free or 0) >= need else "bad"
    return _edition("ram", "Free RAM and the gates", "The one number most gates read, over the last day, with every threshold beside it.", [
        stat("free now (MB)", free, tone(2200)), stat("total (MB)", total, "info"),
        spark("free RAM, 10-minute samples", vals, "MB"),
        table("Gates", ["gate", "needs free MB", "state now"], [["hero batch", 2450, "open" if (free or 0) >= 2450 else "shut"],
              ["rolling restarts", 2200, "open" if (free or 0) >= 2200 else "shut"], ["book miner", 2000, "open" if (free or 0) >= 2000 else "shut"],
              ["hive tier-3 cells (15% of RAM)", int(0.15 * (total or 0)), "open" if (free or 0) >= 0.15 * (total or 0) else "shed"]])])


# ---------------------------------------------------------------- 6. runs
def ed_runs():
    rows = []
    try:
        rows = [json.loads(l) for l in open(os.path.join(HERE, "runs.jsonl"), encoding="utf-8")][-30:]
    except Exception:
        pass
    last = rows[-1] if rows else {}
    return _edition("runs", "Runs of the book's own suite", "Every run of run_suite.py: tests, edition schema checks, scribe, publish.", [
        stat("last run", last.get("ts", "never"), "info"), stat("last result", last.get("result", "-"), "good" if last.get("result") == "PASS" else "warn"),
        spark("tests passed per run", [r.get("passed", 0) for r in rows] or [0]),
        table("Recent runs", ["when", "result", "passed", "failed", "editions", "secs"], [[r.get("ts"), r.get("result"), r.get("passed"), r.get("failed"), r.get("editions"), r.get("secs")] for r in rows[::-1]] or [["-", "-", "-", "-", "-", "-"]])])


ALL = (ed_tasks, ed_github, ed_hero, ed_mining, ed_ram, ed_runs)


def build_all():
    os.makedirs(OUT, exist_ok=True)
    made = []
    for fn in ALL:
        try:
            e = fn()
        except Exception as ex:
            e = _edition(fn.__name__[3:], fn.__name__[3:], "edition failed to build", [text("build error: %s" % type(ex).__name__)])
        tmp = os.path.join(OUT, e["id"] + ".json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(e, f, indent=1)
        os.replace(tmp, os.path.join(OUT, e["id"] + ".json"))
        made.append(e["id"])
    with open(os.path.join(OUT, "index.json"), "w", encoding="utf-8") as f:
        json.dump({"generated": time.strftime("%Y-%m-%dT%H:%M:%S"), "editions": [{"id": i} for i in made]}, f)
    return made


if __name__ == "__main__":
    print(build_all())
