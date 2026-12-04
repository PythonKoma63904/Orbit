"""Steam achievements — the game's schema + the user's unlocks. stdlib urllib,
fail-soft, injectable (mirrors store_meta.py). Non-Steam / no key / no steamid →
{} (honest empty state). Cached per game in achievements_cache (migration 0013).
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from sqlite3 import Connection

from app import atomic
from app.metadata.media_cache import is_picture_file, looks_like_image

_SCHEMA = "https://api.steampowered.com/ISteamUserStats/GetSchemaForGame/v2/"
_PLAYER = "https://api.steampowered.com/ISteamUserStats/GetPlayerAchievements/v1/"
_GLOBAL = ("https://api.steampowered.com/ISteamUserStats/"
           "GetGlobalAchievementPercentagesForApp/v2/")


def _default_opener(url):
    return urllib.request.urlopen(url, timeout=8)


def _get(url, params, opener):
    return json.loads(opener(url + "?" + urllib.parse.urlencode(params)).read())


def parse_global_percentages(global_json: dict) -> dict[str, float]:
    """`{api_name: percent}` from Steam's global-percentages answer.

    **`percent` arrives as a STRING** — `"74.1"`, not `74.1`. Comparing or
    sorting it raw is wrong and looks right ("9.9" > "74.1"), so it is turned
    into a float here, once, and nowhere else. A row orbit can't read is
    skipped rather than stored as text.
    """
    rows = (((global_json or {}).get("achievementpercentages") or {})
            .get("achievements") or [])
    out: dict[str, float] = {}
    for row in rows:
        try:
            out[row["name"]] = float(row["percent"])
        except (KeyError, TypeError, ValueError):
            continue
    return out


def fetch_rarity(appid, *, opener=_default_opener) -> dict[str, float]:
    """How many players worldwide have each achievement, as a percentage.

    **No API key and no steamid.** This endpoint is open, so it answers for a
    game owned on GOG or on a disc too, as long as orbit can name the Steam
    appid — the same bridge the LIST already uses — and it does not need the
    user's profile to be public. Keys on the same `api_name` as everything else.

    Fail-soft by design: `{}` means the hover card simply has no rarity line.
    These numbers move by fractions of a percent per month, so this is fetched
    ONCE alongside the list and cached with it — never on hover.
    """
    if not appid:
        return {}
    try:
        return parse_global_percentages(
            _get(_GLOBAL, {"gameid": appid, "format": "json"}, opener))
    except Exception:
        return {}


def parse_achievements(schema_json: dict, player_json: dict,
                       rarity: dict | None = None) -> dict:
    ach = _schema_items(schema_json)
    if not ach:
        return {}
    unlocks = {a.get("apiname"): a for a in
               ((player_json or {}).get("playerstats", {}) or {}).get("achievements", [])}
    items = []
    for a in ach:
        u = unlocks.get(a.get("name"), {})
        got = bool(u.get("achieved"))
        item = {
            # api_name is Steam's stable id — the diff, the unlocks table, the
            # manual tick and the rarity join all key on it. `name` is the
            # display string and can change with a game update; never key on it.
            "api_name": a.get("name"),
            "name": a.get("displayName") or a.get("name"),
            # Steam WITHHOLDS the description of a hidden achievement until it
            # is unlocked, so "" here is normal and not a fetch failure. The
            # card says so in words rather than leaving a blank gap: measured
            # on a real library, about half of one large game's locked entries
            # and a handful of another's have no description at all.
            "desc": a.get("description", ""),
            "icon": a.get("icon") if got else (a.get("icongray") or a.get("icon")),
            "unlocked": got,
            # NOTE the two shapes: Steam's `unlocktime` is a unix SECOND, while
            # a row merged out of achievement_unlocks is an ISO string. Both
            # reach the frontend through this one field.
            "unlocked_at": u.get("unlocktime") or None,
        }
        pct = (rarity or {}).get(a.get("name"))
        if pct is not None:
            item["rarity"] = pct
        items.append(item)
    return {"v": CACHE_VERSION,
            "unlocked": sum(1 for i in items if i["unlocked"]),
            "total": len(items), "items": items}


class AchievementFetchError(Exception):
    """Steam could not be asked, or answered with something that is not an
    answer: a timeout, an HTTP error, a private profile, junk. NOT the same thing
    as "this game has no achievements" — that is `{}` — and the difference is the
    whole point: the production fetcher swallowed every failure into `{}`, so the
    poller could not tell an outage from a quiet game, its backoff was
    unreachable (the test that "proved" it passed only because its fake raised),
    and it asked again at full rate through the outage."""


def _schema_items(schema) -> list:
    return (((schema or {}).get("game", {}) or {})
            .get("availableGameStats", {}) or {}).get("achievements", []) or []


def fetch_achievements(appid, key, steamid, *, opener=_default_opener) -> dict:
    """The game's list with the user's unlocks on it.

    `{}` means there is honestly nothing to show — no appid, no key, no steamid,
    or a game that has no achievements. Anything that went WRONG raises
    `AchievementFetchError` (the caller decides whether that means backing off or
    showing the list it already has)."""
    if not (appid and key and steamid):
        return {}
    try:
        schema = _get(_SCHEMA, {"key": key, "appid": appid, "l": "english"}, opener)
        if not _schema_items(schema):
            # A game with no achievements. Steam answers the PLAYER call for one
            # with an HTTP 400, which would read as a failure; it is not one,
            # and the request is wasted either way.
            return {}
        player = _get(_PLAYER,
                      {"key": key, "steamid": steamid, "appid": appid, "l": "english"},
                      opener)
        # Rarity rides along with the list it belongs to, so it is cached in
        # the same row and costs nothing on hover. Its own failure is soft, so
        # a rarity outage can never cost the user the achievement list.
        return parse_achievements(schema, player,
                                  fetch_rarity(appid, opener=opener))
    except Exception as exc:
        raise AchievementFetchError(
            f"Steam achievements for app {appid}: {exc}") from exc


# --- per-game cache (achievements_cache, migration 0013) ---

# The stored snapshot's shape. Bump this whenever `parse_achievements` starts
# emitting a field the frontend then relies on, and every cached row re-fetches
# itself once. Two rounds in a row shipped a field that existing caches could
# not have, and both times the symptom was silent and confusing:
#   v1 → v2  `api_name` (round 13). Almost every cached list predated it, so hand
#            ticks were ignored and stored unlocks never merged.
#   v2 → v3  `rarity` (round 14). A list cached hours earlier had `api_name`
#            but no percentages, and the 24-hour window kept serving it — so
#            "N% of players have this" appeared on Terraria and on nothing
#            else, which is exactly what was reported.
# A one-off "does it have field X?" check would have to be written again for
# field Y. This is the version, once.
CACHE_VERSION = 3


def is_current_shape(data) -> bool:
    """Can the frontend rely on everything this snapshot is supposed to carry?

    Not "is it old" — `get_cached`'s age window answers that. This asks whether
    it was written by a version of orbit that emits today's fields, because a
    stale SHAPE fails silently: the list renders, nothing joins onto it, and no
    error is raised anywhere.
    """
    if not isinstance(data, dict):
        return False
    if data.get("v") == CACHE_VERSION:
        return True
    # Pre-versioning rows: judge them by the field that mattered at the time,
    # so an untouched v1 row is still recognised as needing a refresh rather
    # than being mistaken for "no items".
    items = data.get("items") or []
    return not items   # nothing to join is fine


def get_cached(conn: Connection, game_id: int, max_age_hours: int = 24,
               *, joinable: bool = True):
    """The stored snapshot, or None when it is too old — or too old-SHAPED.

    `joinable=False` is the last-resort fallback (see the route): when the
    refresh fails, a pre-`api_name` list is still the user's list and showing it beats
    showing nothing, exactly as round 11 decided. On the normal path the old
    shape returns None so the row re-fetches once and heals itself.
    """
    row = conn.execute(
        "SELECT json, fetched_at FROM achievements_cache WHERE game_id = ?",
        (game_id,)).fetchone()
    if not row:
        return None
    try:
        age = datetime.now(timezone.utc) - datetime.fromisoformat(row["fetched_at"])
        if age.total_seconds() > max_age_hours * 3600:
            return None
    except (ValueError, TypeError):
        return None
    # A row that is not a snapshot is a MISS, never a crash: one corrupt row used
    # to raise out of here, the poller read that as "Steam is failing", backed
    # off for six minutes and — the loop breaks — never reached the next game.
    # The next `set_cached` overwrites it, so a miss is also how it heals.
    try:
        data = json.loads(row["json"])
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    if joinable and not is_current_shape(data):
        return None
    return data


def progress_by_game(conn: Connection) -> dict[int, dict]:
    """`{game_id: {"unlocked": n, "total": m}}` for every game orbit has a list
    for. No network, no age check — a stale count still beats none.

    The stored unlocks are laid over the cached snapshot, the same merge the
    game page does: a disc copy's snapshot says 0 unlocked and every hand tick
    lives in `achievement_unlocks`, so reading the snapshot alone reported a
    hand-ticked CD game as 0% (`r10-cd-shape`: it gets the percentage
    and the bar like everything else). Corrupt rows are skipped; orbit's own
    row (`game_id` 0) is about the library, not a game, and never appears.
    """
    stored: dict[int, set[str]] = {}
    for row in conn.execute("SELECT game_id, api_name FROM achievement_unlocks"
                            " WHERE game_id != 0"):
        stored.setdefault(row["game_id"], set()).add(row["api_name"])

    out: dict[int, dict] = {}
    for row in conn.execute("SELECT game_id, json FROM achievements_cache"):
        try:
            data = json.loads(row["json"])
            items = data.get("items") or []
            total = len(items) or int(data.get("total") or 0)
        except (ValueError, TypeError, AttributeError):
            continue
        if total <= 0:
            continue
        mine = stored.get(row["game_id"]) or set()
        # A row can be in both places (the poller records every unlocked one),
        # and a stale row can name an achievement the game has since dropped —
        # counting the LIST, not the rows, handles both.
        unlocked = (sum(1 for i in items
                        if i.get("unlocked") or i.get("api_name") in mine)
                    if items else int(data.get("unlocked") or 0))
        out[row["game_id"]] = {"unlocked": min(unlocked, total), "total": total}
    return out


def cached_percentages(conn: Connection) -> dict[int, int]:
    """Unlock percentage per game — the backlog's second 'looks finished?'
    signal. One source with the wall and the cover count: `progress_by_game`."""
    return {gid: round(p["unlocked"] * 100 / p["total"])
            for gid, p in progress_by_game(conn).items()}


# --- the snapshot diff: "which of these are newly unlocked" (pure) ----------

def _unlocked_names(snapshot) -> set[str]:
    return {i.get("api_name") for i in (snapshot or {}).get("items", [])
            if i.get("unlocked") and i.get("api_name")}


def newly_unlocked(previous, current) -> list[str]:
    """The api_names unlocked between two snapshots, in the current snapshot's
    order.

    **No previous snapshot means no events.** The first time orbit sees a game
    it learns the user's entire back-catalogue at once; treating that as
    "just unlocked" would fire a hundred toasts for achievements earned
    years ago. An empty dict counts as no previous snapshot for the same
    reason. An achievement that disappears from the schema is likewise not an
    event — it is the game's list that changed, not the user's progress.
    """
    if not previous:
        return []
    before = _unlocked_names(previous)
    return [i["api_name"] for i in (current or {}).get("items", [])
            if i.get("unlocked") and i.get("api_name")
            and i["api_name"] not in before]


# --- the unlocks table (migration 0025) -------------------------------------

def record_unlocks(conn: Connection, game_id: int, api_names,
                   source: str, times: dict | None = None) -> list[str]:
    """Store unlocks; return only the ones that were actually NEW.

    The return value is what the caller toasts, so idempotency lives here
    rather than in every caller: the poller can run every 90 seconds against a
    running game and only the first sighting of an unlock is ever an event.

    `times` maps an api_name to the unix second it was really unlocked, which
    is what Steam's local cache carries (`AchievementTimes`). Without it the
    row is stamped "now", which dates a 2021 achievement to tonight — fine for
    a hand tick, wrong for a file that knows better.
    """
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    written = []
    for api_name in api_names:
        when = (times or {}).get(api_name)
        try:
            at = (datetime.fromtimestamp(int(when), timezone.utc)
                  .isoformat(timespec="seconds")) if when else stamp
        except (OSError, OverflowError, ValueError):
            at = stamp                     # a nonsense timestamp is not a crash
        cur = conn.execute(
            "INSERT OR IGNORE INTO achievement_unlocks"
            " (game_id, api_name, source, unlocked_at) VALUES (?, ?, ?, ?)",
            (game_id, api_name, source, at))
        if cur.rowcount == 1:
            written.append(api_name)
    conn.commit()
    return written


def unlocks_for(conn: Connection, game_id: int) -> dict:
    return {r["api_name"]: {"source": r["source"],
                            "unlocked_at": r["unlocked_at"]}
            for r in conn.execute(
                "SELECT api_name, source, unlocked_at FROM achievement_unlocks"
                " WHERE game_id = ?", (game_id,))}


def forget_unlock(conn: Connection, game_id: int, api_name: str) -> bool:
    """Untick a manual unlock. Returns True when a row was removed."""
    cur = conn.execute(
        "DELETE FROM achievement_unlocks WHERE game_id = ? AND api_name = ?",
        (game_id, api_name))
    conn.commit()
    return cur.rowcount == 1


# --- icons on disk ----------------------------------------------------------

_ICON_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif")


def _icon_rel(game_id: int, api_name: str, url: str) -> str:
    """Where one achievement picture lives, relative to the media dir.

    Named by the PICTURE, not just the achievement: Steam gives each one a
    colour image (unlocked) and a grey one (locked), and both used to want
    `<api_name>.jpg` — so once the grey one was on disk the colour one was
    "already there" and the tile stayed grey after the unlock. A short hash of
    the URL tells them apart, deterministically, so `localise_icons` can find a
    file without asking anyone."""
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", api_name or "")[:60] or "icon"
    ext = pathlib.PurePosixPath(urllib.parse.urlparse(url).path).suffix.lower()
    if ext not in _ICON_EXTS:
        ext = ".jpg"
    tag = hashlib.sha1(url.encode("utf-8")).hexdigest()[:8]
    return f"achievements/{int(game_id)}/{safe}-{tag}{ext}"


def cache_icon(media_dir, game_id: int, api_name: str, url: str, *,
               opener=_default_opener) -> str | None:
    """Save an achievement icon under `media/achievements/<game_id>/`.

    This is the whole point for CD games: once the list has been fetched
    ONCE, the names, descriptions and pictures live on the local disk and the
    checklist works with the network unplugged. Reuses a file it already has
    (the same rule as media_cache — that is what makes a re-fetch cheap), and
    writes through app.atomic so two threads can't collide on a temp name.
    Only a PICTURE is kept or reused: an empty file or a page saved from a 200
    is fetched again, never trusted. Returns a path relative to the media dir,
    or None if it couldn't.
    """
    if not url:
        return None
    rel = _icon_rel(game_id, api_name, url)
    dest = pathlib.Path(media_dir) / rel
    if is_picture_file(dest):
        return rel
    try:
        data = opener(url).read()
        if not looks_like_image(data):
            return None
        dest.parent.mkdir(parents=True, exist_ok=True)
        atomic.write_bytes(dest, data)
    except Exception:
        return None
    return rel


def localise_icons(media_dir, game_id: int, data: dict) -> tuple[dict, list]:
    """A copy of a snapshot with each icon pointing at the file on disk, where
    there is one — `/media/achievements/<id>/…`, which the server already
    serves — and the link it came with where there is not.

    Returns `(copy, missing)`: `missing` is every `(api_name, url)` still to
    fetch. It only STATS files: it is what every request does, so it may never
    wait on a network (a 600-icon game would hang the page for a minute). The
    stored snapshot keeps the original links — they are the source of truth, and
    a file the user deleted can be fetched again."""
    out = dict(data)
    missing: list[tuple[str, str]] = []
    if "items" in data:
        items = []
        for item in data.get("items") or []:
            item = dict(item)
            url = item.get("icon") or ""
            if url.startswith(("http://", "https://")):
                rel = _icon_rel(game_id, item.get("api_name") or "", url)
                if is_picture_file(pathlib.Path(media_dir) / rel):
                    item["icon"] = f"/media/{rel}"
                else:
                    missing.append((item.get("api_name") or "", url))
            items.append(item)
        out["items"] = items
    return out, missing


def cache_icons(media_dir, game_id: int, pairs, *, opener=_default_opener,
                budget: float = 60.0, clock=time.monotonic,
                patience: int = 3) -> int:
    """Fetch the pictures in `pairs` ([(api_name, url)]) that are not on disk.
    Returns how many it saved.

    Bounded twice, because this runs on a background thread that has other
    work: it stops after `budget` seconds (a hung CDN must not hold the thread
    for 600 x its timeout), and after `patience` misses in a row, which is what
    "the network is unplugged" looks like. The rest is picked up next time."""
    deadline = clock() + budget
    saved = misses = 0
    for api_name, url in pairs:
        if clock() >= deadline:
            break
        if is_picture_file(pathlib.Path(media_dir) / _icon_rel(game_id, api_name, url)):
            continue
        if cache_icon(media_dir, game_id, api_name, url, opener=opener):
            saved += 1
            misses = 0
        else:
            misses += 1
            if misses >= patience:
                break
    return saved


def set_cached(conn: Connection, game_id: int, data: dict) -> None:
    conn.execute(
        "INSERT INTO achievements_cache (game_id, json, fetched_at) VALUES (?, ?, ?) "
        "ON CONFLICT(game_id) DO UPDATE SET json = excluded.json, "
        "fetched_at = excluded.fetched_at",
        (game_id, json.dumps(data),
         datetime.now(timezone.utc).isoformat(timespec="seconds")))
    conn.commit()
