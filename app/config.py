"""Data directory layout and settings.json handling.

All app data lives in one folder (Windows: %APPDATA%\\Universal Library; Linux/
other Unix: ~/.local/share/Universal Library, per the XDG Base Directory spec).
Tests override it with the UNILIB_DATA_DIR environment variable.
"""
import codecs
import copy
import json
import logging
import os
import sys
import threading
from datetime import datetime
from pathlib import Path

from app import atomic

logger = logging.getLogger(__name__)

SUBDIRS = [
    "media/covers",
    "media/backgrounds",
    "media/icons",
    "media/screenshots",
    "media/wishlist",
    "exports",
    "logs",
]

DEFAULT_SETTINGS = {
    "port": 8756,
    "scan_roots": [],
    "igdb_client_id": "",
    "igdb_client_secret": "",
    "sgdb_api_key": "",
    "itad_api_key": "",
    "official_stores_only": False,
    # Whose prices the Store, deals, price compare and wishlist ask for: a
    # country code ("GB"), or "" = follow the Windows region (app/region.py).
    # THIS PC's choice - a restore keeps it (backup.THIS_PC_KEYS).
    "store_region": "",
    # Is THIS PC a gaming handheld (MSI Claw, Legion Go, ROG Ally…)? "auto"
    # trusts app/handheld.py's detector; "handheld"/"desktop" are the user's word
    # for a device it does not know or gets wrong. A THIS-PC fact, so a
    # restore keeps it (backup.THIS_PC_KEYS). Read by GET /api/handheld.
    "handheld": "auto",
    "followed_studios": None,
    # `couch` opens couch mode from anywhere — the key a handheld's back
    # button is mapped to in its maker's app.
    "hotkeys": {"enabled": True, "journal": "ctrl+alt+j",
                "summon": "ctrl+alt+o", "couch": "ctrl+alt+c"},
    "autostart": {"enabled": False, "boot_to_couch": False},
    "collection_covers": {},
    "collection_leads": {},
    "folder_art": {},
    # per-SURFACE artwork per game: {"<game id>": {"hero"|"home"|"cover"|
    # "thumb": path-or-url}}. The requirement: a background can be wanted on
    # one place only — the game card, say, or just the Home row. Kept here beside
    # the other art choices rather than as a database column — it is a
    # presentation preference, it rides along in the backup, and it costs no
    # migration. Resolved by app/web/js/game-art.js.
    "game_art": {},
    "hidden_captures": [],
    # ids the user confirmed ARE games in the "these don't look like games" review
    "junk_reviewed": [],
    "auto_scan": {"on_start": True, "interval_hours": 6,
                  "include_account_sync": True},
    # `release_while_playing`: while a game runs and the window is
    # in the tray, really close the hidden window (about 1 GB back) and make it
    # again when the game ends or the user clicks the tray (app/window_host.py)
    "tray": {"minimize_on_launch": True, "release_while_playing": False},
    # close the store launcher orbit had to START for a game, a minute after
    # the game ends (app/launcher_close.py) — never one the user had open themselves.
    # Steam is off: it is the one the user keeps open on purpose.
    "close_launchers": {"epic": True, "ubisoft": True, "battlenet": True,
                        "steam": False},
    "discord": {"enabled": False, "app_id": ""},
    "save_backup": {"keep": 5, "dest": ""},
    # the desktop wallpaper, by itself (app/wallpaper_auto.py): `rotate` a new
    # game per screen every `every_mins` (10/30/60/1440) from `source`
    # ("most_played" | "favorites" | "collection" = the user collection
    # `collection_id`), and `follow_play` — the game being played spread across
    # the screens (a toggle, off by default). What
    # the screens showed before lives in <data>/wallpapers/auto.json, not
    # here: it is this PC's, and a backup must not carry it.
    "wallpaper": {"rotate": False, "every_mins": 30, "source": "most_played",
                  "collection_id": 0, "follow_play": False},
    # Couch mode picks its screen and its sound (app/couch_devices.py):
    # `screen` is a monitor device path, `sound` an audio endpoint id ("" =
    # leave it where it is), each with its name for when it is unplugged.
    # `put_back` returns both when couch mode closes. The ids are THIS PC's
    # (backup.THIS_PC_KEYS): a TV's id means nothing on another machine.
    "couch_devices": {"screen": "", "screen_name": "", "sound": "",
                      "sound_name": "", "put_back": True},
    "onboarded": False,
    # orbit updates itself from its GitHub releases (app/updater.py). Off by
    # default: orbit never asks GitHub by itself until the user turns it on; Settings → Automation and the
    # welcome wizard's last step are where it is switched on.
    "auto_update": False,
    # (app/launch_quiet.py): start Steam -silent before a Steam game's link
    # when Steam is not running, so its window does not come forward. A taste,
    # so it travels in a backup. Off = the link alone, as before.
    "launch_quietly": True,
    # Every key here must be READ by something and every `display.*` the UI
    # reads must be declared here — both halves guarded by
    # tests/test_settings_schema.py. `cover_achievements` lived here after the
    # cover count was deleted, read by nothing, while the docs still called it
    # a live switch; four others (reduce_motion,
    # home_order, sidebar_w, wishlist_sort) shipped the other way round,
    # because PUT /api/settings only validates TOP-LEVEL keys.
    # which style the Shelf draws in — glide | orbit | spines.
    # Glide is the default; any other value reads as Glide (shelf-derive.js).
    "display": {"poster_size": "m", "library_view": "grid", "shelf_style": "glide",
                "show_titles": False, "hero_trailer": True,
                "launch_splash": True,
                "merge_duplicates": True,
                "accent": "", "theme": "midnight", "art_accent": True,
                # the accent REMEMBERED per theme ({theme: colour}); `accent`
                # above stays the one live value everything else reads
                "accents": {},
                "start_page": "home", "default_sort": "title",
                # the wall under headings: none | year | store |
                # installed. "none" is the wall as it always was. Read by
                # views/library.js (wall-groups-derive.js)
                "library_group": "none",
                "reduce_motion": "off",
                # "orbit logo: Moving / Still": "still" parks the
                # orbit logo, never a loading mark. Read by display-apply.js.
                "logo_motion": "moving",
                # one switch for "nothing permanent on the artwork" — the
                # launcher badge, the time-to-beat chip, the controller badge
                # and the tag ring all obey it at once, instead of one switch
                # each
                "clean_covers": False,
                # the frosted glass (backdrop-filter blur) on the badges that sit
                # ON cover art. On = the shipped look; off = a plain backing and
                # ~5 fewer compositor layers per cover on All games. Read by
                # display-apply.js.
                "glass_badges": True,
                # moving covers: a cover the user points at, or picks in
                # couch mode, plays SteamGridDB's animated version. OFF until the user
                # turns it on, because it costs performance and file size.
                # Fetched lazily, 4 MB max each, a 200 MB cache
                # (app/moving_covers.py). Read by display-apply.js and the
                # /api/games/<id>/moving-cover route.
                "moving_covers": False,
                # the caption under a cover draws the game's own logo art
                # instead of its name. Only means anything
                # while `show_titles` is on — it replaces the text, it does not
                # add a second line — and a game with no logo_path keeps the
                # text. Read by views/library.js.
                "logo_titles": False,
                # (`display.look`, the NAME of the Look picked, lived here
                # and was read by nothing — `currentLook()` recomputes the
                # match from the dials themselves. Gone 2026-11, see DEAD_KEYS.)
                # Couch-mode preferences. They lived in the app window's own
                # localStorage until 2026-08-18, which meant NONE of them
                # were in the backup zip, none came back on a new PC, and
                # clearing the WebView2 profile lost the lot — against the
                # stated priority of transferring all app data. `couch.lastTab`
                # stays local on purpose: it is where you were, not a choice.
                # `look` is the 7th and the only one the DESKTOP also has an
                # opinion about: "" = whatever the desktop is wearing, or the
                # id of one of the five Looks so the TV can stay black while
                # the desktop is Daylight. Only the
                # COLOURS of a Look cross over — cover size and titles are the
                # desktop's business; couch draws its own cards.
                # `cardSize` is the 8th (s | m | l): how
                # big the covers are drawn on the TV. `m` is exactly what couch
                # has always drawn, so shipping this resizes nobody's screen.
                # Declared HERE as well as in couch-prefs.js because that is
                # what puts it in the backup — the whole reason these left
                # localStorage.
                "couch": {"autoEnter": "prompt", "openOn": "resume",
                          "hideNoController": False, "sounds": False,
                          "attractIdleMins": 4, "attractPool": "all",
                          "look": "", "cardSize": "m",
                          # couch comes back to the front
                          # when a game started from it ends, and a handheld
                          # opens straight in couch (handheld.starts_in_couch)
                          "returnAfterGame": True, "handheldStart": True,
                          # which way around couch mode is
                          # drawn — rail | bands | guide. A taste, so it
                          # travels in a backup. Until a shell ships, couch
                          # draws Guide (couch/shells/index.js READY).
                          "layout": "rail",
                          # the Shelf style on the couch wall
                          # (glide | orbit | spines, Glide by default)
                          "shelf_style": "glide",
                          # the couch wall draws its covers
                          # (cards, the default) or the Shelf (shelf)
                          "wall_view": "cards"},
                # the sidebar honours all of these; Settings used to offer
                # three, and not the same three, so "hide the sections you
                # don't use" hid three of seven and Favorites/Backlog were
                # permanent rows with no switch anywhere.
                "nav": {"collections": True, "wishlist": True, "stats": True,
                        "tags": True, "saved_views": True, "favorites": True,
                        "backlog": True, "store": True, "home": True,
                        # the other end of the Backlog: the games that left the
                        # pile because they were finished
                        "finished": True},
                "hidden_providers": [],
                "pinned_collections": [],
                "notifications": "toast",
                # WHERE the notices pop is `notifications` above; WHICH ones
                # the shops may raise at all is this (a quieter Store). "deals" (free + a cut of 50% or more) | "free" |
                # "off". It gates only the offers-and-deals family — see
                # app/notices.py store_alert_allowed(), which is the one place
                # that decides, for the scan cycle and the drops feed alike.
                "store_alerts": "deals",
                # games the user told Home they aren't interested in (right-click a
                # shelf card). They stay in the library — Home just stops
                # offering them. Cleared from Settings -> Home.
                "home_excluded": [],
                "home_rows": {"collections": True, "continue_playing": True,
                              "untouched": True, "favorites": True,
                              "free": True, "top_rated": True,
                              "recommended": True, "updated": True,
                              "added": True, "deals": True,
                              "wishlist_drops": True, "coming_up": True,
                              "coming": True, "backlog": True},
                "home_order": None,
                "sidebar_w": 230,
                # "wall-only": the rail leaves entirely and the covers get the
                # whole window. The way back is never inside
                # the thing that is gone — Ctrl+B, or the tab on the left edge
                # that only exists while this is on.
                "wall_only": False,
                # Where the places live (topbar-nav): "sidebar" = the rail,
                # the default and the shipped look; "topbar" = one slim bar
                # across the top, and the content gets the whole width. Any
                # other value reads as "sidebar" (js/topbar.js navStyle()).
                "nav_style": "sidebar",
                "wishlist_sort": "added"},
}


def get_data_dir() -> Path:
    override = os.environ.get("UNILIB_DATA_DIR")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "Universal Library"
    # Linux / other Unix: XDG Base Directory spec.
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg) if xdg else Path.home() / ".local" / "share"
    return base / "Universal Library"


def ensure_data_layout(base: Path) -> None:
    for sub in SUBDIRS:
        (base / sub).mkdir(parents=True, exist_ok=True)


def settings_path(base: Path) -> Path:
    return base / "settings.json"



# Settings orbit once wrote and no longer reads. A settings.json from before
# they were removed still carries them, and every whole-file save used to write
# them straight back — a real file said `cover_achievements: true` months after
# the switch was deleted. Pruned on load, so the next save
# leaves them behind. A path whose parent is a LIST names a value to drop from it.
DEAD_KEYS = (
    ("display", "cover_achievements"),        # the count on covers, removed later
    ("display", "look"),                      # the Look's name — read by nothing
    ("display", "home_rows", "patch_notes"),  # the Home row, an older layout
    ("display", "home_order", "patch_notes"),
)

# Numbers that only work inside a range. Outside it a value is refused by
# PUT /api/settings and replaced by the default when read from a file:
# `{"port": "abc"}` stopped orbit starting at all.
_RANGES = {("port",): (1, 65535),
           ("auto_scan", "interval_hours"): (0, 168),
           ("save_backup", "keep"): (1, 50),
           ("wallpaper", "every_mins"): (10, 1440)}
# Ints in DEFAULT_SETTINGS that may hold a fraction. The couch slideshow delay is
# minutes, and couch-prefs.js already accepts any number >= 0 for it — the
# guards drive it at a few seconds — so the server may not be stricter than the
# one reader of the key.
_FRACTIONAL = {("display", "couch", "attractIdleMins")}


class SettingsError(ValueError):
    """A change PUT /api/settings refuses. The message is shown to the user as it
    is; `field` ("hotkeys.journal") lets the screen point at the one input."""

    def __init__(self, message: str, field: str | None = None):
        super().__init__(message)
        self.field = field


def is_group(default) -> bool:
    """Is this a GROUP of settings (`display`, `display.couch`, `hotkeys`…)?

    A group is merged key by key. A dict whose default is EMPTY is a map keyed
    by the library's ids (`game_art`, `folder_art`, `display.accents`) and is
    replaced whole, like a list or a single value — the same line
    `backup.restored_settings` draws, and for the same reason: an entry kept
    from somewhere else lands on the wrong game."""
    return isinstance(default, dict) and bool(default)


def _problem(path: tuple, default, value) -> str | None:
    """Why `value` can't stand where the schema has `default` — None if it can.

    One rule for both doors: a PUT that breaks it is refused, and a value in the
    file that breaks it is replaced by the default. The file is the one a
    person edits by hand, and `{"display": {"nav": "all"}}` used to survive the
    merge and break every later read of a section toggle (PERS-08)."""
    name = ".".join(path)
    if isinstance(default, dict) or isinstance(value, dict):
        if isinstance(default, dict) and isinstance(value, dict):
            return None
        return f"'{name}' has the wrong shape"
    if default is None:               # followed_studios, home_order: unset or a list
        return None if value is None or isinstance(value, list) else (
            f"'{name}' must be a list")
    if isinstance(default, bool):
        return None if isinstance(value, bool) else (
            f"'{name}' must be true or false")
    if isinstance(default, int) and path in _FRACTIONAL:
        if isinstance(value, bool) or not isinstance(value, (int, float))                 or value < 0:
            return f"'{name}' must be a number of minutes, 0 or more"
        return None
    if isinstance(default, int):
        if isinstance(value, bool) or not isinstance(value, int):
            return f"'{name}' must be a whole number"
        lo, hi = _RANGES.get(path, (None, None))
        if lo is not None and not lo <= value <= hi:
            return f"'{name}' must be between {lo} and {hi}"
        return None
    if isinstance(default, str):
        return None if isinstance(value, str) else f"'{name}' must be text"
    if isinstance(default, list):
        return None if isinstance(value, list) else f"'{name}' must be a list"
    return None


def _sanitized(schema: dict, theirs: dict, path: tuple = ()) -> dict:
    """The file laid over the defaults, key by key, keeping only values of the
    right kind.

    A group recurses, so an older settings.json that predates a newly added key
    inside `display` still gets that key's default (a shallow update would
    drop the whole group's new siblings). A list, a map or a value replaces the
    default whole. A key the schema doesn't know survives harmlessly."""
    out = copy.deepcopy(schema)
    for key, val in theirs.items():
        if key not in schema:
            out[key] = val
            continue
        where = path + (key,)
        problem = _problem(where, schema[key], val)
        if problem:
            # the name only, never the value — this file holds the API keys
            logger.warning("settings.json: %s — using the default instead", problem)
            continue
        out[key] = (_sanitized(schema[key], val, where)
                    if is_group(schema[key]) else val)
    return out


def _prune_dead(settings: dict) -> None:
    for *parents, leaf in DEAD_KEYS:
        node = settings
        for p in parents:
            node = node.get(p) if isinstance(node, dict) else None
        if isinstance(node, dict):
            node.pop(leaf, None)
        elif isinstance(node, list) and leaf in node:
            node[:] = [v for v in node if v != leaf]


def _decode(raw: bytes) -> str:
    """settings.json as text, whatever saved it.

    Windows PowerShell 5.1 writes UTF-8 WITH a byte-order mark
    (`Set-Content -Encoding UTF8`) and UTF-16 for `>` and `Out-File`. A valid
    file saved either way used to read as corrupt — everything reset and the
    welcome wizard came back — and a UTF-16 one raised outside the try, so
    orbit would not start at all (PERS-08, RT-23)."""
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return raw.decode("utf-16")
    return raw.decode("utf-8-sig")


def _keep_broken_copy(path: Path, raw: bytes) -> str | None:
    """Put the file that couldn't be read beside it, under its own dated name.

    Never over an earlier copy: there used to be ONE `settings.json.bad`, never
    overwritten, so the second time a typo happened the keys went with the file
    — the first copy was kept and the new one wasn't (PERS-08). Never twice for
    the same bytes either, or every start of orbit would add another."""
    for old in path.parent.glob(path.name + ".bad*"):
        try:
            if old.read_bytes() == raw:
                return old.name
        except OSError:
            continue
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    for n in range(100):
        bad = path.parent / f"{path.name}.bad-{stamp}{f'-{n}' if n else ''}"
        try:
            with open(bad, "xb") as f:            # x: never over an existing file
                f.write(raw)
            return bad.name
        except FileExistsError:
            continue
        except OSError:
            logger.exception("could not keep a copy of the unreadable settings.json")
            return None
    return None


def _read(base: Path) -> tuple[dict, bool]:
    """(settings, readable). Defaults when there is no file; defaults and
    readable=False when there is one orbit can't make sense of."""
    path = settings_path(base)
    raw = atomic.read_bytes(path)        # serialized vs. concurrent saves
    if not raw:
        return copy.deepcopy(DEFAULT_SETTINGS), True
    try:
        # INSIDE the try, decoding included — UnicodeDecodeError is a
        # ValueError, and it used to escape from above this line
        parsed = json.loads(_decode(raw))
        if not isinstance(parsed, dict):
            raise ValueError("settings.json must hold a JSON object")
    except ValueError:
        # A typo in a hand edit (or a disk hiccup) must not brick the app —
        # boot and every route load settings. Keep the broken file for
        # recovery (it holds the API keys) and run on defaults. The file itself
        # stays where it is: see save_settings.
        kept = _keep_broken_copy(path, raw)
        logger.error("settings.json can't be read — running on defaults%s",
                     f" (a copy is kept as {kept})" if kept else "")
        return copy.deepcopy(DEFAULT_SETTINGS), False
    # A file from before "follow Windows" existed belongs to someone who has
    # only ever seen German prices: keep them (the choice is theirs to make in
    # Settings). A new install has no `onboarded` yet and follows Windows.
    if "store_region" not in parsed and parsed.get("onboarded"):
        parsed["store_region"] = "DE"
    settings = _sanitized(DEFAULT_SETTINGS, parsed)
    _prune_dead(settings)
    return settings, True


# Parsed settings, keyed by path, kept only while the file on disk is
# untouched. `load_settings` is called from ~23 request paths and from four
# background threads: the taskbar polls /api/metadata/status every 2 s and that
# ONE endpoint read, parsed and deep-merged settings.json ~43,000 times a day
# to answer a boolean. Every one of those also took the per-path lock in
# atomic.read_text, which is the same lock writes use — so the re-reads
# serialised the server's threads against each other for no gain.
_cache: dict[str, tuple[tuple, dict]] = {}
_cache_guard = threading.Lock()
# Bumped by every save. The file's stamp (mtime, size) cannot tell two writes
# apart inside one filesystem tick when the size is the same, so a read that
# overlapped a save could cache the OLD content under the NEW file's stamp and
# serve it until the next change (PERS-20). A read is only memoised if no save
# landed while it was reading.
_generation = 0
# A file that exists and couldn't be read: path -> (its stamp, the defaults
# handed out for it). See save_settings.
_unreadable: dict[str, tuple] = {}


def _stamp(path: Path) -> tuple | None:
    """Identity of the file as it is right now, or None if it isn't there."""
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def forget_cached_settings() -> None:
    """Drop the memo. Called by save_settings; also the escape hatch for a test
    that writes settings.json behind our back."""
    global _generation
    with _cache_guard:
        _cache.clear()
        _generation += 1


def load_settings(base: Path) -> dict:
    path = settings_path(base)
    key = str(path)
    with _cache_guard:
        generation = _generation
        hit = _cache.get(key)
    # stamped BEFORE the read: an edit landing between the two then leaves new
    # content under an old stamp, which only costs one more read later
    stamp = _stamp(path)
    if hit is not None and hit[0] == stamp:
        # deep copy on the way OUT, because callers mutate what they get and
        # the memo must not become whatever the last caller did to it
        return copy.deepcopy(hit[1])
    settings, readable = _read(base)
    with _cache_guard:
        if generation == _generation:
            _cache[key] = (stamp, copy.deepcopy(settings))
        if readable:
            _unreadable.pop(key, None)
        else:
            _unreadable[key] = (stamp, copy.deepcopy(settings))
    return settings


# One settings write at a time, across the whole process. A write is three
# steps — read the file, change it, write it back — and two of them in flight
# at once was a coin toss: the second save carried the first one's stale copy
# of everything it hadn't touched, so resizing the sidebar and then ticking a
# box in Settings put the old width back (FE-4, PERS-12). Re-entrant, because
# update_settings holds it around save_settings, which takes it too.
SETTINGS_LOCK = threading.RLock()


def save_settings(base: Path, settings: dict) -> None:
    """Write the whole file. Anything that CHANGES settings should go through
    update_settings, which holds SETTINGS_LOCK from the read to this write."""
    path = settings_path(base)
    with SETTINGS_LOCK:
        broken = _unreadable.get(str(path))
        if broken and broken[0] == _stamp(path) and settings == broken[1]:
            # Boot loads and saves once, to write the defaults on a first run.
            # Straight after a load that FAILED that save would only replace the
            # broken file with defaults: a one-comma typo cost every key in it
            # (PERS-08). Left alone, fixing the typo brings everything back.
            logger.warning("settings.json couldn't be read and nothing has "
                           "changed since — leaving it as it is")
            return
        # atomic.write_text uses a unique temp per call so concurrent writes
        # can't trip over each other's temp file.
        atomic.write_text(path, json.dumps(settings, indent=2))
        # Belt and braces with the mtime stamp: two saves inside one filesystem
        # timestamp tick would otherwise be invisible to the memo.
        forget_cached_settings()
        with _cache_guard:
            _unreadable.pop(str(path), None)


def update_settings(base: Path, mutate) -> dict:
    """Change settings.json as ONE step: load, `mutate(settings)`, save — and no
    other settings write can land in between.

    `mutate` edits the dict in place, or returns the dict to save instead. If
    it raises, nothing is written. A change that changes nothing writes nothing.
    Returns the settings as they now are, defaults filled in."""
    with SETTINGS_LOCK:
        settings = load_settings(base)
        before = copy.deepcopy(settings)
        out = mutate(settings)
        if isinstance(out, dict):
            settings = out
        if settings == before:
            return settings
        save_settings(base, settings)
        return load_settings(base)


def apply_patch(settings: dict, patch, schema: dict = DEFAULT_SETTINGS,
                path: tuple = ()) -> dict:
    """Lay a client's change over `settings`, in place, and return it.

    A client sends ONLY what it changed (`{"display": {"sidebar_w": 300}}`):
    - a group of settings is merged key by key, so everything it didn't send
      keeps the value it has NOW — not the one the client last read;
    - a list, a map (`game_art`, `display.accents`) or a value replaces what
      was there, whole;
    - `null` puts one setting back to its default (`home_order: null` is "the
      standard order"); a whole group can't be nulled away;
    - a value of the wrong kind is refused, and so is an unknown top-level key.
      A nested key the schema doesn't know is kept as sent, as it always was.
    """
    if not isinstance(patch, dict):
        raise SettingsError("settings must be sent as an object")
    if not path:
        unknown = sorted(set(patch) - set(schema))
        if unknown:
            raise SettingsError(f"unknown settings: {unknown}")
    for key, val in patch.items():
        where = path + (key,)
        default = schema.get(key)
        if key not in schema:
            if val is None:
                settings.pop(key, None)
            else:
                settings[key] = copy.deepcopy(val)
            continue
        if val is None:
            if is_group(default):
                raise SettingsError(f"'{'.'.join(where)}' has the wrong shape")
            settings.pop(key, None)
            continue
        problem = _problem(where, default, val)
        if problem:
            raise SettingsError(problem, ".".join(where))
        if is_group(default):
            here = settings.get(key)
            if not isinstance(here, dict):
                here = settings[key] = copy.deepcopy(default)
            apply_patch(here, val, default, where)
        else:
            settings[key] = copy.deepcopy(val)
    if not path and isinstance(patch.get("hotkeys"), dict):
        _check_hotkeys(settings, patch["hotkeys"])
    if not path and "handheld" in patch and patch["handheld"] is not None:
        from app.handheld import SETTINGS
        if patch["handheld"] not in SETTINGS:
            raise SettingsError(
                f"'{patch['handheld']}' isn't one of {', '.join(SETTINGS)}",
                "handheld")
    if not path and patch.get("store_region"):
        from app import region
        if patch["store_region"] not in region.COUNTRIES:
            raise SettingsError(
                f"'{patch['store_region']}' is not a country orbit has prices for",
                "store_region")
    return settings


# The names the Automation tab gives the two global shortcuts.
_HOTKEY_LABELS = {"journal": "Quick journal note", "summon": "Summon orbit",
                  "couch": "Open couch mode"}


def _check_hotkeys(settings: dict, changed: dict) -> None:
    """A combo the listener can't register used to save with a cheerful
    "Saved ✓" and then do nothing, silently, forever (`ctrl+alt+f5`, `f9`, two
    shortcuts on one combo). The one definition of "a combo orbit can use" is
    `hotkeys.parse_hotkey`; this only asks it. Only the shortcuts this change
    touches are judged, so a hand-edited file can't block an unrelated save."""
    from app.hotkeys import hotkey_problem, parse_hotkey
    defaults = DEFAULT_SETTINGS["hotkeys"]
    hotkeys = settings.get("hotkeys") or {}
    names = [k for k, v in defaults.items() if isinstance(v, str)]
    spec = {n: hotkeys.get(n, defaults[n]) for n in names}
    label = {n: _HOTKEY_LABELS.get(n, n) for n in names}
    for name in names:
        problem = hotkey_problem(spec[name]) if name in changed else None
        if problem:
            raise SettingsError(f"{label[name]}: {problem}", f"hotkeys.{name}")
    combo = {n: parse_hotkey(spec[n]) for n in names}
    for name in names:
        if name not in changed or combo[name] is None:
            continue
        for other in names:
            if other != name and combo[other] == combo[name]:
                raise SettingsError(
                    f"{label[name]}: {spec[name]} is already the "
                    f"{label[other]} shortcut — give each one its own",
                    f"hotkeys.{name}")
