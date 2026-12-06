"""editions.py -- the book's editions: six live views of the box built from the same read-only state, one JSON file each in docs/editions/.
Schema (validated by validate_edition, used by the test suite and the scribe): {"id","title","summary","generated","blocks":[...]} where a block is
 {"type":"stat","label","value","tone"?}  {"type":"table","title","cols":[..],"rows":[[..]]}  {"type":"spark","label","values":[numbers],"unit"?}
 {"type":"text","text"}   tone is one of good|warn|bad|info.   Everything is plain data: the page escapes it, nothing here is HTML.
Editions: tasks, github, hero, mining, ram, runs, chats (behind a verified backup + scrub), mined (what the mining loop produced). No model calls, no GitHub Actions; gh and git are only ever READ."""
import csv, io, json, os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
V = os.environ.get("VIPER_HOME", r"C:\Viper")
OUT = os.path.join(HERE, "docs", "editions")
NOWIN = 0x08000000 if os.name == "nt" else 0
TONES = {"good", "warn", "bad", "info"}
REPOS = [("chrisalunlloyd2-sudo/viper-scripts", None), ("chrisalunlloyd2-sudo/ArchivalMoe", None), ("chrisalunlloyd2-sudo/ViperCli", None),
         ("chrisalunlloyd2-sudo/viper-quorum-book", None)]


def _run(cmd, timeout=25, cwd=None):
    # Output goes to a temp FILE, not a pipe: subprocess.run's timeout waits for grandchildren holding a pipe open, which hung whole runs on 12-06.
    import tempfile
    try:
        with tempfile.TemporaryFile() as tf:
            p = subprocess.Popen(cmd, stdout=tf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=NOWIN, cwd=cwd)
            try:
                rc = p.wait(timeout)
            except subprocess.TimeoutExpired:
                try:
                    import psutil
                    for c in psutil.Process(p.pid).children(recursive=True):
                        c.terminate()
                except Exception:
                    pass
                p.terminate()
                return 1, "timed out after %ss" % timeout
            tf.seek(0)
            return rc, tf.read().decode("utf-8", "replace")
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
def _prs(repo):
    rc, out = _run(["gh", "pr", "list", "--repo", repo, "--state", "all", "--limit", "5", "--json", "number,title,state,updatedAt"], 25)
    try:
        return repo, (json.loads(out) if rc == 0 else None)
    except Exception:
        return repo, None


def ed_github():
    from concurrent.futures import ThreadPoolExecutor
    blocks, rows, openprs = [], [], 0
    with ThreadPoolExecutor(max_workers=4) as ex:                       # the four gh calls are network-bound: run them together
        results = list(ex.map(_prs, [r for r, _ in REPOS])) if REPOS else []
    for repo, prs in results:
        if prs is None:
            rows.append([repo.split("/")[1], "-", "unreadable", "gh did not answer", ""])
            continue
        for p in prs:
            openprs += p["state"] == "OPEN"
            rows.append([repo.split("/")[1], "#%s" % p["number"], p["state"], p["title"][:70], p["updatedAt"][:16]])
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


# ---------------------------------------------------------------- 7. chats (text only while a fresh verified backup exists)
CHAT_TEXT_MAX_AGE_S = 26 * 3600
BAD = re.compile(r"[<>]|C:\\Users\\|@[A-Za-z0-9.-]+\.[a-z]{2,}|\b(password|passwd|token|secret|api[_-]?key)\b", re.I)


def _backup_ok():
    try:
        m = json.load(open(os.path.join(V, "databases", "aegis", "book_backup.json"), encoding="utf-8"))
        return bool(m.get("ok")) and time.time() - float(m.get("epoch", 0)) < CHAT_TEXT_MAX_AGE_S
    except Exception:
        return False


def _text_switch():
    try:
        return bool(json.load(open(os.path.join(V, "config", "book_chats.json"), encoding="utf-8")).get("text", True))
    except Exception:
        return True


def ed_chats():
    import sqlite3
    c = sqlite3.connect("file:" + os.path.join(V, "databases", "telemetry", "telemetry.db").replace("\\", "/") + "?mode=ro", uri=True)
    per = c.execute("select substr(ts,1,10), count(*) from chat_history group by 1 order by 1 desc limit 14").fetchall()[::-1]
    blocks = [stat("turns in the last 24 h", c.execute("select count(*) from chat_history where ts >= ?", (time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - 86400)),)).fetchone()[0], "info"),
              stat("turns recorded, all time", c.execute("select count(*) from chat_history").fetchone()[0], "info"),
              spark("turns per day, last 14 days", [n for _, n in per] or [0])]
    ok, sw = _backup_ok(), _text_switch()
    blocks.append(stat("text digest", "on" if (ok and sw) else ("off: switch" if ok else "off: no fresh verified backup"), "good" if (ok and sw) else "warn"))
    if ok and sw:
        rows, withheld = [], 0
        q = ("select max(ts), role, message, count(*) from (select ts, role, message from chat_history order by id desc limit 3000) "
             "group by role, message order by max(ts) desc limit 60")
        for ts, role, msg, n in c.execute(q):
            m = " ".join(str(msg or "").split())[:160]
            hit = bool(BAD.search(m))
            try:
                sys.path.insert(0, os.path.join(V, "scripts"))
                import scan_secrets
                hit = hit or bool(scan_secrets.scan_text(m, "chat"))
            except Exception:
                hit = True                                              # no scrubber, no text
            if hit or not m:
                withheld += 1
                continue
            rows.append([ts[:16], role, m, n])
        rows = [[r[0], r[1], r[2] + (" (x%d)" % r[3] if r[3] > 1 else "")] for r in rows]
        blocks.append(table("Latest turns (scrubbed, cut to 160 characters; %d withheld by the scrub)" % withheld, ["when (UTC)", "role", "text"], rows[:20]))
    blocks.append(text("Chat text appears here only while config\\book_chats.json allows it AND the chat log was backed up and verified within the last 26 hours (book_backup.py)."))
    return _edition("chats", "Local chats", "Activity of the local chat surface; text is shown only behind a verified backup and a scrub.", blocks)


# ---------------------------------------------------------------- 8. what the mining loop produced
def ed_mined():
    rows, lanes, secs = [], {}, []
    try:
        lines = open(os.path.join(V, "databases", "mining", "daemon.jsonl"), encoding="utf-8", errors="replace").readlines()[-400:]
    except Exception:
        lines = []
    for l in lines:
        try:
            r = json.loads(l)
        except Exception:
            continue
        lanes[r.get("best_lane", "?")] = lanes.get(r.get("best_lane", "?"), 0) + 1
        secs.append(float(r.get("secs") or 0))
    for l in lines[-15:][::-1]:
        try:
            r = json.loads(l)
            rows.append([str(r.get("task", ""))[:90], r.get("best_lane"), r.get("best_tier"), r.get("promoted"), r.get("secs")])
        except Exception:
            pass
    return _edition("mined", "What mining produced", "The last 400 mining runs: which lane won, how long it took, what was promoted.", [
        stat("runs sampled", len(secs), "info"), stat("promoted", sum(1 for l in lines if '"promoted": true' in l), "info"),
        spark("seconds per run", secs[-120:] or [0], "s"), table("Winning lane", ["lane", "runs"], [[k, v] for k, v in sorted(lanes.items())]),
        table("Latest runs", ["task", "lane", "tier", "promoted", "secs"], rows or [["-", "-", "-", "-", "-"]])])


# ---------------------------------------------------------------- 9. the process boards (spawn side and end side)
def ed_boards():
    def j(rel):
        try:
            with open(os.path.join(V, "databases", "aegis", rel), encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    pw, kb, pww, kbw = j("proc_watch.json"), j("kill_board.json"), j("proc_watch_weights.json"), j("kill_board_weights.json")
    live = set()
    try:
        import psutil
        for p in psutil.process_iter(["name", "cmdline"]):
            try:
                for a in (p.info["cmdline"] or [])[1:]:
                    if a.lower().endswith(".py"):
                        live.add(os.path.basename(a.strip('"')))
            except Exception:
                continue
    except Exception:
        pass
    roster = sorted(pw.get("roster", {}))
    log = []
    try:
        log = [l.strip()[:140] for l in open(os.path.join(V, "logs", "proc_watch.log"), encoding="utf-8", errors="replace").readlines()[-12:]][::-1]
    except Exception:
        pass
    kr = kb.get("rows", [])
    return _edition("boards", "Process boards", "The quorum watches long-running processes: it spawns a missing one on its own, and lists ones up for ending (detect-only; a person names the pid).", [
        stat("roster", len(roster), "info"), stat("running", sum(1 for s in roster if s in live), "good"),
        stat("missing", sum(1 for s in roster if s not in live), "warn" if any(s not in live for s in roster) else "good"),
        stat("spawns in last hour", len(pw.get("spawns", [])), "info"), stat("up for ending", sum(1 for r in kr if r.get("verdict") != "leave"), "info"),
        table("Roster (spawn side)", ["script", "running"], [[s, "yes" if s in live else "MISSING"] for s in roster] or [["-", "-"]]),
        table("Spawn weights (Hebbian)", ["voter", "weight"], [[k, round(v, 2)] for k, v in sorted(pww.items())] or [["-", "-"]]),
        table("Kill board (end side, detect-only)", ["kind", "age s", "score", "verdict"], [[r["kind"], r["age_s"], r["score"], r["verdict"]] for r in kr[:15]] or [["nothing of the book is up for ending", "-", "-", "-"]]),
        table("Kill weights (trained by named pids)", ["voter", "weight"], [[k, round(v, 2)] for k, v in sorted(kbw.items())] or [["-", "-"]]),
        table("Recent watch log", ["line"], [[l] for l in log] or [["-"]])])


ALL = (ed_tasks, ed_github, ed_hero, ed_mining, ed_ram, ed_runs, ed_chats, ed_mined, ed_boards)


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
