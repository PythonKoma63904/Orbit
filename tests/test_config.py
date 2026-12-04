import json
import threading
import time
from pathlib import Path

from app import config


def test_data_dir_linux_uses_xdg_data_home(monkeypatch):
    monkeypatch.setattr(config.sys, "platform", "linux")
    monkeypatch.delenv("UNILIB_DATA_DIR", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", "/home/me/.xdg")
    assert config.get_data_dir() == Path("/home/me/.xdg") / "Universal Library"


def test_data_dir_linux_defaults_to_local_share(monkeypatch):
    monkeypatch.setattr(config.sys, "platform", "linux")
    monkeypatch.delenv("UNILIB_DATA_DIR", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setattr(config.Path, "home", staticmethod(lambda: Path("/home/me")))
    assert config.get_data_dir() == Path("/home/me/.local/share/Universal Library")


def test_data_dir_windows_uses_appdata(monkeypatch):
    monkeypatch.setattr(config.sys, "platform", "win32")
    monkeypatch.delenv("UNILIB_DATA_DIR", raising=False)
    monkeypatch.setenv("APPDATA", "C:\\Users\\me\\AppData\\Roaming")
    assert config.get_data_dir() == Path("C:\\Users\\me\\AppData\\Roaming") / "Universal Library"


def test_ensure_data_layout_creates_all_folders(tmp_path):
    config.ensure_data_layout(tmp_path)
    for sub in ["media/covers", "media/backgrounds", "media/icons",
                "media/screenshots", "exports", "logs"]:
        assert (tmp_path / sub).is_dir()


def test_data_dir_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("UNILIB_DATA_DIR", str(tmp_path))
    assert config.get_data_dir() == tmp_path


def test_settings_defaults_when_file_missing(tmp_path):
    settings = config.load_settings(tmp_path)
    assert settings["port"] == 8756
    assert settings["scan_roots"] == []
    # art-driven accent tint is on by default (the art-led look)
    assert settings["display"]["art_accent"] is True


def test_settings_roundtrip(tmp_path):
    settings = config.load_settings(tmp_path)
    settings["scan_roots"] = ["D:\\Games"]
    config.save_settings(tmp_path, settings)
    assert config.load_settings(tmp_path)["scan_roots"] == ["D:\\Games"]


def test_settings_deep_merge_backfills_new_nested_defaults(tmp_path):
    # an older settings.json: a display block written before later keys existed
    (tmp_path / "settings.json").write_text(json.dumps({
        "igdb_client_id": "abc",
        "display": {"theme": "oled", "home_rows": {"continue_playing": False}},
    }), encoding="utf-8")
    s = config.load_settings(tmp_path)
    # user values preserved
    assert s["igdb_client_id"] == "abc"
    assert s["display"]["theme"] == "oled"
    assert s["display"]["home_rows"]["continue_playing"] is False
    # newly-added nested defaults backfilled (a shallow update would drop these)
    assert s["display"]["start_page"] == "home"
    assert s["display"]["default_sort"] == "title"
    assert s["display"]["home_rows"]["recommended"] is True   # sibling rows kept
    assert isinstance(s["display"]["nav"], dict)
    assert s["port"] == 8756                                  # top-level default intact


def test_settings_deep_merge_replaces_lists_wholesale(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({
        "scan_roots": [{"id": "folder-a", "path": "D:\\G", "name": "G", "enabled": True}],
        "display": {"hidden_providers": ["epic"]},
    }), encoding="utf-8")
    s = config.load_settings(tmp_path)
    assert s["scan_roots"] == [{"id": "folder-a", "path": "D:\\G", "name": "G", "enabled": True}]
    assert s["display"]["hidden_providers"] == ["epic"]


def test_concurrent_saves_never_race(tmp_path):
    # waitress serves the API on several threads, and the Settings colour picker
    # fires a PUT /api/settings for every step as you drag — many near-
    # simultaneous writes. A fixed temp name (settings.json.tmp) made those
    # writes clobber each other (one thread's replace hit a temp another had
    # already moved/was writing), surfacing on screen as an error. Each save
    # must use its own temp so concurrency is safe and the file stays valid JSON.
    config.save_settings(tmp_path, config.load_settings(tmp_path))
    errors: list[Exception] = []

    def hammer(i):
        try:
            for _ in range(40):
                s = config.load_settings(tmp_path)
                s["display"]["accent"] = "#%06x" % (i * 1000 % 0xFFFFFF)
                config.save_settings(tmp_path, s)
        except Exception as exc:  # noqa: BLE001 - the test records, not raises
            errors.append(exc)

    ts = [threading.Thread(target=hammer, args=(i,)) for i in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert not errors, f"concurrent saves raced: {errors[0]!r}"
    # the file is intact, parseable JSON (not a half-written / clobbered file)
    assert isinstance(config.load_settings(tmp_path)["display"]["accent"], str)


def _bad_copies(base):
    return sorted(p.read_bytes() for p in base.glob("settings.json.bad*"))


def test_corrupt_settings_file_falls_back_to_defaults(tmp_path):
    # A hand-edit typo (or a disk hiccup) must not brick the app: every route
    # and the boot path call load_settings, so a raising json.loads turned one
    # bad character into "the app won't start". Fail soft: keep the broken file
    # aside for recovery (it holds the API keys) and return defaults.
    (tmp_path / "settings.json").write_text(
        '{"port": 8756, "igdb_client_id": "abc",,}', encoding="utf-8")
    settings = config.load_settings(tmp_path)
    assert settings["port"] == 8756                      # defaults, not a crash
    assert settings["igdb_client_id"] == ""
    copies = _bad_copies(tmp_path)                       # recoverable copy kept
    assert len(copies) == 1 and b'"abc"' in copies[0]


def test_every_unreadable_version_of_the_file_is_kept(tmp_path):
    """There used to be ONE `settings.json.bad`, never overwritten — so the
    SECOND time a typo happened, the new broken file (holding the current keys)
    was not kept at all, and boot then saved defaults over it (PERS-08). Each
    unreadable version gets its own dated copy; an earlier one is never
    touched."""
    (tmp_path / "settings.json").write_text('{"a":,}', encoding="utf-8")
    config.load_settings(tmp_path)
    first = _bad_copies(tmp_path)
    (tmp_path / "settings.json").write_text('{"b":,}', encoding="utf-8")
    config.load_settings(tmp_path)
    assert _bad_copies(tmp_path) == sorted(first + [b'{"b":,}'])


def test_the_same_broken_bytes_are_kept_once(tmp_path):
    """orbit is started many times with the same broken file in place — one
    copy, not one per start."""
    (tmp_path / "settings.json").write_text('{"a":,}', encoding="utf-8")
    for _ in range(3):
        config.forget_cached_settings()         # a fresh process, as at boot
        config.load_settings(tmp_path)
    assert _bad_copies(tmp_path) == [b'{"a":,}']


def test_a_typo_never_costs_the_user_the_file_even_with_an_old_bad_copy(tmp_path):
    """PERS-08, the measured case. An old `settings.json.bad` from an earlier
    incident is lying around; the user makes a one-comma typo; orbit boots
    (load, then the first-run save) — and the keys were gone for good: the old
    copy was "never overwritten", so the new file wasn't kept, and the boot
    save replaced it with defaults."""
    (tmp_path / "settings.json.bad").write_text('{"ancient": 1,,}', encoding="utf-8")
    typo = '{"igdb_client_id": "MYKEY", "display": {"theme": "oled"},}'
    (tmp_path / "settings.json").write_text(typo, encoding="utf-8")

    settings = config.load_settings(tmp_path)          # __main__: load...
    config.save_settings(tmp_path, settings)           # ...then save at boot

    assert (tmp_path / "settings.json").read_text(encoding="utf-8") == typo, (
        "boot replaced the file it couldn't read with defaults")
    assert typo.encode() in _bad_copies(tmp_path), "the broken file was not kept"
    assert (tmp_path / "settings.json.bad").read_text(encoding="utf-8") == (
        '{"ancient": 1,,}')
    # and fixing the typo by hand brings everything back
    (tmp_path / "settings.json").write_text(typo.replace("},}", "}}"),
                                            encoding="utf-8")
    assert config.load_settings(tmp_path)["igdb_client_id"] == "MYKEY"


def test_a_real_change_after_an_unreadable_load_is_saved(tmp_path):
    """Leaving the broken file alone is only for a save that changes NOTHING
    (boot's). Once the user changes a setting, it must stick — the copy is kept."""
    (tmp_path / "settings.json").write_text('{"a":,}', encoding="utf-8")
    config.load_settings(tmp_path)
    config.update_settings(tmp_path, lambda s: s["display"].update(theme="oled"))
    assert config.load_settings(tmp_path)["display"]["theme"] == "oled"
    assert _bad_copies(tmp_path) == [b'{"a":,}']


def test_a_file_saved_by_powershell_with_a_byte_order_mark_is_read(tmp_path):
    """Windows PowerShell 5.1 `Set-Content -Encoding UTF8` writes a BOM. The
    file was perfectly valid and read as corrupt: every setting reset and the
    welcome wizard came back (PERS-08)."""
    body = json.dumps({"igdb_client_id": "MYKEY", "display": {"theme": "oled"}})
    (tmp_path / "settings.json").write_bytes(b"\xef\xbb\xbf" + body.encode())
    s = config.load_settings(tmp_path)
    assert s["igdb_client_id"] == "MYKEY" and s["display"]["theme"] == "oled"
    assert _bad_copies(tmp_path) == []


def test_a_utf16_file_is_read_and_never_stops_orbit_starting(tmp_path):
    """`>` and `Out-File` in PowerShell 5.1 write UTF-16. Decoding happened
    OUTSIDE the try, so a UnicodeDecodeError took boot down (RT-23)."""
    body = json.dumps({"igdb_client_id": "MYKEY"})
    for raw in (body.encode("utf-16"), b"\xfe\xff" + body.encode("utf-16-be")):
        (tmp_path / "settings.json").write_bytes(raw)
        config.forget_cached_settings()
        assert config.load_settings(tmp_path)["igdb_client_id"] == "MYKEY"


def test_bytes_that_are_no_text_at_all_fall_back_instead_of_crashing(tmp_path):
    (tmp_path / "settings.json").write_bytes(b'{"a": "\x80\x81"}')
    assert config.load_settings(tmp_path)["port"] == 8756
    assert len(_bad_copies(tmp_path)) == 1


def test_values_of_the_wrong_kind_are_replaced_by_the_default(tmp_path):
    """The merge used to keep whatever the file said: `{"display": {"nav":
    "all"}}` broke every later read of a section toggle, a string port stopped
    orbit starting, and a string interval stopped automatic scanning. One rule
    for the file and for PUT /api/settings (config._problem)."""
    (tmp_path / "settings.json").write_text(json.dumps({
        "port": "abc", "onboarded": "yes", "scan_roots": "C:\\Games",
        "igdb_client_id": "MYKEY",
        "auto_scan": {"interval_hours": "twice a day", "on_start": False},
        "save_backup": {"keep": 0},
        "display": {"nav": "all", "sidebar_w": "wide", "theme": "oled",
                    "home_order": "added", "couch": {"sounds": 1}},
        "game_art": ["not", "a", "map"],
    }), encoding="utf-8")
    s = config.load_settings(tmp_path)
    d = config.DEFAULT_SETTINGS
    assert s["port"] == d["port"] and s["onboarded"] is False
    assert s["scan_roots"] == [] and s["game_art"] == {}
    assert s["auto_scan"]["interval_hours"] == 6
    assert s["auto_scan"]["on_start"] is False             # the good value stays
    assert s["save_backup"]["keep"] == 5                   # out of range
    assert s["display"]["nav"] == d["display"]["nav"]
    assert s["display"]["sidebar_w"] == 230
    assert s["display"]["home_order"] is None
    assert s["display"]["couch"]["sounds"] is False
    assert s["display"]["theme"] == "oled" and s["igdb_client_id"] == "MYKEY"


def test_settings_orbit_no_longer_reads_are_pruned(tmp_path):
    """A real file still carried `cover_achievements: true`, a `look` nothing
    read, and a Home row (`patch_notes`) that was removed — in the row toggles
    AND in the saved row order (S14/S15)."""
    (tmp_path / "settings.json").write_text(json.dumps({"display": {
        "cover_achievements": True, "look": "oled",
        "home_rows": {"patch_notes": True, "deals": False},
        "home_order": ["deals", "patch_notes", "added"],
        "couch": {"look": "oled"}}}), encoding="utf-8")
    d = config.load_settings(tmp_path)["display"]
    assert "cover_achievements" not in d and "look" not in d
    assert "patch_notes" not in d["home_rows"] and d["home_rows"]["deals"] is False
    assert d["home_order"] == ["deals", "added"]
    assert d["couch"]["look"] == "oled", "couch mode's OWN look is a live setting"
    config.update_settings(tmp_path, lambda s: s["display"].update(theme="light"))
    raw = json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
    assert "cover_achievements" not in raw["display"]


def test_dead_keys_are_really_dead():
    """A key on the prune list that the schema still declares would be thrown
    away on every load."""
    for path in config.DEAD_KEYS:
        node = config.DEFAULT_SETTINGS
        for p in path[:-1]:
            node = node.get(p) if isinstance(node, dict) else None
        assert not (isinstance(node, dict) and path[-1] in node), path


# --- one writer at a time, and only what changed (FE-4 / PERS-12) -----------

def _slow_writes(monkeypatch, delay=0.25):
    from app import atomic
    real = atomic.write_text

    def slow(*a, **k):
        time.sleep(delay)
        return real(*a, **k)
    monkeypatch.setattr(atomic, "write_text", slow)


def test_two_writers_changing_different_settings_both_survive(tmp_path, monkeypatch):
    """A settings write is read, change, write. Two in flight at once: the
    second one saved the copy it had read BEFORE the first one landed, and
    the first change was gone — measured with the sidebar width and a toggle."""
    config.save_settings(tmp_path, config.load_settings(tmp_path))
    _slow_writes(monkeypatch)

    def width():
        config.update_settings(tmp_path, lambda s: s["display"].update(sidebar_w=300))

    def wall():
        config.update_settings(tmp_path, lambda s: s["display"].update(wall_only=True))
    a = threading.Thread(target=width)
    b = threading.Thread(target=wall)
    a.start(); time.sleep(0.05); b.start()
    a.join(); b.join()
    d = config.load_settings(tmp_path)["display"]
    assert d["sidebar_w"] == 300 and d["wall_only"] is True, d


def test_a_read_that_overlaps_a_save_is_never_memoised(tmp_path, monkeypatch):
    """PERS-20. The memo is keyed on (mtime, size), which cannot tell two
    same-size writes inside one filesystem tick apart. A read that started
    before a save and finished after it cached the OLD content under the NEW
    stamp, and served it until the file changed again. The stamp is frozen
    here so that is the only way to fail."""
    from app import atomic
    s = config.load_settings(tmp_path)
    s["display"]["theme"] = "oled"
    config.save_settings(tmp_path, s)
    frozen = config._stamp(config.settings_path(tmp_path))
    monkeypatch.setattr(config, "_stamp", lambda _p: frozen)
    config.forget_cached_settings()

    newer = config.load_settings(tmp_path)
    newer["display"]["theme"] = "nebula"
    fired = []

    def overlapping(reader):
        def read(*a, **k):
            out = reader(*a, **k)               # the OLD bytes are in hand...
            if not fired:
                fired.append(1)
                config.save_settings(tmp_path, newer)   # ...as a save lands
            return out
        return read
    monkeypatch.setattr(atomic, "read_bytes", overlapping(atomic.read_bytes))
    monkeypatch.setattr(atomic, "read_text", overlapping(atomic.read_text))
    config.forget_cached_settings()             # so the next load really reads
    config.load_settings(tmp_path)              # the overlapping read
    assert fired, "the read never happened, so this measured nothing"
    assert config.load_settings(tmp_path)["display"]["theme"] == "nebula"


def test_a_failed_change_writes_nothing_and_a_no_op_writes_nothing(tmp_path):
    config.save_settings(tmp_path, config.load_settings(tmp_path))
    before = (tmp_path / "settings.json").stat().st_mtime_ns

    def boom(s):
        s["display"]["theme"] = "oled"
        raise RuntimeError("half way")
    try:
        config.update_settings(tmp_path, boom)
    except RuntimeError:
        pass
    config.update_settings(tmp_path, lambda s: None)
    assert (tmp_path / "settings.json").stat().st_mtime_ns == before
    assert config.load_settings(tmp_path)["display"]["theme"] == "midnight"


def test_only_config_writes_the_settings_file():
    """Every writer goes through update_settings, which holds the one lock
    from the read to the write. A module that loads, edits and calls
    save_settings itself is the lost update this lock exists to stop. (Boot
    in __main__ saves once, before anything else runs.)"""
    import re
    root = Path(__file__).resolve().parent.parent / "app"
    offenders = []
    for p in root.rglob("*.py"):
        if "__pycache__" in p.parts or p.name in ("config.py", "__main__.py"):
            continue
        if re.search(r"\bsave_settings\(", p.read_text(encoding="utf-8")):
            offenders.append(p.name)
    assert not offenders, f"these write settings.json outside update_settings: {offenders}"


# --- what PUT /api/settings accepts (config.apply_patch) --------------------

def _patched(patch, start=None):
    s = config.load_settings(Path("Z:/nowhere-at-all")) if start is None else start
    return config.apply_patch(s, patch)


def test_a_patch_merges_groups_and_replaces_lists_and_maps():
    s = _patched({"display": {"sidebar_w": 300, "nav": {"store": False},
                              "hidden_providers": ["epic"],
                              "accents": {"oled": "#ff0000"}},
                  "game_art": {"1": {"hero": "a.jpg"}}})
    d = s["display"]
    assert d["sidebar_w"] == 300 and d["theme"] == "midnight"   # siblings kept
    assert d["nav"]["store"] is False and d["nav"]["favorites"] is True
    assert d["hidden_providers"] == ["epic"]
    s = config.apply_patch(s, {"display": {"accents": {}}, "game_art": {}})
    assert s["display"]["accents"] == {} and s["game_art"] == {}, (
        "a map is replaced whole — that is how a reset clears it")


def test_null_puts_a_setting_back_to_its_default():
    s = _patched({"display": {"home_order": ["added"], "sidebar_w": 300}})
    s = config.apply_patch(s, {"display": {"home_order": None, "sidebar_w": None}})
    assert "home_order" not in s["display"] and "sidebar_w" not in s["display"]
    import pytest
    with pytest.raises(config.SettingsError):
        _patched({"display": None})              # never a whole group at once
    with pytest.raises(config.SettingsError):
        _patched({"display": {"couch": None}})


def test_a_value_of_the_wrong_kind_is_refused():
    """S16: `{"port": "abc"}` was accepted and stopped orbit starting; a string
    interval stopped the scheduler; only dict-vs-scalar was checked."""
    import pytest
    for bad in ({"port": "abc"}, {"port": 0}, {"port": True},
                {"auto_scan": {"interval_hours": "6"}},
                {"auto_scan": {"interval_hours": 999}},
                {"save_backup": {"keep": 0}}, {"onboarded": "yes"},
                {"display": {"show_titles": 1}}, {"display": {"theme": 3}},
                {"display": {"hidden_providers": "epic"}},
                {"display": {"home_order": "added"}}, {"display": "oops"},
                {"hacker": 1}):
        with pytest.raises(config.SettingsError):
            _patched(bad)
    assert _patched({"port": 9999})["port"] == 9999


def test_hotkeys_orbit_cannot_register_are_refused_by_name():
    """S5: "Saved ✓" for combos the listener silently dropped."""
    import pytest
    for spec in ("f9", "ctrl+alt+enter", "bogus+j", "ctrl+alt+é"):
        with pytest.raises(config.SettingsError) as err:
            _patched({"hotkeys": {"journal": spec}})
        assert err.value.field == "hotkeys.journal"
        assert "journal" in str(err.value).lower()
    with pytest.raises(config.SettingsError) as err:
        _patched({"hotkeys": {"summon": "Ctrl + Alt + J"}})   # = the journal's
    assert err.value.field == "hotkeys.summon"
    assert _patched({"hotkeys": {"journal": "ctrl+alt+f5"}})["hotkeys"]["journal"]
    assert _patched({"hotkeys": {"summon": "ctrl+alt+space"}})
    # a hand-edited file with a junk combo can't block an unrelated change
    start = config.load_settings(Path("Z:/nowhere-at-all"))
    start["hotkeys"]["summon"] = "nonsense"
    assert config.apply_patch(start, {"hotkeys": {"enabled": False}})


def test_the_couch_hotkey_is_a_third_shortcut_judged_like_the_others(tmp_path):
    """r35: "open couch mode" from anywhere — the key a handheld's back button
    is mapped to. Its own combo, refused when it is another one's."""
    import pytest
    s = config.load_settings(tmp_path)
    assert s["hotkeys"]["couch"] == "ctrl+alt+c"
    s = config.apply_patch(s, {"hotkeys": {"couch": "f18"}})
    assert s["hotkeys"]["couch"] == "f18"
    with pytest.raises(config.SettingsError) as err:
        config.apply_patch(s, {"hotkeys": {"couch": "ctrl+alt+o"}})   # = summon
    assert err.value.field == "hotkeys.couch"
    assert "couch" in str(err.value).lower()


def test_scan_roots_round_trips_object_shape(tmp_path):
    s = config.load_settings(tmp_path)
    s["scan_roots"] = [{"id": "folder-aaa", "path": "D:\\Games",
                        "name": "Games", "enabled": True}]
    config.save_settings(tmp_path, s)
    out = config.load_settings(tmp_path)["scan_roots"]
    assert out == [{"id": "folder-aaa", "path": "D:\\Games",
                    "name": "Games", "enabled": True}]


# --- the settings memo (2026-08-26) -----------------------------------------

def test_settings_are_not_re_read_from_disk_on_every_call(tmp_path, monkeypatch):
    """One endpoint (`/api/metadata/status`, polled every 2 s by the taskbar)
    read, parsed and deep-merged settings.json ~43,000 times a day to answer a
    boolean — and each read took the same per-path lock that writes use, so the
    re-reads serialised the server's threads against each other.
    """
    from app import atomic, config
    config.ensure_data_layout(tmp_path)
    config.save_settings(tmp_path, config.load_settings(tmp_path))

    reads = []
    real = atomic.read_bytes
    monkeypatch.setattr(atomic, "read_bytes",
                        lambda *a, **k: (reads.append(1), real(*a, **k))[1])
    for _ in range(20):
        config.load_settings(tmp_path)
    assert len(reads) <= 1, (
        f"settings.json was read {len(reads)} times for 20 identical calls")


def test_a_saved_change_is_visible_immediately(tmp_path):
    """The memo must never serve a stale answer — the whole app reads its
    settings through this, so a stuck value would look like a setting that
    silently refuses to change.
    """
    from app import config
    config.ensure_data_layout(tmp_path)
    config.load_settings(tmp_path)                  # prime the memo
    s = config.load_settings(tmp_path)
    s["port"] = 9999
    config.save_settings(tmp_path, s)
    assert config.load_settings(tmp_path)["port"] == 9999


def test_an_edit_behind_our_back_is_picked_up(tmp_path):
    """A user edits settings.json by hand while orbit is running — the file's
    own stamp, not our bookkeeping, decides whether the memo is still good.
    """
    import json
    import time
    from app import config
    config.ensure_data_layout(tmp_path)
    config.save_settings(tmp_path, config.load_settings(tmp_path))
    config.load_settings(tmp_path)                  # prime
    time.sleep(0.01)
    p = config.settings_path(tmp_path)
    raw = json.loads(p.read_text(encoding="utf-8"))
    raw["port"] = 4321
    p.write_text(json.dumps(raw), encoding="utf-8")
    assert config.load_settings(tmp_path)["port"] == 4321


def test_a_caller_cannot_poison_the_memo(tmp_path):
    """Callers mutate what they are handed (`settings["display"]["x"] = …`).
    Handing out the cached dict itself would make one caller's edit everybody's.
    """
    from app import config
    config.ensure_data_layout(tmp_path)
    config.save_settings(tmp_path, config.load_settings(tmp_path))
    first = config.load_settings(tmp_path)
    first["display"]["theme"] = "poisoned"
    first["scan_roots"].append({"id": "x"})
    second = config.load_settings(tmp_path)
    assert second["display"]["theme"] != "poisoned"
    assert second["scan_roots"] == []
