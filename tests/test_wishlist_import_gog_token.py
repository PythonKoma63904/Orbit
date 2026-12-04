"""The GOG wishlist import borrows the GOG connector's token.

`wishlist_import.run` reaches into `GOGSyncConnector` for a fresh bearer token
(the connector already handles expiry and refresh). When the connector's private
token method was renamed, this call kept compiling and quietly stopped working:
the `except Exception` around it logs "gog bearer unavailable" and the GOG side
of every wishlist import became a silent no-op. This pins the seam from the
importer's side, so a rename shows up here instead of as a wishlist that stops
filling.
"""
from app import db, wishlist_import
from app.sync import connections_repo as cr


def test_the_gog_wishlist_import_asks_gog_with_the_connectors_token(tmp_path, monkeypatch):
    cr.save(tmp_path, "gog", {"refresh_token": "RT", "access_token": "AT",
                              "expires_at": 4102444800})        # the year 2100
    asked = []

    def fake_get_json(url, headers=None, timeout=30):
        asked.append((url, (headers or {}).get("Authorization")))
        return {"wishlist": {}}
    monkeypatch.setattr(wishlist_import, "_get_json", fake_get_json)
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)

    wishlist_import.run(conn, base=tmp_path)

    assert (wishlist_import.GOG_WISHLIST, "Bearer AT") in asked


def test_a_gog_that_is_not_connected_is_skipped_quietly(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(wishlist_import, "_get_json",
                        lambda url, headers=None, timeout=30: asked.append(url) or {})
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    wishlist_import.run(conn, base=tmp_path)
    assert wishlist_import.GOG_WISHLIST not in asked
