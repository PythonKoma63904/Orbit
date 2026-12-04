

# --- the connections.json memo (2026-08-26) ---------------------------------

def test_connections_are_not_re_read_on_every_call(tmp_path, monkeypatch):
    """`GET /api/connections` read and parsed this file TWELVE times per
    request — once per connector in the route, and once more inside each
    connector's own status() — each taking the same per-path lock writes use.
    """
    from app import atomic
    from app.sync import connections_repo

    connections_repo.save(tmp_path, "steam", {"token": "x"})
    connections_repo.forget_cached()
    reads = []
    real = atomic.read_text
    monkeypatch.setattr(atomic, "read_text",
                        lambda *a, **k: (reads.append(1), real(*a, **k))[1])
    for _ in range(12):
        connections_repo.get(tmp_path, "steam")
    assert len(reads) <= 1, f"connections.json read {len(reads)} times for 12 calls"


def test_a_saved_credential_is_visible_immediately(tmp_path):
    """A stale answer here reads as 'you are logged out', so the memo must
    never outlive a write."""
    from app.sync import connections_repo
    connections_repo.save(tmp_path, "steam", {"token": "old"})
    assert connections_repo.get(tmp_path, "steam")["token"] == "old"
    connections_repo.save(tmp_path, "steam", {"token": "new"})
    assert connections_repo.get(tmp_path, "steam")["token"] == "new"
    connections_repo.update(tmp_path, "steam", {"last_synced": "now"})
    got = connections_repo.get(tmp_path, "steam")
    assert got["token"] == "new" and got["last_synced"] == "now"


def test_a_caller_cannot_poison_the_connections_memo(tmp_path):
    from app.sync import connections_repo
    connections_repo.save(tmp_path, "steam", {"token": "x"})
    first = connections_repo.load_all(tmp_path)
    first["steam"]["token"] = "poisoned"
    assert connections_repo.load_all(tmp_path)["steam"]["token"] == "x"
