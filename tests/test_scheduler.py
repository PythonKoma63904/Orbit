import pytest
import requests

from app import db, scan_service
from app.db import games_repo
from app.providers.base import DetectedGame, ProviderError
from app.scheduler import ScanScheduler
from app.sync.base import ConnectorError, OwnedGame, TransientError


def make_conn(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    return conn


class FakeProvider:
    def __init__(self, pid, games=(), error=None):
        self.id = pid
        self._games = list(games)
        self._error = error

    def detect_installed(self):
        if self._error:
            raise self._error
        return self._games


class FakeConnector:
    def __init__(self, cid, owned=(), connected=True, error=None):
        self.id = cid
        self._owned = list(owned)
        self._connected = connected
        self._error = error

    def status(self):
        return "connected" if self._connected else "disconnected"

    def fetch_owned(self):
        if self._error:
            raise self._error
        return self._owned


class FakeWorker:
    def __init__(self):
        self.enqueued = []
        self.unmatched = 0

    def enqueue(self, ids, forced_igdb_id=None):
        self.enqueued += list(ids)

    def enqueue_unmatched(self, respect_strikes=False):
        self.unmatched += 1
        self.respect_strikes = respect_strikes

    def enqueue_coop_missing(self):
        return 0


def test_scan_installed_upserts_and_isolates_errors(tmp_path):
    conn = make_conn(tmp_path)
    res = scan_service.scan_installed(conn, [
        FakeProvider("steam", [DetectedGame("1", "Portal", "C:\\P")]),
        FakeProvider("epic", error=ProviderError("boom"))])
    assert res["steam"]["added"] == 1
    assert "boom" in res["epic"]["error"]


def test_sync_owned_connected_only(tmp_path):
    conn = make_conn(tmp_path)
    res, new_ids = scan_service.sync_owned(conn, [
        FakeConnector("steam", [OwnedGame("1", "Portal", playtime_secs=60)]),
        FakeConnector("gog", connected=False)], tmp_path)
    assert "steam" in res and "gog" not in res
    assert len(new_ids) == 1
    g = games_repo.list_games(conn)[0]
    assert g["owned"] == 1 and g["account_playtime_secs"] == 60


def test_sync_owned_flags_needs_reconnect_on_error(tmp_path):
    from app.sync import connections_repo
    conn = make_conn(tmp_path)
    res, _ = scan_service.sync_owned(
        conn, [FakeConnector("steam", error=ConnectorError("expired"))], tmp_path)
    assert "expired" in res["steam"]["error"]
    assert connections_repo.get(tmp_path, "steam")["needs_reconnect"] is True


@pytest.mark.parametrize("boom", [
    TransientError("Steam isn't answering properly right now."),
    requests.exceptions.Timeout("timed out"),
    requests.exceptions.ConnectionError("no route to host"),
])
def test_sync_owned_does_not_flag_reconnect_when_the_store_is_down(tmp_path, boom):
    """The store having a bad day must not cost the user a valid login. It reports
    the outage, leaves `needs_reconnect` alone, and never says "reconnect"."""
    from app.sync import connections_repo
    conn = make_conn(tmp_path)
    connections_repo.save(tmp_path, "steam", {"connected": True, "api_key": "K"})
    res, _ = scan_service.sync_owned(
        conn, [FakeConnector("steam", error=boom)], tmp_path)
    saved = connections_repo.get(tmp_path, "steam")
    assert saved.get("needs_reconnect") is not True
    assert saved["api_key"] == "K"                     # credentials untouched
    assert "reconnect" not in res["steam"]["error"].lower()


def test_scheduler_run_once_scans_and_syncs(tmp_path):
    make_conn(tmp_path).close()
    worker = FakeWorker()
    sched = ScanScheduler(
        tmp_path / "t.db", tmp_path,
        [FakeProvider("steam", [DetectedGame("1", "Portal", "C:\\P")])],
        [FakeConnector("gog", [OwnedGame("2", "Hades")])],
        worker, has_keys=lambda: True,
        settings_loader=lambda: {"auto_scan": {"include_account_sync": True}})
    res = sched.run_once()
    assert res["scan"]["steam"]["added"] == 1 and "sync" in res
    conn = db.connect(tmp_path / "t.db")
    assert sorted(g["title"] for g in games_repo.list_games(conn)) == ["Hades", "Portal"]
    assert worker.unmatched == 1
    assert worker.respect_strikes is True   # auto path skips benched games


def test_scheduler_runs_wishlist_price_check_with_key(tmp_path, monkeypatch):
    # The price-drop check piggybacks the scan cycle — runs only when an
    # ITAD key exists, and a blow-up never breaks the scan.
    from app import wishlist_prices
    conn = make_conn(tmp_path)
    from app.db import wishlist_repo
    wishlist_repo.add_item(conn, "Ironglass", "https://example.com")
    conn.close()
    calls = []
    monkeypatch.setattr(
        wishlist_prices, "check_wishlist_prices",
        lambda c, *, key, official_only=False, **kw: (
            calls.append((key, official_only)) or {"checked": 1, "drops": []}))
    sched = ScanScheduler(
        tmp_path / "t.db", tmp_path, [], [], FakeWorker(),
        has_keys=lambda: False,
        settings_loader=lambda: {"auto_scan": {}, "scan_roots": [],
                                 "itad_api_key": "K",
                                 "official_stores_only": True})
    res = sched.run_once()
    assert calls == [("K", True)]     # the settings switch reaches the checker
    assert res["wishlist_prices"] == {"checked": 1, "drops": 0}
    # keyless -> skipped entirely
    calls.clear()
    sched2 = ScanScheduler(
        tmp_path / "t.db", tmp_path, [], [], FakeWorker(),
        has_keys=lambda: False,
        settings_loader=lambda: {"auto_scan": {}, "scan_roots": [],
                                 "itad_api_key": ""})
    assert "wishlist_prices" not in sched2.run_once()
    assert calls == []


def test_scheduler_runs_wishlist_import(tmp_path, monkeypatch):
    # wave 1: the wishlist import piggybacks the scan cycle like the price
    # check; a blow-up never breaks the scan.
    from app import wishlist_import
    make_conn(tmp_path).close()
    calls = []
    monkeypatch.setattr(
        wishlist_import, "run",
        lambda conn, *, base: (calls.append(base)
                               or {"steam": 2, "gog": 1, "skipped": 0}))
    sched = ScanScheduler(
        tmp_path / "t.db", tmp_path, [], [], FakeWorker(),
        has_keys=lambda: False,
        settings_loader=lambda: {"auto_scan": {}, "scan_roots": []})
    res = sched.run_once()
    assert calls == [tmp_path]
    assert res["wishlist_import"] == {"steam": 2, "gog": 1, "skipped": 0}
    # a crashing import is swallowed
    monkeypatch.setattr(wishlist_import, "run",
                        lambda conn, *, base: (_ for _ in ()).throw(OSError))
    assert "wishlist_import" not in sched.run_once()


def test_scheduler_runs_notices_check(tmp_path):
    # wave 2: the notices check rides the scan cycle via an injected callable
    # (like providers/connectors — tests never touch real fetchers); a
    # blow-up never breaks the scan.
    make_conn(tmp_path).close()
    calls = []

    def check(conn, settings):
        calls.append(settings["itad_api_key"])
        return {"release": 1, "freebie": 0, "freenow": 0, "bundle": 0}

    sched = ScanScheduler(
        tmp_path / "t.db", tmp_path, [], [], FakeWorker(),
        has_keys=lambda: False,
        settings_loader=lambda: {"auto_scan": {}, "scan_roots": [],
                                 "itad_api_key": "K"},
        notices_check=check)
    res = sched.run_once()
    assert calls == ["K"]
    assert res["notices"] == {"release": 1, "freebie": 0, "freenow": 0,
                              "bundle": 0}
    sched2 = ScanScheduler(
        tmp_path / "t.db", tmp_path, [], [], FakeWorker(),
        has_keys=lambda: False,
        settings_loader=lambda: {"auto_scan": {}, "scan_roots": []},
        notices_check=lambda c, s: (_ for _ in ()).throw(OSError))
    assert "notices" not in sched2.run_once()


def test_scheduler_skips_sync_when_disabled(tmp_path):
    make_conn(tmp_path).close()
    sched = ScanScheduler(
        tmp_path / "t.db", tmp_path,
        [FakeProvider("steam", [DetectedGame("1", "Portal", "C:\\P")])],
        [FakeConnector("gog", [OwnedGame("2", "Hades")])],
        FakeWorker(), has_keys=lambda: False,
        settings_loader=lambda: {"auto_scan": {"include_account_sync": False}})
    res = sched.run_once()
    assert "sync" not in res
    conn = db.connect(tmp_path / "t.db")
    assert [g["title"] for g in games_repo.list_games(conn)] == ["Portal"]


def test_refresh_folder_games_returns_new_without_adding(tmp_path):
    conn = make_conn(tmp_path)
    roots = [{"id": "folder-aaa", "path": "C:\\Games", "name": "Games",
              "enabled": True}]
    hades = DetectedGame("c:\\games\\hades", "Hades", "C:\\Games\\Hades",
                         exe_path="C:\\Games\\Hades\\Hades.exe")

    # brand-new game is REPORTED, not added (it awaits the review pop-up)
    res = scan_service.refresh_folder_games(
        conn, roots, scan_root=lambda path, *, skip_under=(): [hades])
    assert [c["title"] for c in res["folder-aaa"]["new"]] == ["Hades"]
    assert games_repo.list_games(conn) == []

    # once it's approved (added), refresh keeps it current, not "new"
    games_repo.add_detected_games(conn, "folder-aaa", [hades])
    res2 = scan_service.refresh_folder_games(
        conn, roots, scan_root=lambda path, *, skip_under=(): [hades])
    assert res2["folder-aaa"]["new"] == []
    assert res2["folder-aaa"]["refreshed"] == 1

    # gone from disk -> known game flagged not-installed, kept
    res3 = scan_service.refresh_folder_games(
        conn, roots, scan_root=lambda path, *, skip_under=(): [])
    assert res3["folder-aaa"]["missing"] == 1
    assert games_repo.list_games(conn)[0]["installed"] == 0


def test_refresh_folder_games_skips_disabled_roots(tmp_path):
    conn = make_conn(tmp_path)
    roots = [{"id": "folder-x", "path": "C:\\X", "name": "X", "enabled": False}]
    called = []
    scan_service.refresh_folder_games(
        conn, roots,
        scan_root=lambda path, *, skip_under=(): called.append(path) or [])
    assert called == []


def test_scheduler_run_once_refreshes_but_never_adds_new(tmp_path):
    make_conn(tmp_path).close()
    worker = FakeWorker()
    sched = ScanScheduler(
        tmp_path / "t.db", tmp_path, [], [], worker, has_keys=lambda: False,
        settings_loader=lambda: {"auto_scan": {},
            "scan_roots": [{"id": "folder-z", "path": "C:\\G", "name": "G",
                            "enabled": True}]},
        scan_root=lambda path, *, skip_under=(): [
            DetectedGame("c:\\g\\a", "Alpha", "C:\\G\\A",
                         exe_path="C:\\G\\A\\a.exe")])
    res = sched.run_once()
    # the background scan never silently adds a new folder game
    assert [c["title"] for c in res["folders"]["folder-z"]["new"]] == ["Alpha"]
    conn = db.connect(tmp_path / "t.db")
    assert games_repo.list_games(conn) == []
