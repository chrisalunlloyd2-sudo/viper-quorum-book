"""book_miner.py -- the mining pair writes the book's notes (12-06). Local only: the proposer and critic are the same local models mining_pair uses,
every turn goes through the cellular mic at tier 3 (so it waits for the house), and RAM is checked first. A model never touches the page: it writes
a short note FROM FACTS into inbox/, and scribe.py accepts it only if every number in it appears in those facts. One note per run.
Run by Viper-BookMiner (hourly). No GitHub Actions."""
import json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, r"C:\Viper\scripts")
MIN_FREE_MB = 2000


def facts_pool():
    """(slot, facts_text) candidates drawn from the generated data; the oldest-noted slot first."""
    with open(os.path.join(HERE, "docs", "quorum-data.json"), encoding="utf-8") as f:
        d = json.load(f)
    s = (d.get("hebbian", {}).get("status") or {})
    out = []
    for k in ("context", "timeouts"):
        x = s.get(k)
        if x:
            out.append(("c2", "%s quorum: %d observations, under-sized %.1f%%, may_apply=%s, why: %s" % (k, x["n"], x["under_rate"] * 100, x["may_apply"], x["why"])))
    m = d.get("mic_shadow", {})
    out.append(("c3", "mic quorum shadow: %s contested grants, agreement %s" % (m.get("decisions"), m.get("agree"))))
    L = d.get("ledger", {})
    out.append(("c6", "%s open to-dos, typical call %s s, projected busy %s h, pressure %s" % (L.get("open_todos"), L.get("typical_call_s"), L.get("projected_busy_h_single_lane"), L.get("pressure"))))
    g = d.get("gates", {})
    out.append(("c4", "free RAM %s MB; hero gate %s MB; restart gate %s MB; hive tier ceiling %s" % (d.get("free_mb"), g.get("hero_ramgate", {}).get("gate_mb"), g.get("restart_queue", {}).get("gate_mb"), g.get("hive", {}).get("tier_ceiling"))))
    ed = os.path.join(HERE, "docs", "editions")                      # diversify: one fact line per edition, each filed under that edition's tag
    for eid in ("tasks", "github", "hero", "mining", "ram", "runs", "chats", "mined", "boards"):
        try:
            with open(os.path.join(ed, eid + ".json"), encoding="utf-8") as f:
                e = json.load(f)
            st = "; ".join("%s %s" % (b["label"], b["value"]) for b in e["blocks"] if b["type"] == "stat")
            if st:
                out.append((eid, "%s edition: %s" % (e["title"], st)))
        except Exception:
            continue
    return out


def main():
    try:
        import psutil
        if psutil.virtual_memory().available / 1048576 < MIN_FREE_MB:
            print("book_miner: free RAM below %d MB, skipping" % MIN_FREE_MB)
            return 0
    except Exception:
        pass
    import mining_pair as mp
    with open(os.path.join(HERE, "docs", "content.json"), encoding="utf-8") as f:
        notes = json.load(f).get("notes", {})
    pool = facts_pool()
    pool.sort(key=lambda sf: max([n.get("ts", "") for n in notes.get(sf[0], [])] or [""]))
    slot, facts = pool[0]
    sysmsg = ("You write ONE plain sentence (max 40 words) that explains what the FACTS mean for someone reading a status page. "
              "Use only the numbers in the FACTS. No markup, no quotes, no advice you cannot back from the facts.")
    draft, secs, err = mp.ask(mp.PROPOSER, sysmsg, "FACTS: " + facts + "\nSENTENCE:")
    if not draft:
        print("book_miner: proposer failed:", err)
        return 0
    draft = draft.strip().splitlines()[0].strip().strip('"')
    verdict, _, err = mp.ask(mp.CRITIC, "Answer only YES or NO.",
                             "FACTS: %s\nSENTENCE: %s\nDoes the sentence say only things the facts support, with no invented numbers?" % (facts, draft))
    if not verdict or not verdict.strip().upper().startswith("YES"):
        print("book_miner: critic refused:", (verdict or err or "")[:60])
        return 0
    prop = {"kind": "note", "slot": slot, "author": "miner", "text": draft[:600], "facts": facts}
    os.makedirs(os.path.join(HERE, "inbox"), exist_ok=True)
    path = os.path.join(HERE, "inbox", "miner_%d.json" % int(time.time()))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(prop, f)
    print("book_miner: proposed for %s in %.0fs" % (slot, secs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
