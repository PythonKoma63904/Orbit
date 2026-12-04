"""The desktop wallpaper, changing by itself (r25-wp-rotation) and following the
game being played (r25-wp-nowplaying). Both switches live in `settings.wallpaper`
and both are OFF by default — the second was explicitly required to be a
toggle that defaults to off.

**Rotation.** Every `every_mins` a different game goes up on each screen, from
the most played, the favourites or one of the user's own collections. Only while
orbit runs (it sits in the tray); close orbit and the last pair stays up.
orbit drives it itself, not Windows' slideshow, because only orbit can pick a
different game per screen and skip a picture that would be a blur on THAT
screen (`wallpaper.BLURRY_AT`, judged from the core's own enlargement).

**Following play.** When a game orbit tracks has really been running for
HANDOFF_SECS — the watcher's own launcher hand-off window, so a Riot/Ubisoft/EA
stub that lives a few seconds never flashes its art — its banner spreads across
every screen as one picture with the logo on the main screen.

**How the two sit together.** While a followed game is being played, rotation
waits. When the game quits, the picture stays: with rotation off, until
something else is played; with rotation on, for one full interval, then rotation
carries on.

**The user's own wallpaper.** The last picture on each screen that orbit did
NOT put up by itself is remembered on disk (`<data>/wallpapers/auto.json`,
never in a backup — monitor ids and file paths are this PC's). Switching both
off puts it back on every screen that still shows orbit's automatic picture;
a screen the user has changed since is theirs, and is left alone. A picture
the user puts up while rotation runs is noticed and kept for a full interval
before rotation moves on.

The desktop is reached through a callable (the server's
`app.config["WALLPAPER_DESKTOP"]`), so a screenshot server's FakeDesktop
replaces it; the clock is injected; `tick()` is public so tests drive it
without the thread. Details: docs/web-ui.md (Wallpaper section).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app import atomic, config, db, wallpaper
from app.playtime.watcher import HANDOFF_MAX_SECS

logger = logging.getLogger(__name__)

TICK_SECS = 10                 # how often the thread looks
HANDOFF_SECS = HANDOFF_MAX_SECS
EVERY_CHOICES = (10, 30, 60, 1440)
SOURCES = ("most_played", "favorites", "collection")
MOST_PLAYED_POOL = 30          # "your most played" = the top this many
RETRY_MINS = 2                 # after Windows refused, try again this much later
FOLLOW_TRIES = 3               # a game Windows keeps refusing is left after this
STATE_FILE = "auto.json"       # in <data>/wallpapers — this PC's, never backed up
KEPT = "kept"                  # <data>/wallpapers/kept: originals orbit made


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(t: datetime) -> str:
    return t.isoformat(timespec="seconds")


def _parse(text) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(text))
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _same(a, b) -> bool:
    if not a or not b:
        return False
    return (os.path.normcase(os.path.normpath(str(a)))
            == os.path.normcase(os.path.normpath(str(b))))


# ------------------------------------------------------------------ pure --

def settings_of(settings: dict) -> dict:
    """`settings.wallpaper`, every value of the right kind — a hand-edited
    typo reads as the default rather than ending the thread."""
    w = settings.get("wallpaper")
    w = w if isinstance(w, dict) else {}
    every = w.get("every_mins")
    cid = w.get("collection_id")
    return {
        "rotate": w.get("rotate") is True,
        "every_mins": every if every in EVERY_CHOICES else 30,
        "source": w.get("source") if w.get("source") in SOURCES else "most_played",
        "collection_id": cid if isinstance(cid, int) and not isinstance(cid, bool)
        else 0,
        "follow_play": w.get("follow_play") is True,
    }


def due(changed_at: datetime | None, now: datetime, every_mins: int) -> bool:
    return changed_at is None or now - changed_at >= timedelta(minutes=every_mins)


def pick(screens: list[dict], candidates: list[dict], shown: dict,
         on_screen: dict) -> dict:
    """`{screen id: game id}` for the next rotation.

    `candidates` are `{id, w, h}` (the picture's size) in the user's order of
    preference; `shown` is `{game id: round it was last up}`; `on_screen` is
    `{screen id: game id}` as orbit last left them. Each screen gets the game
    shown least recently (never-shown first, then that order) that is not
    already on another screen this round, is not the one this screen just
    showed, and would not be a blur on THIS screen. The screen with the most
    pixels picks first — it is the choosiest. A screen nothing qualifies for
    is left out (it keeps what it shows)."""
    out: dict = {}
    order = {c["id"]: n for n, c in enumerate(candidates)}
    for s in sorted(screens, key=lambda s: -s["w"] * s["h"]):
        best = None
        for c in candidates:
            if c["id"] in out.values() or c["id"] == on_screen.get(s["id"]):
                continue
            up = wallpaper.plan([s], c["w"], c["h"], s["id"])[0]["upscale"]
            if up > wallpaper.BLURRY_AT:
                continue
            rank = (shown.get(c["id"], -1), order[c["id"]])
            if best is None or rank < best[0]:
                best = (rank, c["id"])
        if best is not None:
            out[s["id"]] = best[1]
    return out


def follow_target(watcher) -> int | None:
    """The game being REALLY played — seen for at least HANDOFF_SECS, which a
    launcher stub never is — or None."""
    for gid in watcher.active_game_ids() or []:
        secs = watcher.session_secs(gid)
        if secs is not None and secs >= HANDOFF_SECS:
            return gid
    return None


# ---------------------------------------------------------------- worker --

class WallpaperAuto:
    def __init__(self, base: Path, db_path: Path, desktop, watcher,
                 settings_loader=None, now=_utc_now):
        self._base = Path(base)
        self._db_path = db_path
        self._desktop = desktop               # a callable: the desktop to use
        self._watcher = watcher
        self._load = settings_loader or (lambda: config.load_settings(self._base))
        self._now = now
        self._lock = threading.RLock()
        self._state: dict | None = None
        self._followed = None                 # (game id, session start) done
        self._follow_fails = 0
        self._playing = False                 # a followed game is being played
        self._retry_at: datetime | None = None
        self._note = ""                       # the last problem, in plain words
        self._sizes: dict = {}                # (path, mtime) -> (w, h)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # -- state on disk ------------------------------------------------------

    @property
    def _folder(self) -> Path:
        return self._base / wallpaper.FOLDER

    def _st(self) -> dict:
        if self._state is None:
            try:
                raw = json.loads((self._folder / STATE_FILE).read_text("utf-8"))
            except (OSError, ValueError):
                raw = {}
            raw = raw if isinstance(raw, dict) else {}
            self._state = {
                "original": dict(raw.get("original") or {}),
                "auto": dict(raw.get("auto") or {}),
                "changed_at": raw.get("changed_at"),
                "shown": {int(k): v for k, v in (raw.get("shown") or {}).items()
                          if str(k).isdigit()},
                "round": int(raw.get("round") or 0)}
        return self._state

    def _save(self) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        st = self._st()
        atomic.write_text(self._folder / STATE_FILE, json.dumps(
            {**st, "shown": {str(k): v for k, v in st["shown"].items()}},
            indent=1))

    def status_state(self) -> dict:
        with self._lock:
            return json.loads(json.dumps(self._st()))

    # -- the tick -----------------------------------------------------------

    def tick(self) -> None:
        with self._lock:
            cfg = settings_of(self._load())
            now = self._now()
            if not (cfg["rotate"] or cfg["follow_play"]):
                self._playing = False
                self._followed = None
                if self._st()["auto"]:
                    self._put_back(now)
                return
            if cfg["follow_play"]:
                gid = follow_target(self._watcher)
                if gid is not None:
                    self._playing = True
                    self._follow(gid, now)
                    return                        # rotation waits during play
            if self._playing:
                # the game quit: its picture stays a full interval from here
                self._playing = False
                self._st()["changed_at"] = _iso(now)
                self._save()
            if (cfg["rotate"] and due(_parse(self._st()["changed_at"]), now,
                                      cfg["every_mins"])
                    and (self._retry_at is None or now >= self._retry_at)):
                self._rotate(cfg, now, forced=False)

    def rotate_now(self) -> dict:
        """The "Next picture now" button: a rotation without the wait."""
        with self._lock:
            cfg = settings_of(self._load())
            if not cfg["rotate"]:
                raise wallpaper.WallpaperError(
                    "Turn on \"Change my wallpaper by itself\" first.")
            self._rotate(cfg, self._now(), forced=True)
            if self._note:
                raise wallpaper.WallpaperError(self._note)
            return self.status()

    # -- following the game -------------------------------------------------

    def _follow(self, gid: int, now: datetime) -> None:
        started = getattr(self._watcher, "session_started_at", lambda g: None)(gid)
        key = (gid, str(started))
        if key == self._followed:
            return
        if self._retry_at is not None and now < self._retry_at:
            return
        game, src = self._game_and_art(gid)
        if src is None:
            title = game["title"] if game else "This game"
            self._note = (f"{title} has no picture on this PC yet, so your "
                          "wallpaper stayed as it was.")
            self._followed = key                 # an answer, not a failure
            return
        logo = self._local(game.get("logo_path"))
        desktop = self._desktop()
        try:
            self._remember_users_own(desktop, [s["id"] for s in desktop.screens()])
            res = wallpaper.apply(desktop, self._base, gid, src, "span",
                                  logo=logo)
        except Exception as exc:
            self._follow_fails += 1
            self._note = str(exc)
            self._retry_at = now + timedelta(minutes=RETRY_MINS)
            if self._follow_fails >= FOLLOW_TRIES:
                logger.warning("wallpaper: gave up following game %s", gid)
                self._followed = key
            return
        self._follow_fails = 0
        self._retry_at = None
        self._note = ""
        self._followed = key
        self._took(res, {st["id"]: gid for st in res["set"]},
                   {gid: game["title"]})
        self._save()

    # -- rotating -------------------------------------------------------------

    def _rotate(self, cfg: dict, now: datetime, forced: bool) -> None:
        st = self._st()
        desktop = self._desktop()
        try:
            screens = desktop.screens()
            mine = [sid for sid, a in st["auto"].items()
                    if not _same(desktop.current(sid), a.get("path"))]
        except Exception as exc:
            # a failed read is not an answer: nothing is changed or recorded
            logger.warning("wallpaper: reading the screens failed: %s", exc)
            self._note = "orbit couldn't ask Windows about your screens."
            self._retry_at = now + timedelta(minutes=RETRY_MINS)
            return
        if mine:
            # the user put up a picture: it is theirs now, and it stays a full
            # interval from the moment orbit noticed it
            for sid in mine:
                st["auto"].pop(sid, None)
            if not forced:
                st["changed_at"] = _iso(now)
                self._save()
                return
        cands, titles, arts = self._candidates(cfg)
        on_screen = {sid: a.get("game") for sid, a in st["auto"].items()}
        plan = pick(screens, cands, st["shown"], on_screen)
        if not plan:
            self._note = self._nothing_to_show(cfg, cands)
            st["changed_at"] = _iso(now)          # an answer: ask again later
            self._save()
            return
        failed = None
        st["round"] += 1
        for sid, gid in plan.items():
            try:
                self._remember_users_own(desktop, [sid])
                res = wallpaper.apply(desktop, self._base, gid, arts[gid], sid)
            except Exception as exc:
                failed = str(exc) if isinstance(exc, wallpaper.WallpaperError)                     else "Windows didn't accept the new wallpaper."
                continue
            self._took(res, {sid: gid}, titles)
            st["shown"][gid] = st["round"]
        keep = {c["id"] for c in cands}
        st["shown"] = {g: r for g, r in st["shown"].items() if g in keep}
        if failed:
            # not remembered as done: the interval is not restarted
            self._note = failed
            self._retry_at = now + timedelta(minutes=RETRY_MINS)
        else:
            self._note = ""
            self._retry_at = None
            st["changed_at"] = _iso(now)
        self._save()

    def _nothing_to_show(self, cfg: dict, cands: list) -> str:
        where = {"most_played": "your most played games",
                 "favorites": "your favorites",
                 "collection": "that collection"}[cfg["source"]]
        if not cands:
            return f"There's nothing in {where} with a picture to show yet."
        return (f"None of {where} has a picture sharp enough for your screens, "
                "so your wallpaper stayed as it was.")

    def _candidates(self, cfg: dict):
        """([{id, w, h}] in the user's order, {id: title}, {id: picture path})."""
        from app.db import collections_repo, games_repo
        settings = self._load()
        conn = db.connect(self._db_path)
        try:
            if cfg["source"] == "favorites":
                games = [dict(r) for r in conn.execute(
                    "SELECT * FROM games WHERE hidden = 0 AND favorite = 1")]
            elif cfg["source"] == "collection":
                games = (collections_repo.games_in_user_collection(
                    conn, cfg["collection_id"]) if cfg["collection_id"] else [])
            else:
                games = [g for g in games_repo.list_games(conn)
                         if games_repo.effective_playtime(g) > 0]
        finally:
            conn.close()
        games.sort(key=lambda g: (-games_repo.effective_playtime(g),
                                  (g.get("title") or "").lower()))
        if cfg["source"] == "most_played":
            games = games[:MOST_PLAYED_POOL]
        cands, titles, arts = [], {}, {}
        media = self._base / "media"
        for g in games:
            src = wallpaper.art_for(g, settings, media)
            size = self._size(src) if src else None
            if size:
                cands.append({"id": g["id"], "w": size[0], "h": size[1]})
                titles[g["id"]] = g.get("title") or ""
                arts[g["id"]] = src
        return cands, titles, arts

    def _size(self, src: Path):
        try:
            key = (str(src), src.stat().st_mtime_ns)
        except OSError:
            return None
        if key not in self._sizes:
            try:
                self._sizes[key] = wallpaper.art_size(src)
            except wallpaper.WallpaperError:
                return None
        return self._sizes[key]

    # -- what went up, and putting the user's own back ------------------------

    def _remember_users_own(self, desktop, sids) -> None:
        """BEFORE anything is set: whatever a screen shows that orbit did NOT
        put there by itself is the user's own wallpaper — what switching off puts
        back. Before, not after: `apply` prunes old finished files as it goes,
        and an original orbit made itself (the Set-as-wallpaper button) would
        be deleted before it could be kept."""
        st = self._st()
        for sid in sids:
            now_up = desktop.current(sid)
            if not _same(now_up, st["auto"].get(sid, {}).get("path")):
                st["original"][sid] = self._keep(sid, now_up)

    def _took(self, res: dict, games: dict, titles: dict) -> None:
        """Record what `apply` just put up, as Windows now reports it."""
        st = self._st()
        desktop = self._desktop()
        for s in res["set"]:
            sid = s["id"]
            try:
                now_up = desktop.current(sid)
            except Exception:
                now_up = ""
            gid = games.get(sid)
            st["auto"][sid] = {"path": now_up, "game": gid, "name": s["name"],
                               "title": titles.get(gid, "")}

    def _keep(self, sid: str, path: str) -> str:
        """An original that orbit itself made (the Set-as-wallpaper button)
        lives in <data>/wallpapers, which keeps only the newest few files; a
        copy in `kept/` is out of the prune's reach."""
        if not path:
            return ""
        p = Path(path)
        try:
            p.resolve().relative_to(self._folder.resolve())
        except (OSError, ValueError):
            return path                         # the user's own file, wherever it is
        if p.parent.name == KEPT:
            return path
        prefix = hashlib.sha1(sid.encode()).hexdigest()[:10]
        dest = self._folder / KEPT / f"{prefix}-{p.name}"
        # this screen's older kept original is replaced (it is not on screen:
        # if it were, `path` would be it and we'd have returned above)
        for old in (self._folder / KEPT).glob(f"{prefix}-*"):
            if old != dest:
                try:
                    old.unlink()
                except OSError:
                    pass
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dest)
            return str(dest)
        except OSError:
            return path

    def _put_back(self, now: datetime) -> None:
        if self._retry_at is not None and now < self._retry_at:
            return
        st = self._st()
        desktop = self._desktop()
        try:
            back = {sid: st["original"].get(sid, "")
                    for sid, a in st["auto"].items()
                    if _same(desktop.current(sid), a.get("path"))}
            wallpaper.restore(desktop, {k: v for k, v in back.items() if v})
        except Exception as exc:
            logger.warning("wallpaper: putting the user's own back failed: %s", exc)
            self._note = "orbit couldn't put your own wallpaper back yet."
            self._retry_at = now + timedelta(minutes=RETRY_MINS)
            return
        st["auto"], st["original"] = {}, {}
        st["changed_at"] = None
        self._retry_at = None
        self._note = ""
        self._save()
        # kept/ is NOT emptied here: the files just put back are on screen,
        # and Windows reads them again at the next sign-in

    # -- what the Settings page shows -----------------------------------------

    def status(self) -> dict:
        with self._lock:
            cfg = settings_of(self._load())
            st = self._st()
            changed = _parse(st["changed_at"])
            next_at = None
            if cfg["rotate"] and not self._playing:
                nxt = (changed + timedelta(minutes=cfg["every_mins"])
                       if changed else self._now())
                next_at = _iso(nxt)
            return {"rotate": cfg["rotate"], "follow_play": cfg["follow_play"],
                    "playing": self._playing, "next_at": next_at,
                    "showing": [{"screen": a.get("name") or "", "title":
                                 a.get("title") or "", "game_id": a.get("game")}
                                for a in st["auto"].values()],
                    "note": self._note}

    def _game_and_art(self, gid: int):
        from app.db import games_repo
        conn = db.connect(self._db_path)
        try:
            game = games_repo.get_game(conn, gid)
        finally:
            conn.close()
        if game is None:
            return None, None
        return game, wallpaper.art_for(game, self._load(), self._base / "media")

    def _local(self, rel) -> Path | None:
        """A media/ file by its relative path, or None (remote or missing)."""
        rel = str(rel or "").strip()
        if not rel or rel.lower().startswith(("http://", "https://")):
            return None
        root = (self._base / "media").resolve()
        try:
            p = (root / rel.replace("\\", "/").lstrip("/")).resolve()
            p.relative_to(root)
        except (OSError, ValueError):
            return None
        return p if p.is_file() else None

    # -- the thread -------------------------------------------------------------

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="wallpaper-auto")
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.wait(TICK_SECS):
            try:
                self.tick()
            except Exception:
                logger.exception("wallpaper: the tick hit a snag")

    def stop(self) -> None:
        """Closing orbit leaves the last pictures up — nothing is put back."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10)
            self._thread = None
