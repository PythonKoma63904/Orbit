"""Four edges of the folder scanner and the Steam detector that lied or leaked.

* `best_exe_in(None)` walked the CURRENT WORKING DIRECTORY (`Path("")` is `.`) —
  and could hand back orbit's own exe as "the game".
* An unreadable linked folder (permission, a network share that stalled) came
  back as `[]` — "no games here" — and the vanish sweep flipped every game in it
  to installed = 0. A folder that is MISSING still means that (unplugged drive);
  one that cannot be READ means nothing.
* Linking `D:\\Games` listed `SteamLibrary` as a game.
* A Steam manifest with an empty `installdir` made `install_dir` the whole
  `steamapps\\common` folder, which the playtime watcher then treated as "this
  game's folder" and credited every Steam process to it.
"""
import pathlib

import pytest

from app import db, scan_service, scanner
from app.db import games_repo
from app.providers import steam


def _mk(root, rel, size=10):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"MZ" + b"0" * size)
    return p


# --- PS-17 ------------------------------------------------------------------------

@pytest.mark.parametrize("nothing", [None, "", "   "])
def test_no_folder_means_no_exe_not_the_working_directory(tmp_path, monkeypatch, nothing):
    _mk(tmp_path, "orbit_like.exe")
    monkeypatch.chdir(tmp_path)
    assert scanner.best_exe_in(nothing) is None


def test_a_real_folder_still_finds_its_exe(tmp_path):
    exe = _mk(tmp_path, "Game/game.exe")
    assert scanner.best_exe_in(str(tmp_path / "Game")) == str(exe)


# --- PS-13 ------------------------------------------------------------------------

def _unreadable(monkeypatch, root):
    real = pathlib.Path.iterdir

    def iterdir(self):
        if str(self) == str(root):
            raise PermissionError(5, "Access is denied")
        return real(self)
    monkeypatch.setattr(pathlib.Path, "iterdir", iterdir)


def test_an_unreadable_root_raises_instead_of_claiming_no_games(tmp_path, monkeypatch):
    root = tmp_path / "Games"
    _mk(root, "Alpha/alpha.exe")
    _unreadable(monkeypatch, root)
    with pytest.raises(OSError):
        scanner.scan_root(root)


def test_a_missing_root_is_still_just_empty(tmp_path):
    assert scanner.scan_root(tmp_path / "nope") == []


def test_an_unreadable_root_does_not_sweep_its_games_to_not_installed(tmp_path, monkeypatch):
    root = tmp_path / "Games"
    _mk(root, "Alpha/alpha.exe")
    _mk(root, "Beta/beta.exe")
    fid = scanner.source_id_for_path(root)
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    games_repo.add_detected_games(conn, fid, scanner.scan_root(root))
    roots = [{"id": fid, "path": str(root), "enabled": True}]

    _unreadable(monkeypatch, root)
    result = scan_service.refresh_folder_games(conn, roots, scan_root=scanner.scan_root)

    assert "error" in result[fid]
    assert [r[0] for r in conn.execute("SELECT installed FROM games")] == [1, 1]


# --- PS-18 ------------------------------------------------------------------------

def test_a_launcher_library_inside_the_linked_folder_is_not_a_game(tmp_path):
    foo = _mk(tmp_path, "SteamLibrary/steamapps/common/Foo/Foo.exe").parent
    _mk(tmp_path, "Celeste/Celeste.exe")
    games = scanner.scan_root(tmp_path, skip_under=[str(foo)])
    assert [g.title for g in games] == ["Celeste"]


def test_a_folder_that_is_itself_a_launcher_game_is_still_skipped(tmp_path):
    _mk(tmp_path, "Portal 2/portal2.exe")
    assert scanner.scan_root(tmp_path, skip_under=[str(tmp_path / "Portal 2")]) == []


def test_a_sibling_whose_name_merely_starts_the_same_is_not_swallowed(tmp_path):
    """`Steam` must not hide `SteamWorld Dig` — compare folders, not prefixes."""
    _mk(tmp_path, "SteamWorld Dig/dig.exe")
    skip = [str(tmp_path / "Steam" / "steamapps" / "common" / "Foo")]
    assert [g.title for g in scanner.scan_root(tmp_path, skip_under=skip)] == [
        "SteamWorld Dig"]


# --- PS-20 ------------------------------------------------------------------------

def _steam_with_manifest(tmp_path, installdir_line):
    from tests.test_steam import make_steam_tree
    root = make_steam_tree(tmp_path)
    (root / "steamapps" / "appmanifest_777.acf").write_text(
        '"AppState"\n{\n\t"appid"\t\t"777"\n\t"name"\t\t"No Folder"\n'
        '\t"StateFlags"\t\t"4"\n' + installdir_line + "}", encoding="utf-8")
    return steam.SteamProvider(steam_root_finder=lambda: root)


@pytest.mark.parametrize("line", ['\t"installdir"\t\t""\n', ""])
def test_a_manifest_with_no_installdir_does_not_claim_the_whole_common_folder(
        tmp_path, line):
    games = {g.provider_game_id: g
             for g in _steam_with_manifest(tmp_path, line).detect_installed()}
    assert games["777"].install_dir is None
    assert games["777"].launch_uri == "steam://rungameid/777"   # still playable
    assert games["620"].install_dir.endswith("Portal 2")          # others untouched
