"""`app.db.views_repo` — the user's saved library views ("LAN + installed").

A view is a name plus two opaque client payloads (the serialized filter model
and the sort). The repo's job is: hand those payloads back byte-for-byte, list
them in the order the sidebar shows them, and be honest about ids that don't
exist — the `/api/views` routes turn `None`/`False` straight into a 404 and a
raised IntegrityError into a 409, so a repo that swallowed either would answer
"saved!" to something it never saved.
"""
import json
import sqlite3

import pytest

from app import db
from app.db import views_repo


def make_conn(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    return conn


# --- create / read -----------------------------------------------------------

def test_a_saved_view_hands_back_the_exact_filter_and_sort(tmp_path):
    """filter_json/sort_json are versioned client payloads the repo must not
    interpret — the frontend deserializes them again and rebuilds its filter
    model. Anything lost here silently changes which games the view shows."""
    conn = make_conn(tmp_path)
    filt = {"v": 1, "filter": {"providers": ["steam", "gog"], "installed": True},
            "search": "Ōkami"}
    sort = {"by": "playtime", "dir": -1}
    view = views_repo.create_view(conn, "LAN + installed", filt, sort)

    assert view["name"] == "LAN + installed"
    assert view["id"] > 0
    assert view["created_at"]
    assert json.loads(view["filter_json"]) == filt
    assert json.loads(view["sort_json"]) == sort
    assert views_repo.get_view(conn, view["id"]) == view


def test_an_unknown_id_is_none_not_a_crash(tmp_path):
    """The route asks `get_view(...) is None` to decide on its 404."""
    conn = make_conn(tmp_path)
    assert views_repo.get_view(conn, 999) is None
    assert views_repo.list_views(conn) == []


def test_views_are_listed_ignoring_capitals(tmp_path):
    """The sidebar lists them in this order. Plain SQLite ordering is by byte
    value, which puts every capitalised name above every lowercase one —
    "Borderlands, apex, celeste" instead of the alphabetical order a person
    expects."""
    conn = make_conn(tmp_path)
    for name in ("celeste", "Borderlands", "apex"):
        views_repo.create_view(conn, name, {}, {})
    assert [v["name"] for v in views_repo.list_views(conn)] == [
        "apex", "Borderlands", "celeste"]


def test_a_created_view_is_committed_not_just_pending(tmp_path):
    """Each request thread opens its own connection. A view that lives only in
    the creating connection's open transaction is a view that vanishes the
    moment the popup is closed — and the sidebar (a different request) never
    sees it at all."""
    conn = make_conn(tmp_path)
    views_repo.create_view(conn, "Party", {"v": 1}, {"by": "title"})
    other = db.connect(tmp_path / "t.db")
    try:
        assert [v["name"] for v in views_repo.list_views(other)] == ["Party"]
    finally:
        other.close()


def test_two_views_cannot_share_a_name(tmp_path):
    """The name IS the handle in the sidebar. The route catches this exact
    IntegrityError to answer 409 "a view with that name already exists" — so
    the repo must let it out rather than quietly making a twin."""
    conn = make_conn(tmp_path)
    views_repo.create_view(conn, "LAN", {}, {})
    with pytest.raises(sqlite3.IntegrityError):
        views_repo.create_view(conn, "LAN", {"v": 1}, {})
    assert len(views_repo.list_views(conn)) == 1


# --- rename ------------------------------------------------------------------

def test_renaming_keeps_the_id_and_the_filter(tmp_path):
    """A rename is a rename: the view the sidebar has open must still point at
    the same saved filter afterwards."""
    conn = make_conn(tmp_path)
    filt = {"v": 1, "filter": {"tags": ["couch"]}}
    view = views_repo.create_view(conn, "Couch", filt, {"by": "title"})
    renamed = views_repo.rename_view(conn, view["id"], "Couch co-op")

    assert renamed["id"] == view["id"]
    assert renamed["name"] == "Couch co-op"
    assert json.loads(renamed["filter_json"]) == filt
    assert renamed["created_at"] == view["created_at"]
    assert [v["name"] for v in views_repo.list_views(conn)] == ["Couch co-op"]


def test_renaming_an_unknown_id_reports_none_and_creates_nothing(tmp_path):
    """`UPDATE ... WHERE id = 999` on its own succeeds against zero rows, so
    without the existence check the route would return a cheerful 200 for a
    view that was never there."""
    conn = make_conn(tmp_path)
    assert views_repo.rename_view(conn, 999, "Ghost") is None
    assert views_repo.list_views(conn) == []


def test_a_rename_is_committed(tmp_path):
    conn = make_conn(tmp_path)
    view = views_repo.create_view(conn, "Couch", {}, {})
    views_repo.rename_view(conn, view["id"], "Couch co-op")
    other = db.connect(tmp_path / "t.db")
    try:
        assert views_repo.get_view(other, view["id"])["name"] == "Couch co-op"
    finally:
        other.close()


# --- delete ------------------------------------------------------------------

def test_delete_says_whether_it_deleted_anything(tmp_path):
    """The route's 404 for "unknown view" is this boolean. Deleting twice must
    not report success twice."""
    conn = make_conn(tmp_path)
    view = views_repo.create_view(conn, "LAN", {}, {})
    assert views_repo.delete_view(conn, view["id"]) is True
    assert views_repo.get_view(conn, view["id"]) is None
    assert views_repo.delete_view(conn, view["id"]) is False
    assert views_repo.delete_view(conn, 999) is False


def test_deleting_one_view_leaves_the_neighbours_alone(tmp_path):
    conn = make_conn(tmp_path)
    keep_a = views_repo.create_view(conn, "apex", {}, {})
    doomed = views_repo.create_view(conn, "Borderlands", {}, {})
    keep_b = views_repo.create_view(conn, "celeste", {}, {})
    assert views_repo.delete_view(conn, doomed["id"]) is True
    assert [v["id"] for v in views_repo.list_views(conn)] == [keep_a["id"],
                                                              keep_b["id"]]


def test_a_delete_is_committed(tmp_path):
    """A "deleted" view that comes back on the next poll is the worst of the
    three — the user deletes it again, and again."""
    conn = make_conn(tmp_path)
    view = views_repo.create_view(conn, "LAN", {}, {})
    views_repo.delete_view(conn, view["id"])
    other = db.connect(tmp_path / "t.db")
    try:
        assert views_repo.list_views(other) == []
    finally:
        other.close()
