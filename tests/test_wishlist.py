import pytest

from app import db
from app.db import games_repo, wishlist_repo
from app.providers.base import DetectedGame


def make_conn(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    return conn


def test_wishlist_crud_and_owned_flag(tmp_path):
    conn = make_conn(tmp_path)
    item = wishlist_repo.add_item(conn, "Portal 2", "https://example.com/p2")
    assert item["title"] == "Portal 2"
    assert wishlist_repo.list_items(conn)[0]["owned"] is False

    games_repo.upsert_detected(
        conn, "steam", [DetectedGame("620", "Portal 2", "C:\\X")])
    assert wishlist_repo.list_items(conn)[0]["owned"] is True

    updated = wishlist_repo.update_item(conn, item["id"], {"title": "Portal II"})
    assert updated["title"] == "Portal II"
    assert wishlist_repo.update_item(conn, 999, {"title": "x"}) is None
    assert wishlist_repo.delete_item(conn, item["id"]) is True
    assert wishlist_repo.list_items(conn) == []


@pytest.fixture
def client(tmp_path):
    from app.server import create_app
    app = create_app(tmp_path)
    return app.test_client()


def test_wishlist_api_validation_and_roundtrip(client):
    assert client.post("/api/wishlist",
                       json={"title": "", "url": "https://x.com"}).status_code == 400
    assert client.post("/api/wishlist",
                       json={"title": "X", "url": "ftp://x"}).status_code == 400
    res = client.post("/api/wishlist",
                      json={"title": "Hades II", "url": "https://store.steampowered.com/x"})
    assert res.status_code == 201
    item = res.get_json()
    assert item["cover_path"] is None  # no keys in this test app
    items = client.get("/api/wishlist").get_json()
    assert [i["title"] for i in items] == ["Hades II"]
    assert client.patch(f"/api/wishlist/{item['id']}",
                        json={"url": "https://gog.com/x"}).get_json()["url"] == "https://gog.com/x"
    assert client.delete(f"/api/wishlist/{item['id']}").status_code == 200
    assert client.get("/api/wishlist").get_json() == []


def test_wishlist_delete_removes_cover_file(client, tmp_path):
    item = client.post("/api/wishlist",
                       json={"title": "X", "url": "https://x.com"}).get_json()
    cover = tmp_path / "media" / "wishlist" / f"{item['id']}.png"
    cover.parent.mkdir(parents=True, exist_ok=True)
    cover.write_bytes(b"png")
    from app import db
    conn = db.connect(client.application.config["DB_PATH"])
    wishlist_repo.update_item(conn, item["id"],
                              {"cover_path": f"wishlist/{item['id']}.png"})
    conn.close()
    assert client.delete(f"/api/wishlist/{item['id']}").status_code == 200
    assert not cover.exists()


def test_wishlist_art_fetched_when_sgdb_available(client, monkeypatch):
    class FakeSGDB:
        def search(self, term):
            return [(42, term)]

        def assets(self, gid):
            return {"cover": "https://cdn.example/cover.png",
                    "hero": None, "logo": None, "icon": None}
    client.application.config["SGDB_FACTORY"] = lambda: FakeSGDB()
    monkeypatch.setattr("app.api.routes.media_cache.download_single",
                        lambda data_dir, rel, url: rel)
    res = client.post("/api/wishlist",
                      json={"title": "Hades II", "url": "https://x.com"})
    assert res.get_json()["cover_path"] == f"wishlist/{res.get_json()['id']}.png"


def test_wishlist_uses_chosen_cover_url(client, monkeypatch):
    """A cover_url picked from the autocomplete is downloaded directly (the
    exact game's art), bypassing the fuzzy SGDB search — so metadata is right."""
    calls = []
    monkeypatch.setattr("app.api.routes.media_cache.download_single",
                        lambda data_dir, rel, url: calls.append(url) or rel)
    # no SGDB configured: without cover_url this would get None; with it, it
    # downloads the chosen jpg.
    res = client.post("/api/wishlist", json={
        "title": "Elden Ring", "url": "https://store.steampowered.com/x",
        "cover_url": "https://images.igdb.com/igdb/image/upload/t_cover_big/abc.jpg"})
    item = res.get_json()
    assert item["cover_path"] == f"wishlist/{item['id']}.jpg"
    assert calls == ["https://images.igdb.com/igdb/image/upload/t_cover_big/abc.jpg"]


def test_wishlist_add_tolerates_malformed_igdb_id(client):
    """A junk igdb_id must not 500 the add — it's dropped, the item still lands
    (same tolerant stance as the manual-game autocomplete)."""
    res = client.post("/api/wishlist",
                      json={"title": "X", "url": "https://x", "igdb_id": "abc"})
    assert res.status_code == 201
    assert res.get_json()["igdb_id"] is None


# ---- PATCH / DELETE only touch what belongs to the wishlist ----------------

def _item(client):
    return client.post("/api/wishlist", json={
        "title": "Game", "url": "https://example.com"}).get_json()


def test_patch_refuses_a_cover_path_that_leaves_the_media_folder(client):
    """`cover_path: "../library.db"` was stored as-is, and DELETE then unlinked
    `media/../library.db` - a file outside media/."""
    item = _item(client)
    for bad in ("../library.db", "..\\library.db", "wishlist/../../x.png",
                "/etc/passwd", "C:\\Windows\\win.ini", "\\\\host\\share\\x.png",
                "", 5, ["a"]):
        res = client.patch(f"/api/wishlist/{item['id']}",
                           json={"cover_path": bad})
        assert res.status_code == 400, bad
    assert client.get("/api/wishlist").get_json()[0]["cover_path"] is None


def test_patch_accepts_a_cover_path_inside_media_and_null(client):
    item = _item(client)
    ok = client.patch(f"/api/wishlist/{item['id']}",
                      json={"cover_path": f"wishlist/{item['id']}.png"})
    assert ok.status_code == 200
    assert ok.get_json()["cover_path"] == f"wishlist/{item['id']}.png"
    assert client.patch(f"/api/wishlist/{item['id']}",
                        json={"cover_path": None}).get_json()["cover_path"] is None


def test_patch_refuses_a_tier_that_is_not_a_tier(client):
    """Any string was stored, and the checker reads "not someday" as Must."""
    item = _item(client)
    for bad in ("MUST", "never", "", None, 3):
        assert client.patch(f"/api/wishlist/{item['id']}",
                            json={"tier": bad}).status_code == 400, bad
    for good in ("someday", "must"):
        res = client.patch(f"/api/wishlist/{item['id']}", json={"tier": good})
        assert res.status_code == 200 and res.get_json()["tier"] == good


def test_patch_refuses_an_igdb_id_that_is_not_a_whole_number(client):
    """The stored id is spliced into an IGDB query (`where id = (...)`), so a
    string like "1); fields *" would have been sent to IGDB as query text."""
    item = _item(client)
    for bad in ("1); fields *", "12", 1.5, True, -4, 0, [1]):
        assert client.patch(f"/api/wishlist/{item['id']}",
                            json={"igdb_id": bad}).status_code == 400, bad
    ok = client.patch(f"/api/wishlist/{item['id']}", json={"igdb_id": 99278})
    assert ok.status_code == 200 and ok.get_json()["igdb_id"] == 99278
    assert client.patch(f"/api/wishlist/{item['id']}",
                        json={"igdb_id": None}).get_json()["igdb_id"] is None


def test_delete_never_unlinks_a_file_outside_media(client, tmp_path):
    """Rows saved by the old PATCH may already carry a hostile path - DELETE
    must not trust what is in the database either."""
    victim = tmp_path / "victim.txt"
    victim.write_text("not a cover")
    item = _item(client)
    conn = db.connect(client.application.config["DB_PATH"])
    wishlist_repo.update_item(conn, item["id"], {"cover_path": "../victim.txt"})
    conn.close()
    assert client.delete(f"/api/wishlist/{item['id']}").status_code == 200
    assert victim.exists(), "DELETE reached outside media/ and removed a file"


def test_the_game_page_never_sends_a_junk_igdb_id_to_igdb(client):
    """A junk id already in the database (saved before PATCH validated it) must
    fall back to the title search rather than be spliced into a query."""
    item = _item(client)
    conn = db.connect(client.application.config["DB_PATH"])
    conn.execute("UPDATE wishlist SET igdb_id = '1); fields *' WHERE id = ?",
                 (item["id"],))
    conn.commit()
    conn.close()
    seen = {"by_id": [], "search": []}

    class FakeIGDB:
        def game_by_id(self, igdb_id):
            seen["by_id"].append(igdb_id)
            return None

        def search(self, title, limit=10):
            seen["search"].append(title)
            return []

    client.application.config["IGDB_FACTORY"] = lambda: FakeIGDB()
    res = client.get(f"/api/wishlist/{item['id']}/game")
    assert res.status_code == 200
    assert seen["by_id"] == [], seen
    assert seen["search"] == ["Game"]
