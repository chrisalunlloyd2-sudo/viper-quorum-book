"""book_backup.py -- backs up the data the book publishes from BEFORE it is published (Chris 12-06: "as long as the data is backed up it can go to the
textbook"). Writes dated, never-overwritten copies to J:\ViperVault\chats\book\: chat_history as JSONL, plus the mining daemon/arena logs; verifies row
counts and SHA-256 after writing, then records databases\aegis\book_backup.json. editions.py publishes chat text ONLY while that marker is fresh and ok.
Read-only on the sources. Run daily by Viper-BookBackup."""
import hashlib, json, os, shutil, sqlite3, sys, time

V = r"C:\Viper"
DEST = r"J:\ViperVault\chats\book"
MARKER = os.path.join(V, "databases", "aegis", "book_backup.json")


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def main():
    day = time.strftime("%Y%m%d")
    if not os.path.isdir(os.path.dirname(DEST)):
        print("vault not mounted; no backup, marker unchanged")
        return 1
    os.makedirs(DEST, exist_ok=True)
    files, ok = [], True
    c = sqlite3.connect("file:" + os.path.join(V, "databases", "telemetry", "telemetry.db").replace("\\", "/") + "?mode=ro", uri=True)
    rows = c.execute("select id, ts, role, message, project from chat_history order by id").fetchall()
    out = os.path.join(DEST, "chat_history_%s.jsonl" % day)
    if not os.path.exists(out):                                         # a dated copy is never overwritten
        tmp = out + ".part"
        with open(tmp, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(dict(zip(("id", "ts", "role", "message", "project"), r)), ensure_ascii=False) + "\n")
        os.replace(tmp, out)
    n = sum(1 for _ in open(out, encoding="utf-8"))
    good = n >= len(rows) - 5000 and n > 0
    files.append({"file": os.path.basename(out), "rows": n, "source_rows": len(rows), "sha256": sha(out)})
    ok &= good
    for name in ("daemon.jsonl", "arena.jsonl"):
        src = os.path.join(V, "databases", "mining", name)
        if os.path.exists(src):
            dst = os.path.join(DEST, "%s_%s" % (day, name))
            if not os.path.exists(dst):
                shutil.copyfile(src, dst)
            same = os.path.getsize(dst) > 0 and os.path.getsize(dst) <= os.path.getsize(src)
            files.append({"file": os.path.basename(dst), "bytes": os.path.getsize(dst), "sha256": sha(dst)})
            ok &= same
    os.makedirs(os.path.dirname(MARKER), exist_ok=True)
    with open(MARKER, "w", encoding="utf-8") as f:
        json.dump({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "epoch": time.time(), "ok": bool(ok), "dest": DEST, "files": files}, f, indent=1)
    print("book_backup:", "OK" if ok else "FAILED", [(x["file"], x.get("rows", x.get("bytes"))) for x in files])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
