"""Wallpaper that changes by itself, and follows the game being played
(r25-wp-rotation, r25-wp-nowplaying; app/wallpaper_auto.py).

What these pin, in the order the mistakes would happen:

* the PICK is pure: a different game on each screen, never a picture that
  would be blown up into a blur on THAT screen (a 4K screen and a 1440p one
  take different pictures), and never the game a screen just showed;
* the TICK: nothing happens while both switches are off (the default); the
  first pair goes up as soon as rotation is on, the next one only when the
  interval has passed; a picture the user put up themselves is never replaced
  at the very next tick;
* FOLLOW: a game that has really been running for a minute spreads across the
  desk with its logo on the main screen — a launcher stub that lives a few
  seconds never flashes a wallpaper (the watcher's own hand-off rule);
* while a followed game plays, rotation waits, and after it closes the game's
  picture stays a full interval;
* switching both off puts back the wallpaper there was before — remembered on
  disk, not in the one-shot Undo, and only on screens orbit itself changed;
* the switches are settings (OFF by default) that a restore brings back; the
  remembered wallpaper is this PC's and never travels in a backup.

No test here may reach the real desktop: everything uses FakeDesktop.
"""
from datetime import datetime, timedelta, timezone

import pytest

from app import config, db
from app import wallpaper as wp
from app import wallpaper_auto as wa
from tests.wallpaper_fake import TWO_SCREEN_DESK, SIDE, BIG, FakeDesktop

pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

SHARP = (3840, 1240)     # sharp banners: 1.74x on the 4K, 1.16x on the 1440p
HALF = (1920, 620)       # the other half: 3.48x on the 4K, 2.32x on the 1440p
TINY = (940, 300)        # a screenshot-sized picture: a blur everywhere


# ------------------------------------------------------------------- pick --

def _c(gid, size):
    return {"id": gid, "w": size[0], "h": size[1]}


def test_each_screen_gets_a_different_game():
    got = wa.pick(TWO_SCREEN_DESK, [_c(1, SHARP), _c(2, SHARP), _c(3, SHARP)], {}, {})
    assert set(got) == {BIG, SIDE}
    assert got[BIG] != got[SIDE]


def test_a_picture_that_would_be_a_blur_on_a_screen_is_skipped_there():
    """1920-wide banners are 3.5x on the 4K screen: never put up there.
    Sharp 3840-wide ones (1.74x) are what the concept called sharp."""
    got = wa.pick(TWO_SCREEN_DESK, [_c(1, HALF), _c(2, TINY), _c(3, SHARP)], {}, {})
    assert got[BIG] == 3, got
    assert SIDE not in got or got[SIDE] != 2, "a 940px screenshot is a blur on any screen"


def test_the_users_sharp_banners_qualify_for_the_users_4k_screen():
    """The bar has to let real art through: if the 4K screen could take
    none of the banners, the main screen would never change at all."""
    up = wp.plan(TWO_SCREEN_DESK, *SHARP, BIG)[0]["upscale"]
    assert up <= wp.BLURRY_AT < wp.plan(TWO_SCREEN_DESK, *HALF, BIG)[0]["upscale"]


def test_no_screen_gets_the_game_it_just_showed():
    shown = {1: 5, 2: 5}
    on_screen = {BIG: 1, SIDE: 2}
    got = wa.pick(TWO_SCREEN_DESK, [_c(1, SHARP), _c(2, SHARP)], shown, on_screen)
    assert got == {BIG: 2, SIDE: 1}, "two games swap rather than repeat"


def test_the_least_recently_shown_game_goes_up_next():
    cands = [_c(g, SHARP) for g in (1, 2, 3, 4, 5)]
    shown = {1: 3, 2: 3, 3: 1}           # 4 and 5 never shown
    got = wa.pick(TWO_SCREEN_DESK, cands, shown, {})
    assert set(got.values()) == {4, 5}


def test_nothing_sharp_enough_leaves_the_screen_as_it_is():
    assert wa.pick(TWO_SCREEN_DESK, [_c(1, TINY)], {}, {}) == {}


def test_due_only_after_the_interval():
    t = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    assert wa.due(None, t, 30)
    assert not wa.due(t, t + timedelta(minutes=29), 30)
    assert wa.due(t, t + timedelta(minutes=30), 30)


def test_the_settings_are_read_forgivingly():
    """settings.json is hand-editable; a typo must mean 'the default', not a
    dead worker thread."""
    cfg = wa.settings_of({"wallpaper": {"every_mins": "often", "source": "x",
                                        "rotate": 1, "collection_id": "a"}})
    assert cfg == {"rotate": False, "every_mins": 30, "source": "most_played",
                   "collection_id": 0, "follow_play": False}
    cfg = wa.settings_of({"wallpaper": {"rotate": True, "every_mins": 1440,
                                        "source": "favorites"}})
    assert cfg["rotate"] and cfg["every_mins"] == 1440
    assert cfg["source"] == "favorites"


def test_both_switches_are_off_by_default():
    """The note on concept 4: make it a toggle, and default it to off."""
    w = config.DEFAULT_SETTINGS["wallpaper"]
    assert w["rotate"] is False and w["follow_play"] is False


# --------------------------------------------------------------- the tick --

class Clock:
    def __init__(self):
        self.t = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)

    def now(self):
        return self.t

    def advance(self, **kw):
        self.t += timedelta(**kw)


class Watcher:
    """The two things the follower reads from the playtime watcher."""

    def __init__(self):
        self.playing = {}            # game id -> (seconds seen, started_at)

    def active_game_ids(self):
        return list(self.playing)

    def session_secs(self, gid):
        return self.playing[gid][0] if gid in self.playing else None

    def session_started_at(self, gid):
        return self.playing[gid][1] if gid in self.playing else None


def _art(media, name, size, colour=(60, 40, 120)):
    p = media / "backgrounds" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, colour).save(p)
    return f"backgrounds/{name}"


@pytest.fixture()
def lib(tmp_path):
    data = tmp_path / "data"
    config.ensure_data_layout(data)
    conn = db.connect(data / "library.db")
    db.migrate(conn)
    media = data / "media"
    games = [  # title, playtime h, favourite, art size
        ("Factorio", 900, 1, SHARP), ("Terraria", 400, 0, SHARP),
        ("Hades II", 300, 1, SHARP), ("Balatro", 200, 0, HALF),
        ("Pocket Comet", 100, 1, SHARP), ("Never Played", 0, 0, SHARP)]
    ids = {}
    for n, (title, hours, fav, size) in enumerate(games, 1):
        conn.execute(
            "INSERT INTO games (id, title, sort_title, provider, provider_game_id,"
            " owned, installed, favorite, total_playtime_secs, background_path,"
            " added_at, updated_at) VALUES (?, ?, ?, 'steam', ?, 1, 1, ?, ?, ?,"
            " '2026-01-01', '2026-01-01')",
            (n, title, title.lower(), str(n), fav, hours * 3600,
             _art(media, f"{n}.png", size, (n * 30, 40, 120))))
        ids[title] = n
    conn.commit()
    conn.close()
    return {"data": data, "ids": ids}


def _set(data, **wall):
    config.update_settings(data, lambda s: s["wallpaper"].update(wall))


def _auto(lib, desk=None, watcher=None, clock=None):
    clock = clock or Clock()
    desk = desk or FakeDesktop()
    worker = wa.WallpaperAuto(lib["data"], lib["data"] / "library.db",
                              desktop=lambda: desk, watcher=watcher or Watcher(),
                              now=clock.now)
    return worker, desk, clock


def test_nothing_happens_while_both_switches_are_off(lib):
    worker, desk, clock = _auto(lib)
    for _ in range(5):
        worker.tick()
        clock.advance(hours=1)
    assert desk.calls == []


def test_turning_rotation_on_puts_up_a_pair_and_waits_the_interval(lib):
    _set(lib["data"], rotate=True, every_mins=30)
    worker, desk, clock = _auto(lib)
    worker.tick()
    first = dict(desk.walls)
    assert {c[0] for c in desk.calls} == {BIG, SIDE}, "one picture per screen"
    clock.advance(minutes=29)
    worker.tick()
    assert desk.walls == first, "not before the interval"
    clock.advance(minutes=1)
    worker.tick()
    assert desk.walls[BIG] != first[BIG] and desk.walls[SIDE] != first[SIDE]


def test_rotation_draws_from_the_users_most_played_and_never_a_blur(lib):
    _set(lib["data"], rotate=True, every_mins=10)
    worker, desk, clock = _auto(lib)
    seen = {BIG: set(), SIDE: set()}
    for _ in range(8):
        worker.tick()
        for sid, entry in worker.status_state()["auto"].items():
            seen[sid].add(entry["game"])
        clock.advance(minutes=10)
    ids = lib["ids"]
    assert ids["Never Played"] not in seen[BIG] | seen[SIDE], "most PLAYED"
    assert ids["Balatro"] not in seen[BIG], "3.5x on the 4K screen is a blur"


def test_rotation_from_favourites_only_uses_favourites(lib):
    _set(lib["data"], rotate=True, every_mins=10, source="favorites")
    worker, desk, clock = _auto(lib)
    games = set()
    for _ in range(6):
        worker.tick()
        games |= {e["game"] for e in worker.status_state()["auto"].values()}
        clock.advance(minutes=10)
    ids = lib["ids"]
    assert games and games <= {ids["Factorio"], ids["Hades II"], ids["Pocket Comet"]}


def test_rotation_from_the_users_own_collection(lib):
    conn = db.connect(lib["data"] / "library.db")
    cid = conn.execute("INSERT INTO user_collections (name, created_at)"
                       " VALUES ('Desk', '2026-01-01')").lastrowid
    for g in (lib["ids"]["Terraria"], lib["ids"]["Pocket Comet"]):
        conn.execute("INSERT INTO user_collection_games (collection_id, game_id)"
                     " VALUES (?, ?)", (cid, g))
    conn.commit()
    conn.close()
    _set(lib["data"], rotate=True, source="collection", collection_id=cid)
    worker, desk, clock = _auto(lib)
    worker.tick()
    got = {e["game"] for e in worker.status_state()["auto"].values()}
    assert got == {lib["ids"]["Terraria"], lib["ids"]["Pocket Comet"]}


def test_a_picture_the_user_put_up_by_hand_is_not_replaced_at_the_next_tick(lib):
    _set(lib["data"], rotate=True, every_mins=30)
    worker, desk, clock = _auto(lib)
    worker.tick()
    desk.walls[SIDE] = r"C:\Users\me\Pictures\mine.jpg"     # the user changed it
    clock.advance(minutes=30)
    worker.tick()
    assert desk.walls[SIDE] == r"C:\Users\me\Pictures\mine.jpg", (
        "orbit noticed the user's own picture and waits a full interval from there")
    clock.advance(minutes=30)
    worker.tick()
    assert desk.walls[SIDE] != r"C:\Users\me\Pictures\mine.jpg"


def test_turning_it_off_puts_the_users_own_wallpaper_back(lib, tmp_path):
    mine = tmp_path / "mine.jpg"
    Image.new("RGB", (10, 10)).save(mine)
    desk = FakeDesktop(current={BIG: str(mine), SIDE: str(mine)})
    _set(lib["data"], rotate=True, every_mins=10)
    worker, desk, clock = _auto(lib, desk=desk)
    for _ in range(3):
        worker.tick()
        clock.advance(minutes=10)
    assert desk.walls[BIG] != str(mine)
    _set(lib["data"], rotate=False)
    worker.tick()
    assert desk.walls == {BIG: str(mine), SIDE: str(mine)}


def test_the_users_original_survives_a_restart_of_orbit(lib, tmp_path):
    """Remembered on disk, not in the in-memory Undo: the user turns rotation on,
    closes orbit days later, opens it again and switches it off."""
    mine = tmp_path / "mine.jpg"
    Image.new("RGB", (10, 10)).save(mine)
    desk = FakeDesktop(current={BIG: str(mine), SIDE: str(mine)})
    _set(lib["data"], rotate=True)
    worker, desk, clock = _auto(lib, desk=desk)
    worker.tick()
    again, _, _ = _auto(lib, desk=desk, clock=clock)       # a new orbit
    _set(lib["data"], rotate=False)
    again.tick()
    assert desk.walls == {BIG: str(mine), SIDE: str(mine)}


def test_turning_it_off_leaves_a_screen_the_user_changed_alone(lib, tmp_path):
    mine = tmp_path / "mine.jpg"
    Image.new("RGB", (10, 10)).save(mine)
    desk = FakeDesktop(current={BIG: str(mine), SIDE: str(mine)})
    _set(lib["data"], rotate=True)
    worker, desk, clock = _auto(lib, desk=desk)
    worker.tick()
    desk.walls[SIDE] = r"C:\Users\me\Pictures\new.jpg"
    _set(lib["data"], rotate=False)
    worker.tick()
    assert desk.walls[BIG] == str(mine)
    assert desk.walls[SIDE] == r"C:\Users\me\Pictures\new.jpg"


def test_an_original_orbit_made_is_kept_safe_from_the_prune(lib, monkeypatch):
    """If the user's own wallpaper was one orbit made (the Set-as-wallpaper button),
    its file lives in <data>/wallpapers, which keeps only the newest 24. A
    rotation running for a day would delete the very file it promised to put
    back."""
    monkeypatch.setattr(wp, "KEEP", 2)
    desk = FakeDesktop()
    src = lib["data"] / "media" / "backgrounds" / "1.png"
    wp.apply(desk, lib["data"], 1, src, "span")             # the user's button pick
    originals = {}
    for sid, path in desk.walls.items():
        with Image.open(path) as im:
            originals[sid] = (im.size, im.resize((8, 8)).tobytes())
    _set(lib["data"], rotate=True, every_mins=10)
    worker, desk, clock = _auto(lib, desk=desk)
    for _ in range(8):
        worker.tick()
        clock.advance(minutes=10)
    _set(lib["data"], rotate=False)
    worker.tick()
    from pathlib import Path
    for sid in (BIG, SIDE):
        assert Path(desk.walls[sid]).is_file(), "put back a file that exists"
        with Image.open(desk.walls[sid]) as a:
            assert (a.size, a.resize((8, 8)).tobytes()) == originals[sid], (
                "the picture there was, not another one")


def test_windows_refusing_is_not_remembered_as_done(lib):
    _set(lib["data"], rotate=True)
    desk = FakeDesktop(fail_on=SIDE)
    worker, desk, clock = _auto(lib, desk=desk)
    worker.tick()
    assert worker.status()["note"], "says what went wrong"
    desk.fail_on = None
    clock.advance(minutes=wa.RETRY_MINS)
    worker.tick()
    assert SIDE in {c[0] for c in desk.calls}, "tried again, and got there"


def test_change_now_skips_the_wait(lib):
    _set(lib["data"], rotate=True, every_mins=1440)
    worker, desk, clock = _auto(lib)
    worker.tick()
    first = dict(desk.walls)
    worker.rotate_now()
    assert desk.walls[BIG] != first[BIG]


def test_change_now_while_rotation_is_off_says_so(lib):
    worker, desk, clock = _auto(lib)
    with pytest.raises(wp.WallpaperError, match="Turn on"):
        worker.rotate_now()
    assert desk.calls == []


# ------------------------------------------------------------- follow play --

def test_a_game_that_is_really_running_spreads_across_both_screens(lib):
    _set(lib["data"], follow_play=True)
    w = Watcher()
    worker, desk, clock = _auto(lib, watcher=w)
    gid = lib["ids"]["Hades II"]
    w.playing[gid] = (wa.HANDOFF_SECS, clock.t)
    worker.tick()
    assert {c[0] for c in desk.calls} == {BIG, SIDE}, "one picture across both"
    assert {e["game"] for e in worker.status_state()["auto"].values()} == {gid}


def test_a_launcher_stub_never_flashes_a_wallpaper(lib):
    """Riot/Ubisoft/EA start a stub that hands over to the store client and
    exits within seconds. The watcher holds it (a held stub is not 'playing');
    while it is still young it IS in active_game_ids for a few ticks — the
    follower waits until the session has lived through the hand-off window."""
    from app.playtime import watcher as pw
    _set(lib["data"], follow_play=True)
    t = {"m": 1000.0, "w": datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)}
    procs = []
    real = pw.PlaytimeWatcher(on_session_end=lambda *a: None,
                              process_paths=lambda: list(procs),
                              now=lambda: t["w"], mono=lambda: t["m"])
    worker, desk, clock = _auto(lib, watcher=real)
    gid = lib["ids"]["Terraria"]
    real.track(gid, r"C:\Games\Terraria")

    def run(secs):
        for _ in range(int(secs // 5)):
            t["m"] += 5
            t["w"] += timedelta(seconds=5)
            clock.t = t["w"]
            real.tick()
            worker.tick()

    procs[:] = [r"C:\Games\Terraria\stub.exe"]
    run(10)                                    # the stub, for ten seconds
    procs[:] = []
    run(120)                                   # the store client logs in
    assert desk.calls == [], "the stub flashed a wallpaper"
    procs[:] = [r"C:\Games\Terraria\Terraria.exe"]
    run(30)
    assert desk.calls == [], "half a minute in, still too young to trust"
    run(60)
    assert {c[0] for c in desk.calls} == {BIG, SIDE}, "the real game is followed"


def test_the_followed_game_is_set_once_per_session(lib):
    _set(lib["data"], follow_play=True)
    w = Watcher()
    worker, desk, clock = _auto(lib, watcher=w)
    w.playing[lib["ids"]["Pocket Comet"]] = (120, clock.t)
    for _ in range(5):
        worker.tick()
        clock.advance(seconds=10)
    assert len(desk.calls) == 2, "two screens, once"


def test_the_game_stays_after_it_closes_when_rotation_is_off(lib):
    _set(lib["data"], follow_play=True)
    w = Watcher()
    worker, desk, clock = _auto(lib, watcher=w)
    w.playing[lib["ids"]["Pocket Comet"]] = (120, clock.t)
    worker.tick()
    up = dict(desk.walls)
    w.playing.clear()
    clock.advance(days=3)
    worker.tick()
    assert desk.walls == up, "it stays until something else is played"


def test_rotation_waits_while_the_user_plays_then_a_full_interval_after(lib):
    _set(lib["data"], follow_play=True, rotate=True, every_mins=30)
    w = Watcher()
    worker, desk, clock = _auto(lib, watcher=w)
    worker.tick()                                     # idle: rotation's pair
    gid = lib["ids"]["Hades II"]
    w.playing[gid] = (120, clock.t)
    clock.advance(minutes=1)
    worker.tick()
    game_pair = dict(desk.walls)
    assert {e["game"] for e in worker.status_state()["auto"].values()} == {gid}
    clock.advance(hours=3)                            # a long evening
    worker.tick()
    assert desk.walls == game_pair, "rotation never replaces the game being played"
    w.playing.clear()                                 # the game quits
    worker.tick()
    clock.advance(minutes=29)
    worker.tick()
    assert desk.walls == game_pair, "the game stays a full interval after"
    clock.advance(minutes=1)
    worker.tick()
    assert desk.walls != game_pair, "then rotation carries on"


def test_the_logo_goes_on_the_main_screen_with_its_own_alpha(lib):
    """Art is opened RGBA and pasted with its own alpha as the mask.
    A logo flattened to RGB paints a black box over the banner."""
    media = lib["data"] / "media"
    logo = media / "logos" / "3.png"
    logo.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGBA", (800, 300), (0, 0, 0, 0))
    im.paste((255, 255, 255, 255), (300, 100, 500, 200))     # the mark
    im.save(logo)
    conn = db.connect(lib["data"] / "library.db")
    conn.execute("UPDATE games SET logo_path = 'logos/3.png' WHERE id = 3")
    conn.commit()
    conn.close()
    _set(lib["data"], follow_play=True)
    w = Watcher()
    worker, desk, clock = _auto(lib, watcher=w)
    w.playing[3] = (120, clock.t)
    worker.tick()
    with Image.open(desk.walls[BIG]) as main, Image.open(desk.walls[SIDE]) as side:
        # the logo box: left 5%, bottom 13%, at most 38% wide and 26% tall
        W, H = main.size
        box = main.crop((int(W * .05), int(H * .61), int(W * .43), int(H * .87)))
        lo, hi = box.convert("L").getextrema()
        assert hi > 240, "the logo's mark is on the main screen"
        art = (3 * 30, 40, 120)
        corner = main.getpixel((int(W * .05) + 4, int(H * .87) - 4))
        assert all(abs(c - a) <= 12 for c, a in zip(corner, art)), (
            f"the logo's transparent part shows the banner, not a box: {corner}")
        assert side.convert("L").getextrema()[1] < 200, "no logo on the side screen"


def test_a_game_with_no_picture_is_an_answer_not_a_retry_loop(lib, monkeypatch):
    asked = []
    real = wp.art_for
    monkeypatch.setattr(wp, "art_for", lambda *a: asked.append(1) or real(*a))
    conn = db.connect(lib["data"] / "library.db")
    conn.execute("UPDATE games SET background_path = NULL WHERE id = 2")
    conn.commit()
    conn.close()
    _set(lib["data"], follow_play=True)
    w = Watcher()
    worker, desk, clock = _auto(lib, watcher=w)
    w.playing[2] = (120, clock.t)
    for _ in range(5):
        worker.tick()
        clock.advance(seconds=10)
    assert desk.calls == []
    assert len(asked) == 1, "asked once per session, not every tick"
    assert "picture" in worker.status()["note"]


# ------------------------------------------------- settings, restore, status --

def test_the_switches_ride_a_restore_and_the_remembered_wallpaper_does_not(
        lib, tmp_path):
    """The switches are the user's choices: a restore brings them back. What
    the screens showed before is THIS PC's (monitor ids, file paths): it lives
    beside the finished files in <data>/wallpapers, which no backup carries."""
    from app import backup
    _set(lib["data"], rotate=True, follow_play=True, every_mins=60)
    worker, desk, clock = _auto(lib)
    worker.tick()
    state = lib["data"] / "wallpapers" / wa.STATE_FILE
    assert state.is_file()
    assert "original" not in config.load_settings(lib["data"])["wallpaper"]
    out = tmp_path / "zips"
    out.mkdir()
    z = backup.export_backup(lib["data"], out)
    import zipfile
    with zipfile.ZipFile(z) as zf:
        assert not [n for n in zf.namelist() if n.startswith("wallpapers")]
    _set(lib["data"], rotate=False, follow_play=False, every_mins=30)
    backup.import_backup(lib["data"], z)
    w = config.load_settings(lib["data"])["wallpaper"]
    assert (w["rotate"], w["follow_play"], w["every_mins"]) == (True, True, 60)
    assert state.is_file(), "this PC's remembered wallpaper survives a restore"


def test_a_put_refuses_a_nonsense_interval(lib):
    with pytest.raises(config.SettingsError):
        config.apply_patch(config.load_settings(lib["data"]),
                           {"wallpaper": {"every_mins": 0}})
    with pytest.raises(config.SettingsError):
        config.apply_patch(config.load_settings(lib["data"]),
                           {"wallpaper": {"rotate": "yes"}})


def test_status_says_what_is_up_and_when_it_changes(lib):
    _set(lib["data"], rotate=True, every_mins=30)
    worker, desk, clock = _auto(lib)
    worker.tick()
    st = worker.status()
    assert st["rotate"] is True and st["follow_play"] is False
    assert [s["screen"] for s in st["showing"]] == ["ACME 27Q OLED", "ACME 24G"]
    assert all(s["title"] for s in st["showing"])
    assert st["next_at"] == (clock.t + timedelta(minutes=30)).isoformat(
        timespec="seconds")


# ----------------------------------------------------------------- the API --

def test_the_api_reports_status_and_changes_now(lib):
    from app.server import create_app
    app = create_app(lib["data"])
    desk = FakeDesktop()
    app.config["WALLPAPER_DESKTOP"] = desk          # read at every use
    c = app.test_client()
    st = c.get("/api/wallpaper/auto").get_json()
    assert st["rotate"] is False and st["follow_play"] is False
    r = c.post("/api/wallpaper/auto/next")
    assert r.status_code == 409 and "Turn on" in r.get_json()["error"]
    assert desk.calls == []
    assert c.put("/api/settings", json={"wallpaper": {"rotate": True}}).status_code == 200
    r = c.post("/api/wallpaper/auto/next")
    assert r.status_code == 200, r.get_json()
    assert {x[0] for x in desk.calls} == {BIG, SIDE}
    assert len(r.get_json()["showing"]) == 2


def test_the_app_starts_the_worker_and_stops_it_without_putting_anything_back():
    """Closing orbit leaves the last pictures up (the concept's catch)."""
    import inspect

    from app import __main__ as m
    src = inspect.getsource(m._serve)
    assert "wallpaper_auto.start()" in src and "wallpaper_auto.stop()" in src
    assert "_put_back" not in inspect.getsource(wa.WallpaperAuto.stop)
