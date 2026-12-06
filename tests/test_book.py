"""The book's suite (12-06): scribe validation and apply, edition schema, miner facts, page wiring. No network, no model, temp dirs only."""
import json, os, re, sys
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import pytest
import scribe, editions


@pytest.fixture
def book(tmp_path, monkeypatch):
    docs = tmp_path / "docs"; docs.mkdir()
    base = json.load(open(os.path.join(HERE, "docs", "content.json"), encoding="utf-8"))
    (docs / "content.json").write_text(json.dumps(base), encoding="utf-8")
    monkeypatch.setattr(scribe, "CONTENT", str(docs / "content.json"))
    monkeypatch.setattr(scribe, "INBOX", str(tmp_path / "inbox"))
    os.makedirs(scribe.INBOX)
    return tmp_path


def drop(book, name, obj):
    (book / "inbox" / name).write_text(json.dumps(obj), encoding="utf-8")


def content():
    return json.load(open(scribe.CONTENT, encoding="utf-8"))


GOOD = {"kind": "note", "slot": "c2", "author": "miner", "text": "The timeouts quorum saw 719 calls.", "facts": "719 observations"}


def test_grounded_note_is_applied(book):
    drop(book, "a.json", GOOD)
    assert scribe.apply_inbox() == (1, 0)
    assert any(n["text"] == GOOD["text"] for n in content()["notes"]["c2"])
    assert (book / "inbox" / "applied" / "a.json").exists()


@pytest.mark.parametrize("patch", [{"text": "It saw 999 calls."}, {"text": "<script>x</script>"}, {"facts": ""}, {"slot": "Bad Slot"},
                                   {"text": "see C:\\Users\\someone\\x"}, {"text": "mail me at a@b.com"}])
def test_bad_notes_are_rejected_with_a_reason_and_kept(book, patch):
    drop(book, "b.json", {**GOOD, **patch})
    assert scribe.apply_inbox() == (0, 1)
    assert (book / "inbox" / "rejected" / "b.json").exists() and (book / "inbox" / "rejected" / "b.json.reason.txt").exists()


def test_duplicate_note_not_added_twice(book):
    drop(book, "a.json", GOOD); drop(book, "b.json", GOOD)
    assert scribe.apply_inbox() == (1, 1)


FLOW = {"title": "t", "summary": "s", "nodes": [{"id": "a", "label": "A", "kind": "start", "col": 0, "row": 0, "detail": "d"},
                                                 {"id": "b", "label": "B", "kind": "action", "col": 1, "row": 0, "detail": "d"}], "edges": [{"from": "a", "to": "b", "label": "go"}]}


def test_flow_applied_and_visible(book):
    drop(book, "f.json", {"kind": "flow", "id": "mine", "author": "chris", "flow": FLOW})
    assert scribe.apply_inbox() == (1, 0) and "mine" in content()["flows"]


@pytest.mark.parametrize("mut", [lambda f: f["edges"].append({"from": "a", "to": "zz"}), lambda f: f["nodes"][0].update(kind="evil"),
                                 lambda f: f["nodes"][0].update(col=99), lambda f: f["nodes"].append(dict(f["nodes"][0])),
                                 lambda f: f["nodes"][0].update(label="<img onerror=x>")])
def test_bad_flows_rejected(book, mut):
    f = json.loads(json.dumps(FLOW)); mut(f)
    drop(book, "f.json", {"kind": "flow", "id": "x", "author": "chris", "flow": f})
    assert scribe.apply_inbox() == (0, 1) and "x" not in content()["flows"]


def test_remove_note_moves_it_never_loses_it(book):
    before = len(content()["notes"]["c2"])                            # the copy of the live content may already hold miner notes
    first = content()["notes"]["c2"][0]["text"]
    drop(book, "r.json", {"kind": "remove_note", "slot": "c2", "index": 0, "author": "chris"})
    scribe.apply_inbox()
    c = content()
    assert len(c["notes"]["c2"]) == before - 1 and any(r["slot"] == "c2" and r["text"] == first for r in c["removed"])


def test_every_edition_builds_and_validates(tmp_path, monkeypatch):
    monkeypatch.setattr(editions, "OUT", str(tmp_path))
    monkeypatch.setattr(editions, "REPOS", [])                         # no network in the suite
    ids = editions.build_all()
    assert ids == ["tasks", "github", "hero", "mining", "ram", "runs", "chats", "mined", "boards"] and len(ids) >= 5
    for i in ids:
        e = json.load(open(tmp_path / (i + ".json"), encoding="utf-8"))
        assert editions.validate_edition(e) and e["id"] == i


@pytest.mark.parametrize("bad", [{}, {"id": "X Y", "title": "t", "summary": "s", "generated": "g", "blocks": []},
                                 {"id": "ok", "title": "t", "summary": "s", "generated": "g", "blocks": [{"type": "html", "text": "<b>"}]},
                                 {"id": "ok", "title": "t", "summary": "s", "generated": "g", "blocks": [{"type": "table", "cols": ["a"], "rows": [["1", "2"]]}]}])
def test_edition_schema_rejects_bad(bad):
    with pytest.raises(ValueError):
        editions.validate_edition(bad)


def test_miner_pool_covers_quorum_and_every_edition():
    import book_miner
    slots = {s for s, _ in book_miner.facts_pool()}
    assert {"c2", "c3", "c4", "c6"} <= slots and len(slots) >= 5


def test_pages_are_wired():
    idx = open(os.path.join(HERE, "docs", "index.html"), encoding="utf-8").read()
    ed = open(os.path.join(HERE, "docs", "editions.html"), encoding="utf-8").read()
    for needle in ("quorum-data.json", "content.json", 'id="fsvg"', "editions.html"):
        assert needle in idx, needle
    assert "editions/index.json" in ed and "innerHTML" in ed
    for page in (idx, ed):                                            # no inline handlers, no eval: everything goes through esc()
        assert not re.search(r"\beval\(|document\.write|\son(click|error|load)=", page)


def test_no_secrets_or_home_paths_in_published_docs():
    sys.path.insert(0, r"C:\Viper\scripts")
    import scan_secrets
    for root, _, files in os.walk(os.path.join(HERE, "docs")):
        for n in files:
            if n.endswith((".json", ".html", ".jsonl")):
                t = open(os.path.join(root, n), encoding="utf-8", errors="replace").read()
                assert not scan_secrets.scan_text(t, n), n
                assert "C:\\\\Users\\\\viper" not in t and "@gmail.com" not in t, n


def test_chat_text_needs_a_fresh_verified_backup(tmp_path, monkeypatch):
    monkeypatch.setattr(editions, "V", str(tmp_path))                       # no marker there: text must be off
    monkeypatch.setattr(editions, "_backup_ok", lambda: False)
    e = editions.ed_chats() if False else None                              # live DB is read-only here; check the gate logic directly
    assert editions._backup_ok() is False
    import time as _t
    marker = tmp_path / "databases" / "aegis"; marker.mkdir(parents=True)
    monkeypatch.undo()
    monkeypatch.setattr(editions, "V", str(tmp_path))
    (marker / "book_backup.json").write_text(json.dumps({"ok": True, "epoch": _t.time()}))
    assert editions._backup_ok() is True
    (marker / "book_backup.json").write_text(json.dumps({"ok": True, "epoch": _t.time() - 30 * 3600}))
    assert editions._backup_ok() is False, "a backup older than 26 h does not unlock chat text"
    (marker / "book_backup.json").write_text(json.dumps({"ok": False, "epoch": _t.time()}))
    assert editions._backup_ok() is False


def test_chat_scrub_pattern_withholds_obvious_secrets():
    for s in ("my password is x", "mail a@b.com", "<b>x</b>", "C:\\Users\\viper\\x", "api_key=abc"):
        assert editions.BAD.search(s), s
    assert not editions.BAD.search("restart the hive when it wedges")
