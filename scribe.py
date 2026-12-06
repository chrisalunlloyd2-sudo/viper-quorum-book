"""scribe.py -- the book's local editor. Models, bots and Chris drop JSON proposals in inbox/; the scribe validates them DETERMINISTICALLY
(no model decides what goes on the page), applies the good ones to docs/content.json, regenerates the data, scrubs, and (with --publish) commits and
pushes docs/ of THIS repo only. Rejected proposals are kept, with the reason, in inbox/rejected/. Nothing is deleted. No GitHub Actions.

Proposal shapes (one JSON file each):
  {"kind":"note","slot":"c2","author":"miner","text":"...","facts":"the facts the text was written from"}
  {"kind":"flow","id":"my_flow","author":"chris","flow":{"title":..,"summary":..,"nodes":[{id,label,kind,col,row,detail}],"edges":[{from,to,label}]}}
  {"kind":"remove_note","slot":"c2","index":0,"author":"chris"}       (moves the note to content.removed; never loses it)
"""
import json, os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
DOCS = os.path.join(HERE, "docs")
CONTENT = os.path.join(DOCS, "content.json")
INBOX = os.path.join(HERE, "inbox")
KINDS = {"start", "gate", "vote", "action", "stop", "store"}
ID_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
NODE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,24}$")
BAD_TEXT = re.compile(r"[<>]|javascript:|\bon\w+\s*=|C:\\Users\\|@[A-Za-z0-9.-]+\.[a-z]{2,}", re.I)
MAX_NODES, MAX_EDGES, MAX_NOTES_PER_SLOT = 40, 90, 12


def _text(s, n, what):
    if not isinstance(s, str) or not s.strip() or len(s) > n:
        raise ValueError("%s must be a non-empty string up to %d chars" % (what, n))
    if BAD_TEXT.search(s):
        raise ValueError("%s contains markup, a script hook, a home path or an email" % what)
    return s.strip()


def validate_flow(f):
    if not isinstance(f, dict):
        raise ValueError("flow must be an object")
    out = {"title": _text(f.get("title"), 80, "title"), "summary": _text(f.get("summary", "-"), 300, "summary"), "nodes": [], "edges": []}
    nodes = f.get("nodes")
    if not isinstance(nodes, list) or not 1 <= len(nodes) <= MAX_NODES:
        raise ValueError("nodes: 1..%d" % MAX_NODES)
    ids = set()
    for n in nodes:
        nid = n.get("id")
        if not isinstance(nid, str) or not NODE_ID_RE.match(nid) or nid in ids:
            raise ValueError("bad or duplicate node id %r" % (nid,))
        if n.get("kind") not in KINDS:
            raise ValueError("node %s: kind must be one of %s" % (nid, sorted(KINDS)))
        col, row = n.get("col"), n.get("row")
        if not (isinstance(col, int) and isinstance(row, int) and 0 <= col <= 9 and 0 <= row <= 7):
            raise ValueError("node %s: col 0..9 and row 0..7 integers" % nid)
        ids.add(nid)
        out["nodes"].append({"id": nid, "label": _text(n.get("label"), 70, "label"), "kind": n["kind"], "col": col, "row": row,
                             "detail": _text(n.get("detail", "-"), 400, "detail")})
    edges = f.get("edges", [])
    if not isinstance(edges, list) or len(edges) > MAX_EDGES:
        raise ValueError("edges: up to %d" % MAX_EDGES)
    for e in edges:
        if e.get("from") not in ids or e.get("to") not in ids:
            raise ValueError("edge %s->%s names a node that does not exist" % (e.get("from"), e.get("to")))
        ed = {"from": e["from"], "to": e["to"]}
        if e.get("label"):
            ed["label"] = _text(e["label"], 30, "edge label")
        out["edges"].append(ed)
    return out


def validate_note(p):
    slot = p.get("slot")
    if not isinstance(slot, str) or not ID_RE.match(slot):
        raise ValueError("slot must match [a-z0-9_-]{1,32}")
    text = _text(p.get("text"), 600, "text")
    author = _text(p.get("author", "unknown"), 24, "author")
    if author != "chris":                                           # grounding: a model may not invent a number
        facts = str(p.get("facts") or "")
        if not facts:
            raise ValueError("a model note must carry the facts it was written from")
        for num in re.findall(r"\d+(?:\.\d+)?", text):
            if num not in facts:
                raise ValueError("number %s is not in the facts the note was written from" % num)
    return slot, {"author": author, "text": text, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}


def _scrub(blob):
    try:
        sys.path.insert(0, r"C:\Viper\scripts")
        import scan_secrets
        hits = scan_secrets.scan_text(blob, "book")
        return [str(h)[:120] for h in (hits or [])]
    except Exception as e:
        return ["scrub unavailable: %s" % type(e).__name__]


def _move(path, sub, why=""):
    d = os.path.join(INBOX, sub)
    os.makedirs(d, exist_ok=True)
    dst = os.path.join(d, os.path.basename(path))
    if os.path.exists(dst):
        dst = os.path.join(d, "%d_%s" % (int(time.time()), os.path.basename(path)))
    os.replace(path, dst)
    if why:
        with open(dst + ".reason.txt", "w", encoding="utf-8") as f:
            f.write(why)


def apply_inbox():
    with open(CONTENT, encoding="utf-8") as f:
        c = json.load(f)
    c.setdefault("removed", [])
    done = rej = 0
    os.makedirs(INBOX, exist_ok=True)
    for name in sorted(os.listdir(INBOX)):
        p = os.path.join(INBOX, name)
        if not (os.path.isfile(p) and name.endswith(".json")):
            continue
        try:
            with open(p, encoding="utf-8") as f:
                prop = json.load(f)
            kind = prop.get("kind")
            if kind == "note":
                slot, note = validate_note(prop)
                lst = c["notes"].setdefault(slot, [])
                if any(n["text"] == note["text"] for n in lst):
                    raise ValueError("duplicate note")
                lst.append(note)
                if len(lst) > MAX_NOTES_PER_SLOT:                   # the oldest model note is retired into content.removed, not lost
                    for i, n in enumerate(lst):
                        if n["author"] not in ("seed", "chris"):
                            c["removed"].append({"slot": slot, **lst.pop(i)})
                            break
            elif kind == "flow":
                fid = prop.get("id")
                if not isinstance(fid, str) or not ID_RE.match(fid):
                    raise ValueError("flow id must match [a-z0-9_-]{1,32}")
                c["flows"][fid] = validate_flow(prop.get("flow"))
            elif kind == "remove_note":
                lst = c["notes"].get(prop.get("slot"), [])
                i = int(prop.get("index", -1))
                if not 0 <= i < len(lst):
                    raise ValueError("no such note")
                c["removed"].append({"slot": prop["slot"], **lst.pop(i)})
            else:
                raise ValueError("unknown kind %r" % kind)
            bad = _scrub(json.dumps(prop))
            if bad:
                raise ValueError("scrub: " + "; ".join(bad))
            _move(p, "applied")
            done += 1
        except Exception as e:
            _move(p, "rejected", "%s: %s" % (type(e).__name__, e))
            rej += 1
    tmp = CONTENT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(c, f, indent=1)
    os.replace(tmp, CONTENT)
    return done, rej


class _R:
    def __init__(self, rc, out):
        self.returncode, self.stdout, self.stderr = rc, out, out


def git(*a, limit_s=120):
    """git with a hard time limit. Output goes to a temp file, not a pipe (a hung git left its children holding the pipe and the run never ended:
    a push sat in git-remote-https for 55 minutes on 12-06). On timeout the git process and its children are ended and rc=124 is returned."""
    import tempfile, psutil
    with tempfile.TemporaryFile() as tf:
        p = subprocess.Popen(["git", "-C", HERE] + list(a), stdout=tf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=0x08000000,
                             env=dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never"))
        try:
            rc = p.wait(limit_s)
        except subprocess.TimeoutExpired:
            try:
                for c in psutil.Process(p.pid).children(recursive=True):
                    c.terminate()
            except Exception:
                pass
            p.terminate()
            return _R(124, "git %s timed out after %ds" % (a[0] if a else "", limit_s))
        tf.seek(0)
        return _R(rc, tf.read().decode("utf-8", "replace"))


def publish():
    blob = open(CONTENT, encoding="utf-8").read() + open(os.path.join(DOCS, "quorum-data.json"), encoding="utf-8").read()
    edir = os.path.join(DOCS, "editions")
    for n in sorted(os.listdir(edir)) if os.path.isdir(edir) else []:
        blob += open(os.path.join(edir, n), encoding="utf-8").read()
    bad = _scrub(blob)
    if bad:
        print("PUBLISH BLOCKED by scrub:", bad[:3])
        return 1
    if git("remote", "get-url", "origin").returncode != 0:
        print("no origin yet; nothing to push")
        return 0
    git("add", "docs")
    if not git("status", "--porcelain", "docs").stdout.strip():
        return 0
    git("-c", "user.name=viper", "-c", "user.email=viper@localhost", "commit", "-q", "-m", "book: live update " + time.strftime("%Y-%m-%dT%H:%M"))
    r = git("push", "origin", "HEAD:refs/heads/live")
    print("pushed" if r.returncode == 0 else "push failed: " + r.stderr[-200:])
    return r.returncode


LOCK = os.path.join(HERE, "scribe.lock")


def _already_running():
    """One scribe at a time (12-06: the scheduler's limit ends the console, not its children, so runs piled up under RAM pressure).
    A lock whose pid is dead or older than 15 min is stale. Overwrites only its own lock file."""
    try:
        import psutil
        d = json.load(open(LOCK, encoding="utf-8"))
        if psutil.pid_exists(d["pid"]) and time.time() - d["ts"] < 900 and d["pid"] != os.getpid():
            return True
    except Exception:
        pass
    with open(LOCK, "w", encoding="utf-8") as f:
        json.dump({"pid": os.getpid(), "ts": time.time()}, f)
    return False


def _step(path, limit_s):
    """Run one of the book's OWN scripts. Past `limit_s` end it and the children IT started: subprocess.run's timeout leaves grandchildren
    holding the pipes, which is how runs piled up on 12-06."""
    import psutil
    p = subprocess.Popen([sys.executable, path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, creationflags=0x08000000)
    try:
        p.wait(limit_s)
    except subprocess.TimeoutExpired:
        try:
            for c in psutil.Process(p.pid).children(recursive=True):
                c.terminate()
        except Exception:
            pass
        p.terminate()
        print("scribe: %s exceeded %d s and was ended with its children; the run continues with the previous data" % (os.path.basename(path), limit_s))


def main():
    if _already_running():
        print("scribe: another run is in progress; skipping")
        return 0
    done, rej = apply_inbox()
    for script in ("generate.py", "editions.py"):
        _step(os.path.join(HERE, script), 240)
    print("scribe: applied %d, rejected %d" % (done, rej))
    return publish() if "--publish" in sys.argv else 0


if __name__ == "__main__":
    sys.exit(main())
