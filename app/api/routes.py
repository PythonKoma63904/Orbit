"""REST endpoints. Thin layer: parse request, call module, shape JSON."""
import json
import re
import sqlite3
import webbrowser
from datetime import datetime, timezone
from pathlib import Path

from flask import Blueprint, current_app, g, jsonify, request

from app import (achievements, art_surface, backup, clipboard, config, db,
                 folder_moves, galaxy_hours, game_files, local_art,
                 orbit_achievements, riot, save_backup, scan_service, scanner,
                 wallpaper)
from app.clipboard import ClipboardBusy
from app.db import (collections_repo, games_repo, journal_repo, tags_repo,
                    views_repo, wishlist_repo)
from app.launcher import (GameLaunchError, LaunchGuard, explain_os_error,
                          launch_game)
from app.os_open import open_external
from app.metadata import media_cache
from app.providers.base import ProviderError
from app.store_errors import StoreUnreachable
from app.sync import connections_repo, login_window
from app.sync.base import (ConnectorError, TRANSIENT_ERRORS, connect_unavailable,
                           transient_message)

api = Blueprint("api", __name__)

# How long a restore waits for the metadata job in flight (a slow artwork
# download) before it gives up and changes nothing.
RESTORE_WAITS_FOR_A_JOB_SECS = 30.0


def get_conn():
    if "conn" not in g:
        g.conn = db.connect(current_app.config["DB_PATH"])
    return g.conn


@api.teardown_app_request
def close_conn(exc):
    conn = g.pop("conn", None)
    if conn is not None:
        conn.close()


@api.get("/app")
def app_identity():
    """Who's listening? A second launch asks this before handing itself over
    (app/single_instance.py) — and a quitting orbit says so, or a quick
    relaunch would hand over to it and then find nothing open (RT-09)."""
    return jsonify({"app": "orbit",
                    "quitting": bool(current_app.config.get("QUITTING"))})


@api.post("/app/quit")
def app_quit():
    """Close orbit the way the tray's Quit does: the running session is filed
    at its last sighting and nothing orbit started is touched. The installer
    knocks here before it replaces the files — it used to `taskkill /F /T`,
    which killed every game orbit had launched with it (audit RT-04)."""
    quit_app = current_app.config.get("QUIT_APP")
    if quit_app is None:                      # tests, or not wired yet
        return jsonify({"quitting": False}), 409
    current_app.logger.info("asked to quit by %s",
                            request.headers.get("User-Agent", "a local caller"))
    # nothing in orbit's own window uses this door: a setup or the uninstaller
    # is closing it, so a downloaded update must not start beside them
    updater = current_app.config.get("UPDATER")
    if updater is not None:
        updater.closed_from_outside()
    import threading
    threading.Timer(0.3, quit_app).start()    # let this answer leave first
    return jsonify({"quitting": True})


@api.get("/update")
def update_status():
    """Where orbit's own update stands (app/updater.py). Never goes online."""
    return jsonify(current_app.config["UPDATER"].status())


@api.post("/update/check")
def update_check():
    """"Check now" — ask GitHub once. With the switch on, a newer version
    starts downloading in the background, as it would on the schedule."""
    return jsonify(current_app.config["UPDATER"].check_now())


@api.post("/update/install")
def update_install():
    """"Restart and update" / "Update now". The installer it starts asks this
    orbit to quit through /app/quit, then opens the new one."""
    from app.updater import UpdateError
    try:
        return jsonify(current_app.config["UPDATER"].request_install())
    except UpdateError as exc:
        return jsonify({"error": str(exc)}), 409


@api.post("/window/just-ended")
def window_just_ended():
    """The game that ended while orbit's window was let go
    (app/window_host.py) — answered ONCE, to the page made again after it, so
    it can still say "2 h added to …". {game: null} otherwise, and after."""
    gid = current_app.config.pop("JUST_ENDED", None)
    game = games_repo.get_game(get_conn(), gid) if gid else None
    return jsonify({"game": game})


@api.post("/window/show")
def window_show():
    """Bring the desktop window forward (second-launch case). Honest False
    when there is no window (--browser mode / tests)."""
    current_app.logger.info("another launch asked for orbit's window")
    window = current_app.config.get("WEBVIEW_WINDOW")
    if window is None:
        return jsonify({"ok": False})
    try:
        window.show()
    except Exception:
        current_app.logger.exception("window show failed")
        return jsonify({"ok": False})
    return jsonify({"ok": True})


@api.get("/games")
def list_games():
    hidden = request.args.get("hidden") == "1"
    return jsonify(games_repo.list_games(get_conn(), hidden=hidden))


@api.post("/providers/scan")
def scan_providers():
    only = request.args.get("provider")  # rescan just one launcher when set
    results = scan_service.scan_installed(
        get_conn(), current_app.config["PROVIDERS"], only)
    _fill_local_art()
    if current_app.config["HAS_KEYS"]():
        current_app.config["METADATA_WORKER"].enqueue_unmatched()
    return jsonify(results)


def _fill_local_art() -> dict:
    """Art the launchers keep on this PC, into every game that has none yet —
    the day-one wall without keys (`app/local_art.py`). Fail-soft, and it only
    ever fills an EMPTY column."""
    return local_art.fill_from_providers(
        get_conn(), current_app.config["DATA_DIR"],
        current_app.config.get("PROVIDERS", []))


@api.post("/games/manual")
def add_manual_game():
    body = request.get_json(force=True) or {}
    title = (body.get("title") or "").strip()
    exe_path = (body.get("exe_path") or "").strip()
    if not title:
        return jsonify({"error": "title is required"}), 400
    if not exe_path or not Path(exe_path).is_file():
        return jsonify({"error": f"executable not found: {exe_path or '(empty)'}"}), 400
    game = games_repo.add_manual_game(
        get_conn(), title, exe_path, (body.get("install_dir") or "").strip() or None)
    try:                                  # chosen from the title autocomplete
        forced = int(body["igdb_id"])
    except (KeyError, TypeError, ValueError):
        forced = None
    if current_app.config["HAS_KEYS"]():
        current_app.config["METADATA_WORKER"].enqueue([game["id"]],
                                                      forced_igdb_id=forced)
    return jsonify(game), 201


@api.delete("/games/<int:game_id>")
def delete_game(game_id):
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    if game["provider"] != "manual":
        return jsonify({"error": "only manually added games can be deleted —"
                        " provider games come back on the next scan; hide instead"}), 409
    games_repo.delete_game(get_conn(), game_id)
    game_files.forget(current_app.config["DATA_DIR"], get_conn(), [game_id])
    return jsonify({"ok": True})


TAG_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
DEFAULT_TAG_COLOR = "#8b5cf6"


@api.get("/tags")
def list_tags():
    return jsonify(tags_repo.list_tags(get_conn()))


@api.post("/tags")
def create_tag():
    body = request.get_json(force=True) or {}
    name = (body.get("name") or "").strip()
    color = (body.get("color") or "").strip() or DEFAULT_TAG_COLOR
    if not name:
        return jsonify({"error": "name is required"}), 400
    if not TAG_COLOR_RE.match(color):
        return jsonify({"error": "color must be a #rrggbb hex"}), 400
    try:
        return jsonify(tags_repo.create_tag(get_conn(), name, color)), 201
    except sqlite3.IntegrityError:
        return jsonify({"error": "a tag with that name already exists"}), 409


@api.patch("/tags/<int:tag_id>")
def update_tag(tag_id):
    if tags_repo.get_tag(get_conn(), tag_id) is None:
        return jsonify({"error": "unknown tag"}), 404
    body = request.get_json(force=True) or {}
    fields = {}
    if "name" in body:
        if not str(body["name"]).strip():
            return jsonify({"error": "name is required"}), 400
        fields["name"] = str(body["name"]).strip()
    if "color" in body:
        if not TAG_COLOR_RE.match(str(body["color"])):
            return jsonify({"error": "color must be a #rrggbb hex"}), 400
        fields["color"] = str(body["color"])
    try:
        return jsonify(tags_repo.update_tag(get_conn(), tag_id, fields))
    except sqlite3.IntegrityError:
        return jsonify({"error": "a tag with that name already exists"}), 409


@api.delete("/tags/<int:tag_id>")
def delete_tag(tag_id):
    if not tags_repo.delete_tag(get_conn(), tag_id):
        return jsonify({"error": "unknown tag"}), 404
    return jsonify({"ok": True})


@api.get("/games/<int:game_id>/tags")
def game_tags(game_id):
    if games_repo.get_game(get_conn(), game_id) is None:
        return jsonify({"error": "unknown game"}), 404
    return jsonify(tags_repo.tags_for_game(get_conn(), game_id))


@api.put("/games/<int:game_id>/tags")
def set_game_tags(game_id):
    if games_repo.get_game(get_conn(), game_id) is None:
        return jsonify({"error": "unknown game"}), 404
    ids = (request.get_json(force=True) or {}).get("tag_ids", [])
    if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
        return jsonify({"error": "tag_ids must be a list of ids"}), 400
    return jsonify(tags_repo.set_game_tags(get_conn(), game_id, ids))


@api.post("/tags/<int:tag_id>/assign")
def assign_tag(tag_id):
    if tags_repo.get_tag(get_conn(), tag_id) is None:
        return jsonify({"error": "unknown tag"}), 404
    body = request.get_json(force=True) or {}
    ids = body.get("game_ids", [])
    if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
        return jsonify({"error": "game_ids must be a list of ids"}), 400
    if body.get("remove"):
        tags_repo.remove_tag_from_games(get_conn(), tag_id, ids)
    else:
        tags_repo.add_tag_to_games(get_conn(), tag_id, ids)
    return jsonify({"ok": True})


@api.get("/views")
def list_views():
    return jsonify(views_repo.list_views(get_conn()))


@api.post("/views")
def create_view():
    body = request.get_json(force=True) or {}
    name = (body.get("name") or "").strip()
    if not name:
        return jsonify({"error": "name is required"}), 400
    try:
        return jsonify(views_repo.create_view(
            get_conn(), name, body.get("filter", {}), body.get("sort", {}))), 201
    except sqlite3.IntegrityError:
        return jsonify({"error": "a view with that name already exists"}), 409


@api.patch("/views/<int:view_id>")
def rename_view(view_id):
    if views_repo.get_view(get_conn(), view_id) is None:
        return jsonify({"error": "unknown view"}), 404
    name = ((request.get_json(force=True) or {}).get("name") or "").strip()
    if not name:
        return jsonify({"error": "name is required"}), 400
    try:
        return jsonify(views_repo.rename_view(get_conn(), view_id, name))
    except sqlite3.IntegrityError:
        return jsonify({"error": "a view with that name already exists"}), 409


@api.delete("/views/<int:view_id>")
def delete_view(view_id):
    if not views_repo.delete_view(get_conn(), view_id):
        return jsonify({"error": "unknown view"}), 404
    return jsonify({"ok": True})


@api.get("/user-collections")
def list_user_collections():
    return jsonify(collections_repo.list_user_collections(get_conn()))


@api.post("/user-collections")
def create_user_collection():
    name = ((request.get_json(force=True) or {}).get("name") or "").strip()
    if not name:
        return jsonify({"error": "name is required"}), 400
    try:
        return jsonify(collections_repo.create_collection(get_conn(), name)), 201
    except sqlite3.IntegrityError:
        return jsonify({"error": "a collection with that name already exists"}), 409


@api.patch("/user-collections/<int:cid>")
def update_user_collection(cid):
    """Rename it, or remember the order it should open in (0027)."""
    if collections_repo.get_collection(get_conn(), cid) is None:
        return jsonify({"error": "unknown collection"}), 404
    body = request.get_json(force=True) or {}
    if "sort" in body:
        sort = (body.get("sort") or "").strip()
        # "" clears it; anything else must be a key the page can actually
        # render, or the collection opens in an order that does not exist.
        if sort and sort not in collections_repo.COLLECTION_SORTS:
            return jsonify({"error": f"unknown sort: {sort}"}), 400
        return jsonify(collections_repo.set_sort(get_conn(), cid, sort))
    name = (body.get("name") or "").strip()
    if not name:
        return jsonify({"error": "name is required"}), 400
    try:
        return jsonify(collections_repo.rename_collection(get_conn(), cid, name))
    except sqlite3.IntegrityError:
        return jsonify({"error": "a collection with that name already exists"}), 409


@api.delete("/user-collections/<int:cid>")
def delete_user_collection(cid):
    if not collections_repo.delete_collection(get_conn(), cid):
        return jsonify({"error": "unknown collection"}), 404
    return jsonify({"ok": True})


@api.get("/user-collections/<int:cid>")
def user_collection_detail(cid):
    col = collections_repo.get_collection(get_conn(), cid)
    if col is None:
        return jsonify({"error": "unknown collection"}), 404
    return jsonify({"name": col["name"],
                    # "" = never sorted by hand; the page uses its default
                    "sort": col["sort"] or "",
                    "owned": collections_repo.games_in_user_collection(get_conn(), cid)})


@api.post("/user-collections/<int:cid>/games")
def update_user_collection_games(cid):
    if collections_repo.get_collection(get_conn(), cid) is None:
        return jsonify({"error": "unknown collection"}), 404
    body = request.get_json(force=True) or {}
    ids = body.get("game_ids", [])
    if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
        return jsonify({"error": "game_ids must be a list of ids"}), 400
    op = body.get("op", "add")
    if op == "remove":
        collections_repo.remove_games(get_conn(), cid, ids)
    elif op == "set":
        collections_repo.set_collection_games(get_conn(), cid, ids)
    else:
        collections_repo.add_games(get_conn(), cid, ids)
    return jsonify({"ok": True})


@api.post("/open-url")
def open_url():
    url = ((request.get_json(force=True) or {}).get("url") or "").strip()
    if not url.startswith(("http://", "https://")):
        return jsonify({"error": "only http(s) links can be opened"}), 400
    webbrowser.open(url)
    return jsonify({"ok": True})


# One key-shaped word: what the API key assistant may learn from the user's clipboard.
# A privacy gate, not a service classifier — api-keys-derive.js decides whose
# key it is. Prose, a link, a path, a password with spaces never leave here.
_KEY_SHAPED = re.compile(r"[A-Za-z0-9_-]{16,128}")


@api.post("/clipboard/key")
def clipboard_key():
    """The API key assistant's ear (key-assistant.js polls it while armed).
    `since: null` takes the baseline without reading; an unchanged counter is
    not read; a busy clipboard keeps `seq` at `since`, so the next poll reads
    again — a failed read is never an answer. Nothing here is logged or kept.
    The reading is app/clipboard.py, injectable as `CLIPBOARD`."""
    board = current_app.config.get("CLIPBOARD") or clipboard
    since = (request.get_json(force=True, silent=True) or {}).get("since")
    seq = board.sequence()
    if since is None or seq == since:
        return jsonify({"seq": seq, "token": None})
    try:
        text = (board.read_text() or "").strip()
    except ClipboardBusy:
        return jsonify({"seq": since, "token": None})
    return jsonify({"seq": seq,
                    "token": text if _KEY_SHAPED.fullmatch(text) else None})


@api.post("/dialog/pick-file")
def pick_file():
    window = current_app.config.get("WEBVIEW_WINDOW")
    if window is None:
        return jsonify({"error": "no app window — paste the path instead"}), 409
    import webview
    file_types = (("Backup zip (*.zip)", "All files (*.*)")
                  if request.args.get("kind") == "backup"
                  else ("Programs (*.exe)", "All files (*.*)"))
    picked = window.create_file_dialog(webview.OPEN_DIALOG, file_types=file_types)
    return jsonify({"path": picked[0] if picked else None})


# --- Custom game folders (linked scan roots, each its own sidebar category) ---

def _folders_setting(base):
    return config.load_settings(base).get("scan_roots", [])


def _change_folders(base, change):
    """Read, change and write `scan_roots` as ONE step (config.update_settings),
    so two folder edits can't each save the list the other one started from.
    `change(roots)` edits the list in place; its answer is returned."""
    answer = []

    def mutate(settings):
        roots = settings.get("scan_roots") or []
        answer.append(change(roots))
        settings["scan_roots"] = roots
    config.update_settings(base, mutate)
    return answer[0]


def _folder_counts(conn):
    return {r["provider"]: r["n"] for r in conn.execute(
        "SELECT provider, COUNT(*) n FROM games WHERE hidden = 0 GROUP BY provider")}


@api.get("/folders")
def list_folders():
    base = current_app.config["DATA_DIR"]
    counts = _folder_counts(get_conn())
    return jsonify([{**r, "count": counts.get(r["id"], 0)}
                    for r in _folders_setting(base)])


@api.post("/folders")
def add_folder():
    base = current_app.config["DATA_DIR"]
    body = request.get_json(force=True) or {}
    path = (body.get("path") or "").strip()
    if not path or not Path(path).is_dir():
        return jsonify({"error": f"folder not found: {path or '(empty)'}"}), 400
    fid = scanner.source_id_for_path(path)

    def add(roots):
        existing = next((r for r in roots if r["id"] == fid), None)
        if existing:
            existing["enabled"] = True
            return dict(existing)
        folder = {"id": fid, "path": path,
                  "name": (body.get("name") or "").strip()
                  or scanner.default_name_for_path(path), "enabled": True}
        roots.append(folder)
        return dict(folder)
    folder = _change_folders(base, add)
    res = scan_service.refresh_folder_games(
        get_conn(), [folder], scan_root=current_app.config["SCAN_ROOT"])
    return jsonify({"folder": folder,
                    "candidates": res.get(fid, {}).get("new", [])}), 201


@api.patch("/folders/<fid>")
def rename_folder(fid):
    base = current_app.config["DATA_DIR"]
    name = ((request.get_json(force=True) or {}).get("name") or "").strip()
    if not name:
        return jsonify({"error": "name is required"}), 400

    def rename(roots):
        folder = next((r for r in roots if r["id"] == fid), None)
        if folder is not None:
            folder["name"] = name
            return dict(folder)
        return None
    folder = _change_folders(base, rename)
    if folder is None:
        return jsonify({"error": "unknown folder"}), 404
    return jsonify(folder)


@api.delete("/folders/<fid>")
def remove_folder(fid):
    base = current_app.config["DATA_DIR"]

    # Full removal ("remove a wrong folder"): drop the linked-folder entry
    # AND delete its games. Files on disk are untouched. An explicit removal isn't
    # a re-scan, so the rule that re-scans never delete is intact. Replaces the
    # earlier soft-disable.
    def drop(roots):
        found = any(r["id"] == fid for r in roots)
        roots[:] = [r for r in roots if r["id"] != fid]
        return found
    if not _change_folders(base, drop):
        return jsonify({"error": "unknown folder"}), 404
    ids = games_repo.ids_of_provider(get_conn(), fid)
    deleted = games_repo.delete_by_provider(get_conn(), fid)
    game_files.forget(base, get_conn(), ids)
    return jsonify({"ok": True, "deleted": deleted})


@api.post("/folders/scan")
def scan_folders_route():
    """Re-scan linked folders: refresh known games (vanished -> not installed)
    and return any NEW games as `candidates` for the user to review. Adds
    nothing on its own."""
    base = current_app.config["DATA_DIR"]
    only = request.args.get("id")
    roots = [r for r in _folders_setting(base)
             if r.get("enabled", True) and (only is None or r["id"] == only)]
    res = scan_service.refresh_folder_games(
        get_conn(), roots, scan_root=current_app.config["SCAN_ROOT"])
    candidates = [c for r in res.values() for c in r.get("new", [])]
    return jsonify({"candidates": candidates})


@api.post("/folders/confirm")
def confirm_folder_games():
    """Add the user-approved subset of a folder scan. Only ids that are
    current linked folders are accepted; each exe must still exist."""
    from app.providers.base import DetectedGame
    base = current_app.config["DATA_DIR"]
    valid_ids = {r["id"] for r in _folders_setting(base)}
    games = (request.get_json(force=True) or {}).get("games", [])
    by_provider: dict[str, list] = {}
    for g in games:
        prov = g.get("provider")
        exe = (g.get("exe_path") or "").strip()
        if prov not in valid_ids or not exe or not Path(exe).is_file():
            continue
        by_provider.setdefault(prov, []).append(DetectedGame(
            provider_game_id=g["provider_game_id"],
            title=(g.get("title") or "").strip() or "Untitled",
            install_dir=g.get("install_dir"), exe_path=exe))
    added = 0
    for prov, detected in by_provider.items():
        added += games_repo.add_detected_games(get_conn(), prov, detected)["added"]
        for d in detected:      # "No, it's a new game" answers the bell's question
            folder_moves.settle(get_conn(), d.provider_game_id)
    if added and current_app.config["HAS_KEYS"]():
        current_app.config["METADATA_WORKER"].enqueue_unmatched()
    return jsonify({"added": added}), 201


@api.post("/folders/move")
def move_folder_game():
    """"Yes, it's the same game": re-point a folder game whose folder the user
    renamed at the new folder. The old entry KEEPS its id, so its playtime,
    sessions, tags, art, achievement ticks and save backups stay attached
    (folder_moves). The candidate must be a folder in one of the user's linked
    folders that is really there; its key is worked out here, not trusted."""
    base = current_app.config["DATA_DIR"]
    body = request.get_json(force=True) or {}
    cand = body.get("candidate") or {}
    game_id = body.get("game_id")
    if not isinstance(game_id, int) or not isinstance(cand, dict):
        return jsonify({"error": "game_id and candidate are required"}), 400
    roots = {r["id"]: r for r in _folders_setting(base)}
    folder = str(cand.get("install_dir") or "").strip()
    exe = str(cand.get("exe_path") or "").strip()
    if cand.get("provider") not in roots:
        return jsonify({"error": "That folder isn't one of your linked folders."}), 400
    if not folder or not Path(folder).is_dir() or not exe or not Path(exe).is_file():
        return jsonify({"error": f"That folder isn't there any more: {folder}"}), 400
    try:
        game = folder_moves.move_game(get_conn(), game_id, {
            "provider": cand["provider"],
            "provider_game_id": scanner.normalize_path(folder),
            "install_dir": folder, "exe_path": exe})
    except folder_moves.MoveRefused as exc:
        return jsonify({"error": str(exc)}), 409
    return jsonify(game)


@api.post("/dialog/pick-folder")
def pick_folder():
    window = current_app.config.get("WEBVIEW_WINDOW")
    if window is None:
        return jsonify({"error": "no app window — paste the path instead"}), 409
    import webview
    picked = window.create_file_dialog(webview.FOLDER_DIALOG)
    return jsonify({"path": picked[0] if picked else None})


def _fetch_wishlist_art(item_id: int, title: str) -> str | None:
    """Best SGDB cover, best-effort — never fails the request."""
    try:
        sgdb = current_app.config["SGDB_FACTORY"]()
        if sgdb is None:
            return None
        results = sgdb.search(title)
        if not results:
            return None
        cover = sgdb.assets(results[0][0]).get("cover")
        if not cover:
            return None
        ext = cover.split("?")[0].rsplit(".", 1)
        suffix = "." + ext[1].lower() if len(ext) == 2 and len(ext[1]) <= 4 else ".png"
        return media_cache.download_single(
            current_app.config["DATA_DIR"], f"wishlist/{item_id}{suffix}", cover)
    except Exception:
        current_app.logger.exception("wishlist art fetch failed for %r", title)
        return None


def _region():
    """The country/currency every price on screen is asked for (app/region.py)."""
    from app import region
    return region.current(config.load_settings(current_app.config["DATA_DIR"]))


def _wl_decorate(item: dict | None, reg: dict) -> dict | None:
    """`currency` = what the row's prices are in; `alert_active` = whether the
    typed price is in that same currency (one set in euros says nothing about
    pounds - the wishlist shows it paused instead of guessing a rate)."""
    from app import wishlist_prices
    if item is not None:
        item["currency"] = reg["currency"]
        item["alert_active"] = wishlist_prices.alert_applies(item, reg["currency"])
    return item


def _wl_rows(conn) -> list[dict]:
    """The wishlist in the chosen country's currency. A row still holding the
    old country's prices is cleared first (`adopt_currency`), so a switch never
    shows a number from the other country, not even until the next check."""
    from app import wishlist_prices
    reg = _region()
    wishlist_prices.adopt_currency(conn, reg["currency"])
    return [_wl_decorate(r, reg) for r in wishlist_repo.list_items(conn)]


@api.get("/region")
def get_region():
    """Whose prices orbit is showing: {country, currency, following, windows,
    cheap_cap, choices}. The one answer the Settings picker and every price on
    screen read (js/money.js)."""
    from app import region
    reg = _region()
    return jsonify({**reg, "cheap_cap": region.cheap_cap(reg["currency"]),
                    "windows_name": (region.COUNTRIES.get(reg["windows"]) or
                                     (None,))[0],
                    "country_name": region.COUNTRIES[reg["country"]][0],
                    "choices": region.choices()})


@api.get("/handheld")
def get_handheld():
    """Is this PC a gaming handheld? {device, setting, handheld, extras}: what
    the detector found (a name or null), the user's override (auto | handheld |
    desktop), the answer the screens act on, and who owns that device's extra
    buttons ({app, buttons} or null) — app/handheld.py."""
    from app import handheld
    detect = current_app.config.get("HANDHELD_DETECT") or handheld.detect
    setting = config.load_settings(current_app.config["DATA_DIR"]).get("handheld")
    device = detect()
    return jsonify({"device": device, "setting": setting or "auto",
                    "handheld": handheld.is_handheld(setting, device),
                    "extras": handheld.extras(device)})


@api.get("/games/<int:game_id>/launch-outcome")
def game_launch_outcome(game_id):
    """What became of this game's last Play (app/launch_outcome.py):
    {state, failed, message, next, repair, exit_code, title} once known,
    {state: "watching"} until then, {state: "none"} when orbit has nothing to
    say (no Play this run, or a game it can't watch). The desktop's
    "Couldn't start" dialog and couch show the same words."""
    return jsonify(current_app.config["LAUNCH_OUTCOMES"].get(game_id))


@api.post("/launch-outcome/take")
def take_launch_outcome():
    """The newest failed answer of a COUCH Play, handed over once ({} when
    there is none) — couch asks after it was brought back to the front."""
    return jsonify(current_app.config["LAUNCH_OUTCOMES"].take())


@api.get("/battery")
def get_battery():
    """This PC's own battery for couch mode's clock: {present, percent,
    charging}. `present: false` on a PC with none or when Windows can't tell
    (app/battery.py) — the web Battery API would call a desktop "100 %"."""
    from app import battery
    return jsonify(battery.read(current_app.config.get("BATTERY")
                                or battery.status_real))


@api.get("/wishlist")
def list_wishlist():
    return jsonify(_wl_rows(get_conn()))


def _download_wishlist_cover(item_id: int, url: str) -> str | None:
    """Download a chosen cover (e.g. the IGDB art the user picked from the
    autocomplete) directly — never fails the request."""
    tail = url.split("?")[0].rsplit(".", 1)
    suffix = "." + tail[1].lower() if len(tail) == 2 and len(tail[1]) <= 4 else ".png"
    try:
        return media_cache.download_single(
            current_app.config["DATA_DIR"], f"wishlist/{item_id}{suffix}", url)
    except Exception:
        current_app.logger.exception("wishlist cover download failed")
        return None


@api.post("/wishlist")
def add_wishlist():
    body = request.get_json(force=True) or {}
    title = (body.get("title") or "").strip()
    url = (body.get("url") or "").strip()
    if not title:
        return jsonify({"error": "title is required"}), 400
    if not url.startswith(("http://", "https://")):
        return jsonify({"error": "link must start with http:// or https://"}), 400
    try:                                  # chosen from the title autocomplete
        igdb_id = int(body["igdb_id"])
    except (KeyError, TypeError, ValueError):
        igdb_id = None
    item = wishlist_repo.add_item(get_conn(), title, url, igdb_id)
    # prefer the exact cover the user picked in the autocomplete (so the art is
    # right, not a fuzzy SGDB guess); fall back to an SGDB title search.
    cover_url = (body.get("cover_url") or "").strip()
    cover = (_download_wishlist_cover(item["id"], cover_url)
             if cover_url.startswith(("http://", "https://"))
             else _fetch_wishlist_art(item["id"], title))
    if cover:
        item = wishlist_repo.update_item(get_conn(), item["id"],
                                         {"cover_path": cover})
    return jsonify(item), 201


def _wl_price_block(item: dict) -> dict | None:
    """Stored cheapest-offer snapshot + live all-time low (the charted price
    history line). Fail-soft: no snapshot → None; no key → no history."""
    if item.get("last_price_cents") is None:
        return None
    reg = _region()
    price = {"cents": item["last_price_cents"], "currency": reg["currency"],
             "regular_cents": item.get("last_regular_cents"),
             "cut": item.get("last_price_cut") or 0,
             "shop": item.get("last_price_shop"),
             "url": item.get("last_price_url"),
             "history_low_cents": None}
    key_getter = current_app.config.get("ITAD_KEY_GETTER")
    key = key_getter() if key_getter else ""
    if key and item.get("itad_id"):
        try:
            from app import price_compare
            official = bool(config.load_settings(
                current_app.config["DATA_DIR"]).get("official_stores_only"))
            prices = (current_app.config.get("ITAD_PRICES")
                      or (lambda ids: price_compare.prices_for_ids(
                          ids, key=key, official_only=official,
                          country=reg["country"])))
            hl = (prices([item["itad_id"]]).get(item["itad_id"]) or {}).get(
                "history_low")
            if hl is not None:
                price["history_low_cents"] = round(hl * 100)
        except Exception:
            current_app.logger.exception("history-low fetch failed")
    return price


@api.get("/wishlist/<int:item_id>/game")
def wishlist_game(item_id):
    """Full IGDB metadata for a wishlist entry so its card opens a real in-app
    detail page. Uses the stored igdb_id, else searches IGDB by title. Fail-soft:
    a minimal payload (title/cover/url) when there are no keys / no match."""
    from app import wishlist_prices
    wishlist_prices.adopt_currency(get_conn(), _region()["currency"])
    item = wishlist_repo.get_item(get_conn(), item_id)
    if item is None:
        return jsonify({"error": "unknown wishlist item"}), 404
    base = {"id": item["id"], "title": item["title"], "url": item["url"],
            "cover_path": item["cover_path"], "price": _wl_price_block(item)}
    igdb = current_app.config["IGDB_FACTORY"]()
    if igdb is None:
        return jsonify(base)
    try:
        from app.metadata.igdb import image_url, parse_game
        # `igdb_id` is spliced into the IGDB query text, so only a real whole
        # number goes in; a junk value saved before PATCH validated it falls
        # back to the title search instead of reaching IGDB as query text.
        raw = (igdb.game_by_id(item["igdb_id"]) if _is_igdb_id(item["igdb_id"])
               else (igdb.search(item["title"], limit=1) or [None])[0])
        if not raw:
            return jsonify(base)
        g = parse_game(raw)
        cover = (image_url(g["cover_image_id"], "cover_big")
                 if g.get("cover_image_id") else None)
        shots = [image_url(s, "screenshot_big") for s in g.get("screenshot_ids") or []]
        hero = (image_url(g["artwork_ids"][0], "1080p") if g.get("artwork_ids")
                else (shots[0] if shots else None))
        return jsonify({**base, "igdb_id": g["igdb_id"], "summary": g.get("summary"),
                        "genres": g.get("genres"), "developer": g.get("developer"),
                        "publisher": g.get("publisher"), "release_date": g.get("release_date"),
                        "rating": g.get("rating"), "cover_url": cover, "hero_url": hero,
                        "screenshots": shots[:8], "videos": g.get("videos") or []})
    except Exception:
        current_app.logger.exception("wishlist game metadata failed")
        return jsonify(base)


def _is_igdb_id(v) -> bool:
    """A real IGDB game id: a positive whole number (never a bool, never text —
    the value is spliced into IGDB query strings)."""
    return isinstance(v, int) and not isinstance(v, bool) and v > 0


def _media_file(rel) -> Path | None:
    """The file a stored `cover_path` names — but only when it genuinely sits
    inside `media/`. Anything else (absolute, UNC, drive-relative, `..` out of
    the folder, the folder itself) is None. PATCH used to store any string and
    DELETE then unlinked `media/<that string>`, so `../library.db` named a file
    outside the folder the wishlist owns."""
    if not isinstance(rel, str) or not rel.strip():
        return None
    from pathlib import PureWindowsPath
    parts = PureWindowsPath(rel)
    if parts.is_absolute() or parts.drive or parts.root:
        return None                       # decided before resolve() can touch a UNC host
    media = (Path(current_app.config["DATA_DIR"]) / "media").resolve()
    try:
        target = (media / rel).resolve()
    except (OSError, ValueError):
        return None
    return target if target != media and target.is_relative_to(media) else None


@api.patch("/wishlist/<int:item_id>")
def patch_wishlist(item_id):
    body = request.get_json(force=True) or {}
    if wishlist_repo.get_item(get_conn(), item_id) is None:
        return jsonify({"error": "unknown wishlist item"}), 404
    if "url" in body and not str(body["url"]).startswith(("http://", "https://")):
        return jsonify({"error": "link must start with http:// or https://"}), 400
    if "title" in body and not str(body["title"]).strip():
        return jsonify({"error": "title is required"}), 400
    if "alert_below_cents" in body:
        v = body["alert_below_cents"]
        if v is not None and (not isinstance(v, int) or isinstance(v, bool)
                              or v < 0):
            return jsonify({"error": "alert_below_cents must be a positive "
                            "number of cents or null"}), 400
    # Every other writable column is checked as well: the checker reads "not
    # someday" as Must, IGDB queries are built from igdb_id, and DELETE unlinks
    # whatever cover_path says.
    if "tier" in body and body["tier"] not in ("must", "someday"):
        return jsonify({"error": "tier must be 'must' or 'someday'"}), 400
    if "igdb_id" in body and body["igdb_id"] is not None \
            and not _is_igdb_id(body["igdb_id"]):
        return jsonify({"error": "igdb_id must be a whole number or null"}), 400
    if "cover_path" in body and body["cover_path"] is not None \
            and _media_file(body["cover_path"]) is None:
        return jsonify({"error": "cover_path must name a file inside the "
                        "media folder, or be null"}), 400
    # a typed price is in the currency the prices are in NOW; the client never
    # names it (and cannot move a row's snapshot to another currency)
    body = {k: v for k, v in body.items()
            if k not in ("alert_currency", "price_currency")}
    if "alert_below_cents" in body:
        body["alert_currency"] = (_region()["currency"]
                                  if body["alert_below_cents"] is not None else None)
    return jsonify(_wl_decorate(
        wishlist_repo.update_item(get_conn(), item_id, body), _region()))


def _wl_on_sale(r: dict) -> bool:
    cents = r.get("last_price_cents")
    reg = r.get("last_regular_cents")
    return cents is not None and ((r.get("last_price_cut") or 0) > 0
                                  or (reg is not None and cents < reg))


def _wl_at_target_price(r: dict) -> bool:
    """The game sits at or under the price the USER named (`alert_below_cents`) —
    a sale or not. That number is the authority on when orbit speaks."""
    target, cents = r.get("alert_below_cents"), r.get("last_price_cents")
    return (r.get("alert_active", True) and target is not None
            and cents is not None and cents <= target)


@api.post("/wishlist/import")
def wishlist_import_now():
    """Pull the connected Steam + GOG wishlists in now (also runs on every
    scheduled scan). Sides without a connection return 0."""
    from app import wishlist_import
    res = wishlist_import.run(get_conn(),
                              base=current_app.config["DATA_DIR"])
    return jsonify(res)


@api.get("/wishlist/gamepass")
def wishlist_gamepass_flags():
    """Which wishlist games are on Game Pass right now. Binding
    rule: ONLY answers when the Xbox account is actually connected;
    otherwise always {} — no teasing a service the user isn't using."""
    from app.db.games_repo import make_sort_title
    from app.sync import connections_repo
    base = current_app.config["DATA_DIR"]
    if not connections_repo.get(base, "xbox").get("connected"):
        return jsonify({"flags": {}})
    try:
        fetcher = current_app.config.get("CATALOG_FETCHER")
        titles = {make_sort_title(e["title"]) for e in (fetcher() if fetcher
                                                        else []) if e.get("title")}
        flags = {str(r["id"]): True for r in
                 get_conn().execute("SELECT id, title FROM wishlist")
                 if make_sort_title(r["title"]) in titles}
        return jsonify({"flags": flags})
    except Exception:
        current_app.logger.exception("gamepass flags failed")
        return jsonify({"flags": {}})


@api.get("/wishlist/demos")
def wishlist_demos():
    """Which wishlist games have a free Steam demo —
    {item_id: demo_appid}. Only rows that came from the Steam import carry an
    appid to check. Fail-soft {} on any error."""
    from app import store_meta
    getter = current_app.config.get("DEMO_APPID_GETTER") or store_meta.demo_appid
    try:
        rows = [(r["id"], r["source_id"]) for r in get_conn().execute(
            "SELECT id, source_id FROM wishlist WHERE source = 'steam'"
            " AND source_id IS NOT NULL")]
        # `getter` is TTL-cached per appid (store_meta._CACHE), so this is warm
        # after the first visit — but on a COLD cache it was one Steam round
        # trip per wishlist row, run one after another, holding a server thread
        # for the length of all of them. Same calls, overlapped.
        out = {}
        if rows:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=min(8, len(rows))) as pool:
                for (item_id, _), demo in zip(
                        rows, pool.map(lambda r: getter(r[1]), rows)):
                    if demo:
                        out[str(item_id)] = demo
        return jsonify({"demos": out})
    except Exception:
        current_app.logger.exception("wishlist demos failed")
        return jsonify({"demos": {}})


def _studio_save():
    """A save(patch) that persists into settings.json (studios seeding)."""
    base = current_app.config["DATA_DIR"]

    def save(patch):
        config.update_settings(base, lambda settings: settings.update(patch))
    return save


@api.get("/studios")
def studios_list():
    """Followed studios — seeds once from the top-played games."""
    from app import studios
    settings = config.load_settings(current_app.config["DATA_DIR"])
    return jsonify({"studios": studios.followed(
        get_conn(), settings, _studio_save(),
        igdb_factory=current_app.config["IGDB_FACTORY"])})


@api.delete("/studios/<int:cid>")
def studios_unfollow(cid):
    from app import studios
    # the list is read and written back under one lock: two quick unfollows
    # each saved the list the other started from, and one studio came back
    kept = []
    config.update_settings(
        current_app.config["DATA_DIR"],
        lambda settings: kept.extend(studios.unfollow(settings, settings.update, cid)))
    return jsonify({"studios": kept})


@api.get("/studios/upcoming")
def studios_upcoming():
    """Future releases from followed studios — calendar + Home row food."""
    from app import studios
    settings = config.load_settings(current_app.config["DATA_DIR"])
    ids = [s["id"] for s in settings.get("followed_studios") or []]
    return jsonify({"upcoming": studios.upcoming(
        current_app.config["IGDB_FACTORY"], ids)})


@api.get("/studios/<int:cid>/games")
def studios_games(cid):
    """A studio's best-known games (the studio page); library matches carry
    owned=True so the page can badge them."""
    from app import studios
    rows = studios.studio_games(current_app.config["IGDB_FACTORY"], cid)
    owned = {r["igdb_id"] for r in
             get_conn().execute("SELECT igdb_id FROM games WHERE igdb_id"
                                " IS NOT NULL")}
    for r in rows:
        r["owned"] = r.get("igdb_id") in owned
    return jsonify({"games": rows})


@api.get("/studios/resolve")
def studios_resolve():
    """Company id for a developer display name (game-page link). Fail-soft
    null when keyless/no hit."""
    name = (request.args.get("name") or "").strip()
    igdb = current_app.config["IGDB_FACTORY"]()
    if not name or igdb is None:
        return jsonify({"id": None})
    try:
        return jsonify({"id": igdb.company_by_name(name)})
    except Exception:
        current_app.logger.exception("company resolve failed")
        return jsonify({"id": None})


@api.get("/notices")
def list_notices():
    """Unseen one-shot notices (release day · freebies · free-now ·
    bundle matches) for the app-wide toast tick."""
    from app import notices
    return jsonify({"unseen": notices.unseen(get_conn())})


@api.post("/notices/ack")
def ack_notice():
    from app import notices
    body = request.get_json(force=True) or {}
    try:
        notice_id = int(body["id"])
    except (KeyError, TypeError, ValueError):
        return jsonify({"error": "id required"}), 400
    notices.ack(get_conn(), notice_id)
    return jsonify(ok=True)


@api.get("/notices/history")
def notices_history():
    """Newest-first notices, read or not — the bell panel (feedback:
    toasts vanish fast, the bell keeps them reviewable)."""
    from app import notices
    return jsonify({"notices": notices.history(get_conn())})


@api.post("/notices/ack-all")
def ack_all_notices():
    from app import notices
    return jsonify({"acked": notices.ack_all(get_conn())})


@api.post("/notify/native")
def notify_native():
    """Show one notice as a Windows tray balloon (the 'Windows toast'
    notification style). Fail-soft no-op when the tray isn't up."""
    body = request.get_json(force=True) or {}
    fn = current_app.config.get("TRAY_NOTIFY")
    try:
        if fn:
            fn(str(body.get("title") or "orbit"), str(body.get("body") or ""))
            return jsonify(ok=True)
    except Exception:
        current_app.logger.exception("native notify failed")
    return jsonify(ok=False)


@api.post("/wishlist/check-prices")
def wishlist_check_prices():
    """Run the ITAD price check over the whole wishlist now (the scheduler
    also runs it each scan cycle). Fail-soft; keyless → checked 0."""
    from app import wishlist_prices
    key_getter = current_app.config.get("ITAD_KEY_GETTER")
    official = bool(config.load_settings(
        current_app.config["DATA_DIR"]).get("official_stores_only"))
    key = key_getter() if key_getter else ""
    res = wishlist_prices.check_wishlist_prices(
        get_conn(), key=key,
        official_only=official, country=_region()["country"],
        search=current_app.config.get("ITAD_SEARCH"),
        prices=current_app.config.get("ITAD_PRICES"))
    # ...and top up the charted history for any row that is due (the charted history). Separate call, not folded into the check: a history fetch that
    # hangs must never cost the user the price snapshot actually asked for.
    try:
        wishlist_prices.sync_price_history(
            get_conn(), key=key, country=_region()["country"],
            history=current_app.config.get("ITAD_HISTORY"))
    except Exception:
        current_app.logger.exception("wishlist price history sync failed")
    return jsonify({"checked": res["checked"], "drops": len(res["drops"])})


@api.get("/wishlist/price-history")
def wishlist_price_history():
    """Cached price points per wishlist row (DB only, no network) — the
    sparkline + "is this actually a good price?" verdict.

    Keyed by string id and fetched for the whole grid at once, exactly like
    /wishlist/gamepass and /wishlist/demos, because the wishlist decorates
    every card from one response rather than one request per card."""
    from app import wishlist_prices
    since = wishlist_prices._days_ago(wishlist_prices.HISTORY_DAYS)
    wishlist_prices.adopt_currency(get_conn(), _region()["currency"])
    return jsonify({"history": wishlist_repo.price_history(
        get_conn(), since=since)})


@api.get("/wishlist/drops")
def wishlist_drops():
    """Price-drop feed (DB only, no network): `active` = wishlist items whose
    stored cheapest offer is a real deal, or sits at/under the price the user named
    (the Home row); `unseen` = drops the UI hasn't toasted yet (a new low since
    the last ack) — always a subset of `active`.

    A snapshot nothing has refreshed for ~three days (two scan intervals, never
    under 72 h) is not "current" and is left out: the normal cure for an ended
    sale is `wishlist_prices._forget_offer`, this is the backstop for when the
    checks cannot run at all."""
    from app import notices, wishlist_prices
    settings = config.load_settings(current_app.config["DATA_DIR"])
    max_age = wishlist_prices.snapshot_max_age(settings)
    rows = _wl_rows(get_conn())
    # A price the user NAMED is recorded by the checker whether or not it is a sale
    # (a game at EUR 9 under an alert at EUR 10 has no cut), so the feed has to carry it
    # too — requiring a cut here meant that alert was never toasted at all.
    active = [r for r in rows
              if not r.get("owned")
              and wishlist_prices.snapshot_is_current(r, max_age)
              and (_wl_on_sale(r) or _wl_at_target_price(r))]
    active.sort(key=lambda r: r.get("last_price_cut") or 0, reverse=True)
    unseen = [r for r in active
              if r.get("notified_price_cents") is not None
              and (r.get("drop_ack_cents") is None
                   or r["notified_price_cents"] < r["drop_ack_cents"])]
    # "A quieter Store" (display.store_alerts) filters what SPEAKS, never what
    # the wishlist and Home's price-drop row show: `active` is a place you went
    # looking, `unseen` is the toast, the tray balloon and the bell's badge.
    # Filtering here rather than in the three consumers is what keeps them
    # from disagreeing about how quiet quiet is.
    mode = (settings.get("display") or {}).get("store_alerts", "deals")
    unseen = [r for r in unseen
              if notices.store_alert_allowed(
                  mode, "drop", cut=r.get("last_price_cut") or 0,
                  targeted=bool(r.get("alert_active")))]
    return jsonify({"active": active, "unseen": unseen})


@api.post("/wishlist/<int:item_id>/rematch")
def wishlist_rematch(item_id):
    """"This isn't the right game" — forget the stored price match and look
    it up again right now. The match is resolved once and never re-checked,
    so a wrong one used to pin the card to another game's price forever."""
    from app import wishlist_prices
    conn = get_conn()
    if wishlist_repo.get_item(conn, item_id) is None:
        return jsonify({"error": "unknown wishlist item"}), 404
    # The year of prices and the "synced" stamp belong to the game that was
    # matched, not to the row: keeping them made the sparkline and the "is this
    # a good price?" verdict judge the NEW match by the OLD game's numbers.
    conn.execute(
        "UPDATE wishlist SET itad_id = NULL, last_price_cents = NULL,"
        " last_regular_cents = NULL, last_price_cut = NULL,"
        " last_price_shop = NULL, last_price_url = NULL,"
        " notified_price_cents = NULL, drop_ack_cents = NULL,"
        " history_synced_at = NULL WHERE id = ?",
        (item_id,))
    conn.execute("DELETE FROM wishlist_price_history WHERE wishlist_id = ?",
                 (item_id,))
    conn.commit()
    key_getter = current_app.config.get("ITAD_KEY_GETTER")
    key = key_getter() if key_getter else ""
    if key:
        settings = config.load_settings(current_app.config["DATA_DIR"])
        wishlist_prices.check_wishlist_prices(
            conn, key=key, only=item_id, country=_region()["country"],
            official_only=bool(settings.get("official_stores_only")),
            search=current_app.config.get("ITAD_SEARCH"),
            prices=current_app.config.get("ITAD_PRICES"))
        # ...and chart the right game's history now rather than at the next
        # scan: this is the button pressed to FIX the card, so the user is looking
        # at it. Separate try, like /wishlist/check-prices: a slow history
        # fetch must never cost the rematch that was asked for.
        try:
            wishlist_prices.sync_price_history(
                conn, key=key, only=item_id, country=_region()["country"],
                history=current_app.config.get("ITAD_HISTORY"))
        except Exception:
            current_app.logger.exception("rematch history sync failed")
    return jsonify(wishlist_repo.get_item(conn, item_id))


@api.post("/wishlist/drops/ack")
def wishlist_drops_ack():
    """Mark an item's current notified price as shown — its toast won't repeat
    until the price falls to a NEW low."""
    body = request.get_json(force=True) or {}
    try:
        item_id = int(body["id"])
    except (KeyError, TypeError, ValueError):
        return jsonify({"error": "id required"}), 400
    if wishlist_repo.get_item(get_conn(), item_id) is None:
        return jsonify({"error": "unknown wishlist item"}), 404
    conn = get_conn()
    conn.execute("UPDATE wishlist SET drop_ack_cents = notified_price_cents"
                 " WHERE id = ?", (item_id,))
    conn.commit()
    return jsonify({"ok": True})


@api.delete("/wishlist/<int:item_id>")
def delete_wishlist(item_id):
    item = wishlist_repo.get_item(get_conn(), item_id)
    if item is None:
        return jsonify({"error": "unknown wishlist item"}), 404
    wishlist_repo.delete_item(get_conn(), item_id)
    if item["cover_path"]:  # no orphan art files
        # Only a file that really is inside media/: the stored path is data,
        # and a row saved by the old (unvalidated) PATCH can name anything.
        cover = _media_file(item["cover_path"])
        if cover is None:
            current_app.logger.warning(
                "not removing %r: outside the media folder", item["cover_path"])
        else:
            try:
                cover.unlink(missing_ok=True)
            except OSError:
                current_app.logger.warning("could not remove %s", item["cover_path"])
    return jsonify({"ok": True})


def _minimize_on_launch():
    """Hide the window to the tray when a game starts (reliable hide/show; the
    server keeps tracking playtime). No-op in --browser mode or when disabled."""
    window = current_app.config.get("WEBVIEW_WINDOW")
    if window is None:
        return
    tray = config.load_settings(current_app.config["DATA_DIR"]).get("tray", {})
    if tray.get("minimize_on_launch", True):
        try:
            window.hide()
        except Exception:
            current_app.logger.exception("minimize-on-launch failed")


def _tell_launch_failed(game, message):
    """A desktop shortcut forwards its launch to this running orbit and exits,
    so there is no screen of its own to show a failure on — the 409 went to a
    process that was already gone and a double-clicked game just did not
    start. A tray balloon is the surface that needs no window (which a launch
    may have tucked away anyway). Fail-soft: the answer is the 409 regardless."""
    notify = current_app.config.get("TRAY_NOTIFY")
    if notify is None:
        return
    try:
        notify(f"orbit couldn't start {game.get('title') or 'the game'}", message)
    except Exception:
        current_app.logger.exception("launch-failed balloon failed")


@api.post("/games/<int:game_id>/launch")
def launch(game_id):
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    action = None
    if "action" in body:
        actions = json.loads(game.get("play_actions") or "[]")
        idx = body["action"]
        if not isinstance(idx, int) or not 0 <= idx < len(actions):
            return jsonify({"error": "unknown play action"}), 400
        action = actions[idx]
    guard = current_app.config.setdefault("LAUNCH_GUARD", LaunchGuard())
    # is the store launcher this link starts already running? If not, orbit is
    # about to start it, and closes it a minute after the game
    closer = current_app.config.get("LAUNCHER_CLOSER")
    link = (action.get("target") if action and action.get("is_uri")
            else None if action else game.get("launch_uri"))
    if closer is not None and link:
        try:
            closer.before_launch(game_id, link)
        except Exception:
            current_app.logger.exception("launcher check before launch failed")
    try:
        started = launch_game(game, action=action, guard=guard,
                              quiet=current_app.config.get("LAUNCH_QUIET"))
    except (GameLaunchError, OSError) as exc:
        if closer is not None and link:
            closer.launch_failed(game_id)
        if isinstance(exc, GameLaunchError):
            message = str(exc)
        else:       # launch_game explains what it knows; never a bare 500 for the rest
            current_app.logger.exception("launching game %s failed", game_id)
            message = explain_os_error(
                exc, game.get("launch_uri") or game.get("exe_path") or "",
                uri=bool(game.get("launch_uri")))
        if body.get("via") == "shortcut":
            _tell_launch_failed(game, message)
        # A launcher's game started from its own exe that won't start may be a
        # damaged install, so the message offers "Repair files…". A launcher
        # LINK that won't open means the launcher itself is missing, and a
        # repair link would fail the same way.
        repair = (action is None and not game.get("launch_uri")
                  and game.get("provider") in REPAIR_PROVIDERS)
        return jsonify({"error": message, "repair": repair}), 409
    if not started:      # the second click of a double click: the first is starting it
        return jsonify({"ok": True, "already_starting": True})
    # couch comes back when a game it started ends (couch_return.py) — only a
    # couch Play arms it, and any other Play means the user is not on the sofa
    couch_return = current_app.config.get("COUCH_RETURN")
    if couch_return is not None:
        if body.get("via") == "couch":
            couch_return.arm(game_id)
        else:
            couch_return.disarm()
    # what this Play does next: started, or why not (launch_outcome.py)
    outcomes = current_app.config.get("LAUNCH_OUTCOMES")
    if outcomes is not None:
        try:
            outcomes.begin(game, link=link,
                           via=body.get("via"),
                           repairable=game.get("provider") in REPAIR_PROVIDERS)
        except Exception:
            current_app.logger.exception("watching the launch failed")
    # Companion apps ride along (fail-soft — never blocks a launch)
    try:
        from app import launcher as launcher_mod
        launcher_mod.start_sidekicks(game)
    except Exception:
        current_app.logger.exception("sidekicks failed")
    if game.get("install_dir"):
        # League: its matches, and (to record lobby time) its client folder
        match_dir, client_dir = riot.watch_folders(game.get("exe_path"),
                                                   game["install_dir"])
        current_app.config["WATCHER"].track(game_id, match_dir,
                                            client_dir=client_dir)
    splash_ctl = current_app.config.get("SPLASH")
    if splash_ctl is not None:      # launch splash — never blocks a launch
        try:
            splash_ctl.show_for(game)
        except Exception:
            current_app.logger.exception("launch splash failed")
    _minimize_on_launch()
    return jsonify({"ok": True})


INSTALL_SCHEMES = ("steam://", "com.epicgames.launcher://", "goggalaxy://",
                   "battlenet://", "ms-windows-store://", "http://", "https://")


@api.post("/games/<int:game_id>/relink")
def relink_game(game_id):
    """Re-point a game at a new .exe after its path went dead (never deletes,
    re-links instead). The exe must exist; install_dir is derived from it."""
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    exe = ((request.get_json(force=True) or {}).get("exe_path") or "").strip()
    if not exe or not Path(exe).is_file():
        return jsonify({"error": f"executable not found: {exe or '(empty)'}"}), 400
    return jsonify(games_repo.relink(get_conn(), game_id, exe, str(Path(exe).parent)))


@api.post("/games/<int:game_id>/open-folder")
def open_game_folder(game_id):
    """Open the game's install folder in Explorer."""
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    folder = (game.get("install_dir") or "").strip()
    if not folder or not Path(folder).is_dir():
        return jsonify({"error": "no install folder on disk for this game"}), 409
    opener = current_app.config.get("FOLDER_OPENER") or open_external
    opener(folder)
    return jsonify({"ok": True})


@api.get("/games/<int:game_id>/save-backup")
def save_backup_get(game_id):
    if games_repo.get_game(get_conn(), game_id) is None:
        return jsonify({"error": "unknown game"}), 404
    return jsonify({
        "config": save_backup.get_config(get_conn(), game_id),
        "snapshots": save_backup.list_snapshots(_save_base(), game_id),
    })


@api.put("/games/<int:game_id>/save-backup")
def save_backup_set(game_id):
    if games_repo.get_game(get_conn(), game_id) is None:
        return jsonify({"error": "unknown game"}), 404
    body = request.get_json(force=True) or {}
    path = (body.get("save_path") or "").strip()
    if not path or not Path(path).is_dir():
        return jsonify({"error": f"save folder not found: {path or '(empty)'}"}), 400
    return jsonify(save_backup.set_config(get_conn(), game_id, path,
                                          bool(body.get("enabled", True))))


@api.delete("/games/<int:game_id>/save-backup")
def save_backup_remove(game_id):
    save_backup.remove_config(get_conn(), game_id)
    return jsonify({"ok": True})


def _save_keep():
    return config.load_settings(current_app.config["DATA_DIR"]).get(
        "save_backup", {}).get("keep", 5)


def _save_base():
    """Where snapshots go: the user's chosen folder (save_backup.dest,
    easy to dig through) or the data dir by default. One rule,
    shared with the backup, which carries the snapshots from the same place."""
    base = current_app.config["DATA_DIR"]
    return backup.save_base(base, config.load_settings(base))


@api.post("/games/<int:game_id>/save-backup/run")
def save_backup_run(game_id):
    if games_repo.get_game(get_conn(), game_id) is None:
        return jsonify({"error": "unknown game"}), 404
    name = save_backup.backup_now(_save_base(), get_conn(),
                                  game_id, keep=_save_keep())
    if name is None:
        return jsonify({"error": "couldn't back up — set a save folder that exists"}), 409
    return jsonify({"snapshot": name})


@api.post("/games/<int:game_id>/save-backup/restore")
def save_backup_restore(game_id):
    snap = ((request.get_json(force=True) or {}).get("snapshot") or "").strip()
    # A running game holds its saves open and writes them again when it quits
    # — over whatever was restored (audit PERS-02).
    watcher = current_app.config.get("WATCHER")
    if watcher is not None and game_id in (watcher.active_game_ids() or []):
        return jsonify({"error": "Close the game first — orbit won't swap its "
                                 "saves while it's running. Nothing was "
                                 "changed."}), 409
    try:
        save_backup.restore(_save_base(), get_conn(), game_id, snap,
                            keep=_save_keep())
    except FileNotFoundError as exc:
        return jsonify({"error": str(exc)}), 400
    except save_backup.RestoreError as exc:
        return jsonify({"error": str(exc)}), 409
    except Exception:
        current_app.logger.exception("save restore failed")
        return jsonify({"error": "The restore didn't finish. orbit's log has "
                                 "the details."}), 500
    return jsonify({"ok": True})


@api.post("/games/<int:game_id>/install")
def install_game(game_id):
    """Redirect a download request to the platform's native client via its
    install deep link (the downloader). We never download files ourselves."""
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    url = (game.get("store_url") or "").strip()
    if not url.startswith(INSTALL_SCHEMES):
        return jsonify({"error": "no install link for this game — "
                        "connect its account and sync first"}), 409
    if url.startswith(("http://", "https://")):
        webbrowser.open(url)
    else:
        open_external(url)
    return jsonify({"ok": True})


# The launchers that take an uninstall request by link, and the shape of the id
# each one uses. The link is built HERE from the row's own provider id — never
# from anything the page sends — and an id that is not that shape is refused
# rather than spliced into a URI. (`/api/open-url` stays http(s)-only; the
# right-click menu sent these links there for its whole life and got a 400.)
# context-menu.js names the same launchers (test_uninstall_route.py).
UNINSTALL_LINKS = {
    "steam": (re.compile(r"\d+"), "steam://uninstall/{}"),
    "epic": (re.compile(r"[A-Za-z0-9._-]+"),
             "com.epicgames.launcher://apps/{}?action=uninstall"),
}
# Every other launcher's way out: Windows' own list of installed apps.
INSTALLED_APPS_URI = "ms-settings:appsfeatures"


@api.post("/games/<int:game_id>/uninstall")
def uninstall_game(game_id):
    """Hand an uninstall to the launcher that owns the game (`via` absent or
    "launcher"), or open Windows' Installed apps (`via: "apps"`). orbit never
    removes game files itself, and the launcher asks the user to confirm as well."""
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    via = (request.get_json(silent=True) or {}).get("via") or "launcher"
    opener = current_app.config.get("URI_OPENER") or open_external
    if via == "apps":
        opener(INSTALLED_APPS_URI)
        return jsonify({"ok": True})
    if via != "launcher":
        return jsonify({"error": "uninstall goes through the launcher or "
                        "Installed apps"}), 400
    rule = UNINSTALL_LINKS.get(game.get("provider"))
    pid = str(game.get("provider_game_id") or "")
    if rule is None or not rule[0].fullmatch(pid):
        return jsonify({"error": "this launcher has no uninstall link — "
                        "use Installed apps instead"}), 409
    opener(rule[1].format(pid))
    return jsonify({"ok": True})


# "Repair files…", Uninstall's twin. Built here from the row's own
# provider id, like UNINSTALL_LINKS. Steam takes a repair by link
# (`steam://validate/<id>`, Valve's Steam browser protocol: "Validates the local
# files of an app"); GOG Galaxy can be opened on the game's page, where the
# button is. Epic, Ubisoft, Battle.net and the Xbox app document only a LAUNCH
# link — opening it would start the game being repaired — so they get
# no link, and repair.js names the button instead (test_repair_route.py holds
# repair.js to this table).
REPAIR_LINKS = {
    "steam": (re.compile(r"\d+"), "steam://validate/{}"),
    "gog": (re.compile(r"\d+"), "goggalaxy://openGameView/{}"),
}
# Every launcher that keeps a repair button somewhere (the link-less ones too).
REPAIR_PROVIDERS = frozenset({"steam", "gog", "epic", "ubisoft", "battlenet", "xbox"})


@api.post("/games/<int:game_id>/repair")
def repair_game(game_id):
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    rule = REPAIR_LINKS.get(game.get("provider"))
    pid = str(game.get("provider_game_id") or "")
    if rule is None or not rule[0].fullmatch(pid):
        return jsonify({"error": "this launcher can't be opened at a repair — "
                        "use its own Verify button"}), 409
    opener = current_app.config.get("URI_OPENER") or open_external
    opener(rule[1].format(pid))
    return jsonify({"ok": True})


@api.get("/playtime/active")
def active_playtime():
    watcher = current_app.config["WATCHER"]
    return jsonify({"active_game_ids": watcher.active_game_ids()})


def _client_time_state(conn):
    """The Settings switch: whether client time (League's lobby) counts, and
    which games it is about - every game orbit records client time for."""
    recorded = games_repo.games_with_client_time(conn)
    games = sorted(r["title"] for r in conn.execute(
        "SELECT id, title, exe_path FROM games")
        if r["id"] in recorded or riot.has_client(r["exe_path"]))
    return {"counts": games_repo.counts_client_time(conn), "games": games}


@api.get("/playtime/client-time")
def client_time_get():
    return jsonify(_client_time_state(get_conn()))


@api.put("/playtime/client-time")
def client_time_set():
    body = request.get_json(silent=True)
    counts = body.get("counts") if isinstance(body, dict) else None
    if not isinstance(counts, bool):
        return jsonify({"error": "counts must be true or false"}), 400
    games_repo.set_counts_client_time(get_conn(), counts)
    return jsonify(_client_time_state(get_conn()))


@api.get("/playtime/galaxy")
def galaxy_hours_status():
    """Settings → Your library: is GOG Galaxy here, and the last import."""
    return jsonify(galaxy_hours.status(get_conn(), current_app.config["GALAXY_DB"]))


@api.post("/playtime/galaxy")
def galaxy_hours_import():
    """"Bring in hours from GOG Galaxy" — re-runnable; reads a copy of
    Galaxy's file, then files the hours (docs/playtime.md)."""
    path = current_app.config["GALAXY_DB"]
    if not Path(path).is_file():
        return jsonify({"error": "GOG Galaxy isn't installed on this PC, "
                        "so there are no hours to bring in."}), 404
    try:
        result = galaxy_hours.run(get_conn(), path)
    except (galaxy_hours.GalaxyError, OSError) as exc:
        message = (str(exc) if isinstance(exc, galaxy_hours.GalaxyError)
                   else "Couldn't copy GOG Galaxy's library file — nothing was "
                        "changed. Try again in a moment.")
        return jsonify({"error": message}), 503
    new_ids = result.pop("new_ids")
    if new_ids and current_app.config["HAS_KEYS"]():
        current_app.config["METADATA_WORKER"].enqueue(new_ids)
    return jsonify(result)


def _window_geometry(window):
    """Best-effort snapshot of a pywebview window's windowed geometry (x, y, w, h).
    Attribute names vary across pywebview versions/backends — return None on any
    miss so the caller simply skips the explicit restore."""
    try:
        x, y = getattr(window, "x", None), getattr(window, "y", None)
        w, h = getattr(window, "width", None), getattr(window, "height", None)
        if None in (w, h):
            return None
        return {"x": x, "y": y, "w": w, "h": h}
    except Exception:
        return None


def _restore_window_geometry(window, geom):
    """Put a window back to a snapshot taken before fullscreen (Verify-4). Each step
    is guarded — a backend missing resize()/move() just no-ops."""
    if not geom:
        return
    try:
        if geom.get("w") and geom.get("h"):
            window.resize(geom["w"], geom["h"])
    except Exception:
        current_app.logger.debug("window.resize unavailable", exc_info=True)
    try:
        if geom.get("x") is not None and geom.get("y") is not None:
            window.move(geom["x"], geom["y"])
    except Exception:
        current_app.logger.debug("window.move unavailable", exc_info=True)


def _window_handle(window):
    """The window's HWND as an int, or None (a test's fake, a window let go)."""
    try:
        native = getattr(window, "native", None)
        handle = getattr(native, "Handle", None)
        if handle is None:
            return None
        try:
            return int(handle)                 # what __main__ does with it
        except TypeError:
            return int(handle.ToInt64())       # a .NET IntPtr that won't
    except Exception:
        return None


@api.get("/couch/devices")
def couch_devices_list():
    """Settings → Automation → Couch mode: the screens and sound outputs this
    PC has right now, by name (app/couch_devices.py). Read-only."""
    return jsonify(current_app.config["COUCH_DEVICES"].available())


def _running_game():
    """{id, title} of a game with a session still open (a launcher hand-off
    and a client lobby count), or None."""
    watcher = current_app.config.get("WATCHER")
    try:
        ids = watcher.open_game_ids() if watcher else []
    except Exception:
        ids = []
    if not ids:
        return None
    game = games_repo.get_game(get_conn(), ids[0])
    return {"id": ids[0], "title": game["title"] if game else "A game"}


@api.get("/power")
def power_state():
    """What couch mode's power lines need before the user holds A: is a game still
    running? (app/power.py)"""
    return jsonify({"running": _running_game()})


@api.post("/power")
def power_action():
    """Sleep / restart / shut down, from couch mode's ☰ menu. Never
    while a game has a session open — it says which game and does nothing.
    Before a restart or shut down every session the watcher still holds is
    filed and the sound goes back, because Windows is about to close orbit."""
    from app import power
    action = (request.get_json(silent=True) or {}).get("action")
    if action not in power.ACTIONS:
        return jsonify({"error": "orbit can only sleep, restart or shut down."}), 400
    game = _running_game()
    if game:
        return jsonify({"error": f"{game['title']} is still running — quit it "
                                 "first, then try again.", "running": game}), 409
    if action != "sleep":
        watcher = current_app.config.get("WATCHER")
        if watcher is not None:
            watcher.flush_all()
        current_app.config["COUCH_DEVICES"].sound_back()
    current_app.logger.info("couch power menu: %s", action)
    try:
        power.start(action, current_app.config["POWER"])
    except power.PowerError as exc:
        return jsonify({"error": str(exc)}), 500
    return jsonify({"ok": True, "action": action})


@api.post("/window/fullscreen")
def window_fullscreen():
    """Toggle the desktop window's OS fullscreen for couch mode. State-tracked so
    repeated on/off requests don't double-toggle. On exit, restore the pre-couch
    window geometry (Verify-4). No-op in --browser mode (the fullscreen UI still
    works, just without real OS fullscreen)."""
    on = bool((request.get_json(silent=True) or {}).get("on", True))
    if not on and current_app.config.get("COUCH_RETURN") is not None:
        # the user left couch: a game the user started from it no longer brings it back
        current_app.config["COUCH_RETURN"].disarm()
    window = current_app.config.get("WEBVIEW_WINDOW")
    if window is None:
        return jsonify({"ok": False})
    if on != current_app.config.get("_FULLSCREEN", False):
        couch = current_app.config["COUCH_DEVICES"]
        try:
            if on:
                # snapshot the windowed geometry BEFORE going fullscreen so exit can
                # put the window back exactly where it was (pos + size) — pywebview's
                # own restore was leaving it "messed up" (Verify-4).
                current_app.config["_WIN_GEOM"] = _window_geometry(window)
                # the couch screen and sound — BEFORE the toggle,
                # because pywebview fullscreens on the screen the window is on
                couch.arrive(_window_handle(window))
            (current_app.config.get("WINDOW_FULLSCREEN") or window.toggle_fullscreen)()
            current_app.config["_FULLSCREEN"] = on
            if not on:
                # a window couch_devices moved is its to put back (or, with
                # "put both back" off, to leave on the couch screen)
                if not couch.leave(_window_handle(window)):
                    _restore_window_geometry(window, current_app.config.get("_WIN_GEOM"))
                # Re-activate the window so the embedded WebView regains input
                # focus. The Gamepad API only delivers input to a FOCUSED document;
                # the OS-fullscreen toggle drops focus from the WebView control, so
                # the pad goes "dead" on the desktop and "press any button to re-
                # enter couch" detection stops working (the recurring R5/Verify-3
                # report). JS window.focus() can't restore a native control's focus
                # — show() maps to WinForms Show()+Activate(), bringing the window
                # forward and handing focus back to the WebView. Guarded so a
                # backend/test window without show() simply no-ops.
                try:
                    window.show()
                except Exception:
                    current_app.logger.debug("window.show() unavailable", exc_info=True)
        except Exception:
            current_app.logger.exception("toggle fullscreen failed")
    return jsonify({"ok": True})


@api.get("/settings")
def get_settings():
    return jsonify(config.load_settings(current_app.config["DATA_DIR"]))


@api.get("/settings/defaults")
def get_settings_defaults():
    """What orbit ships with — so "put it back how it was" needs no second copy.

    Settings → Appearance has a reset, and the alternative was a list of default
    values written out again in JavaScript. Two copies of a schema drift: this
    file has already watched `display.cover_achievements` outlive its feature
    and four `display.*` keys ship without ever being declared. The client asks
    instead of remembering.
    """
    return jsonify(config.DEFAULT_SETTINGS)


@api.put("/settings")
def put_settings():
    """Change only what was sent. `config.apply_patch` merges it into the file
    as it is NOW, under the one settings lock — so a screen sending
    `{"display": {"sidebar_w": 300}}` can't put back anything another screen
    changed since it last read. It used to REPLACE whole top-level keys with
    what each screen remembered, and the last write won (FE-4, PERS-12)."""
    incoming = request.get_json(force=True)
    if incoming is None:
        incoming = {}
    base = current_app.config["DATA_DIR"]
    try:
        _check_snapshot_folder(incoming)
        settings = config.update_settings(
            base, lambda current: config.apply_patch(current, incoming))
    except config.SettingsError as exc:
        body = {"error": str(exc)}
        if exc.field:
            body["field"] = exc.field
        return jsonify(body), 400
    return jsonify(settings)


def _check_snapshot_folder(incoming) -> None:
    """A typed save-snapshot folder must be one orbit can write into, or
    the user hears it now — not the next time a game closes and no snapshot appears
    ("New snapshots land there from now on" was said for any typo, S12)."""
    sb = incoming.get("save_backup") if isinstance(incoming, dict) else None
    dest = sb.get("dest") if isinstance(sb, dict) else None
    if isinstance(dest, str) and dest.strip():
        problem = save_backup.folder_problem(Path(dest.strip()))
        if problem:
            raise config.SettingsError(problem, "save_backup.dest")


@api.post("/backup/export")
def backup_export():
    body = request.get_json(silent=True) or {}
    base = current_app.config["DATA_DIR"]
    dest = (body.get("dest") or "").strip()
    dest_dir = Path(dest) if dest else (base / "exports")
    try:
        path = backup.export_backup(base, dest_dir,
                                    include_secrets=bool(body.get("include_secrets")))
    except Exception:
        current_app.logger.exception("backup export failed")
        return jsonify({"error": "export failed — see the log."}), 500
    return jsonify({"path": str(path)})


@api.get("/backup/status")
def backup_status():
    """What has changed since the newest zip in the backup folder — the counts,
    not the sentence (that is backup-diff-derive.js)."""
    return jsonify(backup.backup_status(current_app.config["DATA_DIR"]))


@api.post("/backup/inspect")
def backup_inspect():
    path = ((request.get_json(force=True) or {}).get("path") or "").strip()
    if not path or not Path(path).is_file():
        return jsonify({"error": "backup file not found"}), 400
    return jsonify(backup.read_manifest(Path(path)))


@api.post("/backup/import")
def backup_import():
    body = request.get_json(force=True) or {}
    path = (body.get("path") or "").strip()
    if not path or not Path(path).is_file():
        return jsonify({"error": f"backup file not found: {path or '(empty)'}"}), 400
    base = current_app.config["DATA_DIR"]
    # Park the metadata worker first: its queued jobs carry the OLD game ids,
    # and after the swap those ids belong to different games — it would write
    # one game's cover and genres onto another's row, with no error anywhere.
    # That includes the job IN FLIGHT: the swap waits for it, and if it is
    # still going after the wait, nothing is changed (audit RT-11).
    worker = current_app.config.get("METADATA_WORKER")
    if worker is not None:
        if not worker.stop(timeout=RESTORE_WAITS_FOR_A_JOB_SECS):
            worker.start()
            return jsonify({"error": "orbit is still saving one game's details. "
                                     "Nothing was changed — try the restore "
                                     "again in a minute."}), 409
        worker.discard_queued()
    # Settings come back unless the user unticks "Also restore my settings" — what a
    # restore does to each kind of setting is backup.restored_settings.
    # Still running meanwhile, and waited out by the swap's retries: the scan
    # scheduler, the achievement poller and the playtime watcher.
    try:
        res = backup.import_backup(
            base, Path(path),
            restore_settings=bool(body.get("restore_settings", True)))
    except backup.BackupError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception:
        # import_backup takes back every step before anything but a BackupError
        # escapes, so "nothing was changed" is a fact here. WHY it failed is
        # not something a catch-all can tell — the old text guessed "the file
        # may be corrupt" for a full disk too.
        current_app.logger.exception("backup import failed")
        return jsonify({"error": "The restore didn't finish, and nothing was "
                                 "changed. orbit's log has the details."}), 500
    finally:
        if worker is not None:
            worker.start()
    # The restored library's id floor knows only ITS games; this PC's save
    # snapshots (merged in) and anything else still filed under a newer id
    # must not be inherited by the next game added (audit PERS-05).
    try:
        conn = db.connect(base / "library.db")
        try:
            game_files.sweep_orphans(base, conn)
        finally:
            conn.close()
    except Exception:
        current_app.logger.exception("tidying after the restore failed")
    return jsonify(res)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _connector(cid):
    for c in current_app.config.get("CONNECTORS", []):
        if c.id == cid:
            return c
    return None


@api.get("/connections")
def list_connections():
    base = current_app.config["DATA_DIR"]
    out = []
    for c in current_app.config.get("CONNECTORS", []):
        meta = connections_repo.get(base, c.id)
        status = c.status()
        if status == "connected" and meta.get("needs_reconnect"):
            status = "needs_reconnect"
        out.append({"id": c.id, "display_name": c.display_name,
                    "auth_kind": c.auth_kind, "status": status,
                    "syncs_live": getattr(c, "syncs_live", True),
                    "last_synced": meta.get("last_synced"),
                    # what the last failed sync said — the card used to show
                    # "Needs reconnect" and nothing about why (S11)
                    "reason": (meta.get("reconnect_reason")
                               if status == "needs_reconnect" else None)})
    # Ubisoft Connect signs in like the others now, but it ALSO detects installed
    # games on a normal launcher scan — surface that install count on its card so
    # the user sees both ("log in to import your library" + "N already detected").
    providers = {p.id: p for p in current_app.config.get("PROVIDERS", [])}
    for entry in out:
        prov = providers.get(entry["id"]) if entry["id"] == "ubisoft" else None
        if prov is None:
            continue
        try:
            entry["detected"] = len(prov.detect_installed())
        except Exception:
            entry["detected"] = 0
    return jsonify(out)


class _SaveFailed(Exception):
    """The platform answered; keeping what it sent failed HERE — a locked
    library, a full disk. That says nothing about the sign-in, and the
    catch-all used to flag `needs_reconnect` and advise a reconnect for it
    (settings audit S9)."""


def _sync_connector(c) -> dict:
    """Import one connected account's owned library + enqueue metadata for the
    new ids. Raises whatever `fetch_owned()` raises — the one call that can say
    anything about the login — and `_SaveFailed` for a fault after it. Shared
    by the manual Sync button and auto-sync-on-connect."""
    base = current_app.config["DATA_DIR"]
    owned = c.fetch_owned()
    try:
        result = games_repo.upsert_owned(get_conn(), c.id, owned)
        fields = {"needs_reconnect": False}
        if getattr(c, "syncs_live", True):  # same rule as scan_service.sync_owned
            fields["last_synced"] = _now_iso()
        connections_repo.update(base, c.id, fields)
        if result["new_ids"]:
            _fill_local_art()
        if current_app.config["HAS_KEYS"]() and result["new_ids"]:
            current_app.config["METADATA_WORKER"].enqueue(result["new_ids"])
    except Exception as exc:
        raise _SaveFailed(str(exc)) from exc
    return result


def _autosync(c) -> dict:
    """Best-effort sync right after a successful connect/login. Never raises —
    a failed first sync must NOT undo the connection; the real error rides back
    so the UI can show it honestly. Returns {"synced": …} or {"sync_error": …}."""
    base = current_app.config["DATA_DIR"]
    try:
        return {"synced": _sync_connector(c)}
    except TRANSIENT_ERRORS as exc:
        # the store having a bad moment must not undo a login just made
        current_app.logger.info("first sync after connecting %s: %s unavailable",
                                c.id, type(exc).__name__)
        return {"sync_error": transient_message(exc, c.display_name)}
    except ConnectorError as exc:
        connections_repo.update(base, c.id, {"needs_reconnect": True,
                                             "reconnect_reason": str(exc)})
        return {"sync_error": str(exc)}
    except _SaveFailed:
        current_app.logger.exception("saving %s's library after connecting failed",
                                     c.id)
        return {"sync_error": f"{c.display_name} connected, but orbit couldn't "
                "save its games — see the log, then press Sync now. Your "
                "sign-in was not touched."}
    except Exception:  # nobody foresaw it, so it may not blame the login
        current_app.logger.exception("auto-sync after connect failed for %s", c.id)
        return {"sync_error": f"{c.display_name} connected, but the first sync "
                "failed unexpectedly — press Sync now in a moment. Your sign-in "
                "was not touched."}


def _connect_unreachable(c, exc):
    """The store had a bad moment WHILE the user was signing in. The sync-time
    wording ("your sign-in is fine and still saved / orbit will try again")
    would be a lie here: nothing was saved and nothing retries — the button has
    to be pressed again."""
    current_app.logger.info("%s unreachable while connecting: %s", c.id,
                            type(exc).__name__)
    return jsonify({"error": connect_unavailable(c.display_name)}), 503


@api.post("/connections/<cid>/connect")
def connect_account(cid):
    c = _connector(cid)
    if c is None:
        return jsonify({"error": "unknown connection"}), 404
    if c.auth_kind != "key":
        return jsonify({"error": "this account connects with a login, not a key"}), 400
    try:
        c.connect(request.get_json(force=True) or {})
    except TRANSIENT_ERRORS as exc:
        return _connect_unreachable(c, exc)
    except ConnectorError as exc:
        return jsonify({"error": str(exc)}), 400
    connections_repo.update(current_app.config["DATA_DIR"], c.id,
                            {"needs_reconnect": False})
    # import the owned library straight away (auto-sync on connect)
    return jsonify({"ok": True, "status": c.status(), **_autosync(c)})


@api.post("/connections/sync-all")
def sync_all():
    results, new_ids = scan_service.sync_owned(
        get_conn(), current_app.config.get("CONNECTORS", []),
        current_app.config["DATA_DIR"])
    if new_ids:
        _fill_local_art()
    if current_app.config["HAS_KEYS"]() and new_ids:
        current_app.config["METADATA_WORKER"].enqueue(new_ids)
    return jsonify(results)


@api.post("/connections/<cid>/login")
def login_account(cid):
    c = _connector(cid)
    if c is None:
        return jsonify({"error": "unknown connection"}), 404
    if c.auth_kind != "oauth":
        return jsonify({"error": "this account connects with a key, not login"}), 400
    can_window = current_app.config.get("LOGIN_WINDOW_OPENER") is not None
    return jsonify({"login_url": c.login_url(), "can_window": can_window})


@api.post("/connections/<cid>/login-window")
def login_window_connect(cid):
    c = _connector(cid)
    if c is None:
        return jsonify({"error": "unknown connection"}), 404
    if c.auth_kind != "oauth":
        return jsonify({"error": "this account connects with a key, not login"}), 400
    opener = current_app.config.get("LOGIN_WINDOW_OPENER")
    if opener is None:
        return jsonify({"error": "no app window — paste the login URL instead"}), 409
    capture = login_window.LoginCapture(c.login_redirect, c.login_capture,
                                        c.login_ready_marker, c.login_read_js)
    value = opener(c.login_url(), capture)
    if not value:
        current_app.logger.info("login-window %s: nothing captured "
                                "(window closed or no redirect)", cid)
        return jsonify({"error": "login window was closed before finishing"}), 409
    # log only the shape, never the value — it carries the auth code
    current_app.logger.info("login-window %s: captured %d chars (%s mode)",
                            cid, len(value), c.login_capture)
    try:
        c.complete_login(value)
    except TRANSIENT_ERRORS as exc:
        return _connect_unreachable(c, exc)
    except ConnectorError as exc:
        current_app.logger.info("login-window %s rejected: %s", cid, exc)
        return jsonify({"error": str(exc)}), 400
    except Exception:  # bad gateway / non-JSON token response — not a 500
        current_app.logger.exception("login-window %s crashed in complete_login",
                                     cid)
        return jsonify({"error": f"{c.display_name} login could not be "
                        "completed — please try again."}), 400
    connections_repo.update(current_app.config["DATA_DIR"], c.id,
                            {"needs_reconnect": False})
    return jsonify({"ok": True, "status": c.status(), **_autosync(c)})


@api.post("/connections/<cid>/login-complete")
def login_complete(cid):
    c = _connector(cid)
    if c is None:
        return jsonify({"error": "unknown connection"}), 404
    redirect_url = (request.get_json(force=True) or {}).get("redirect_url", "")
    try:
        c.complete_login(redirect_url)
    except TRANSIENT_ERRORS as exc:
        return _connect_unreachable(c, exc)
    except ConnectorError as exc:
        return jsonify({"error": str(exc)}), 400
    connections_repo.update(current_app.config["DATA_DIR"], c.id,
                            {"needs_reconnect": False})
    return jsonify({"ok": True, "status": c.status(), **_autosync(c)})


@api.post("/connections/<cid>/sync")
def sync_account(cid):
    c = _connector(cid)
    if c is None:
        return jsonify({"error": "unknown connection"}), 404
    base = current_app.config["DATA_DIR"]
    try:
        return jsonify(_sync_connector(c))
    except TRANSIENT_ERRORS as exc:
        # FIRST, because TransientError is a ConnectorError. The store being
        # unavailable is not a reason to send the user to re-authenticate: the
        # connection stays Connected and the saved credentials are untouched.
        current_app.logger.info("%s unavailable on a manual sync: %s", c.id,
                                type(exc).__name__)
        return jsonify({"error": transient_message(exc, c.display_name)}), 409
    except ConnectorError as exc:
        connections_repo.update(base, c.id, {"needs_reconnect": True,
                                             "reconnect_reason": str(exc)})
        return jsonify({"error": str(exc)}), 409
    except _SaveFailed:
        # BEFORE the catch-all: the platform answered and the fault is on this
        # PC, so the sign-in is left exactly as it was — no flag, no advice to
        # reconnect an account that was never broken
        current_app.logger.exception("saving %s's library failed", c.id)
        return jsonify({"error": f"{c.display_name} sync failed unexpectedly — "
                        "see the log; your sign-in was not touched."}), 409
    except Exception:  # nobody foresaw it, so it may not blame the login
        current_app.logger.exception("sync failed for %s", c.id)
        return jsonify({"error": scan_service.unexpected_message(c.display_name)}), 409


@api.delete("/connections/<cid>")
def disconnect_account(cid):
    if _connector(cid) is None:
        return jsonify({"error": "unknown connection"}), 404
    connections_repo.delete(current_app.config["DATA_DIR"], cid)
    return jsonify({"ok": True})


MULTIPLAYER_VALUES = {"none", "lan", "online", "lan_online", "unknown"}


@api.get("/games/<int:game_id>")
def game_detail(game_id):
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    # The activity feed: sittings, not launches — a 0-second launcher hand-off
    # printed as "Played for …" (a 0-second launch is not a day). The count and
    # the longest sitting come from every session, not this newest-50 list.
    game["sessions"] = [s for s in games_repo.list_sessions(get_conn(), game_id)
                        if games_repo.is_play(s)]
    summary = games_repo.session_summary(get_conn(), game_id)
    game["session_count"] = summary["count"]
    game["longest_session_secs"] = summary["longest_secs"]
    # League: time in matches and time in the client outside them (None for
    # every other game) - the page shows both, whichever the switch counts
    split = games_repo.playtime_split(get_conn(), game_id)
    game["playtime_split"] = split and {
        **split, "counts_client": games_repo.counts_client_time(get_conn())}
    # hours other programs report (GOG Galaxy: Xbox, Epic…) - the rail lists
    # each one and lets the user pick which number counts
    game["playtime_sources"] = games_repo.playtime_sources_for(get_conn(), game_id)
    # The view a click on the hours opens - every launcher beside the
    # hours it recorded, adding up to the one number every page shows
    game["hours_by_launcher"] = games_repo.hours_by_launcher(
        game, game["playtime_sources"])
    shots_dir = (current_app.config["DATA_DIR"] / "media" / "screenshots"
                 / str(game_id))
    # numeric order (1, 2, … 10), not lexicographic (1, 10, 2) — the files are
    # saved as <n>.jpg by the media cache
    game["screenshots"] = [
        f"screenshots/{game_id}/{p.name}" for p in sorted(
            shots_dir.glob("*"),
            key=lambda p: (not p.stem.isdigit(),
                           int(p.stem) if p.stem.isdigit() else 0, p.name))
    ] if shots_dir.is_dir() else []
    game["tags"] = tags_repo.tags_for_game(get_conn(), game_id)
    game["user_collections"] = collections_repo.collections_for_game(get_conn(), game_id)
    return jsonify(game)


@api.patch("/games/<int:game_id>")
def patch_game(game_id):
    body = request.get_json(force=True) or {}
    if games_repo.get_game(get_conn(), game_id) is None:
        return jsonify({"error": "unknown game"}), 404
    if "multiplayer" in body:
        if body["multiplayer"] not in MULTIPLAYER_VALUES:
            return jsonify({"error": "invalid multiplayer value"}), 400
        games_repo.set_multiplayer(get_conn(), game_id, body["multiplayer"])
    if "controller_support" in body:
        if body["controller_support"] not in games_repo.CONTROLLER_VALUES:
            return jsonify({"error": "invalid controller_support value"}), 400
        games_repo.set_controller_support(
            get_conn(), game_id, body["controller_support"])
    user_fields = {k: body[k] for k in games_repo.USER_EDITABLE if k in body}
    if user_fields:
        if "title" in user_fields and not str(user_fields["title"]).strip():
            return jsonify({"error": "title is required"}), 400
        if "genres" in user_fields and not (
                isinstance(user_fields["genres"], list)
                and all(isinstance(g, str) for g in user_fields["genres"])):
            return jsonify({"error": "genres must be a list of names"}), 400
        games_repo.update_user_fields(get_conn(), game_id, user_fields)
    if "user_rating" in body:
        value = body["user_rating"]
        if value is not None and (not isinstance(value, int)
                                  or isinstance(value, bool)
                                  or not 1 <= value <= 5):
            return jsonify({"error": "user_rating must be 1-5 or null"}), 400
        games_repo.set_user_rating(get_conn(), game_id, value)
    if "hidden" in body:
        games_repo.set_hidden(get_conn(), game_id, bool(body["hidden"]))
    if "no_splash" in body:
        games_repo.set_no_splash(get_conn(), game_id, bool(body["no_splash"]))
    if "completion_status" in body:
        if body["completion_status"] not in games_repo.COMPLETION_STATUSES:
            return jsonify({"error": "invalid completion_status"}), 400
        games_repo.set_completion(get_conn(), game_id, body["completion_status"])
    if "favorite" in body:
        games_repo.set_favorite(get_conn(), game_id, bool(body["favorite"]))
    if "notes" in body:
        notes = str(body["notes"] or "")
        if len(notes) > 4000:
            return jsonify({"error": "notes too long (max 4000 chars)"}), 400
        games_repo.set_notes(get_conn(), game_id, notes)
    if "sort_as" in body:
        games_repo.set_sort_as(get_conn(), game_id, body["sort_as"])
    if "launch_args" in body:
        games_repo.set_launch_args(get_conn(), game_id, str(body["launch_args"] or ""))
    if "play_actions" in body:
        actions = body["play_actions"]
        if not isinstance(actions, list) or not all(
                isinstance(a, dict) and str(a.get("name") or "").strip()
                and str(a.get("target") or "").strip() for a in actions):
            return jsonify({"error": "each play action needs a name and a target"}), 400
        clean = [{"name": str(a["name"]).strip(), "target": str(a["target"]).strip(),
                  "args": str(a.get("args") or ""), "is_uri": bool(a.get("is_uri"))}
                 for a in actions]
        games_repo.set_play_actions(get_conn(), game_id, clean)
    if "playtime_pick" in body:
        # which source's hours count for this game; null = all of them added up
        pick = body["playtime_pick"]
        if not games_repo.valid_playtime_pick(get_conn(), game_id, pick):
            return jsonify({"error": "pick one of this game's hours, or null "
                            "to add them all up"}), 400
        games_repo.set_playtime_pick(get_conn(), game_id, pick)
    if "players_typed" in body:
        # the player count where IGDB has none (0036): a whole number of
        # players or null to clear it — never a bool, never text
        n = body["players_typed"]
        if n is not None and (not isinstance(n, int) or isinstance(n, bool)
                              or not 1 <= n <= 1000):
            return jsonify({"error": "players must be a whole number 1-1000 or null"}), 400
        games_repo.set_players_typed(get_conn(), game_id, n)
    if "manual_playtime_secs" in body:
        secs = body["manual_playtime_secs"]
        if secs is not None and (not isinstance(secs, int) or secs < 0):
            return jsonify({"error": "manual playtime must be seconds ≥ 0"}), 400
        conn = get_conn()
        conn.execute("UPDATE games SET manual_playtime_secs = ? WHERE id = ?",
                     (secs, game_id))
        conn.commit()
    if "sidekicks" in body:
        kicks = body["sidekicks"]
        if not isinstance(kicks, list) or not all(
                isinstance(k, dict) and str(k.get("target") or "").strip()
                for k in kicks):
            return jsonify({"error": "each sidekick needs a target"}), 400
        clean = [{"name": str(k.get("name") or Path(str(k["target"])).stem),
                  "target": str(k["target"]).strip(),
                  "close_on_exit": bool(k.get("close_on_exit"))}
                 for k in kicks]
        games_repo.set_sidekicks(get_conn(), game_id, clean)
    return jsonify(games_repo.get_game(get_conn(), game_id))


def _find_captures(game):
    from app import captures
    steam_root_get = current_app.config.get("CAPTURES_STEAM_ROOT")
    dir_get = current_app.config.get("CAPTURES_DIR")
    found = captures.find_captures(
        game,
        steam_root=steam_root_get() if steam_root_get else None,
        captures_dir=dir_get() if dir_get else None)
    hidden = set(config.load_settings(
        current_app.config["DATA_DIR"]).get("hidden_captures") or [])
    return [c for c in found if c["path"] not in hidden]


@api.get("/games/<int:game_id>/captures")
def game_captures(game_id):
    """The user's OWN screenshots for a game (Steam F12 + Game Bar), newest
    first. Read-only; images are fetched by index (never by client path)."""
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    try:
        found = _find_captures(game)
    except Exception:
        current_app.logger.exception("captures scan failed for %s", game_id)
        found = []
    return jsonify({"total": len(found),
                    "captures": [{"i": i, "name": c["name"],
                                  "kind": c.get("kind", "image"),
                                  "taken_at": c["taken_at"]}
                                 for i, c in enumerate(found)]})


@api.get("/games/<int:game_id>/captures/<int:idx>")
def game_capture_file(game_id, idx):
    from flask import send_file
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    try:
        found = _find_captures(game)
    except Exception:
        found = []
    if not 0 <= idx < len(found):
        return jsonify({"error": "unknown capture"}), 404
    return send_file(found[idx]["path"])


@api.post("/games/<int:game_id>/shortcut")
def game_shortcut(game_id):
    """Create a desktop / Start-menu shortcut: a .url file whose
    orbit://launch/<id> link keeps splash, tracking and Discord in play."""
    from app import shortcuts
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    body = request.get_json(force=True) or {}
    where = body.get("where", "desktop")
    home = Path.home()
    if where == "custom" and body.get("path"):   # user-picked folder (S13)
        dest_dir = Path(body["path"])
    elif where == "startmenu":
        dest_dir = (home / "AppData/Roaming/Microsoft/Windows/Start Menu"
                           "/Programs")
    else:
        dest_dir = home / "Desktop"
    dest_override = current_app.config.get("SHORTCUT_DEST")
    if dest_override:
        dest_dir = dest_override
    try:
        shortcuts.register_protocol()      # idempotent, per-user
        path = shortcuts.create_shortcut(
            game, dest_dir, media_dir=current_app.config["DATA_DIR"] / "media",
            fallback_icon=Path(__file__).resolve().parents[1]
            / "web" / "favicon.ico")
        return jsonify({"created": str(path)})
    except Exception:
        current_app.logger.exception("shortcut failed")
        return jsonify({"error": "could not create the shortcut"}), 500


@api.get("/autostart")
def autostart_get():
    from app import autostart
    settings = config.load_settings(current_app.config["DATA_DIR"])
    return jsonify({"enabled": autostart.is_autostart_enabled(),
                    "boot_to_couch": bool((settings.get("autostart") or {})
                                          .get("boot_to_couch"))})


@api.post("/autostart")
def autostart_set():
    """Start-with-Windows toggle: writes the per-user Run entry AND
    remembers boot-to-couch in settings (read by __main__ at boot)."""
    from app import autostart
    body = request.get_json(force=True) or {}
    enabled = bool(body.get("enabled"))
    writer = current_app.config.get("AUTOSTART_WRITER") or autostart.set_autostart
    if not writer(enabled):
        return jsonify({"error": "could not update Windows autostart"}), 500
    autostart_now = {"enabled": enabled,
                     "boot_to_couch": bool(body.get("boot_to_couch"))}
    config.update_settings(current_app.config["DATA_DIR"],
                           lambda s: s.update(autostart=autostart_now))
    return jsonify(autostart_now)


@api.post("/now-playing/end")
def now_playing_end():
    """Politely close the running game — WM_CLOSE to its windows,
    exactly like clicking ✕; never a kill. Also ends its sidekicks once the
    watcher sees the session close."""
    from app import window_close
    watcher = current_app.config.get("WATCHER")
    active = (watcher.active_game_ids() or []) if watcher else []
    if not active:
        return jsonify({"closed": 0})
    game = games_repo.get_game(get_conn(), active[0])
    if game is None:                    # row deleted while the session ran
        return jsonify({"closed": 0})
    closer = current_app.config.get("WINDOW_CLOSER")
    if closer:
        return jsonify({"closed": closer(game)})
    pids = window_close.pids_under(game.get("install_dir") or "")
    return jsonify({"closed": window_close.close_windows_of(pids)})


@api.get("/storage")
def storage_view():
    """Installed games with measured sizes, heaviest first."""
    from app import storage
    return jsonify({"games": storage.storage_list(get_conn())})


@api.post("/storage/measure")
def storage_measure():
    """Walk install folders for games missing a size. Can take ~half a
    minute on big installs — the button says so."""
    from app import storage
    try:
        return jsonify({"measured": storage.measure_missing(get_conn())})
    except Exception:
        # Not `{"measured": 0}` with a 200: that answered "nothing needed
        # measuring" to a walk that had FAILED, and the page re-drew the very
        # same button as if nothing had happened (V2-12).
        current_app.logger.exception("storage measure failed")
        return jsonify({"error": "orbit couldn't measure the install folders "
                                 "— its log has the details."}), 500


@api.get("/controller/battery")
def controller_battery():
    """First pad's battery for the couch pill. Fail-soft null;
    wired pads report wired=true (the pill hides)."""
    reader = current_app.config.get("BATTERY_READER")
    try:
        if reader is None:
            from app.controller_watch import read_battery
            reader = read_battery
        return jsonify({"battery": reader()})
    except Exception:
        return jsonify({"battery": None})


@api.get("/now-playing")
def now_playing():
    """The game the watcher currently sees running — {game} or
    {game: null}. In-memory watcher state; cheap to poll."""
    watcher = current_app.config.get("WATCHER")
    try:
        active = (watcher.active_game_ids() or []) if watcher else []
    except Exception:
        active = []
    if not active:
        return jsonify({"game": None})
    return jsonify({"game": games_repo.get_game(get_conn(), active[0])})


@api.post("/captures/screenshot")
def capture_screenshot():
    """Grab the screen into the Game Bar captures folder with a
    title-prefixed name, so it AUTO-imports into that game's captures
    gallery."""
    from datetime import datetime

    body = request.get_json(force=True) or {}
    game = games_repo.get_game(get_conn(), int(body.get("game_id", 0)))
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    from app.captures import fs_name, reserve_capture_path
    grabber = current_app.config.get("SCREEN_GRABBER")
    caps_dir = current_app.config["CAPTURES_DIR"]()
    now = current_app.config.get("CAPTURE_NOW") or datetime.now
    dest = None
    try:
        stamp = now().strftime("%d.%m.%Y %H_%M_%S")
        dest = reserve_capture_path(
            caps_dir, f"{fs_name(game['title'])} orbit {stamp}", ".png")
        if grabber is not None:               # injected in tests
            grabber().save(dest)
        else:
            # WGC first: tonemapped like the screen, so HDR doesn't blow out
            # (a "flashbang" otherwise); GDI only as a last-resort fallback.
            # Aim at the monitor the game's window is on, not the primary.
            from app import screen_capture, window_close
            mon = screen_capture.monitor_index_for_pids(
                window_close.pids_under(game.get("install_dir") or ""))
            if not screen_capture.grab_screen_wgc(dest, monitor_index=mon):
                from PIL import ImageGrab     # Pillow is already a dep (tray)
                ImageGrab.grab().save(dest)
        return jsonify({"saved": dest.name})
    except Exception:
        current_app.logger.exception("screenshot failed")
        if dest is not None:                  # the reserved name, never filled
            dest.unlink(missing_ok=True)
        return jsonify({"error": "capture failed"}), 500


def _get_recorder():
    """The one clip recorder, injectable (CLIP_RECORDER) for tests."""
    rec = current_app.config.get("CLIP_RECORDER")
    if rec is None:
        from app.screen_capture import ClipRecorder
        rec = current_app.config["CLIP_RECORDER"] = ClipRecorder()
    return rec


@api.get("/captures/record")
def capture_record_state():
    """Is a clip being recorded right now? (drives the record-button label)"""
    try:
        return jsonify({"recording": _get_recorder().is_recording()})
    except Exception:
        return jsonify({"recording": False})


@api.post("/captures/record")
def capture_record():
    """Start/stop orbit's own clip recording (for a machine with no Game
    Bar). WGC frames + bundled ffmpeg -> a title-prefixed .mp4 in the
    captures folder, so it auto-imports like screenshots do."""
    from datetime import datetime

    from app.screen_capture import RecordingFailed

    body = request.get_json(force=True) or {}
    action = body.get("action")
    rec = _get_recorder()
    dest = None
    try:
        if action == "start":
            game = games_repo.get_game(get_conn(), int(body.get("game_id", 0)))
            if game is None:
                return jsonify({"error": "unknown game"}), 404
            if rec.is_recording():
                return jsonify({"error": "already recording"}), 409
            from app.captures import fs_name, reserve_capture_path
            caps_dir = current_app.config["CAPTURES_DIR"]()
            now = current_app.config.get("CAPTURE_NOW") or datetime.now
            stamp = now().strftime("%d.%m.%Y %H_%M_%S")
            dest = reserve_capture_path(
                caps_dir, f"{fs_name(game['title'])} orbit clip {stamp}", ".mp4")
            # record the monitor the game's window is on (the first clip
            # captured the wrong screen)
            from app import screen_capture, window_close
            mon = screen_capture.monitor_index_for_pids(
                window_close.pids_under(game.get("install_dir") or ""))
            if not rec.start(dest, monitor_index=mon):
                dest.unlink(missing_ok=True)
                return jsonify({"error": "already recording"}), 409
            return jsonify({"recording": True})
        if action == "stop":
            try:
                saved = rec.stop()
            except RecordingFailed:            # the writer logged the cause
                return jsonify({"error": "the recording failed — nothing "
                                         "was saved"}), 500
            if saved is None:
                return jsonify({"error": "nothing was recorded"}), 409
            return jsonify({"recording": False, "saved": saved.name})
        return jsonify({"error": "action must be start or stop"}), 400
    except Exception:
        current_app.logger.exception("clip recording failed")
        if dest is not None and dest.exists() and not dest.stat().st_size:
            dest.unlink(missing_ok=True)       # a reserved name, never filled
        return jsonify({"error": "recording failed"}), 500


def _capture_at(game, body):
    """The capture the UI meant, or None.

    The list is re-globbed and re-sorted by mtime on every request, so a new
    screenshot landing (or a capture being hidden) after the page rendered
    shifts every index by one — "delete this file" then deleted its
    neighbour. The client now sends the name it showed; it has to match.
    """
    try:
        idx = int((body or {}).get("i", -1))
    except (TypeError, ValueError):
        return None
    try:
        found = _find_captures(game)
    except Exception:
        found = []
    if not 0 <= idx < len(found):
        return None
    cap = found[idx]
    want = (body or {}).get("name")
    if want and cap.get("name") != want:
        return None
    return cap


@api.post("/games/<int:game_id>/captures/hide")
def game_capture_hide(game_id):
    """Hide one of the user's captures from orbit's galleries. The
    file stays on disk; its path lands in settings.hidden_captures."""
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    cap = _capture_at(game, request.get_json(force=True))
    if cap is None:
        return jsonify({"error": "that capture moved — reopen the page"}), 404
    def hide(settings):
        settings["hidden_captures"] = sorted(
            set(settings.get("hidden_captures") or []) | {cap["path"]})
    config.update_settings(current_app.config["DATA_DIR"], hide)
    return jsonify({"hidden": cap["name"]})


@api.post("/games/<int:game_id>/captures/delete")
def game_capture_delete(game_id):
    """Delete one of the user's captures from disk. Picked by INDEX
    into the freshly-computed list — never a client path."""
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    cap = _capture_at(game, request.get_json(force=True))
    if cap is None:
        return jsonify({"error": "that capture moved — reopen the page"}), 404
    try:
        Path(cap["path"]).unlink()
        return jsonify({"deleted": cap["name"]})
    except Exception:
        current_app.logger.exception("capture delete failed")
        return jsonify({"error": "could not delete the file"}), 500


@api.post("/games/<int:game_id>/captures/set-background")
def game_capture_set_background(game_id):
    """Use one of the user's own captures as this game's hero background
    The capture is picked by INDEX into the freshly-computed list
    (never a client path); the file is copied through the custom-art
    name and the field is locked against refetches."""
    import shutil
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    cap = _capture_at(game, request.get_json(force=True))
    if cap is None:
        return jsonify({"error": "that capture moved — reopen the page"}), 404
    if cap.get("kind") == "video":
        return jsonify({"error": "clips can't be a background"}), 400
    src = Path(cap["path"])
    base = current_app.config["DATA_DIR"]
    dest_rel = f"backgrounds/{game_id}-custom{src.suffix.lower()}"
    dest = base / "media" / dest_rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)
    conn = get_conn()
    games_repo.update_art(conn, game_id, "background_path", dest_rel)
    return jsonify(games_repo.get_game(conn, game_id))


@api.get("/games/<int:game_id>/moving-cover")
def game_moving_cover(game_id):
    """The cover's animated version, asked for the moment the user points at it
    (`display.moving_covers`, off by default) — {url} to play, or
    {url: null, why}: "off", "playing", "none" (an answer the page may keep for
    the session), "retry", "nokey". The judgement is app/moving_covers.py's;
    this only adds the two things the route knows:
      * the switch — off asks nobody;
      * the watcher — nothing moves while a game is REALLY played (the
        hand-off rule, `secs_since_play() == 0`), and nothing downloads while
        orbit's chores wait (`chores_may_run`, the minute after included);
        a cover already on disk still plays in that minute."""
    base = current_app.config["DATA_DIR"]
    settings = config.load_settings(base)
    if not settings["display"].get("moving_covers"):
        return jsonify({"url": None, "why": "off"})
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    watcher = current_app.config.get("WATCHER")
    if watcher is not None and watcher.secs_since_play() == 0:
        return jsonify({"url": None, "why": "playing"})
    may_fetch = watcher is None or watcher.chores_may_run()
    return jsonify(current_app.config["MOVING_COVERS"].answer(
        game, current_app.config["SGDB_FACTORY"], may_fetch=may_fetch,
        game_art=settings.get("game_art")))


@api.get("/games/<int:game_id>/pcgw")
def game_pcgw(game_id):
    """PCGamingWiki page for a game — {page, url} or {} when none.
    Appid-exact for Steam games, title match otherwise. Fail-soft."""
    from app import pcgw
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    getter = current_app.config.get("PCGW_GETTER")
    kwargs = {"get": getter} if getter else {}
    appid = (game["provider_game_id"] if game["provider"] == "steam" else None)
    res = (pcgw.page_for(appid=appid, **kwargs) if appid
           else pcgw.page_for(title=game["title"], **kwargs))
    return jsonify(res or {})


@api.get("/games/<int:game_id>/save-candidates")
def game_save_candidates(game_id):
    """Auto-detected save-folder candidates (no more digging).
    PCGW wikitext -> expanded Windows paths -> only folders that exist."""
    from app import pcgw, save_locate
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    fetcher = current_app.config.get("SAVE_CANDIDATES_FETCHER")
    try:
        if fetcher:
            return jsonify({"candidates": fetcher(game)})
        getter = current_app.config.get("PCGW_GETTER")
        kwargs = {"get": getter} if getter else {}
        appid = (game["provider_game_id"]
                 if game["provider"] == "steam" else None)
        res = (pcgw.page_for(appid=appid, **kwargs) if appid
               else pcgw.page_for(title=game["title"], **kwargs))
        if not res or not res.get("page"):
            return jsonify({"candidates": []})
        steam_root_get = current_app.config.get("CAPTURES_STEAM_ROOT")
        found = save_locate.candidates(
            page=res["page"], install_dir=game.get("install_dir"),
            steam_root=str(steam_root_get()) if steam_root_get
            and steam_root_get() else None,
            **({"get": getter} if getter else {}))
        return jsonify({"candidates": found})
    except Exception:
        current_app.logger.exception("save-candidate scan failed")
        return jsonify({"candidates": []})


@api.get("/games/<int:game_id>/news")
def game_news_history(game_id):
    """This game's own update history — up to 8 recent dev
    announcements (Steam games only; others → empty)."""
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    if game["provider"] != "steam" or not game["provider_game_id"]:
        return jsonify({"news": []})
    fetcher = current_app.config.get("NEWS_HISTORY_FETCHER")
    try:
        from app import game_news
        items = (fetcher(game["provider_game_id"]) if fetcher
                 else game_news.news_history(game["provider_game_id"]))
        return jsonify({"news": items})
    except Exception:
        current_app.logger.exception("news history failed")
        return jsonify({"news": []})


@api.get("/games/<int:game_id>/steam-update")
def game_steam_update(game_id):
    """"Update waiting" beside Play: `{waiting: true, bytes: N|null}`
    when Steam's own content log says an update is queued for this installed
    Steam game and not yet downloaded; `{}` otherwise — unknown is never
    waiting. The one reader is app/providers/steam_updates.py."""
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    if game["provider"] != "steam" or not game.get("installed"):
        return jsonify({})
    return jsonify(current_app.config["STEAM_UPDATES"].waiting(
        str(game["provider_game_id"] or "")) or {})


@api.post("/steam/downloads")
def steam_downloads():
    """The chip's hand-off: Steam's own downloads page (`steam://open/downloads`,
    Valve's protocol list). Steam starts the update there; orbit never does."""
    opener = current_app.config.get("URI_OPENER") or open_external
    opener("steam://open/downloads")
    return jsonify({"ok": True})


@api.get("/games/<int:game_id>/journal")
def game_journal(game_id):
    if games_repo.get_game(get_conn(), game_id) is None:
        return jsonify({"error": "unknown game"}), 404
    return jsonify(journal_repo.list_entries(get_conn(), game_id))


@api.post("/games/<int:game_id>/journal")
def add_journal_entry(game_id):
    """One timestamped journal entry. kind defaults to 'note'."""
    if games_repo.get_game(get_conn(), game_id) is None:
        return jsonify({"error": "unknown game"}), 404
    body = request.get_json(force=True) or {}
    kind = body.get("kind") or "note"
    if kind not in journal_repo.KINDS:
        return jsonify({"error": f"kind must be one of "
                        f"{sorted(journal_repo.KINDS)}"}), 400
    text = str(body.get("body") or "").strip()
    if not text:
        return jsonify({"error": "the entry text is required"}), 400
    if len(text) > journal_repo.MAX_BODY:
        return jsonify({"error": f"entry too long "
                        f"(max {journal_repo.MAX_BODY} chars)"}), 400
    return jsonify(journal_repo.add_entry(get_conn(), game_id, kind, text)), 201


@api.delete("/games/<int:game_id>/journal/<int:entry_id>")
def delete_journal_entry(game_id, entry_id):
    if not journal_repo.delete_entry(get_conn(), game_id, entry_id):
        return jsonify({"error": "unknown journal entry"}), 404
    return jsonify({"ok": True})


@api.get("/games/unlaunchable")
def unlaunchable_games():
    """Installed rows with no way to start them (the "these don't look like
    games" review). That is what a launcher's non-game entries look like —
    the Battle.net client itself, GOG's DLC/component keys, a Blizzard title
    with no product code. Rows the user has said to keep are remembered in
    settings.junk_reviewed and never asked about again."""
    settings = config.load_settings(current_app.config["DATA_DIR"])
    keep = set(settings.get("junk_reviewed") or [])
    rows = get_conn().execute(
        "SELECT id, title, cover_path, provider, install_dir FROM games"
        " WHERE installed = 1 AND hidden = 0"
        " AND (exe_path IS NULL OR exe_path = '')"
        " AND (launch_uri IS NULL OR launch_uri = '')"
        " ORDER BY provider, sort_title")
    return jsonify({"games": [dict(r) for r in rows if r["id"] not in keep]})


@api.post("/games/<int:game_id>/keep")
def keep_game(game_id):
    """"It IS a game, stop asking" — remembers the id so the review list
    skips it from now on."""
    if games_repo.get_game(get_conn(), game_id) is None:
        return jsonify({"error": "unknown game"}), 404
    def keep(settings):
        settings["junk_reviewed"] = sorted(
            set(settings.get("junk_reviewed") or []) | {game_id})
    saved = config.update_settings(current_app.config["DATA_DIR"], keep)
    return jsonify({"ok": True, "kept": saved["junk_reviewed"]})


@api.post("/games/bulk")
def bulk_games():
    """Apply one op to many games in a single call (multi-select bulk edit).
    Detected games are never deleted — bulk 'delete' only affects manual games;
    others are reported back in `skipped`."""
    body = request.get_json(force=True) or {}
    ids = body.get("game_ids", [])
    op = body.get("op", "")
    if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
        return jsonify({"error": "game_ids must be a list of ids"}), 400
    conn = get_conn()
    skipped = 0
    if op in ("hide", "unhide"):
        for i in ids:
            games_repo.set_hidden(conn, i, op == "hide")
    elif op in ("favorite", "unfavorite"):
        for i in ids:
            games_repo.set_favorite(conn, i, op == "favorite")
    elif op == "completion":
        if body.get("value") not in games_repo.COMPLETION_STATUSES:
            return jsonify({"error": "invalid completion_status"}), 400
        for i in ids:
            games_repo.set_completion(conn, i, body["value"])
    elif op in ("tag", "untag"):
        if not isinstance(body.get("value"), int):
            return jsonify({"error": "value must be a tag id"}), 400
        (tags_repo.add_tag_to_games if op == "tag"
         else tags_repo.remove_tag_from_games)(conn, body["value"], ids)
    elif op == "delete":
        gone = []
        for i in ids:
            g = games_repo.get_game(conn, i)
            if g and g["provider"] == "manual":
                games_repo.delete_game(conn, i)
                gone.append(i)
            else:
                skipped += 1
        game_files.forget(current_app.config["DATA_DIR"], conn, gone)
    else:
        return jsonify({"error": f"unknown op: {op}"}), 400
    return jsonify({"ok": True, "skipped": skipped})


ART_KINDS = {"cover": ("covers", "cover_path"),
             "background": ("backgrounds", "background_path")}


def _sgdb_for_game(game):
    """SGDB client + game id for art browsing (sgdb_id, else title search)."""
    sgdb = current_app.config["SGDB_FACTORY"]()
    if sgdb is None:
        return None, None
    sgdb_id = game.get("sgdb_id")
    if sgdb_id is None:
        hits = sgdb.search(game["title"])
        sgdb_id = hits[0][0] if hits else None
    return sgdb, sgdb_id


@api.get("/artsearch")
def art_search():
    """SGDB art by free-text name — the folder/collection editors' "find
    more art" button. Only ever fetched on an explicit
    click, never automatically (by rule)."""
    q = (request.args.get("q") or "").strip()
    kind = request.args.get("kind", "hero")
    if not q or kind not in ("hero", "cover"):
        return jsonify({"error": "need q and kind=hero|cover"}), 400
    try:
        sgdb, sgdb_id = _sgdb_for_game({"title": q})
        if sgdb is None:
            return jsonify({"error": "SteamGridDB key not configured"}), 409
        if sgdb_id is None:
            return jsonify([])
        return jsonify(sgdb.heroes(sgdb_id) if kind == "hero"
                       else sgdb.grids(sgdb_id))
    except Exception:  # user-initiated fetch — answer JSON, never a 500 page
        current_app.logger.exception("art search failed for %r", q)
        return jsonify({"error": "SteamGridDB is unreachable — try again."}), 502


@api.get("/games/<int:game_id>/art-options")
def art_options(game_id):
    kind = request.args.get("kind", "")
    if kind not in ART_KINDS:
        return jsonify({"error": "kind must be cover or background"}), 400
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    try:
        sgdb, sgdb_id = _sgdb_for_game(game)
        if sgdb is None:
            return jsonify({"error": "SteamGridDB key not configured"}), 409
        if sgdb_id is None:
            return jsonify([])
        return jsonify(sgdb.grids(sgdb_id) if kind == "cover"
                       else sgdb.heroes(sgdb_id))
    except Exception:  # user-initiated fetch — answer JSON, never a 500 page
        current_app.logger.exception("art options failed for game %s", game_id)
        return jsonify({"error": "SteamGridDB is unreachable — try again."}), 502


@api.post("/games/<int:game_id>/art")
def apply_art(game_id):
    body = request.get_json(force=True) or {}
    kind, url = body.get("kind", ""), (body.get("url") or "").strip()
    if kind not in ART_KINDS or not url.startswith(("http://", "https://")):
        return jsonify({"error": "kind (cover|background) and an http(s) url"
                        " are required"}), 400
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    folder, field = ART_KINDS[kind]
    tail = url.split("?")[0].rsplit(".", 1)
    suffix = "." + tail[1].lower() if len(tail) == 2 and len(tail[1]) <= 4 else ".png"
    # custom filename: the worker overwrites <id>.<ext>, never this one
    rel = media_cache.download_single(
        current_app.config["DATA_DIR"], f"{folder}/{game_id}-custom{suffix}", url)
    if rel is None:
        return jsonify({"error": "could not download that image"}), 502
    games_repo.update_art(get_conn(), game_id, field, rel)
    return jsonify(games_repo.get_game(get_conn(), game_id))


@api.post("/games/<int:game_id>/art-surface")
def apply_art_surface(game_id):
    """A picture for ONE place only ("only on this page" / "big Home cards" /
    "small cards") — downloaded into media/ and recorded under settings.game_art
    as a LOCAL path, never as the artwork site's URL (audit V2-02: a remote URL
    taints the page's colour-wash canvas and leaves the hero blank offline)."""
    body = request.get_json(force=True) or {}
    surface, url = body.get("surface", ""), (body.get("url") or "").strip()
    if surface not in art_surface.SURFACES or not url.startswith(("http://", "https://")):
        return jsonify({"error": "surface (hero|home|card|cover|thumb) and an "
                        "http(s) url are required"}), 400
    if games_repo.get_game(get_conn(), game_id) is None:
        return jsonify({"error": "unknown game"}), 404
    rel = art_surface.choose(current_app.config["DATA_DIR"], game_id, surface, url)
    if rel is None:
        return jsonify({"error": "could not download that image"}), 502
    # one name per place (`<id>-<surface>.<ext>`): a new pick is a new picture
    games_repo.drop_focus(get_conn(), game_id, [rel])
    return jsonify({"path": rel})


@api.put("/games/<int:game_id>/focus")
def set_art_focus(game_id):
    """Which part of one picture shows (0038): `{path, x, y}` in
    percent, or `{path, x: null}` for the middle again. `path` must be one of
    THIS game's own pictures on disk — its cover, its background, or one it
    has chosen for a single place — so the column only ever holds points that
    something can draw. Answers the game row."""
    body = request.get_json(force=True) or {}
    path = str(body.get("path") or "").lstrip("/")
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    chosen = (config.load_settings(current_app.config["DATA_DIR"])
              .get("game_art") or {}).get(str(game_id)) or {}
    mine = {game.get("cover_path"), game.get("background_path"),
            *(v for k, v in chosen.items() if k in art_surface.SURFACES)}
    if not path or path not in mine or art_surface.is_remote(path):
        return jsonify({"error": "that picture is not one of this game's"}), 400
    if body.get("x") is None:
        point = None
    else:
        try:
            point = (float(body["x"]), float(body["y"]))
        except (KeyError, TypeError, ValueError):
            return jsonify({"error": "x and y are percentages"}), 400
        if not all(0 <= v <= 100 for v in point):
            return jsonify({"error": "x and y are percentages"}), 400
    games_repo.set_focus(get_conn(), game_id, path, point)
    return jsonify(games_repo.get_game(get_conn(), game_id))


@api.post("/art/localize")
def localize_game_art():
    """Move per-place art choices that were saved as a remote URL onto disk (once,
    fail-soft per picture). The game page asks for this when it finds one."""
    return jsonify(art_surface.localize_remote(current_app.config["DATA_DIR"]))


@api.post("/games/<int:game_id>/reset-info")
def reset_info(game_id):
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    games_repo.unlock_all(get_conn(), game_id)
    media_root = current_app.config["DATA_DIR"] / "media"
    for folder in ("covers", "backgrounds"):
        for f in (media_root / folder).glob(f"{game_id}-custom.*"):
            try:
                f.unlink()
            except OSError:
                current_app.logger.warning("could not remove %s", f)
    # A column that named one of those files must not keep naming it: without
    # keys nothing refetches, and with them the source may have no picture. Put
    # back the stock file orbit downloaded if it is still there, else nothing.
    for field, folder in (("cover_path", "covers"),
                          ("background_path", "backgrounds")):
        if Path(game.get(field) or "").stem.endswith("-custom"):
            stock = sorted((p for p in (media_root / folder).glob(f"{game_id}.*")
                            if p.suffix != ".tmp"),
                           key=lambda p: (".igdb." in p.name, p.name))
            games_repo.set_art_path(get_conn(), game_id, field,
                                    f"{folder}/{stock[0].name}" if stock else None)
    queued = 0
    if current_app.config["HAS_KEYS"]():
        current_app.config["METADATA_WORKER"].enqueue([game_id])
        queued = 1
    return jsonify({"ok": True, "queued": queued})


@api.get("/wishlist/<int:item_id>/art-options")
def wishlist_art_options(item_id):
    item = wishlist_repo.get_item(get_conn(), item_id)
    if item is None:
        return jsonify({"error": "unknown wishlist item"}), 404
    try:
        sgdb, sgdb_id = _sgdb_for_game(item)  # item has "title", no "sgdb_id"
        if sgdb is None:
            return jsonify({"error": "SteamGridDB key not configured"}), 409
        return jsonify(sgdb.grids(sgdb_id) if sgdb_id else [])
    except Exception:  # user-initiated fetch — answer JSON, never a 500 page
        current_app.logger.exception("wishlist art options failed for %s", item_id)
        return jsonify({"error": "SteamGridDB is unreachable — try again."}), 502


@api.post("/wishlist/<int:item_id>/art")
def wishlist_apply_art(item_id):
    body = request.get_json(force=True) or {}
    url = (body.get("url") or "").strip()
    if not url.startswith(("http://", "https://")):
        return jsonify({"error": "an http(s) url is required"}), 400
    item = wishlist_repo.get_item(get_conn(), item_id)
    if item is None:
        return jsonify({"error": "unknown wishlist item"}), 404
    tail = url.split("?")[0].rsplit(".", 1)
    suffix = "." + tail[1].lower() if len(tail) == 2 and len(tail[1]) <= 4 else ".png"
    rel = media_cache.download_single(
        current_app.config["DATA_DIR"], f"wishlist/{item_id}{suffix}", url)
    if rel is None:
        return jsonify({"error": "could not download that image"}), 502
    return jsonify(wishlist_repo.update_item(get_conn(), item_id,
                                             {"cover_path": rel}))


@api.get("/stats")
def stats():
    return jsonify(games_repo.compute_stats(get_conn()))


def _year_image_path():
    """Where the poster lives: one file per year, beside the backups."""
    from datetime import date
    base = current_app.config["DATA_DIR"]
    return base / "exports" / f"orbit-{date.today().year}-in-games.png"


@api.post("/stats/year-image")
def make_year_image():
    """Paint the year as one tall PNG.

    The body IS `stats-derive.js`' `yearStory()` — the same figures the Stats
    deck is showing on screen, so nothing is derived twice. This endpoint owns
    only the file: compose, write it where the user can find it, and answer with the
    path so the page can say where it went.
    """
    from app import year_image
    story = request.get_json(silent=True) or {}
    if not (story.get("top") or []):
        return jsonify({"error": "play a few games first — there's no year to "
                        "draw yet."}), 409
    dest = _year_image_path()
    try:
        width, height = year_image.save(
            story, current_app.config["DATA_DIR"] / "media", dest)
    except Exception:
        current_app.logger.exception("year image failed")
        return jsonify({"error": "couldn't paint the picture — see the log."}), 500
    return jsonify({"name": dest.name, "path": str(dest),
                    "width": width, "height": height})


@api.get("/stats/year-image")
def get_year_image():
    """The poster itself, for the preview in the page."""
    from flask import send_file
    dest = _year_image_path()
    if not dest.is_file():
        return jsonify({"error": "no picture yet"}), 404
    return send_file(dest, mimetype="image/png")


@api.post("/stats/year-image/reveal")
def reveal_year_image():
    """Show it in Explorer — a path the user has to retype is not a saved file.
    Shares FOLDER_OPENER with the game folder route (injectable in tests)."""
    folder = _year_image_path().parent
    folder.mkdir(parents=True, exist_ok=True)
    opener = current_app.config.get("FOLDER_OPENER") or open_external
    opener(str(folder))
    return jsonify({"ok": True})


# ---- game art on the desktop (app/wallpaper.py) -------------------
#
# The desktop is `app.config["WALLPAPER_DESKTOP"]` — the real
# `wallpaper.WindowsDesktop` in the app, a fake in every test and screenshot
# server (it changes the wallpaper of whatever PC it runs on).

def _wallpaper_source(game_id):
    """(game, picture path) — (None, None) for an unknown game."""
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return None, None
    base = current_app.config["DATA_DIR"]
    return game, wallpaper.art_for(game, config.load_settings(base), base / "media")


def _fit(step):
    return {"box": [round(v, 2) for v in step["box"]],
            "upscale": step["upscale"], "soft": step["soft"]}


def _wallpaper_now(desktop, screen_id):
    """What this screen shows right now, when orbit made it: `{game_id, title,
    file}` (`game_id`/`title` None once that game is gone), else None. Asking
    is best-effort — a screen orbit can't read is simply "not orbit's"."""
    try:
        made = wallpaper.made_by_orbit(current_app.config["DATA_DIR"],
                                       desktop.current(screen_id))
    except Exception:
        current_app.logger.debug("reading the current wallpaper failed",
                                 exc_info=True)
        return None
    if not made:
        return None
    game = games_repo.get_game(get_conn(), made[0])
    return {"game_id": game["id"] if game else None,
            "title": game["title"] if game else None, "file": made[1]}


@api.get("/wallpaper/screens")
def wallpaper_screens():
    """The screens, to scale — and with `?game=<id>`, how that game's picture
    would sit on each one (`fit`) and across all of them (`span`): the crop
    box in the picture's own pixels and how much it is enlarged, so the picker
    can preview exactly what will be set and warn before it is."""
    desktop = current_app.config["WALLPAPER_DESKTOP"]
    try:
        screens = desktop.screens()
    except wallpaper.WallpaperError as exc:
        return jsonify({"error": str(exc)}), 503
    layout = wallpaper.desk_layout(screens)
    out = [{"id": s["id"], "name": s["name"], "primary": bool(s.get("primary")),
            "w": s["w"], "h": s["h"], "scale": s["scale"],
            "desk": [round(v, 2) for v in layout[s["id"]]],
            "now": _wallpaper_now(desktop, s["id"])} for s in screens]
    resp = {"screens": out, "art": None}
    game_id = request.args.get("game", type=int)
    if game_id is None or not screens:
        return jsonify(resp)
    game, src = _wallpaper_source(game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    if src is None:
        resp["art_error"] = ("This game has no picture on this PC yet. Refresh "
                             "metadata from the ⋯ menu to fetch one.")
        return jsonify(resp)
    try:
        aw, ah = wallpaper.art_size(src)
    except wallpaper.WallpaperError as exc:
        resp["art_error"] = str(exc)
        return jsonify(resp)
    media = (current_app.config["DATA_DIR"] / "media").resolve()
    resp["art"] = {"w": aw, "h": ah, "path": src.relative_to(media).as_posix()}
    for s in out:
        s["fit"] = _fit(wallpaper.plan(screens, aw, ah, s["id"])[0])
    if len(screens) > 1:
        span = {st["screen"]["id"]: _fit(st)
                for st in wallpaper.plan(screens, aw, ah, "span")}
        for s in out:
            s["span"] = span[s["id"]]
    return jsonify(resp)


@api.post("/wallpaper")
def set_wallpaper():
    """Put a game's picture on one screen (`target`: a screen id) or across
    all of them (`target: "span"`). Remembers what was there for Undo."""
    body = request.get_json(silent=True) or {}
    target = str(body.get("target") or "")
    try:
        game_id = int(body.get("game_id"))
    except (TypeError, ValueError):
        game_id = None
    if game_id is None or not target:
        return jsonify({"error": "Pick a game and a screen."}), 400
    game, src = _wallpaper_source(game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    if src is None:
        return jsonify({"error": "This game has no picture on this PC yet. "
                        "Refresh metadata from the ⋯ menu to fetch one."}), 409
    try:
        res = wallpaper.apply(current_app.config["WALLPAPER_DESKTOP"],
                              current_app.config["DATA_DIR"], game_id, src, target)
    except wallpaper.WallpaperError as exc:
        return jsonify({"error": str(exc)}), 409
    except Exception:
        current_app.logger.exception("setting the wallpaper failed")
        return jsonify({"error": "orbit couldn't change the wallpaper. Your "
                        "desktop is as it was."}), 500
    current_app.config["WALLPAPER_UNDO"] = res["previous"]
    return jsonify({"set": res["set"], "title": game["title"]})


@api.get("/wallpaper/wall")
def wallpaper_wall():
    """The Wallpaper room's wall: every game with a picture on this PC that a
    wallpaper can be made from — `[{id, path}]`, `path` under `media/`. The
    same choice `wallpaper.art_for` makes when it is set, so a tile never
    shows a different picture from the one that would go up."""
    base = current_app.config["DATA_DIR"]
    settings = config.load_settings(base)
    media = (base / "media").resolve()
    out = []
    for game in games_repo.list_games(get_conn()):
        src = wallpaper.art_for(game, settings, media)
        if src is not None:
            out.append({"id": game["id"], "path": src.relative_to(media).as_posix()})
    return jsonify({"games": out})


@api.get("/wallpaper/file/<name>")
def wallpaper_file(name):
    """One of orbit's finished wallpapers, so the room can show what a screen
    has on it right now. Only a name `_file_for` could have written, only from
    `<data>/wallpapers/` — never the user's own pictures, never another folder."""
    if not wallpaper.FILE_NAME.match(name):
        return jsonify({"error": "not found"}), 404
    folder = current_app.config["DATA_DIR"] / wallpaper.FOLDER
    if not (folder / name).is_file():
        return jsonify({"error": "not found"}), 404
    # the name changes whenever the picture does (`_file_for`), so it can be kept
    from flask import send_from_directory
    return send_from_directory(folder, name, mimetype="image/jpeg", max_age=86400)


@api.post("/wallpaper/undo")
def undo_wallpaper():
    """Put back what the last change replaced — once."""
    previous = current_app.config.pop("WALLPAPER_UNDO", None)
    if not previous:
        return jsonify({"error": "There's nothing to undo."}), 409
    try:
        back = wallpaper.restore(current_app.config["WALLPAPER_DESKTOP"], previous)
    except Exception:
        current_app.logger.exception("undoing the wallpaper failed")
        return jsonify({"error": "orbit couldn't put your old wallpaper "
                        "back."}), 500
    if not back:
        return jsonify({"error": "Your old wallpaper wasn't a picture orbit "
                        "can put back (a colour or a slideshow)."}), 409
    return jsonify({"restored": len(back)})


@api.get("/wallpaper/auto")
def wallpaper_auto_status():
    """What the automatic wallpaper is doing: the switches, what is up on
    which screen, when the next change is due, and the last problem in plain
    words (app/wallpaper_auto.py)."""
    return jsonify(current_app.config["WALLPAPER_AUTO"].status())


@api.post("/wallpaper/auto/next")
def wallpaper_auto_next():
    """"Next picture now" — a rotation without waiting for the interval."""
    try:
        return jsonify(current_app.config["WALLPAPER_AUTO"].rotate_now())
    except wallpaper.WallpaperError as exc:
        return jsonify({"error": str(exc)}), 409
    except Exception:
        current_app.logger.exception("the next wallpaper failed")
        return jsonify({"error": "orbit couldn't change the wallpaper."}), 500


@api.get("/games/<int:game_id>/store-extras")
def store_extras(game_id):
    """Live Steam extras (players, reviews, Metacritic, DLC, screenshots) for a
    Steam game. Non-Steam → {}. Fail-soft: never errors the game page."""
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    appid = game["provider_game_id"] if game["provider"] == "steam" else None
    if not appid:
        return jsonify({})
    fetcher = current_app.config.get("STORE_EXTRAS_FETCHER")
    try:
        return jsonify(fetcher(appid) if fetcher else {})
    except Exception:
        current_app.logger.exception("store-extras fetch failed for %s", appid)
        return jsonify({})


_STEAM_BRIDGE: dict = {}   # igdb_id -> Steam appid, ANSWERS only (see _trailer_appid)


def _trailer_appid(game):
    """The Steam appid to fetch a trailer for. `_steam_appid_for`, with the IGDB
    bridge remembered for the session — the Home hero and couch mode ask for the
    same games over and over, and a non-Steam row would otherwise cost an IGDB
    query every time one came round. A failed or empty bridge is not remembered."""
    if game["provider"] == "steam" or not game.get("igdb_id"):
        return _steam_appid_for(game)
    key = game["igdb_id"]
    if key not in _STEAM_BRIDGE:
        appid = _steam_appid_for(game)
        if not appid:
            return None
        _STEAM_BRIDGE[key] = appid
    return _STEAM_BRIDGE[key]


def _trailer_json(appid):
    fetcher = current_app.config.get("TRAILER_FETCHER")
    if not (appid and fetcher):
        return jsonify({})
    try:
        return jsonify(fetcher(appid) or {})
    except Exception:
        current_app.logger.exception("trailer fetch failed for %s", appid)
        return jsonify({})


@api.get("/games/<int:game_id>/trailer")
def game_trailer(game_id):
    """The game's Steam trailer as {hls, thumb} — {} when there is none, and the
    page falls back to the IGDB YouTube id (js/trailer.js)."""
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    return _trailer_json(_trailer_appid(game))


@api.get("/wishlist/<int:item_id>/trailer")
def wishlist_trailer(item_id):
    """The same for a wishlist entry: its Steam store link names the appid."""
    item = wishlist_repo.get_item(get_conn(), item_id)
    if item is None:
        return jsonify({"error": "unknown wishlist item"}), 404
    m = re.search(r"store\.steampowered\.com/app/(\d+)", item.get("url") or "")
    return _trailer_json(m.group(1) if m else None)


@api.get("/games/<int:game_id>/dlc")
def game_dlc(game_id):
    """Showable DLC for a game as a uniform [{name, cover, url, shape}]. `shape`
    is the picture's: IGDB's DLC covers are "poster", Steam's headers "wide"
    (a header cropped into a poster tile showed its middle third). Prefers IGDB
    dlcs/expansions; for a Steam game without them, resolves the Steam DLC
    appids to names+art live (cached, fail-soft). Empty otherwise."""
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    igdb = json.loads(game.get("dlcs") or "[]")
    if igdb:
        return jsonify([{"name": d.get("name"), "cover": d.get("cover_url"),
                         "url": _store_search(d.get("name") or ""),
                         "shape": "poster"} for d in igdb])
    appid = game["provider_game_id"] if game["provider"] == "steam" else None
    if not appid:
        return jsonify([])
    fetcher = current_app.config.get("STORE_EXTRAS_FETCHER")
    resolver = current_app.config.get("DLC_RESOLVER")
    try:
        extras = fetcher(appid) if fetcher else {}
        resolved = resolver(extras.get("dlc_appids") or []) if resolver else []
        return jsonify([{"name": d["name"], "cover": d.get("image"),
                         "url": d.get("store_url"), "shape": "wide"}
                        for d in resolved])
    except Exception:
        current_app.logger.exception("dlc resolve failed for %s", appid)
        return jsonify([])


@api.get("/games/<int:game_id>/mods")
def game_mods(game_id):
    """The mods the user has switched on, read from the game's own list when its page
    opens (app/mods.py) — read-only, never cached, {"mods": []}
    for a game orbit cannot read (the page then shows no section at all)."""
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    from app import mods
    return jsonify(mods.for_game(game, current_app.config.get("MOD_PLACES")))


@api.get("/games/<int:game_id>/hltb")
def game_hltb(game_id):
    """Time-to-beat for a game: the row cache, else one IGDB time_to_beat call
    (cached onto the row), else an honest {} (the page hides the section).
    The HowLongToBeat title scraper was retired 2026-07-03 — their site killed
    the unofficial endpoint (twice) and IGDB covers matched games."""
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    if any(game.get(k) for k in
           ("hltb_main_secs", "hltb_extra_secs", "hltb_full_secs")):
        return jsonify({"main_secs": game["hltb_main_secs"],
                        "main_extra_secs": game["hltb_extra_secs"],
                        "completionist_secs": game["hltb_full_secs"]})
    data = {}
    igdb_factory = current_app.config.get("IGDB_FACTORY")
    if game.get("igdb_id") and igdb_factory:
        igdb = igdb_factory()
        if igdb is not None:
            try:
                tt = igdb.time_to_beat(game["igdb_id"])
                if tt:
                    data = {"main_secs": tt.get("main"),
                            "main_extra_secs": tt.get("extra"),
                            "completionist_secs": tt.get("full")}
            except Exception:
                current_app.logger.exception("igdb time_to_beat failed for %s", game["title"])
    if data and any(data.values()):
        games_repo.set_hltb(get_conn(), game_id, data.get("main_secs"),
                            data.get("main_extra_secs"), data.get("completionist_secs"))
    else:
        data = {}
    return jsonify(data)


def _steam_appid_for(game):
    """The Steam appid for ANY library row, or None.

    A Steam row carries it. For everything else — a GOG copy, a CD, a folder
    game — IGDB knows which Steam game it is, which the app already relies on
    for controller support. That bridge is what makes the achievement LIST work
    for a game bought anywhere: `GetSchemaForGame` takes a key and an appid and
    needs no ownership at all.
    """
    if game["provider"] == "steam" and game["provider_game_id"]:
        return game["provider_game_id"]
    factory = current_app.config.get("IGDB_FACTORY")
    if not (game.get("igdb_id") and factory):
        return None
    try:
        igdb = factory()
        return igdb.steam_appid_by_game_id(game["igdb_id"]) if igdb else None
    except Exception:
        current_app.logger.exception("igdb appid bridge failed for %s",
                                     game["title"])
        return None


def _merge_unlocks(conn, game_id, data):
    """Lay the stored unlocks over a Steam snapshot and recount.

    Steam wins the label where both know about an achievement — it is the
    authoritative source and a hand tick is the user's stand-in for it. The
    (game_id, api_name) primary key means there is only ever one row either
    way, so nothing can be counted twice.
    """
    stored = achievements.unlocks_for(conn, game_id)
    items = data.get("items") or []
    for item in items:
        row = stored.get(item.get("api_name"))
        if item.get("unlocked"):
            item["source"] = "steam"
        elif row:
            item["unlocked"] = True
            item["unlocked_at"] = row["unlocked_at"]
            item["source"] = row["source"]
        else:
            item["source"] = None
    data["unlocked"] = sum(1 for i in items if i.get("unlocked"))
    data["total"] = len(items)
    return data


@api.get("/games/<int:game_id>/achievements")
def game_achievements(game_id):
    """The game's achievement list, from all the sources that apply.

    The list itself is public, so this answers for a DRM-free copy too; what
    differs is where the UNLOCKS come from (Steam's player endpoint, or the
    user's own ticks). An empty answer always says WHY — "no achievements",
    "no Steam key" and "we can't tell which Steam game this is" are three
    different things and showing nothing for all three is what made the old
    panel useless.
    """
    conn = get_conn()
    game = games_repo.get_game(conn, game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    appid = _steam_appid_for(game)
    if not appid:
        return jsonify({"items": [], "total": 0, "unlocked": 0,
                        "reason": "orbit can't tell which Steam game this is, "
                                  "so there's no list to show. Use Fix match "
                                  "on the game's page if it's the wrong game."})
    data = achievements.get_cached(conn, game_id)
    if data is None:
        creds = connections_repo.get(current_app.config["DATA_DIR"], "steam")
        fetcher = current_app.config.get("ACHIEVEMENTS_FETCHER")
        try:
            data = (fetcher(appid, creds.get("api_key"), creds.get("steam_id"))
                    if fetcher else {})
        except achievements.AchievementFetchError as exc:
            # Steam unreachable / private profile: an outage, not a bug - one
            # line, then the list already on disk below.
            current_app.logger.warning("achievements fetch failed: %s", exc)
            data = {}
        except Exception:
            current_app.logger.exception("achievements fetch failed for %s",
                                         appid)
            data = {}
        if data:
            achievements.set_cached(conn, game_id, data)
        else:
            # The refresh failed (offline, no key, private profile). Fall back
            # to the list already on disk, however old: caching the list is
            # what makes CD games work with the network unplugged, and
            # dropping it after 24 hours turned a checklist the user had into
            # "Connect Steam in Settings". An empty answer is not a wipe —
            # the same rule the poller obeys.
            data = achievements.get_cached(conn, game_id,
                                           max_age_hours=24 * 365 * 20,
                                           joinable=False) or {}
    if not data.get("items"):
        creds = connections_repo.get(current_app.config["DATA_DIR"], "steam")
        # Say the true thing for THIS game. A DRM-free copy that orbit reached
        # only through the IGDB appid bridge is not "a Steam game that failed";
        # saying "Steam couldn't be reached" about Lantern Drift, which has no
        # Steam anything, is an excuse that names the wrong culprit
        # `game["provider"]` is what actually distinguishes them.
        if game["provider"] != "steam":
            reason = ("No achievement list exists for this copy. orbit can "
                      "show one for a game that also sells on Steam; tick "
                      "them off by hand for anything else.")
        elif not creds.get("api_key"):
            reason = "Connect Steam in Settings to load the achievement list."
        else:
            reason = ("This game has no achievements, or Steam couldn't be "
                      "reached.")
        return jsonify({"items": [], "total": 0, "unlocked": 0,
                        "reason": reason})
    merged = _merge_unlocks(conn, game_id, dict(data))
    # Icons already on disk are served from there (so the checklist keeps its
    # pictures offline); the rest keep their link, and the poller's own thread
    # is asked to fetch them - a request never waits on a CDN.
    media = current_app.config["DATA_DIR"] / "media"
    merged, missing = achievements.localise_icons(media, game_id, merged)
    poller = current_app.config.get("ACHIEVEMENT_POLLER")
    if missing and poller is not None:
        poller.want_icons(media, game_id, missing)
    return jsonify(merged)


@api.post("/games/<int:game_id>/achievements/<api_name>")
def set_manual_achievement(game_id, api_name):
    """Tick an achievement by hand — the answer for a CD or a DRM-free build,
    which emit nothing at all for anything to detect."""
    body = request.get_json(silent=True) or {}
    conn = get_conn()
    if games_repo.get_game(conn, game_id) is None:
        return jsonify({"error": "unknown game"}), 404
    if body.get("unlocked"):
        achievements.record_unlocks(conn, game_id, [api_name], "manual")
        return jsonify({"unlocked": True})
    achievements.forget_unlock(conn, game_id, api_name)
    return jsonify({"unlocked": False})


@api.get("/achievements/orbit")
def orbit_achievements_route():
    """orbit's own achievements — computed from what it already tracks, so
    they work offline, for every game, forever. Stored on first sight so an
    unlock is an event exactly once (and one notice, never two)."""
    from app import notices
    conn = get_conn()
    facts = orbit_achievements.gather_facts(conn)
    unlocked = orbit_achievements.evaluate(facts)
    fresh = achievements.record_unlocks(conn, 0, sorted(unlocked), "orbit")
    for name in fresh:
        d = orbit_achievements.BY_NAME[name]
        notices.add(conn, "achievement", f"0:{name}",
                    title=f"Achievement unlocked — {d['name']}",
                    body=d["desc"])
    stored = achievements.unlocks_for(conn, 0)
    return jsonify({"items": [
        {"api_name": d["api_name"], "name": d["name"], "desc": d["desc"],
         "icon": d["icon"], "unlocked": d["api_name"] in unlocked,
         "unlocked_at": (stored.get(d["api_name"]) or {}).get("unlocked_at")}
        for d in orbit_achievements.DEFINITIONS],
        "total": len(orbit_achievements.DEFINITIONS),
        "unlocked": len(unlocked)})


@api.get("/achievements/summary")
def achievements_summary():
    """Every game's achievement progress, from the local cache only (no
    network). Keys are game ids. `pct` is the backlog's 'looks finished?'
    signal; `games` carries the raw counts the wall and the cover count need
    (`N / M` is a different sentence from `62%`, and rounding away the numbers
    loses which of two 90%s is the bigger feat)."""
    progress = achievements.progress_by_game(get_conn())
    return jsonify({
        "pct": {gid: round(p["unlocked"] * 100 / p["total"])
                for gid, p in progress.items()},
        "games": progress})


@api.get("/deals")
def deals():
    """Public store specials for the Home 'On sale now' widget. Fail-soft:
    never errors the page — returns an empty list when offline."""
    fetcher = current_app.config.get("DEALS_FETCHER")
    try:
        return jsonify({"deals": fetcher() if fetcher else []})
    except Exception:
        current_app.logger.exception("deals fetch failed")
        return jsonify({"deals": []})


@api.get("/store/free")
def store_free():
    """Aggregated "Free to grab": Epic weekly free (now + next), Steam
    free-to-keep, and any GOG giveaway. Fail-soft per source — and `unavailable`
    is added when a source could not be asked at all, so an empty answer is never
    mistaken for "nothing is free" (audit V2-10)."""
    cfg = current_app.config
    down = []

    def safe(key, default):
        fn = cfg.get(key)
        try:
            return fn() if fn else default
        except StoreUnreachable:
            # not a bug in orbit: a store that did not answer — no traceback
            current_app.logger.warning("%s: the store did not answer", key)
            down.append(key)
            return default
        except Exception:
            current_app.logger.exception("%s failed", key)
            down.append(key)
            return default

    epic = safe("EPIC_FREE_FETCHER", {"now": [], "next": []})
    # "Fail-soft" has to mean the wrong SHAPE too, not just an exception: a
    # source that answers with a list took the whole endpoint down with it,
    # and with it the four sources that were working.
    if not isinstance(epic, dict):
        down.append("EPIC_FREE_FETCHER")
        epic = {"now": [], "next": []}
    out = {
        "epic_now": epic.get("now", []),
        "epic_next": epic.get("next", []),
        "steam": safe("STEAM_FREE_FETCHER", []),
        "gog": safe("GOG_GIVEAWAY_FETCHER", []),
    }
    # Flag what the user already has: once a freebie is claimed and synced, the band
    # kept offering it (with a Claim button) for the rest of the week, while
    # the deals row right next to it hides owned games.
    from app.db.games_repo import make_sort_title
    mine = {r[0] for r in get_conn().execute("SELECT sort_title FROM games")}
    for items in out.values():
        for it in items:
            it["owned"] = make_sort_title(it.get("title") or "") in mine
    if down:
        out["unavailable"] = True        # after the loop above: it walks the lists
    return jsonify(out)


@api.get("/store/dlc-deals")
def store_dlc_deals():
    """On-sale DLC of games the user owns. Fail-soft → []."""
    from app import dlc_deals, price_compare
    fetcher = current_app.config.get("DLC_DEALS_FETCHER")
    try:
        if fetcher:
            return jsonify({"deals": fetcher(get_conn())})
        settings = config.load_settings(current_app.config["DATA_DIR"])
        key = settings.get("itad_api_key", "")
        if not key:
            # nobody was asked, so the tab may not say "nothing is on sale"
            return jsonify({"deals": [], "needs_key": True})
        official = bool(settings.get("official_stores_only"))
        # strict: a request that FAILED must raise, so deals_for can tell "ITAD
        # does not know this DLC" (remembered) from "ITAD did not answer" (not)
        country = _region()["country"]
        return jsonify({"deals": dlc_deals.deals_for(
            get_conn(), key=key, country=country,
            search=lambda n: price_compare.search_game_id(
                n, key=key, strict=True),
            prices=lambda ids: price_compare.prices_for_ids(
                ids, key=key, official_only=official, strict=True,
                country=country))})
    except Exception:
        current_app.logger.exception("dlc deals failed")
        return jsonify({"deals": [], "unavailable": True})


@api.get("/store/dlc-prices")
def store_dlc_prices():
    """Best current price per DLC name (game-page price chips, S11).
    ?n=Name repeated, capped at 40. Fail-soft {}."""
    from app import dlc_deals, price_compare
    names = [n for n in request.args.getlist("n") if n.strip()][:40]
    fetcher = current_app.config.get("DLC_PRICES_FETCHER")
    try:
        if fetcher:
            return jsonify(fetcher(names))
        settings = config.load_settings(current_app.config["DATA_DIR"])
        key = settings.get("itad_api_key", "")
        official = bool(settings.get("official_stores_only"))
        country = _region()["country"]
        return jsonify(dlc_deals.prices_for_names(
            names, key=key,
            search=lambda n: price_compare.search_game_id(
                n, key=key, strict=True),
            prices=lambda ids: price_compare.prices_for_ids(
                ids, key=key, official_only=official, strict=True,
                country=country)))
    except Exception:
        current_app.logger.exception("dlc prices failed")
        return jsonify({})


@api.get("/store/upcoming")
def store_upcoming():
    """Steam 'popular coming soon' (genre-enriched) for the Store page; the
    frontend ranks by the user's taste. Fail-soft — but `unavailable` says the
    store could not be asked, so the page never reads it as "no games"."""
    fetcher = current_app.config.get("COMING_SOON_FETCHER")
    try:
        return jsonify({"upcoming": fetcher() if fetcher else []})
    except StoreUnreachable:
        current_app.logger.warning("coming-soon: the store did not answer")
        return jsonify({"upcoming": [], "unavailable": True})
    except Exception:
        current_app.logger.exception("coming-soon fetch failed")
        return jsonify({"upcoming": [], "unavailable": True})


def _start_arg():
    try:
        return max(0, int(request.args.get("start", 0)))
    except (TypeError, ValueError):
        return 0


@api.get("/store/onsale")
def store_onsale():
    """One page of Steam specials for the Store 'On sale' tab (infinite scroll).
    Fail-soft → an empty page."""
    fetcher = current_app.config.get("STEAM_SEARCH_FETCHER")
    try:
        return jsonify(fetcher(start=_start_arg()) if fetcher
                       else {"deals": [], "more": False, "next": 0})
    except Exception:
        current_app.logger.exception("onsale fetch failed")
        return jsonify({"deals": [], "more": False, "next": 0, "unavailable": True})


@api.get("/store/cheap")
def store_cheap():
    """One page of Steam specials priced under max (default 5 whole units of
    the chosen currency) for the Store 'Under 5' tab (cheapest-first, infinite scroll). Fail-soft."""
    fetcher = current_app.config.get("STEAM_SEARCH_FETCHER")
    try:
        max_cents = int(round(float(request.args.get("max", 5)) * 100))
    except (TypeError, ValueError):
        max_cents = 500
    try:
        return jsonify(fetcher(start=_start_arg(), sort="Price_ASC",
                               max_cents=max_cents) if fetcher
                       else {"deals": [], "more": False, "next": 0})
    except Exception:
        current_app.logger.exception("cheap deals fetch failed")
        return jsonify({"deals": [], "more": False, "next": 0, "unavailable": True})


@api.get("/store/epic-deals")
def store_epic_deals():
    """Epic on-sale listings via ITAD. Empty without an ITAD key. Fail-soft."""
    fetcher = current_app.config.get("EPIC_DEALS_FETCHER")
    try:
        return jsonify({"deals": fetcher() if fetcher else []})
    except Exception:
        current_app.logger.exception("epic deals fetch failed")
        return jsonify({"deals": [], "unavailable": True})


@api.post("/store/prices")
def store_prices():
    """Cheapest current price per Steam appid via ITAD (the key-price line).
    Empty without an ITAD key. Fail-soft."""
    from app import price_compare
    key_getter = current_app.config.get("ITAD_KEY_GETTER")
    key = key_getter() if key_getter else ""
    appids = (request.get_json(silent=True) or {}).get("appids") or []
    if not key or not appids:
        return jsonify({"prices": {}})
    # "Ignore key resellers" promises "wishlist alerts AND the Store page" —
    # this route (Home's and the Store page's keys line) used to ignore it.
    official = bool(config.load_settings(
        current_app.config["DATA_DIR"]).get("official_stores_only"))
    try:
        return jsonify({"prices": price_compare.cheapest_prices(
            appids, key=key, official_only=official,
            country=_region()["country"])})
    except Exception:
        current_app.logger.exception("itad prices failed")
        return jsonify({"prices": {}})


@api.get("/store/news")
def store_news():
    """'What changed': the newest fresh Steam news item per owned/
    recently-played Steam game, mapped back to the library. Fail-soft."""
    fetcher = current_app.config.get("NEWS_FETCHER")
    if fetcher is None:
        return jsonify({"news": []})
    rows = get_conn().execute(
        """SELECT id, title, provider_game_id, cover_path FROM games
           WHERE provider = 'steam' AND hidden = 0 AND provider_game_id IS NOT NULL
           ORDER BY COALESCE(last_played_at, account_last_played_at) DESC,
                    installed DESC, id""").fetchall()
    by_appid = {str(r["provider_game_id"]): r for r in rows}
    try:
        items = fetcher(list(by_appid)) or {}
    except Exception:
        current_app.logger.exception("game news fetch failed")
        return jsonify({"news": []})
    news = []
    for appid, item in items.items():
        g = by_appid.get(str(appid))
        if g is None:
            continue
        news.append({"game_id": g["id"], "title": g["title"],
                     "cover_path": g["cover_path"], **item})
    news.sort(key=lambda n: n.get("date") or 0, reverse=True)
    return jsonify({"news": news})


@api.get("/catalog/gamepass")
def catalog_gamepass():
    """PC Game Pass catalog for the discover view. Fail-soft (empty when the
    unofficial MS endpoint is unavailable)."""
    fetcher = current_app.config.get("CATALOG_FETCHER")
    try:
        return jsonify({"games": fetcher() if fetcher else []})
    except Exception:
        current_app.logger.exception("gamepass catalog fetch failed")
        return jsonify({"games": []})


@api.get("/collections")
def list_collections():
    return jsonify(games_repo.list_collections(get_conn()))


def _store_search(name):
    from urllib.parse import quote_plus
    return f"https://store.steampowered.com/search/?term={quote_plus(name)}"


def _parse_keyspec(keyspec):
    """`franchise:10~franchise:20` -> [{"kind","id"}…]; None if malformed.
    A bare `franchise/10` legacy form arrives as two path segments and is
    handled by the back-compat route below."""
    keys = []
    for part in keyspec.split("~"):
        kind, _, raw = part.partition(":")
        if kind not in ("franchise", "collection") or not raw.isdigit():
            return None
        keys.append({"kind": kind, "id": int(raw)})
    return keys or None


def _collection_name(owned, keys):
    want = {(k["kind"], k["id"]) for k in keys}
    seen = {f["name"] for g in owned
            for f in json.loads(g["franchises"] or "[]")
            if (f["kind"], f["id"]) in want}
    return " · ".join(sorted(seen)) if seen else "Collection"


@api.get("/collections/<keyspec>")
def collection_detail(keyspec):
    # fast: just the owned games from the local DB (no network). keyspec is one
    # or more franchise/collection keys (merged collections carry several).
    keys = _parse_keyspec(keyspec)
    if keys is None:
        return jsonify({"error": "unknown collection"}), 404
    owned = games_repo.games_in_collection(get_conn(), keys)
    return jsonify({"name": _collection_name(owned, keys), "owned": owned})


# a game needs at least this many IGDB reviews to count as a "real" series entry
# (drops mobile/browser shovelware); tunable.
_SERIES_RATING_FLOOR = 12


@api.get("/collections/<keyspec>/more")
def collection_more(keyspec):
    # slow: IGDB members the user doesn't own — fetched lazily by the page.
    keys = _parse_keyspec(keyspec)
    if keys is None:
        return jsonify({"error": "unknown collection"}), 404
    owned = games_repo.games_in_collection(get_conn(), keys)
    owned_igdb = {g["igdb_id"] for g in owned if g["igdb_id"]}
    # also exclude by normalised TITLE — IGDB often has duplicate entries for the
    # same game (different ids), so id-matching alone lets an owned game (e.g.
    # Clockwork Captain) slip into the "missing" list.
    _norm = lambda s: re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()
    # ...but only when the years agree too: a REBOOT shares its original's name
    # and is another game. Owning Tomb Raider (2013) hid Tomb Raider (1996) from
    # the wall (God of War, Doom, Prey, Hitman alike). A duplicate entry of one
    # game has its year; a year either side covers a late PC port. Unknown on
    # either side: the title alone decides, as before.
    owned_years: dict[str, set] = {}
    for g in owned:
        y = (g.get("release_date") or "")[:4]
        owned_years.setdefault(_norm(g["title"]), set()).add(int(y) if y.isdigit() else None)

    def owned_by_title(m):
        years = owned_years.get(_norm(m["name"]))
        if not years:
            return False
        year = m.get("year")
        return year is None or None in years or any(abs(year - y) <= 1 for y in years)
    # each key's display name (from the owned games' franchise tags) — used to keep
    # the "missing" list to actual series games, not loose tie-ins.
    name_by_key = {}
    for g in owned:
        for f in json.loads(g["franchises"] or "[]"):
            name_by_key[(f["kind"], f["id"])] = f.get("name") or ""
    more, seen = [], set()
    igdb = current_app.config["IGDB_FACTORY"]()
    if igdb is not None:
        try:
            for k in keys:
                nm = name_by_key.get((k["kind"], k["id"]), "")
                members = (igdb.games_in_franchise(k["id"], nm) if k["kind"] == "franchise"
                           else igdb.games_in_collection(k["id"], nm))
                for m in members:
                    if (m["igdb_id"] in owned_igdb or m["igdb_id"] in seen
                            or owned_by_title(m)):
                        continue
                    seen.add(m["igdb_id"])
                    more.append(m)
        except Exception:
            current_app.logger.exception("collection members fetch failed")
    # the complete, curated series: real games above the review-count floor,
    # release-ordered. Each gets a best-store link (else a Steam search).
    out = []
    for m in more:
        if (m.get("rating_count") or 0) < _SERIES_RATING_FLOOR:
            continue
        out.append({**m, "store_url": m.get("store_url") or _store_search(m["name"])})
    out.sort(key=lambda m: m.get("year") or 9999)
    return jsonify({"more": out})


NO_KEYS = ("Add an IGDB or SteamGridDB key first — Settings → General. "
           "Either one works on its own.")


@api.get("/metadata/status")
def metadata_status():
    status = current_app.config["METADATA_WORKER"].status()
    status["keys_configured"] = current_app.config["HAS_KEYS"]()
    status["keys"] = current_app.config["METADATA_KEYS"]()
    return jsonify(status)


@api.get("/metadata/queue")
def metadata_queue():
    """Per-game view of the fetch queue for the Settings panel: the active job
    (with its stage), the games still waiting, and recently finished jobs."""
    return jsonify(current_app.config["METADATA_WORKER"].queue_state())


@api.post("/metadata/refresh")
def metadata_refresh():
    if not current_app.config["HAS_KEYS"]():
        return jsonify({"error": NO_KEYS}), 409
    worker = current_app.config["METADATA_WORKER"]
    body = request.get_json(force=True) or {}
    if "game_id" in body:
        try:
            gid = int(body["game_id"])
        except (TypeError, ValueError):
            return jsonify({"error": "game_id must be a number"}), 400
        worker.enqueue([gid])
        count = 1
    elif body.get("all"):
        count = worker.enqueue_all()        # re-fetch everything (after an update)
    elif body.get("missing"):
        count = worker.enqueue_missing()    # only games still missing info
    else:
        count = worker.enqueue_unmatched()
    return jsonify({"queued": count})


@api.post("/metadata/controller-refresh")
def metadata_controller_refresh():
    """Fast controller-support backfill for Steam games — keyless (no IGDB), no
    media. Quickly populates the controller badges without a full re-fetch."""
    worker = current_app.config["METADATA_WORKER"]
    return jsonify({"queued": worker.enqueue_controller_all()})


@api.get("/metadata/benched")
def metadata_benched():
    """Games that gave up matching after STRIKE_LIMIT failed auto-fetches — the
    Settings 'Couldn't match' list. The scheduler stops auto-retrying these so
    launches stay quiet; the user retries or fixes them by hand."""
    return jsonify({"benched": games_repo.list_benched(get_conn()),
                    "limit": games_repo.STRIKE_LIMIT})


@api.post("/metadata/benched/retry")
def metadata_benched_retry():
    """Give benched games a fresh start: clear strikes then re-queue. Body
    {game_id} retries one; no body retries all benched games."""
    if not current_app.config["HAS_KEYS"]():
        return jsonify({"error": NO_KEYS}), 409
    conn = get_conn()
    body = request.get_json(silent=True) or {}
    worker = current_app.config["METADATA_WORKER"]
    if "game_id" in body:
        try:
            gid = int(body["game_id"])
        except (TypeError, ValueError):
            return jsonify({"error": "game_id must be a number"}), 400
        games_repo.reset_match_strikes(conn, gid)
        ids = [gid]
    else:
        ids = games_repo.reset_benched_strikes(conn)
    if ids:
        worker.enqueue(ids)
    return jsonify({"queued": len(ids)})


# Matching is IGDB's job: a SteamGridDB key on its own finds art, never a match.
NEEDS_IGDB = ("Matching a game needs your IGDB keys — add them in "
              "Settings → General.")


def _no_igdb():
    return current_app.config["IGDB_FACTORY"]() is None


@api.get("/metadata/search")
def metadata_search():
    if _no_igdb():
        return jsonify({"error": NEEDS_IGDB}), 409
    q = request.args.get("q", "").strip()
    if not q:
        return jsonify([])
    from app.metadata.igdb import image_url
    igdb = current_app.config["IGDB_FACTORY"]()
    try:
        results = igdb.search(q)
    except Exception:  # offline / IGDB down — a JSON error, never a 500 page
        current_app.logger.exception("igdb search failed for %r", q)
        return jsonify({"error": "IGDB search failed — check your "
                        "connection."}), 502
    out = []
    for g in results:
        cover = (g.get("cover") or {}).get("image_id")
        out.append({"igdb_id": g["id"], "name": g.get("name"),
                    "year": (g.get("first_release_date") or 0),
                    "cover_url": image_url(cover, "cover_small") if cover else None})
    return jsonify(out)


@api.post("/games/<int:game_id>/match")
def match_game(game_id):
    if _no_igdb():
        return jsonify({"error": NEEDS_IGDB}), 409
    if games_repo.get_game(get_conn(), game_id) is None:
        return jsonify({"error": "unknown game"}), 404
    body = request.get_json(force=True) or {}
    try:
        forced = int(body["igdb_id"])
    except (KeyError, TypeError, ValueError):
        return jsonify({"error": "igdb_id required"}), 400
    current_app.config["METADATA_WORKER"].enqueue(
        [game_id], forced_igdb_id=forced)
    return jsonify({"queued": 1})


# ---- your saves, with the picture the game took (app/save_pictures.py) ----

def _save_folder(game):
    """(reader, folder) for a game's saves — the ONE folder both save routes
    read: the folder the user gave its save backup, then what the reader's
    PCGamingWiki rows expand to on this PC (SAVE_PICTURE_FOLDERS in tests)."""
    from app import save_pictures
    reader = save_pictures.reader_for(game)
    if reader is None:
        return None, None
    found = current_app.config.get("SAVE_PICTURE_FOLDERS") or save_pictures.folders_on_this_pc
    cfg = save_backup.get_config(get_conn(), game["id"])
    folders = ([Path(cfg["save_path"])] if cfg and cfg.get("save_path") else [])
    return reader, save_pictures.locate(reader, folders + list(found(game, reader)))


@api.get("/games/<int:game_id>/saves")
def game_saves(game_id):
    """The saves with the picture each one keeps, newest first — read when the
    page opens, never written. {"saves": []} for a game orbit can't read (the
    page then shows no row at all)."""
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return jsonify({"error": "unknown game"}), 404
    from app import save_pictures
    try:
        reader, folder = _save_folder(game)
        if folder is None:
            return jsonify({"saves": []})
        return jsonify({"source": reader.source,
                        "saves": save_pictures.list_saves(reader, folder)})
    except Exception as exc:
        # the type only: an OSError's text is a path, and a path names a save
        current_app.logger.warning("reading the saves of game %s failed (%s)",
                                   game_id, type(exc).__name__)
        return jsonify({"saves": []})


@api.get("/games/<int:game_id>/saves/picture")
def game_save_picture(game_id):
    """One save's picture as WebP at `w` px (32–1920). `name` is a name the
    list gave out, fenced to the save folder by save_pictures.inside — the
    /media/thumb/ guard."""
    game = games_repo.get_game(get_conn(), game_id)
    if game is None:
        return ("", 404)
    from app import save_pictures
    width = max(32, min(request.args.get("w", 640, type=int), 1920))
    try:
        reader, folder = _save_folder(game)
        got = (save_pictures.thumbnail(current_app.config["DATA_DIR"], game_id,
                                       reader, folder, request.args.get("name", ""),
                                       width) if folder is not None else None)
    except Exception as exc:
        current_app.logger.warning("a save picture of game %s failed (%s)",
                                   game_id, type(exc).__name__)
        got = None
    if got is None:
        return ("", 404)
    return current_app.response_class(got[0], mimetype=got[1])
