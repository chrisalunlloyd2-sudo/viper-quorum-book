"""generate.py -- builds docs/quorum-data.json for the live Quorum textbook from the box's own state (read-only; no model calls).
Everything is derived from files the system already writes: Hebbian state, mic quorum shadow log, gate states, hive heartbeat, telemetry.db hive_cells,
the BDI contract board. No secrets, no personal data, no chat text. Run by the Viper-QuorumBook task every 10 min. Safe to run by hand."""
import json, os, sqlite3, sys, time, statistics

V = os.environ.get("VIPER_HOME", r"C:\Viper")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "quorum-data.json")
sys.path.insert(0, os.path.join(V, "scripts"))


def jload(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def tail(p, n=12):
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            return [l.rstrip() for l in f.readlines()[-n:]]
    except Exception:
        return []


def free_mb():
    try:
        import psutil
        return int(psutil.virtual_memory().available / 1048576), int(psutil.virtual_memory().total / 1048576)
    except Exception:
        return None, None


def hebbian():
    try:
        import hebbian_context as hc
        s = hc.status()
        d = hc._load()
        tm = d.get("timeouts", {"tasks": {}})
        proj = {}
        for t, v in tm.get("tasks", {}).items():
            secs = sorted(v.get("secs") or [])
            if secs:
                proj[t] = {"p80_s": secs[int(0.8 * (len(secs) - 1))], "max_s": secs[-1], "n": len(secs)}
        return {"status": s, "projected": proj}
    except Exception as e:
        return {"error": type(e).__name__}


def mic_shadow():
    rows = []
    for l in tail(os.path.join(V, "databases", "aegis", "mic_quorum_shadow.jsonl"), 2000):
        try:
            rows.append(json.loads(l))
        except Exception:
            pass
    if not rows:
        return {"decisions": 0, "agree": None, "recent_disagreements": [], "note": "no contested grants logged yet (shadow fills as processes restart)"}
    dis = [r for r in rows if not r.get("agree")]
    return {"decisions": len(rows), "agree": round(1 - len(dis) / len(rows), 3), "recent_disagreements": dis[-8:]}


def gates(free):
    rg = jload(os.path.join(V, "databases", "aegis", "hero_ramgate.json"), {})
    rq = jload(os.path.join(V, "databases", "aegis", "restart_queue.json"), {})
    hs = jload(os.path.join(V, "databases", "aegis", "hive_selfreset.json"), {"resets": []})
    hr = jload(os.path.join(V, "databases", "aegis", "hive_running.json"), {})
    live_sr = (jload(os.path.join(V, "config", "hive_selfreset.json"), {}) or {}).get("live", False)
    live_mq = (jload(os.path.join(V, "config", "mic_quorum.json"), {}) or {}).get("live", False)
    return {
        "hero_ramgate": {"gate_mb": 2450, "last_launch": rg.get("last_launch"), "last_free": rg.get("last_free"), "cooldown_h": 3,
                         "log": tail(os.path.join(V, "logs", "hero_ramgate.log"), 5)},
        "restart_queue": {"gate_mb": 2200, "batch": 3, "left": rq.get("left"), "log": tail(os.path.join(V, "logs", "restart_queue.log"), 5)},
        "hive_selfreset": {"live": live_sr, "resets_24h": len([t for t in hs.get("resets", []) if time.time() - t < 86400]), "max_per_day": 3,
                           "log": tail(os.path.join(V, "logs", "hive_selfreset.log"), 5)},
        "mic_quorum": {"live": live_mq},
        "hive": {"throttle": hr.get("throttle_factor"), "tier_ceiling": hr.get("tier_ceiling"), "scheduled": hr.get("scheduled"),
                 "shed": hr.get("shed"), "reason": hr.get("throttle_reason"), "heartbeat": hr.get("ts")},
        "hive_shed_line_mb": int(0.15 * (free[1] or 0)) if free[1] else None,
    }


def cells():
    out = []
    try:
        c = sqlite3.connect("file:" + os.path.join(V, "databases", "telemetry", "telemetry.db").replace("\\", "/") + "?mode=ro", uri=True)
        for r in c.execute("select cell,tier,last_run,last_ok,runs,fails,consecutive_fails,last_secs,retired_at from hive_cells order by tier,cell"):
            out.append({"cell": r[0], "tier": r[1], "last_run": r[2], "ok": bool(r[3]), "runs": r[4], "fails": r[5], "streak": r[6],
                        "secs": r[7], "retired": bool(r[8])})
    except Exception:
        pass
    return out


def todos():
    d = jload(os.path.join(V, "databases", "bdi_agent", "contracts.json"), {}) or {}
    by = {}
    for v in d.values():
        if isinstance(v, dict):
            k = str(v.get("state") or v.get("status") or "?").lower()
            by[k] = by.get(k, 0) + 1
    return by


def ledger(heb, td, free):
    """To-dos weighed against projected loads: open work x measured seconds per call = projected busy time; the mic is ONE lane."""
    secs = [v["p80_s"] for v in heb.get("projected", {}).values()] or [30.0]
    typical = round(statistics.median(secs), 1)
    open_n = td.get("open", 0)
    busy_h = round(open_n * typical / 3600.0, 2)
    pressure = "low" if busy_h < 1 else ("moderate" if busy_h < 6 else "high")
    return {"open_todos": open_n, "parked": td.get("parked", 0), "typical_call_s": typical, "projected_busy_h_single_lane": busy_h,
            "pressure": pressure, "free_mb": free[0],
            "reading": "open to-dos x typical measured call time on the one-mic lane; the quorum defers heavy calls while RAM is short"}


def directions(g, led, heb, ms):
    out = []
    st = (heb.get("status") or {})
    for name in ("context", "timeouts"):
        s = st.get(name)
        if s and not s.get("may_apply"):
            out.append("Hebbian %s quorum is gated off: %s" % (name, s.get("why")))
    if g["hero_ramgate"]["last_launch"]:
        out.append("Hero batch last launched %s; next possible after the %d h cooldown when free RAM >= %d MB twice."
                   % (g["hero_ramgate"]["last_launch"], g["hero_ramgate"]["cooldown_h"], g["hero_ramgate"]["gate_mb"]))
    if not g["mic_quorum"]["live"]:
        out.append("Mic quorum is shadow-only: judge it on agreement rate and tier-3 waits, then flip config\\mic_quorum.json.")
    if not g["hive_selfreset"]["live"]:
        out.append("Hive self-reset is detect-only until config\\hive_selfreset.json has live=true.")
    if led["pressure"] != "low":
        out.append("Work pressure is %s (%.1f projected busy hours on the single mic lane)." % (led["pressure"], led["projected_busy_h_single_lane"]))
    return out


def activity():
    """Counts only (no text): local chats and mining/arena runs in the last 24 h and last hour. Chat CONTENT is private and never read."""
    out = {}
    cut24, cut1 = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - 86400)), time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - 3600))   # chat ts is UTC ISO "T"
    try:
        c = sqlite3.connect("file:" + os.path.join(V, "databases", "telemetry", "telemetry.db").replace("\\", "/") + "?mode=ro", uri=True)
        out["chat_turns_24h"] = c.execute("select count(*) from chat_history where ts >= ?", (cut24,)).fetchone()[0]
        out["chat_turns_1h"] = c.execute("select count(*) from chat_history where ts >= ?", (cut1,)).fetchone()[0]
        out["tool_calls_24h"] = c.execute("select count(*) from tool_tape where id > (select max(id) - 30000 from tool_tape) and ts >= ?", (cut24,)).fetchone()[0]
        out["agent_events_24h"] = c.execute("select count(*) from agent_events where id > (select max(id) - 30000 from agent_events) and timestamp >= ?", (cut24.replace("T", " "),)).fetchone()[0]
    except Exception as e:
        out["error"] = type(e).__name__
    for name, rel in (("arena_rows", r"databases\miningrena.jsonl"), ("mining_daemon_rows", r"databases\mining\daemon.jsonl")):
        p = os.path.join(V, rel)
        try:
            out[name + "_total"] = sum(1 for _ in open(p, encoding="utf-8", errors="replace"))
            out[name + "_last_modified"] = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(os.path.getmtime(p)))
        except Exception:
            pass
    return out


def main():
    free = free_mb()
    heb, td, g = hebbian(), todos(), None
    g = gates(free)
    led = ledger(heb, td, free)
    ms = mic_shadow()
    data = {"generated": time.strftime("%Y-%m-%dT%H:%M:%S"), "free_mb": free[0], "total_mb": free[1], "hebbian": heb, "mic_shadow": ms,
            "gates": g, "cells": cells(), "todos": td, "ledger": led, "activity": activity(), "directions": directions(g, led, heb, ms)}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, OUT)
    print("wrote", OUT, len(data["cells"]), "cells")


if __name__ == "__main__":
    main()
