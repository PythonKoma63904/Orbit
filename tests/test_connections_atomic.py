"""connections.json: updates don't lose each other, and a broken file is not fatal.

Audit finding PS-07 (repro `h_connections_lost_update`; also PERS-12 part and
PERS-23). Every connector keeps its tokens in this one file. `update()` read,
changed and wrote it back in three steps with nothing between them, so a token
refresh that landed in the middle of another connector-thread's update was
written over with the OLD tokens — and Epic/GOG/Xbox refresh tokens are
single-use, so the next sync found a dead one. And a `connections.json` cut off
mid-write made every connection route raise (an unguarded `json.loads`).
"""
import json
import threading

from app.server import create_app
from app.sync import connections_repo as cr


def test_an_update_in_the_middle_of_another_update_is_not_written_over(tmp_path):
    cr.save(tmp_path, "gog", {"refresh_token": "RT1", "access_token": "T1",
                              "expires_at": 0})
    a_has_read, b_is_done = threading.Event(), threading.Event()
    local = threading.local()
    real_get = cr.get

    def slow_get(base, cid):
        data = real_get(base, cid)
        if getattr(local, "is_a", False):
            a_has_read.set()
            b_is_done.wait(0.6)       # A dawdles between its read and its write
        return data
    cr.get = slow_get
    try:
        def a():
            local.is_a = True
            cr.update(tmp_path, "gog", {"needs_reconnect": True})

        def b():
            a_has_read.wait(5)
            cr.update(tmp_path, "gog", {"refresh_token": "RT2", "access_token": "T2"})
            b_is_done.set()
        ta, tb = threading.Thread(target=a), threading.Thread(target=b)
        ta.start()
        tb.start()
        ta.join(10)
        tb.join(10)
    finally:
        cr.get = real_get

    saved = cr.get(tmp_path, "gog")
    assert saved["refresh_token"] == "RT2" and saved["access_token"] == "T2"
    assert saved["needs_reconnect"] is True        # and A's own change landed too


def test_updates_to_different_connectors_do_not_lose_each_other(tmp_path):
    cr.save(tmp_path, "gog", {"n": 0})
    cr.save(tmp_path, "epic", {"n": 0})

    def bump(cid):
        for _ in range(40):
            data = cr.get(tmp_path, cid)
            cr.update(tmp_path, cid, {"n": data["n"] + 1})
    # each thread owns ONE connector, but they share the file: a lost write
    # shows up as a count that stops short
    ts = [threading.Thread(target=bump, args=(c,)) for c in ("gog", "epic")]
    for t in ts:
        t.start()
    for t in ts:
        t.join(30)
    assert (cr.get(tmp_path, "gog")["n"], cr.get(tmp_path, "epic")["n"]) == (40, 40)


def test_save_and_delete_take_part_in_the_same_lock(tmp_path):
    cr.save(tmp_path, "gog", {"a": 1})
    cr.save(tmp_path, "epic", {"b": 2})
    cr.delete(tmp_path, "gog")
    assert cr.load_all(tmp_path) == {"epic": {"b": 2}}


# --- a broken file ---------------------------------------------------------------------

def test_a_truncated_connections_file_reads_as_no_connections(tmp_path):
    (tmp_path / "connections.json").write_text('{"gog": {"refresh_token": "RT', encoding="utf-8")
    cr.forget_cached()
    assert cr.load_all(tmp_path) == {}
    assert cr.get(tmp_path, "gog") == {}


def test_the_broken_file_is_kept_aside_and_never_overwritten(tmp_path):
    first = '{"gog": {"refresh_token": "RT'
    (tmp_path / "connections.json").write_text(first, encoding="utf-8")
    cr.forget_cached()
    cr.load_all(tmp_path)
    bad = tmp_path / "connections.json.bad"
    assert bad.read_text(encoding="utf-8") == first

    (tmp_path / "connections.json").write_text("{still broken", encoding="utf-8")
    cr.forget_cached()
    cr.load_all(tmp_path)
    assert bad.read_text(encoding="utf-8") == first   # the earlier copy survives


def test_a_file_that_is_not_an_object_counts_as_broken(tmp_path):
    (tmp_path / "connections.json").write_text("[1, 2, 3]", encoding="utf-8")
    cr.forget_cached()
    assert cr.load_all(tmp_path) == {}
    assert (tmp_path / "connections.json.bad").exists()


def test_after_a_broken_read_the_next_save_writes_a_good_file(tmp_path):
    (tmp_path / "connections.json").write_text("{nope", encoding="utf-8")
    cr.forget_cached()
    cr.update(tmp_path, "steam", {"connected": True})
    assert json.loads((tmp_path / "connections.json").read_text(encoding="utf-8")) == {
        "steam": {"connected": True}}


def test_every_connection_route_survives_a_broken_file(tmp_path):
    app = create_app(tmp_path)
    (tmp_path / "connections.json").write_text('{"gog": {"refresh_', encoding="utf-8")
    cr.forget_cached()
    client = app.test_client()

    listed = client.get("/api/connections")

    assert listed.status_code == 200
    assert {c["status"] for c in listed.get_json()} == {"disconnected"}
    assert client.post("/api/connections/sync-all").status_code == 200


def test_the_log_never_carries_the_contents_of_the_broken_file(tmp_path, caplog):
    secret = '{"gog": {"refresh_token": "SECRET-TOKEN-VALUE'
    (tmp_path / "connections.json").write_text(secret, encoding="utf-8")
    cr.forget_cached()
    with caplog.at_level("DEBUG"):
        cr.load_all(tmp_path)
    assert "SECRET-TOKEN-VALUE" not in caplog.text
