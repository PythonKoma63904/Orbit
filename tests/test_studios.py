"""Followed studios (wave 4): auto-seed from top-played games, unfollow,
upcoming + studio-games caches. IGDB injected — no network."""
from app import db as _db
from app import studios


def _conn(tmp_path):
    conn = _db.connect(tmp_path / "library.db")
    _db.migrate(conn)
    return conn


def _add_game(conn, title, igdb_id, playtime):
    conn.execute(
        "INSERT INTO games (title, sort_title, provider, provider_game_id,"
        " added_at, updated_at, igdb_id, account_playtime_secs) VALUES"
        " (?, ?, 'steam', ?, '2026-01-01', '2026-01-01', ?, ?)",
        (title, title.lower(), title, igdb_id, playtime))
    conn.commit()


class FakeIGDB:
    def __init__(self):
        self.asked = []

    def developers_for(self, ids):
        self.asked.append(list(ids))
        return [{"id": 51, "name": "Ghost Ship Games"},
                {"id": 70, "name": "Example Studio"}]


def test_followed_seeds_once_from_top_played(tmp_path):
    conn = _conn(tmp_path)
    _add_game(conn, "DRG", 7, 999)
    _add_game(conn, "Factorio", 8, 500)
    saved = {}
    settings = {"followed_studios": None}
    fake = FakeIGDB()
    out = studios.followed(conn, settings, saved.update,
                           igdb_factory=lambda: fake)
    assert [s["name"] for s in out] == ["Ghost Ship Games", "Example Studio"]
    assert saved["followed_studios"] == out
    assert fake.asked == [[7, 8]]          # top-played igdb ids, one query
    # second call: already seeded — no re-query even though list unchanged
    out2 = studios.followed(conn, {"followed_studios": out}, saved.update,
                            igdb_factory=lambda: fake)
    assert out2 == out and fake.asked == [[7, 8]]
    # user removed everything: [] stays [] (never re-seeds)
    assert studios.followed(conn, {"followed_studios": []}, saved.update,
                            igdb_factory=lambda: fake) == []


def test_followed_without_keys_or_games_is_empty_not_seeded(tmp_path):
    conn = _conn(tmp_path)
    saved = {}
    out = studios.followed(conn, {"followed_studios": None}, saved.update,
                           igdb_factory=lambda: None)
    assert out == [] and saved == {}       # keyless → try again later


def test_unfollow_removes_and_saves():
    saved = {}
    settings = {"followed_studios": [{"id": 51, "name": "A"},
                                     {"id": 70, "name": "B"}]}
    out = studios.unfollow(settings, saved.update, 51)
    assert out == [{"id": 70, "name": "B"}]
    assert saved["followed_studios"] == out


def test_studio_routes(tmp_path, monkeypatch):
    from app import studios as st
    from app.server import create_app
    app = create_app(tmp_path)
    monkeypatch.setattr(st, "followed",
                        lambda conn, s, save, igdb_factory: [
                            {"id": 51, "name": "Ghost Ship Games"}])
    monkeypatch.setattr(st, "upcoming",
                        lambda f, ids: [{"name": "Pocket Comet", "date": "2026-09-21"}])
    monkeypatch.setattr(st, "studio_games",
                        lambda f, cid: [{"igdb_id": 7, "name": "DRG"}])
    c = app.test_client()
    assert c.get("/api/studios").get_json()["studios"][0]["id"] == 51
    up = c.get("/api/studios/upcoming").get_json()["upcoming"]
    assert up[0]["name"] == "Pocket Comet"
    g = c.get("/api/studios/51/games").get_json()["games"][0]
    assert g["owned"] is False
    assert c.delete("/api/studios/51").status_code == 200


def test_upcoming_and_studio_games_cached_failsoft():
    studios.reset_cache()
    calls = []

    class IG:
        def upcoming_by_companies(self, ids, *, now_ts):
            calls.append(("up", list(ids)))
            return [{"name": "Pocket Comet"}]

        def games_by_company(self, cid):
            calls.append(("games", cid))
            return [{"name": "DRG"}]

    ig = IG()
    assert studios.upcoming(lambda: ig, [51]) == [{"name": "Pocket Comet"}]
    assert studios.upcoming(lambda: ig, [51]) == [{"name": "Pocket Comet"}]
    assert studios.studio_games(lambda: ig, 51) == [{"name": "DRG"}]
    assert studios.studio_games(lambda: ig, 51) == [{"name": "DRG"}]
    assert calls == [("up", [51]), ("games", 51)]      # each fetched once
    studios.reset_cache()
    assert studios.upcoming(lambda: None, [51]) == []   # keyless
    def boom(): raise RuntimeError("down")
    assert studios.upcoming(boom, [51]) == []           # fail-soft
