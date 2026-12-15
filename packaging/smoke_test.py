"""Smoke-test the FROZEN exe — does the shipped artifact carry the change?

Why this file exists: an earlier smoke run was recorded as passing ("17/17")
with the claim that "cascade ORDER is now part of the smoke test". A later pass
went looking for that smoke test and there wasn't one — the run was ad hoc and left no artifact,
so the claim described a guard that did not exist. It exists now.

pytest proves the SOURCE tree works. This proves the thing the user actually
double-clicks works: PyInstaller can drop a file from a spec, a data glob can
miss a new folder, and a one-folder build can ship yesterday's JS. Every check
here is about the packaged bytes, not the repo.

Run after `packaging\\build.ps1 -Installer`:

    .venv\\Scripts\\python packaging\\smoke_test.py

It boots the frozen exe against a THROWAWAY data dir on a spare port (never the
live dir, never 8756), asks it questions over HTTP, and shuts it down.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
DIST = ROOT / "dist" / "orbit"
PORT = 8799

results: list[tuple[bool, str]] = []


def check(ok, label, detail=""):
    results.append((bool(ok), label))
    print(f"  {'PASS' if ok else 'FAIL'}  {label}{(' — ' + detail) if detail and not ok else ''}")


def get(path, timeout=10):
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}{path}",
                                timeout=timeout) as r:
        return r.status, r.read()


def get_full(path, timeout=10):
    """status, body and headers — the thumbnail checks care about the type."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}{path}",
                                    timeout=timeout) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, b"", {}


def main() -> int:
    exe = DIST / "orbit.exe"
    if not exe.exists():
        print(f"no frozen build at {exe} — run packaging\\build.ps1 -Installer")
        return 2

    version = json.loads((ROOT / "app" / "web" / "changelog.json")
                         .read_text(encoding="utf-8"))[0]["version"]
    print(f"smoke-testing {exe} against changelog version {version}\n")

    internal = DIST / "_internal"
    web = internal / "app" / "web"
    if not web.exists():                       # layout varies by PyInstaller mode
        found = list(DIST.rglob("app/web/index.html"))
        web = found[0].parent if found else web

    # ---- 1. the packaged files, not the repo's -----------------------------
    packaged_changelog = web / "changelog.json"
    check(packaged_changelog.exists(), "the build ships changelog.json")
    if packaged_changelog.exists():
        shipped = json.loads(packaged_changelog.read_text(encoding="utf-8"))
        check(shipped[0]["version"] == version,
              f"the packaged changelog reads {version}",
              f"got {shipped[0]['version']}")

    index = (web / "index.html").read_text(encoding="utf-8") if (web / "index.html").exists() else ""
    check(bool(index), "the build ships index.html")
    # no native OS surface — a native Windows tooltip must not reach the artifact
    check(not re.search(r'(?<![-\w])title\s*=\s*["\']', index),
          "no native Windows tooltip in the shipped index.html")

    # `app.css` is a manifest of @imports into `css/surfaces/`, so resolve it
    # the way the browser does — and let the resolver raise if the build
    # dropped a surface file or shipped one nothing imports. A `read_text` of
    # app.css alone would hand every check below forty-five import lines and
    # pass on an artifact carrying no CSS at all.
    sys.path.insert(0, str(ROOT))
    from tests.css_sources import resolve as _resolve_css
    try:
        css_text = _resolve_css(web / "css")
    except Exception as exc:                                  # noqa: BLE001
        css_text = ""
        check(False, "the shipped CSS resolves through its manifest", str(exc))
    check("color-scheme: dark" in css_text,
          "the shipped CSS declares a colour scheme")
    # the [data-tip] utility must be declared ABOVE the
    # components, or every cover's badges fall off the bottom of the card.
    # This one shipped broken once; ORDER is the thing to assert, not presence.
    tip = css_text.find("[data-tip]")
    badge = css_text.find(".ctrl-badge")
    check(tip != -1 and badge != -1 and tip < badge,
          "[data-tip] is declared before .ctrl-badge",
          f"tip@{tip} badge@{badge}")
    check(not re.search(r"repeat\(\s*auto-(?:fill|fit)\s*,\s*[^)]*minmax", css_text),
          "no stretching auto-fill track in the shipped CSS")

    js = " ".join(p.read_text(encoding="utf-8", errors="ignore")
                  for p in (web / "js").rglob("*.js")) if (web / "js").exists() else ""
    check("achievement" in js.lower(), "the shipped JS carries the achievements UI")
    check("setManualAchievement" in js, "the shipped JS can tick one by hand")

    # New frontend files. A missing view module is invisible to
    # pytest (it never imports the browser tree) and blanks the screen in the
    # real window — which is the whole reason this file exists.
    for rel in ("js/views/achievements.js", "js/achievements-derive.js"):
        check((web / rel).exists(), f"the build ships {rel}")
    check("achievementWall" in js,
          "the shipped JS carries the closest-to-done ordering")
    check('route("achievements"' in js,
          "the shipped JS routes #/achievements")
    check("ach-chip" in css_text,
          "the shipped CSS styles the cover achievement count")

    mig = list(internal.rglob("0025_achievement_unlocks.sql")) or \
        list(DIST.rglob("0025_achievement_unlocks.sql"))
    check(bool(mig), "the build ships migration 0025")

    # No new file, but a behaviour a stale build would silently undo.
    # The Connections card must stop describing Battle.net's login-time snapshot
    # as a fresh sync — and a page that shipped yesterday's JS still renders
    # perfectly, so only the shipped bytes can say.
    check("Library captured" in js,
          "the shipped JS says 'Library captured' for a capture-only account")

    # The achievement hover card. Exactly the shape this file exists
    # for — a NEW module plus a base-layer CSS law. A stale build renders the
    # game page perfectly and simply shows nothing when a tile is hovered, which
    # is the bug this change was made to fix in the first place.
    check((web / "js/hover-card.js").exists(),
          "the build ships js/hover-card.js")
    check("attachHoverCard" in js,
          "the shipped JS wires the achievement hover card")
    check("of players have this" in js,
          "the shipped JS carries the achievement rarity line")
    check(".hcard" in css_text, "the shipped CSS styles the hover card")
    # …and the one-line law that `hidden` means hidden, which six components had each
    # been re-deriving. `hidden` losing to a component's `display` is invisible
    # to pytest and paints an empty box on the user's screen.
    check(re.search(r"\[hidden\]\s*\{\s*display:\s*none\s*!important",
                    css_text) is not None,
          "the shipped CSS makes `hidden` mean hidden")

    # Two new modules and a settings key. A stale build renders every
    # page perfectly and simply has no drag handle and no sort box — the exact
    # class of silent regression this file exists for.
    for rel in ("js/sidebar-resize.js", "js/wishlist-sort.js"):
        check((web / rel).exists(), f"the build ships {rel}")
    check("mountSidebarResizer" in js, "the shipped JS wires the sidebar drag")
    check("sb-grip" in css_text, "the shipped CSS styles the sidebar handle")
    check("#sidebar > .sb-grip" in css_text,
          "the sidebar handle outranks motion.css's `#sidebar > *`")
    check("WISHLIST_SORTS" in js, "the shipped JS can sort the wishlist")

    # orbit's own drop-down. A stale build renders every page
    # perfectly and opens a white Windows list the moment anything is sorted —
    # the thing reported three times.
    check((web / "js/select.js").exists(), "the build ships js/select.js")
    check("watchSelects" in js, "the shipped JS replaces every native drop-down")
    check(".sel-pop" in css_text, "the shipped CSS styles the drop-down list")
    # Trailers: one player, Steam first — without it every view's import of
    # trailer.js fails and Home, couch, the game page and the wishlist all die.
    check((web / "js/trailer.js").exists(), "the build ships js/trailer.js")
    check("--card-glow-rest" in css_text, "the shipped CSS has the unlit card glow")
    # "Set as wallpaper". The picker is lazy-imported by the game
    # page, so a build missing it renders the page perfectly and fails only on
    # the click. The Python half (app/wallpaper.py, plain ctypes COM) is asked
    # over HTTP below — collect_submodules("app") should carry it.
    for name in ("js/wallpaper-picker.js", "js/wallpaper-derive.js",
                 # Settings → Updates and the "Restart and update" question
                 # (the toast and the bell lazy-import update.js on a click)
                 "js/update.js", "js/update-derive.js",
                 # The player count (Backlog, Library filter,
                 # couch rows), the refund line, Repair files and paste-a-key
                 # (key-redeem.js is lazy: a build without it dies on Ctrl+V)
                 "js/players-derive.js", "js/refund-derive.js",
                 "js/repair.js", "js/key-derive.js", "js/key-redeem.js",
                 # Moving covers (opt-in; lazy layer over the still cover)
                 "js/moving-covers.js",
                 # "Choose the focus" — lazy-imported by the
                 # game page's art chooser, so a build without it dies on the click
                 "js/art-focus.js",
                 # Couch screen + sound, wall groups, Early Access
                 "js/couch-devices-derive.js", "js/wall-groups-derive.js",
                 "js/early-access-derive.js",
                 # the API key assistant (Settings → General and the wizard
                 # both import it: a build without it blanks both screens)
                 "js/key-assistant.js", "js/api-keys-derive.js",
                 "js/clipboard.js",
                 # v3.61.0: hours by launcher, Update waiting, Your saves
                 "js/hours-view.js", "js/steam-update-derive.js",
                 "js/save-pictures.js", "js/saves-derive.js",
                 # v3.62.0: couch is carved into an engine, shells and pages —
                 # a build missing one of these opens no couch at all
                 "js/couch/engine.js", "js/couch/shells/index.js",
                 "js/couch/shells/guide.js", "js/couch/pages/home.js",
                 "js/couch/pages/game.js", "js/orbit-mark.js",
                 "js/library-sort.js", "js/game-actions-derive.js",
                 "js/settings-model.js", "js/couch-nav-derive.js",
                 "js/couch-menu-derive.js", "js/battery-derive.js",
                 # v3.63.0: the three shells, the shared pages, the chooser
                 "js/couch/shells/rail.js", "js/couch/shells/bands.js",
                 "js/couch/pages/nav.js", "js/couch/pages/settings.js",
                 "js/couch/pages/stats.js", "js/couch/pages/wishlist.js",
                 "js/couch/pages/outcome.js", "js/couch/ask.js",
                 "js/couch-layout-picker.js", "js/couch-preview.js",
                 "js/couch-library-derive.js", "js/couch-ask-derive.js",
                 # v3.64.0: every remaining page in couch, search, the top bar
                 "js/couch/pages/shelf-page.js", "js/couch/pages/discover.js",
                 "js/couch/pages/backlog.js", "js/couch/pages/calendar.js",
                 "js/couch/pages/storage.js", "js/couch/pages/wallpaper.js",
                 "js/couch/pages/search.js", "js/topbar.js",
                 # v3.65.0: the Shelf view, one engine and three styles
                 "js/shelf-derive.js", "js/shelf/engine.js",
                 "js/shelf/styles/glide.js", "js/shelf/styles/orbit.js",
                 "js/shelf/styles/spines.js", "js/shelf/styles/shared.js"):
        check((web / name).exists(), f"the build ships {name}")
    check(".ka-card" in css_text, "the shipped CSS styles the API key assistant's cards")
    check(".wp-screen" in css_text, "the shipped CSS styles the map of the screens")
    check(".shelf-info" in css_text and ".shelf-ttl" in css_text,
          "the shipped CSS styles the Shelf view's info block")
    check('html[data-nav="topbar"]' in css_text,
          "the shipped CSS styles the top bar (Settings, Navigation)")
    check("object-fit: contain" in css_text,
          "the shipped CSS contains logo images (they were being stretched)")

    # The four TV features. No new module this time — everything went
    # into fullscreen.js and fs-input.js — which makes a stale build MORE
    # dangerous, not less: couch mode would boot, look completely normal, and
    # simply not have the two new tabs or a working favourite button. Only the
    # shipped bytes can say, so assert the behaviour by its markers.
    check('id: "store", label: "Store"' in js,
          "the shipped JS carries the couch Store tab")
    # The achievements screen belongs in the Quick menu rather than the tab
    # row ("doesnt need to be at the genres"), so assert BOTH halves — a stale
    # build would put it back in the tabs and look perfectly fine doing it.
    # v3.63.0: the ☰ lines come from couch-menu-derive's model (one list for
    # every layout), so the marker is the model's line, not a hand-written label
    check("openAchievements" in js and 'id: "achievements", kind: "go"' in js,
          "the shipped JS opens achievements from the couch Quick menu")
    # v3.62.0: the tab row is the Guide shell's TABS list now. The whole-JS
    # search for `id: "achievements"` stopped meaning "a couch tab" once the
    # ☰ menu model and the game page's own tabs legitimately carried that id,
    # so read the tab list itself.
    guide = web / "js" / "couch" / "shells" / "guide.js"
    tabs = guide.read_text(encoding="utf-8").split("const TABS = [", 1)[-1].split("];", 1)[0] \
        if guide.exists() else ""
    check(bool(tabs) and 'label: "Store"' in tabs and "achievements" not in tabs.lower()
          and 'label: "Achievements", filter' not in js,
          "achievements is NOT a couch tab")
    check("toggleFavorite" in js and "fs-fav-badge" in js,
          "the shipped JS can favourite a game with the pad")
    check('fav: "LT"' in js and 'fav: "L2"' in js,
          "the shipped JS names the favourite trigger for both pads")
    check("btn(6)" in js, "the shipped JS reads the left trigger")
    check("couch.openOn" in js,
          "the shipped JS carries the couch resume setting")
    check("achievementWall" in js and "fs-ach-wall" in css_text,
          "the shipped build reuses the closest-to-done order on the TV")
    # NB `.fs-wl-card` deliberately has no rule of its own — a store card IS a
    # `.fs-card`, so the focus ring, the lift budget and the whole-card fit are
    # the ones already tuned. Assert its PARTS, and above all the price, which
    # is the thing that must never be ellipsised.
    for cls in (".fs-ach-wall", ".fs-orbit-tile", ".fs-wl-price", ".fs-wl-cap",
                ".fs-fav-badge", ".fs-hero-resume"):
        check(cls in css_text, f"the shipped CSS styles {cls}")
    # …and the clearance that was 4.4px before this change. A wall is not a
    # shelf: it must NOT pay its reserve back with a negative margin.
    wall = re.search(r"\.fs-ach-wall\s*\{[^}]*\}", css_text)
    check(wall is not None and "var(--fs-card-lift)" in wall.group(0)
          and "margin-top: -" not in wall.group(0),
          "the couch achievements wall keeps its whole focus-lift reserve")

    # The Backlog redesign. A stale build is at its most dangerous
    # here — it would ship the OLD Backlog, which renders perfectly and simply
    # is not the intended page. So assert both halves: the new page's own
    # markers are present, and the replaced panel's are gone.
    check((web / "js/views/backlog.js").exists(),
          "the build ships js/views/backlog.js")
    check("PILE_SORTS" in js and "sortPile" in js,
          "the shipped JS carries the four pile sorts")
    check("/media/thumb/" in js,
          "the shipped JS asks for resized covers, not full-size ones")
    for cls in (".bl-wall", ".bl-tile", ".bl-sticky", ".bl-fallback"):
        check(cls in css_text, f"the shipped CSS styles {cls}")
    check(".bl-ribbon" not in css_text and "bl-ribbon" not in js,
          "the replaced pile ribbon is gone from the shipped build")
    # The tile is an <a>; without this it paints periwinkle underlined text on
    # every game with no cover art, which is what shipped once.
    tile_rule = re.search(r"\.bl-tile\s*\{[^}]*\}", css_text)
    check(tile_rule is not None and "text-decoration: none" in tile_rule.group(0),
          "the shipped CSS kills the link default on a cover tile")
    # explicit px tracks — the wall's track and row are px handed down from JS
    check("--bl-tile-w" in css_text and "--bl-tile-h" in css_text,
          "the shipped CSS sizes the wall from JS-computed pixels")

    # ---- 1b. the licence payload (GPL-3.0 + third-party notices) ------------
    lic = DIST / "LICENSE"
    check(lic.exists() and "GNU GENERAL PUBLIC LICENSE" in
          lic.read_text(encoding="utf-8", errors="ignore")
          and "Version 3, 29 June 2007" in
          lic.read_text(encoding="utf-8", errors="ignore"),
          "the build ships the GPL-3.0 LICENSE beside the exe")
    check((DIST / "THIRD_PARTY_NOTICES.md").exists(),
          "the build ships THIRD_PARTY_NOTICES.md beside the exe")
    check((DIST / "licenses" / "third-party").is_dir()
          and (DIST / "licenses" / "LGPL-3.0.txt").exists()
          and (DIST / "licenses" / "MPL-2.0.txt").exists(),
          "the build ships licenses\\ (LGPL-3.0, MPL-2.0, third-party/)")
    check((web / "fonts" / "OFL.txt").exists(),
          "the build ships the fonts' OFL.txt next to the fonts")
    ffm = list(internal.rglob("ffmpeg-win-x86_64-*.exe"))
    check(len(ffm) == 1, "the build ships the ffmpeg encoder (clip recording)")
    # dead weight kept out: build tools and OpenCV's video DLL
    check(not (internal / "PyInstaller").exists()
          and not list(internal.rglob("opencv_videoio_ffmpeg*.dll")),
          "no PyInstaller package and no OpenCV ffmpeg DLL in the build")

    # ---- 2. boot it and ask it questions -----------------------------------
    data_dir = pathlib.Path(tempfile.mkdtemp(prefix="orbit-smoke-"))
    # The port lives in settings.json, not an env var — write it before boot so
    # the frozen build can never touch the real one on 8756.
    (data_dir / "settings.json").write_text(
        json.dumps({"port": PORT}), encoding="utf-8")
    # A cover for the thumbnail endpoint to resize. 600x900 of noise, like the
    # real ones: a flat image compresses to nothing and would "shrink" even
    # without Pillow doing any work.
    cover_bytes = b""
    try:
        from PIL import Image                                  # repo venv only
        covers = data_dir / "media" / "covers"
        covers.mkdir(parents=True, exist_ok=True)
        img = Image.frombytes("RGB", (600, 900),
                              os.urandom(600 * 900 * 3))
        img.save(covers / "smoke.jpg", "JPEG", quality=92)
        cover_bytes = (covers / "smoke.jpg").read_bytes()
    except Exception as exc:                                   # noqa: BLE001
        print(f"  (no test cover: {exc!r} — thumbnail checks skipped)")
    env = {**os.environ, "UNILIB_DATA_DIR": str(data_dir)}
    # --headless: serve only. It used to boot with --minimized — window mode,
    # hidden — which re-registered the user's orbit:// handler to point at
    # dist\orbit\orbit.exe, registered the global hotkeys, and left a ghost
    # tray icon behind when terminate() killed it (audit RT-19). Headless
    # never touches the registry, the tray or the keyboard, and opens nothing.
    proc = subprocess.Popen([str(exe), "--headless"], cwd=str(DIST), env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    booted = False
    try:
        for _ in range(60):
            try:
                if get("/api/app", timeout=3)[0] == 200:
                    booted = True
                    break
            except (urllib.error.URLError, OSError):
                time.sleep(1)
        check(booted, f"the frozen exe boots and answers on :{PORT}")
        if booted:
            for path in ("/api/games", "/api/settings", "/api/achievements/orbit",
                         "/api/achievements/summary", "/api/stats"):
                try:
                    status, body = get(path)
                    check(status == 200, f"GET {path} answers 200", str(status))
                except Exception as exc:                      # noqa: BLE001
                    check(False, f"GET {path} answers 200", repr(exc))
            try:
                _, body = get("/api/achievements/orbit")
                items = json.loads(body).get("items", [])
                check(len(items) >= 5,
                      "orbit's own achievements answer from the frozen build",
                      f"{len(items)} items")
            except Exception as exc:                          # noqa: BLE001
                check(False, "orbit's own achievements answer", repr(exc))
            # The wall and the cover count both read `games`, and a
            # backend module dropped from the spec would 500 this route rather
            # than fail quietly.
            try:
                _, body = get("/api/achievements/summary")
                payload = json.loads(body)
                check(isinstance(payload.get("games"), dict)
                      and isinstance(payload.get("pct"), dict),
                      "the summary answers with per-game counts", str(payload)[:80])
            except Exception as exc:                          # noqa: BLE001
                check(False, "the summary answers with per-game counts", repr(exc))
            # The card's wording is driven by this field. A backend
            # that dropped it would fall back to "Last synced" on every account
            # and quietly restore the lie about Battle.net.
            try:
                _, body = get("/api/connections")
                conns = json.loads(body)
                bnet = next((c for c in conns if c["id"] == "battlenet"), None)
                check(bnet is not None and bnet.get("syncs_live") is False,
                      "the frozen build marks Battle.net capture-only",
                      str(bnet)[:80])
                check(all(c.get("syncs_live") is True for c in conns
                          if c["id"] != "battlenet"),
                      "every other account still syncs live")
            except Exception as exc:                          # noqa: BLE001
                check(False, "the frozen build marks Battle.net capture-only",
                      repr(exc))
            try:
                # READ-ONLY: lists the PC's screens through IDesktopWallpaper (no
                # wallpaper is ever set by this script). A 500 here means the
                # frozen build lost app.wallpaper or its COM call.
                status, body = get("/api/wallpaper/screens")
                screens = json.loads(body).get("screens", [])
                check(status == 200 and len(screens) >= 1,
                      "the frozen build can see this PC's screens",
                      f"{status} {body[:120]!r}")
            except Exception as exc:                          # noqa: BLE001
                check(False, "the frozen build can see this PC's screens",
                      repr(exc))
            try:
                # orbit's own updater. Asking its status never goes
                # online; a frozen build must know the version it was built
                # as (the number an update is compared against), and with the
                # switch at its default it must be off and idle. dist\orbit is
                # no installed copy, so it may not offer to install itself.
                status, body = get("/api/update")
                upd = json.loads(body)
                check(status == 200 and upd.get("current") == version
                      and upd.get("auto") is False and upd.get("state") == "idle"
                      and upd.get("can_install") is False,
                      f"the frozen build's updater is {version}, off and idle",
                      f"{status} {body[:200]!r}")
            except Exception as exc:                          # noqa: BLE001
                check(False, "the frozen build's updater answers", repr(exc))
            try:
                _, body = get("/api/settings")
                display = json.loads(body).get("display", {})
                # This used to assert `cover_achievements` was present. That
                # setting was DELETED in v3.28.0 — its feature came off covers
                # earlier and the key outlived it, read by nothing, for
                # several releases. Checking for the settings the packaged build
                # actually serves keeps the same guarantee (the frozen exe has
                # the current schema, not yesterday's) without pinning a key
                # that is supposed to be gone.
                for key in ("wall_only", "clean_covers", "couch"):
                    check(key in display,
                          f"the frozen build knows the {key} setting")
                check("cover_achievements" not in display,
                      "the deleted cover-count setting is gone from the build")
                # `display.look` went the same way earlier (written, read by nothing) — and this list still asked
                # for it, so the first build after the removal failed here.
                check("look" not in display,
                      "the deleted Look-name setting is gone from the build")
            except Exception as exc:                          # noqa: BLE001
                check(False, "the frozen build serves the current settings",
                      repr(exc))
            check((data_dir / "library.db").exists(),
                  "it created its database in the THROWAWAY dir")
            # Three migrations were added (0028 sessions, 0029 stores,
            # 0030 game ids never reused). The frozen exe migrating its own
            # fresh database to the newest one proves they are IN the bundle
            # and apply in order — a missing .sql is a build that boots on an
            # old schema and fails on the first new query.
            try:
                import sqlite3
                con = sqlite3.connect(f"file:{data_dir / 'library.db'}?mode=ro",
                                      uri=True)
                try:
                    has_floor = con.execute(
                        "SELECT count(*) FROM sqlite_master "
                        "WHERE name = 'game_id_floor'").fetchone()[0]
                    # League's client time (0032) - the view every
                    # playtime reader asks
                    has_counted = con.execute(
                        "SELECT count(*) FROM sqlite_master "
                        "WHERE name = 'counted_sessions'").fetchone()[0]
                finally:
                    con.close()
                check(has_floor == 1,
                      "the frozen build migrated its database to 0030")
                check(has_counted == 1,
                      "the frozen build migrated its database to 0032")
            except Exception as exc:                          # noqa: BLE001
                check(False, "the frozen build migrated its database to 0032",
                      repr(exc))

            # v3.28.0 added three JS modules. The spec copies app/web wholesale,
            # so they SHOULD come along — but "should" is what this file exists
            # to disbelieve: a one-folder build shipping yesterday's JS is the
            # named failure mode, and a module the app imports but the bundle
            # lacks is a blank screen, not an error anyone sees here.
            for mod, marker in (("looks.js", "export const LOOKS"),
                                ("game-art.js", "export function artFor"),
                                # v3.30.0: the ONE builder of a /media URL. If
                                # this export is missing from the bundle, every
                                # view that imports it throws on render and the
                                # app is a blank frame with no error.
                                ("game-art.js", "export function mediaUrl"),
                                # v3.29.0: the start-up screen's driver
                                ("boot-splash.js", "export function bootDone"),
                                # v3.38.0: the ONE undo bar (the library's bulk
                                # edit and the Backlog's amnesty both import
                                # it, and `router.js` calls dismissUndo on
                                # every route change — a missing module here
                                # breaks navigation itself, not one screen)
                                ("undo-bar.js", "export function offerUndo"),
                                # v3.38.0: the Backup screen's "what changed"
                                # line, imported lazily — a missing module is a
                                # silently absent line, not an error
                                ("backup-diff-derive.js",
                                 "export function backupDiffLine"),
                                ("couch-prefs.js", "export const COUCH_DEFAULTS"),
                                # The new modules: the one applier of
                                # display settings (app.js and settings.js
                                # both import it), the scroll trail, the
                                # storage page's maths and the wishlist's
                                # price-alert wording
                                ("display-apply.js",
                                 "export function applyDisplay"),
                                ("scroll-trail.js",
                                 "export function makeScrollTrail"),
                                ("storage-derive.js",
                                 "export function formatSize"),
                                ("wishlist-alert.js",
                                 "export const ALERT_HINT")):
                try:
                    st, body = get(f"/js/{mod}")
                    check(st == 200 and marker in body.decode("utf-8", "replace"),
                          f"the shipped build serves js/{mod}")
                except Exception as exc:                      # noqa: BLE001
                    check(False, f"the shipped build serves js/{mod}", repr(exc))

            # v3.29.0: the start-up screen is markup in the shell plus its
            # own surface. `app.css` is a manifest of @imports, so a surface
            # that fails to ship is a silently unstyled screen — here, a
            # full-window overlay with no background, over the whole app.
            try:
                st, body = get("/")
                check(st == 200 and b'id="boot"' in body,
                      "the shipped index.html carries the start-up screen")
            except Exception as exc:                          # noqa: BLE001
                check(False, "the shipped index.html carries the start-up screen",
                      repr(exc))
            try:
                st, body = get("/css/surfaces/boot.css")
                check(st == 200 and b"#boot" in body,
                      "the shipped build serves css/surfaces/boot.css")
            except Exception as exc:                          # noqa: BLE001
                check(False, "the shipped build serves css/surfaces/boot.css",
                      repr(exc))

            # The thumbnail endpoint. This is the one check in this
            # file that can only be made against a FROZEN build — the endpoint
            # degrades gracefully by serving the original when Pillow cannot
            # decode, so a spec that dropped PIL still answers 200 with a
            # perfectly good cover and the Backlog just goes back to being
            # ~135 MB of artwork. Assert that the bytes actually SHRANK.
            if cover_bytes:
                try:
                    st, body, hdrs = get_full("/media/thumb/300/covers/smoke.jpg")
                    check(st == 200, "GET /media/thumb/… answers 200", str(st))
                    check(len(body) < len(cover_bytes) // 3,
                          "a cover comes back resized, so Pillow is packaged",
                          f"{len(body)}B of {len(cover_bytes)}B — PIL missing "
                          f"from the spec, the endpoint fell back to the original")
                    check("webp" in hdrs.get("Content-Type", "").lower(),
                          "the resized cover is WebP",
                          hdrs.get("Content-Type", "?"))
                    cached = data_dir / "media" / ".thumbs" / "300" / "covers" / "smoke.webp"
                    check(cached.is_file(),
                          "it cached the resized cover next to the art",
                          f"no {cached}")
                    st2, body2, _ = get_full("/media/thumb/300/covers/smoke.jpg")
                    check(st2 == 200 and body2 == body,
                          "asking twice serves the cache, byte for byte")
                except Exception as exc:                      # noqa: BLE001
                    check(False, "the thumbnail endpoint answers", repr(exc))
                # …and it must not hand out anything above the media dir
                st3, _, _ = get_full("/media/thumb/300/..%2f..%2fsettings.json")
                check(st3 != 200,
                      "the thumbnail endpoint refuses to escape media/",
                      f"served settings.json with {st3}")
            # RT-04: the installer closes a running orbit through this door
            # before it replaces the files — so the packaged build must have
            # it, and must really leave when asked.
            port_file = data_dir / "orbit.port"
            check(port_file.exists()
                  and port_file.read_text(encoding="utf-8").strip() == str(PORT),
                  "the frozen exe records the port it serves on (orbit.port)")
            try:
                req = urllib.request.Request(
                    f"http://127.0.0.1:{PORT}/api/app/quit", method="POST")
                urllib.request.urlopen(req, timeout=5).read()
                proc.wait(timeout=20)
                check(True, "the frozen exe quits through its quit door")
            except Exception as exc:                          # noqa: BLE001
                check(False, "the frozen exe quits through its quit door",
                      repr(exc))
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
        shutil.rmtree(data_dir, ignore_errors=True)

    passed = sum(1 for ok, _ in results if ok)
    print(f"\n{passed}/{len(results)} checks passed")
    if passed != len(results):
        print("FAILED: " + ", ".join(label for ok, label in results if not ok))
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
