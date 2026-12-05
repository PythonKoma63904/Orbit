"""Flask application factory and wiring."""
import io
import logging
import re
from pathlib import Path

from flask import Flask, Response, jsonify, request

from app import atomic, config, db
from app.api.routes import api
from app.sync import connections_repo
from app.db import games_repo
from app.playtime.watcher import PlaytimeWatcher
from app.providers.battlenet import BattleNetProvider
from app.providers.epic import EpicProvider
from app.providers.gog import GOGProvider
from app.providers.steam import SteamProvider
from app.providers.ubisoft import UbisoftProvider
from app.providers.xbox import XboxProvider
from app.sync.battlenet_sync import BattleNetSyncConnector
from app.sync.epic_sync import EpicSyncConnector
from app.sync.gog_sync import GOGSyncConnector
from app.sync.steam_sync import SteamSyncConnector
from app.sync.ubisoft_sync import UbisoftSyncConnector
from app.sync.xbox_sync import XboxSyncConnector


def _whole_webp(path: Path) -> bool:
    """Is this cached thumbnail a COMPLETE file, not the stump of a killed one?

    A WebP records its own byte length at offset 4, so the file can be asked
    whether it is all there — no decode, twelve bytes. Needed because caches
    written by the pre-2026-08-16 in-place writer may already be truncated on
    disk, and a stump with a fresh mtime looks newer than its source forever.
    """
    try:
        with open(path, "rb") as f:
            head = f.read(12)
        return (len(head) == 12 and head[:4] == b"RIFF" and head[8:] == b"WEBP"
                and path.stat().st_size >= int.from_bytes(head[4:8], "little") + 8)
    except OSError:
        return False


# The only names orbit answers to, on any port. A DNS-rebinding page sends its
# OWN hostname in Host (it merely resolves here), so refusing every other name
# is what defeats rebinding — the port proves nothing either way.
_LOOPBACK_HOST = re.compile(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::\d{1,5})?",
                            re.IGNORECASE)
_WRITES = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _refuse(why: str):
    """403 — JSON on the API (api.js shows `error` as the message), plain text
    for a page. Logged, so a caller that was refused can be found later."""
    logging.getLogger(__name__).warning(
        "refused %s %s (Host=%r Origin=%r Sec-Fetch-Site=%r)",
        request.method, request.path, request.headers.get("Host"),
        request.headers.get("Origin"), request.headers.get("Sec-Fetch-Site"))
    if request.path.startswith("/api/"):
        return jsonify({"error": why}), 403
    return Response(f"Forbidden: {why}\n", 403, mimetype="text/plain")


def create_app(data_dir: Path | None = None) -> Flask:
    base = data_dir or config.get_data_dir()
    config.ensure_data_layout(base)
    db_path = base / "library.db"
    conn = db.connect(db_path)
    db.migrate(conn)
    conn.close()

    static_dir = Path(__file__).parent / "web"
    app = Flask(__name__, static_folder=str(static_dir), static_url_path="")
    app.config["DATA_DIR"] = base
    app.config["DB_PATH"] = db_path
    app.config["PROVIDERS"] = [SteamProvider(), EpicProvider(), GOGProvider(),
                               BattleNetProvider(), XboxProvider(),
                               UbisoftProvider()]
    app.config["CONNECTORS"] = [SteamSyncConnector(base), GOGSyncConnector(base),
                                XboxSyncConnector(base), EpicSyncConnector(base),
                                BattleNetSyncConnector(base),
                                UbisoftSyncConnector(base)]

    def end_session(game_id, started_at, ended_at, duration_secs, kind="game"):
        # Runs on the watcher thread -> needs its own connection. Only the
        # record_session below may raise: the watcher retries a hook that
        # raises, and everything after the commit used to be able to (a
        # malformed save_backup setting, a locked settings.json) — so the
        # same session was filed again every 5 s, one hour becoming six.
        session_conn = db.connect(db_path)
        try:
            games_repo.record_session(
                session_conn, game_id, started_at, ended_at, duration_secs,
                kind=kind)
            if kind != "game":
                # League's client closing: filed, and that is all — the save
                # backup and the sidekicks belong to the end of a match
                return
            try:
                from app import save_backup
                sb = config.load_settings(base).get("save_backup", {})
                backup_base = Path(sb["dest"]) if sb.get("dest") else base
                save_backup.backup_on_session_end(
                    backup_base, session_conn, game_id, sb.get("keep", 5))
            except Exception:
                logging.getLogger(__name__).exception(
                    "save backup after the session failed")
        finally:
            session_conn.close()
        # wave 7: end the sidekicks orbit started for this game (only ones
        # marked close_on_exit; a Discord the user had open already stays)
        try:
            from app import launcher as launcher_mod
            launcher_mod.close_sidekicks(game_id)
        except Exception:
            logging.getLogger(__name__).exception("sidekick close failed")

    def save_heartbeat(rows):
        # the running sessions, once a minute, so a killed orbit loses at most
        # that minute; __main__ files what is left at the next start
        beat_conn = db.connect(db_path)
        try:
            games_repo.save_open_sessions(beat_conn, rows)
        finally:
            beat_conn.close()

    app.config["WATCHER"] = PlaytimeWatcher(on_session_end=end_session,
                                            on_heartbeat=save_heartbeat)

    from app.metadata.igdb import IGDBClient, TwitchAuth
    from app.metadata.queue import MetadataWorker
    from app.metadata.sgdb import SGDBClient

    # One TwitchAuth per credential pair, kept for the life of the process.
    # The factory is called once PER GAME by the metadata worker, and a fresh
    # TwitchAuth starts with an empty token cache — so every game POSTed to
    # id.twitch.tv/oauth2/token before its first query. Measured in round 23:
    # 20 games produced exactly 20 token requests, i.e. one needless auth
    # call per game on every full refresh (hundreds, 2000 for a big library),
    # against an endpoint Twitch explicitly asks you to cache against. The
    # 1-hour cache inside TwitchAuth never survived a single job.
    _twitch_cache: dict[tuple[str, str], TwitchAuth] = {}

    def igdb_factory():
        settings = config.load_settings(base)
        cid, secret = settings["igdb_client_id"], settings["igdb_client_secret"]
        if not (cid and secret):
            return None
        auth = _twitch_cache.get((cid, secret))
        if auth is None:
            # keyed on the credentials, so changing them in Settings takes
            # effect immediately instead of reusing a stale token
            auth = _twitch_cache[(cid, secret)] = TwitchAuth(cid, secret)
        return IGDBClient(auth)

    def sgdb_factory():
        settings = config.load_settings(base)
        if not settings["sgdb_api_key"]:
            return None
        return SGDBClient(settings["sgdb_api_key"])

    app.config["METADATA_WORKER"] = MetadataWorker(
        db_path, base, igdb_factory=igdb_factory, sgdb_factory=sgdb_factory)
    app.config["IGDB_FACTORY"] = igdb_factory
    app.config["SGDB_FACTORY"] = sgdb_factory
    from app import store_deals, store_meta, epic_store, gog_store, steam_upcoming
    from app import region

    # Every store call asks for the chosen country's prices (r27): read at CALL
    # time, so changing the choice in Settings takes effect on the next request.
    # Caches inside the stores are keyed by this country.
    def _country(settings=None):
        return region.current(settings if settings is not None
                              else config.load_settings(base))["country"]

    app.config["DEALS_FETCHER"] = lambda: store_deals.fetch_steam_deals(
        country=_country())
    app.config["EPIC_FREE_FETCHER"] = lambda: epic_store.fetch_epic_free(
        country=_country())
    app.config["STEAM_FREE_FETCHER"] = lambda: store_deals.fetch_steam_free(
        country=_country())
    app.config["GOG_GIVEAWAY_FETCHER"] = gog_store.fetch_gog_giveaway
    app.config["COMING_SOON_FETCHER"] = lambda: steam_upcoming.fetch_coming_soon(
        country=_country())
    from app import steam_search
    app.config["STEAM_SEARCH_FETCHER"] = lambda **kw: steam_search.fetch_specials(
        country=_country(), **kw)
    from app import price_compare

    def _itad_key():
        return config.load_settings(base).get("itad_api_key", "")

    app.config["ITAD_KEY_GETTER"] = _itad_key
    app.config["EPIC_DEALS_FETCHER"] = lambda: price_compare.fetch_epic_deals(
        key=_itad_key(), country=_country())
    app.config["STORE_EXTRAS_FETCHER"] = store_meta.fetch_store_extras
    app.config["DLC_RESOLVER"] = store_meta.resolve_dlc
    app.config["TRAILER_FETCHER"] = store_meta.fetch_trailer
    from app import game_news
    app.config["NEWS_FETCHER"] = game_news.fetch_news_for
    from app import achievements
    app.config["ACHIEVEMENTS_FETCHER"] = achievements.fetch_achievements
    from app import catalog
    app.config["CATALOG_FETCHER"] = lambda: catalog.fetch_gamepass_catalog(
        market=_country())
    # the desktop wallpaper (r25-wp-*). The REAL desktop of whatever PC this
    # runs on — tests and screenshot servers replace it with
    # tests/wallpaper_fake.FakeDesktop, and conftest makes the real setter raise.
    from app import wallpaper
    app.config["WALLPAPER_DESKTOP"] = wallpaper.WindowsDesktop()
    # rotation + "follow the game being played" (r25-wp-rotation/-nowplaying).
    # Started by __main__ only; it reads the desktop through app.config at
    # every use, so a screenshot server's FakeDesktop is the one it touches.
    from app.wallpaper_auto import WallpaperAuto
    app.config["WALLPAPER_AUTO"] = WallpaperAuto(
        base, db_path, desktop=lambda: app.config["WALLPAPER_DESKTOP"],
        watcher=app.config["WATCHER"])
    app.config["WEBVIEW_WINDOW"] = None  # set by __main__ in window mode
    app.config["LOGIN_WINDOW_OPENER"] = None  # set by __main__ in window mode
    from app import scanner
    app.config["SCAN_ROOT"] = scanner.scan_root  # injectable for tests
    # captures gallery: the user's own screenshots — Steam F12 + Game Bar
    from app.providers.steam import read_steam_root_from_registry
    app.config["CAPTURES_STEAM_ROOT"] = read_steam_root_from_registry
    app.config["CAPTURES_DIR"] = lambda: Path.home() / "Videos" / "Captures"
    # Each key works on its own (r28): IGDB alone matches games and fills
    # their details and IGDB art, SteamGridDB alone fetches art. HAS_KEYS
    # means "the metadata worker has something to do", so it is either key;
    # what needs IGDB specifically (Fix match, the title search) asks
    # METADATA_KEYS. It used to demand both, and one key did nothing at all.
    app.config["METADATA_KEYS"] = lambda: {"igdb": igdb_factory() is not None,
                                           "sgdb": sgdb_factory() is not None}
    app.config["HAS_KEYS"] = lambda: any(app.config["METADATA_KEYS"]().values())

    from app import gog_store, notices
    from app.scheduler import ScanScheduler

    def _notices_check(conn, settings):
        # wave 2: real fetchers wired here (injected into the scheduler like
        # providers/connectors, so tests never touch the network)
        return notices.check_all(
            conn, settings=settings, igdb_factory=igdb_factory,
            epic_fetch=lambda: epic_store.fetch_epic_free(
                country=_country(settings)),
            gog_fetch=gog_store.fetch_gog_giveaway,
            bundles_fetch=lambda: price_compare.fetch_bundles(
                key=settings.get("itad_api_key", ""),
                country=_country(settings)),
            # No notify= here: the scan cycle fired a tray balloon the moment
            # a notice was inserted, which ignored the Notifications setting
            # (a balloon still popped on "Silent") and doubled up with the
            # frontend's own popup 90 s later. app.js owns popping now — it
            # is the only place that knows the chosen style.
            notify=None)

    app.config["SCAN_SCHEDULER"] = ScanScheduler(
        db_path, base, app.config["PROVIDERS"], app.config["CONNECTORS"],
        app.config["METADATA_WORKER"], app.config["HAS_KEYS"],
        scan_root=scanner.scan_root, notices_check=_notices_check)

    # Steam achievements while a game is running. Its own thread rather than a
    # step in the scan cycle, because the scan cycle runs every few HOURS and
    # an unlock toast has to land during the session it belongs to. It does
    # nothing at all unless a game is actually running.
    from app.achievement_poll import AchievementPoller

    def _poll_conn():
        # busy_timeout used to be set here and only here; db.connect() sets it
        # for every caller now, along with WAL (round 23).
        return db.connect(db_path)

    def _local_unlocks(appid):
        """Steam's own cache on disk — no API key, private profile fine.
        Read-only, always: orbit never writes into Steam's directory."""
        from app import steam_local_stats
        from app.providers.steam import read_steam_root_from_registry
        creds = connections_repo.get(base, "steam") or {}
        return steam_local_stats.read_unlocks(
            read_steam_root_from_registry(), appid,
            steam_local_stats.steam_id3(creds.get("steam_id")))

    app.config["ACHIEVEMENT_POLLER"] = AchievementPoller(
        conn_factory=_poll_conn,
        active_ids=lambda: app.config["WATCHER"].active_game_ids(),
        fetcher=achievements.fetch_achievements,
        local_reader=_local_unlocks,
        creds=lambda: connections_repo.get(base, "steam"))

    # Updates from orbit's GitHub releases — off unless the user switches
    # `auto_update` on. Only a FROZEN orbit has an exe the installer can have
    # put there; a source run never installs (app/updater.py install_mode).
    # Started by __main__ only, like the other workers.
    import sys
    from app import updater as updater_mod

    def _update_ready(version):
        # one notice per version (UNIQUE(kind, ref)); app.js pops it, and a
        # click on it asks "restart and update now?"
        c = db.connect(db_path)
        try:
            notices.add(c, "update", version, title=f"orbit {version} is ready",
                        body="It installs when you close orbit. "
                             "Click to restart and update now.")
        finally:
            c.close()

    app.config["UPDATER"] = updater_mod.Updater(
        current=updater_mod.current_version(static_dir),
        settings=lambda: config.load_settings(base),
        exe=sys.executable if getattr(sys, "frozen", False) else None,
        game_running=lambda: bool(app.config["WATCHER"].active_game_ids()),
        on_ready=_update_ready, log_dir=base / "logs")

    app.register_blueprint(api, url_prefix="/api")

    @app.route("/")
    def index():
        return app.send_static_file("index.html")

    @app.route("/splash/<int:game_id>")
    def splash_page(game_id):
        # the launch-splash window's page — art + logo + "Launching…"
        from app import splash as splash_mod
        conn = db.connect(db_path)
        try:
            game = games_repo.get_game(conn, game_id)
        finally:
            conn.close()
        if game is None:
            return "unknown game", 404
        return splash_mod.splash_html(game)

    @app.route("/hotkey/journal")
    def hotkey_journal_page():
        # wave 6: the quick-note popup — the running game, else the most
        # recently played one (the "note right after quitting" case)
        from app import hotkey_pages
        from app.db import games_repo as gr
        conn = db.connect(db_path)
        try:
            game = None
            watcher = app.config.get("WATCHER")
            active = (watcher.active_game_ids() or []) if watcher else []
            if active:
                game = gr.get_game(conn, active[0])
            else:
                row = conn.execute(
                    "SELECT id FROM games WHERE last_played_at IS NOT NULL"
                    " ORDER BY last_played_at DESC LIMIT 1").fetchone()
                if row:
                    game = gr.get_game(conn, row["id"])
        finally:
            conn.close()
        return hotkey_pages.journal_html(game)

    @app.route("/hotkey/summon")
    def hotkey_summon_page():
        from app import hotkey_pages
        return hotkey_pages.summon_html()

    from flask import send_from_directory

    @app.route("/media/<path:rel>")
    def media(rel):
        return send_from_directory(base / "media", rel)

    @app.route("/media/thumb/<int:width>/<path:rel>")
    def media_thumb(rel, width):
        """A cover at the size it is actually painted.

        The Backlog wall draws every unfinished game at once — a couple of
        hundred covers on a real library, whose originals are 600x900 and
        average ~596 KB. Sending those to draw a 76px tile is well over 100 MB
        over the wire and about half a gigabyte of decoded RGBA in a WebView2
        window. Resized once, cached on disk next to the art, and immutable
        thereafter.

        Fail-soft on purpose: any decode problem falls back to the original
        file, so a corrupt or exotic image is a slow cover, never a missing
        one. Pillow is already a runtime dependency (pystray needs it).
        """
        # 1920 because a hero banner is genuinely full-bleed on a 4K window.
        # This is not a resize bomb: Pillow's thumbnail() only ever SHRINKS, so
        # a width above the source's own just returns the source's size.
        width = max(32, min(width, 1920))
        src = (base / "media" / rel)
        try:
            src = src.resolve()
            src.relative_to((base / "media").resolve())   # no ../ escapes
        except (ValueError, OSError):
            return ("", 404)
        if not src.is_file():
            return ("", 404)
        cache = base / "media" / ".thumbs" / str(width) / rel
        cache = cache.with_suffix(".webp")
        if (not _whole_webp(cache)
                or cache.stat().st_mtime < src.stat().st_mtime):
            try:
                from PIL import Image
                buf = io.BytesIO()
                with Image.open(src) as im:
                    # Keep transparency. EVERY logo in the library is a PNG
                    # with an alpha channel, and flattening one to RGB paints
                    # a black box behind it — invisible while only the Backlog
                    # (covers, opaque) used this endpoint, and a wall of black
                    # rectangles the moment logos came through it.
                    alpha = (im.mode in ("RGBA", "LA")
                             or (im.mode == "P" and "transparency" in im.info))
                    im = im.convert("RGBA" if alpha else "RGB")
                    im.thumbnail((width, width * 4), Image.LANCZOS)
                    im.save(buf, "WEBP", quality=82, method=4)
                # All-or-nothing. Written in place, an encode killed halfway
                # (the window closed while the wall is still filling) left a
                # truncated file behind with a *fresh* mtime, so the freshness
                # test above trusted it forever and that cover stayed blank
                # through every reload — confirmed by experiment, 2026-08-16.
                cache.parent.mkdir(parents=True, exist_ok=True)
                atomic.write_bytes(cache, buf.getvalue())
            except Exception:
                # the file's own idiom — there is no module-level `log` here,
                # and a NameError in this handler would turn the graceful
                # fallback into a 500 on exactly the images that need it
                logging.getLogger(__name__).debug(
                    "thumb failed for %s, serving the original", rel)
                return send_from_directory(base / "media", rel)
        return send_from_directory(cache.parent, cache.name)

    @app.before_request
    def _answer_only_orbit():
        """Refuse whatever orbit's own window and processes did not send.

        127.0.0.1 is not a wall. Any page in the user's browser can POST here
        with no CORS preflight (a self-submitting form, or fetch() with a
        text/plain body — and the routes' get_json(force=True) parses both),
        and a DNS-rebinding page is SAME-ORIGIN outright. The round-25 audit
        proved both: a form launched an exe; a rebinding page read the API
        keys from /api/settings and rewrote a play action into `cmd.exe /c`.
        App-wide and before routing, so no route — blueprint, page, static,
        media or a path nothing owns — is left out:
          * the Host must be a loopback name (`_LOOPBACK_HOST`), any port;
          * a write carrying an Origin must carry orbit's OWN, this exact
            scheme://host:port (so a page on another local server can't write
            either), and Sec-Fetch-Site may not name another site. A MISSING
            Origin passes on purpose: Python's urllib/requests send none
            (single_instance, shortcuts), nor does the installer's WinHttp
            (its quit request); every browser sends one on a write.
        Guarded by tests/test_local_origin_guard.py.
        """
        host = request.headers.get("Host", "")
        if not _LOOPBACK_HOST.fullmatch(host):
            return _refuse("orbit only answers at 127.0.0.1 or localhost.")
        if request.method in _WRITES:
            origin = request.headers.get("Origin")
            own = f"{request.scheme}://{host}".lower()
            if ((origin is not None and origin.lower() != own)
                    or request.headers.get("Sec-Fetch-Site")
                    not in (None, "same-origin", "none")):
                return _refuse("This change didn't come from orbit's own "
                               "window, so orbit refused it.")
        return None

    @app.after_request
    def _no_store_shell(resp):
        # The window's WebView2 profile is kept between launches
        # (<data>\webview, __main__._webview_start_kwargs — so its localStorage
        # survives a restart), and a kept cache made CSS/JS/font edits — and a
        # new build's — invisible until it expired. This app is fully local,
        # so never cache the SPA shell — always fresh. Artwork under /media is
        # immutable per file, so it may still cache.
        if not request.path.startswith("/media/"):
            resp.headers["Cache-Control"] = "no-store, max-age=0"
            resp.headers["Pragma"] = "no-cache"
            resp.headers["Expires"] = "0"
            resp.headers.pop("ETag", None)
        return resp

    return app
