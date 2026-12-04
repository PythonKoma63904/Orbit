"""A scan never undoes something the user did by hand.

Two of the user's own actions used to be reverted by the very next scan:

* **Fix match** (RH6 -> Rally Horizon 6) wrote the title, but `upsert_detected`
  rewrote every unlocked title on each scan, so the folder name came straight
  back. A real game was still "RH6" with its igdb_id set — a matched game
  wearing the name of the folder it lives in.
* **Re-link game** pointed a row at a new exe and folder, but locked nothing,
  so the next scan wrote the detector's old path over it — and a row the
  detector no longer reports at all (moved outside the linked folder) was swept
  to installed = 0 minutes after the user had told orbit where it was.

The audit's repro for both is `b_rules_4_5_and_C1_C2`.
"""
import sqlite3
import threading

from app import db
from app.db import games_repo
from app.providers.base import DetectedGame
from app.sync.base import OwnedGame


def make_conn(tmp_path, name="t.db"):
    conn = db.connect(tmp_path / name)
    db.migrate(conn)
    return conn


def rh6(**over):
    fields = dict(provider_game_id="d:\\games\\rh6", title="RH6",
                  install_dir="D:\\Games\\RH6", exe_path="D:\\Games\\RH6\\rh6.exe")
    fields.update(over)
    return DetectedGame(**fields)


def row(conn, gid=1):
    return dict(conn.execute("SELECT * FROM games WHERE id = ?", (gid,)).fetchone())


# --- Fix match ---------------------------------------------------------------

def test_a_scan_does_not_undo_fix_match(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "folder-abc", [rh6()])
    games_repo.rename_to_match(conn, 1, "Rally Horizon 6")

    games_repo.upsert_detected(conn, "folder-abc", [rh6()])

    g = row(conn)
    assert g["title"] == "Rally Horizon 6"
    assert g["sort_title"] == "rally horizon 6"


def test_a_scan_still_refreshes_everything_else_on_a_matched_game(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "folder-abc", [rh6()])
    games_repo.rename_to_match(conn, 1, "Rally Horizon 6")
    conn.execute("UPDATE games SET installed = 0 WHERE id = 1")
    conn.commit()

    games_repo.upsert_detected(conn, "folder-abc", [
        rh6(install_dir="E:\\Moved\\RH6", exe_path="E:\\Moved\\RH6\\rh6.exe")])

    g = row(conn)
    assert (g["install_dir"], g["exe_path"], g["installed"]) == (
        "E:\\Moved\\RH6", "E:\\Moved\\RH6\\rh6.exe", 1)


def test_picking_a_different_match_later_renames_again(tmp_path):
    """The reason `rename_to_match` was never a plain `title` lock: the caller
    skips a rename for a locked title (the user typed it), which would have made the
    SECOND Fix-match a no-op."""
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "folder-abc", [rh6()])
    games_repo.rename_to_match(conn, 1, "Rally Horizon 6")

    assert "title" not in games_repo.locked_set(conn, 1)   # the caller's test
    games_repo.rename_to_match(conn, 1, "Forza Horizon 5")

    assert row(conn)["title"] == "Forza Horizon 5"
    games_repo.upsert_detected(conn, "folder-abc", [rh6()])
    assert row(conn)["title"] == "Forza Horizon 5"


def test_a_store_rename_still_reaches_a_game_nobody_fixed(tmp_path):
    """The fix must not freeze every title — Steam renames games."""
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "steam", [
        DetectedGame("9104730", "Clockwork Captain: Global Tides", "C:\\S")])
    games_repo.upsert_detected(conn, "steam", [
        DetectedGame("9104730", "Clockwork Captain 2", "C:\\S")])
    assert row(conn)["title"] == "Clockwork Captain 2"


def test_a_title_the_user_typed_is_still_locked_against_scans(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "steam", [DetectedGame("620", "Portal 2", "C:\\X")])
    games_repo.update_user_fields(conn, 1, {"title": "My Portal"})
    games_repo.upsert_detected(conn, "steam", [DetectedGame("620", "Portal 2", "C:\\X")])
    assert row(conn)["title"] == "My Portal"


def test_reset_info_hands_the_name_back_to_the_scan(tmp_path):
    """"Reset info" means "stop pinning my edits" — including a Fix-match name."""
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "folder-abc", [rh6()])
    games_repo.rename_to_match(conn, 1, "Rally Horizon 6")
    games_repo.unlock_all(conn, 1)
    games_repo.upsert_detected(conn, "folder-abc", [rh6()])
    assert row(conn)["title"] == "RH6"


def test_a_blank_match_title_changes_nothing(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "folder-abc", [rh6()])
    games_repo.rename_to_match(conn, 1, "   ")
    assert row(conn)["title"] == "RH6"
    assert games_repo.locked_set(conn, 1) == set()


# --- Re-link -------------------------------------------------------------------

def relinked(tmp_path, *, provider="folder-abc"):
    """A row the user re-linked to a real exe that exists on disk."""
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, provider, [rh6()])
    new_dir = tmp_path / "Right"
    new_dir.mkdir()
    exe = new_dir / "right.exe"
    exe.write_bytes(b"MZ")
    games_repo.relink(conn, 1, str(exe), str(new_dir))
    return conn, str(exe), str(new_dir)


def test_a_scan_does_not_undo_relink(tmp_path):
    conn, exe, folder = relinked(tmp_path)

    games_repo.upsert_detected(conn, "folder-abc", [rh6()])   # old paths again

    g = row(conn)
    assert (g["exe_path"], g["install_dir"], g["installed"]) == (exe, folder, 1)


def test_the_folder_review_popup_does_not_undo_relink_either(tmp_path):
    conn, exe, folder = relinked(tmp_path)

    games_repo.add_detected_games(conn, "folder-abc", [rh6()])

    g = row(conn)
    assert (g["exe_path"], g["install_dir"]) == (exe, folder)


def test_a_relinked_game_the_scan_no_longer_reports_is_not_swept(tmp_path):
    """The user moved the game out of the linked folder and pointed orbit at it.
    The detector has stopped reporting the old path — which is exactly why it had
    to be re-linked — so the vanish sweep must not flip it back the moment it runs."""
    conn, exe, folder = relinked(tmp_path)

    result = games_repo.upsert_detected(conn, "folder-abc", [])

    assert result["missing"] == 0
    assert row(conn)["installed"] == 1


def test_a_relinked_game_whose_new_exe_is_gone_is_swept_like_any_other(tmp_path):
    conn, exe, folder = relinked(tmp_path)
    import os
    os.remove(exe)

    result = games_repo.upsert_detected(conn, "folder-abc", [])

    assert result["missing"] == 1
    g = row(conn)
    assert g["installed"] == 0
    assert g["exe_path"] == exe          # still there to re-link again, never blanked


def test_reset_info_keeps_where_the_user_said_the_game_lives(tmp_path):
    conn, exe, folder = relinked(tmp_path)
    games_repo.lock_fields(conn, 1, ["title", "summary"])

    games_repo.unlock_all(conn, 1)

    assert games_repo.locked_set(conn, 1) == {"exe_path", "install_dir"}
    games_repo.upsert_detected(conn, "folder-abc", [rh6()])
    assert row(conn)["exe_path"] == exe


def test_a_game_nobody_relinked_still_follows_the_detector(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "gog", [
        DetectedGame("1", "Pocket Comet", "C:\\Old", exe_path="C:\\Old\\g.exe")])
    games_repo.upsert_detected(conn, "gog", [
        DetectedGame("1", "Pocket Comet", "D:\\New", exe_path="D:\\New\\g.exe")])
    g = row(conn)
    assert (g["install_dir"], g["exe_path"]) == ("D:\\New", "D:\\New\\g.exe")


# --- the rules that must keep holding ------------------------------------------

def test_vanished_means_installed_zero_never_deleted(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "folder-abc", [rh6()])
    games_repo.record_session(conn, 1, "2026-01-01T00:00:00+00:00",
                              "2026-01-01T01:00:00+00:00", 3600)
    result = games_repo.upsert_detected(conn, "folder-abc", [])
    assert result["missing"] == 1
    g = row(conn)
    assert g["installed"] == 0 and g["total_playtime_secs"] == 3600


def test_what_the_user_set_survives_a_scan(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "folder-abc", [rh6()])
    games_repo.set_favorite(conn, 1, True)
    games_repo.set_notes(conn, 1, "keep me")
    games_repo.set_launch_args(conn, 1, "-windowed")
    games_repo.set_hidden(conn, 1, True)
    games_repo.set_user_rating(conn, 1, 9)
    games_repo.upsert_detected(conn, "folder-abc", [rh6()])
    g = row(conn)
    assert (g["favorite"], g["notes"], g["launch_args"], g["hidden"],
            g["user_rating"]) == (1, "keep me", "-windowed", 1, 9)


# --- two scans at once (PS-08, the row half) -------------------------------------

def _race_two_connections(tmp_path, first, second):
    """Run `first` and `second` (each: conn -> result) on two connections that
    both finish their "is it already there?" look before either inserts."""
    path = tmp_path / "race.db"
    c0 = db.connect(path)
    db.migrate(c0)
    c0.close()
    barrier = threading.Barrier(2)

    class Racing(sqlite3.Connection):
        def execute(self, sql, *a):
            cur = super().execute(sql, *a)
            if "FROM games WHERE provider" in sql and sql.lstrip().startswith("SELECT"):
                try:
                    barrier.wait(timeout=3)
                except threading.BrokenBarrierError:
                    pass       # the second look of the loser (it re-reads) — no wait
            return cur

    out = {}

    def work(name, fn):
        conn = sqlite3.connect(str(path), factory=Racing, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 10000")
        try:
            out[name] = fn(conn)
        except Exception as exc:                    # noqa: BLE001 — that IS the test
            out[name] = f"{type(exc).__name__}: {exc}"
        finally:
            conn.close()

    ts = [threading.Thread(target=work, args=("first", first)),
          threading.Thread(target=work, args=("second", second))]
    for t in ts:
        t.start()
    for t in ts:
        t.join(30)
    check = sqlite3.connect(str(path))
    rows = check.execute("SELECT COUNT(*) FROM games").fetchone()[0]
    check.close()
    return out, rows


def test_two_scans_inserting_the_same_new_game_do_not_collide(tmp_path):
    """The schedule and a click on Scan, in the same second, both saw "no row
    yet" and both inserted: the loser died on UNIQUE(provider, provider_game_id)."""
    d = DetectedGame("123", "New Game", "C:\\x", None, "steam://rungameid/123")
    out, rows = _race_two_connections(
        tmp_path,
        lambda c: games_repo.upsert_detected(c, "steam", [d]),
        lambda c: games_repo.upsert_detected(c, "steam", [d]))
    assert all(isinstance(v, dict) for v in out.values()), out
    assert rows == 1
    assert sorted(v["added"] for v in out.values()) == [0, 1]


def test_a_scan_and_a_sync_inserting_the_same_game_do_not_collide(tmp_path):
    d = DetectedGame("123", "New Game", "C:\\x", None, "steam://rungameid/123")
    out, rows = _race_two_connections(
        tmp_path,
        lambda c: games_repo.upsert_detected(c, "steam", [d]),
        lambda c: games_repo.upsert_owned(c, "steam", [OwnedGame("123", "New Game")]))
    assert all(isinstance(v, dict) for v in out.values()), out
    assert rows == 1
