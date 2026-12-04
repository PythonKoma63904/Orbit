from app.sync import connections_repo as cr


def test_get_missing_returns_empty(tmp_path):
    assert cr.get(tmp_path, "steam") == {}


def test_save_then_get_roundtrips(tmp_path):
    cr.save(tmp_path, "steam", {"connected": True, "api_key": "k", "steam_id": "1"})
    assert cr.get(tmp_path, "steam")["api_key"] == "k"
    assert (tmp_path / "connections.json").exists()


def test_update_merges_fields(tmp_path):
    cr.save(tmp_path, "steam", {"connected": True, "api_key": "k"})
    cr.update(tmp_path, "steam", {"last_synced": "2026-06-13T00:00:00+00:00"})
    data = cr.get(tmp_path, "steam")
    assert data["api_key"] == "k"
    assert data["last_synced"] == "2026-06-13T00:00:00+00:00"


def test_delete_removes_only_that_connector(tmp_path):
    cr.save(tmp_path, "steam", {"connected": True})
    cr.save(tmp_path, "gog", {"connected": True})
    cr.delete(tmp_path, "steam")
    assert cr.get(tmp_path, "steam") == {}
    assert cr.get(tmp_path, "gog") == {"connected": True}
