"""A renamed game folder is the same game, when the user says so.

Games found in the user's own linked folders are keyed by their folder path
(`scanner.scan_root`: provider = the linked folder's id, provider_game_id = the
game folder's normalised path). Renaming `D:\\Games\\Some Game` therefore
looked like a brand-new game, and the old entry — playtime, sessions, tags,
the heart, notes, art, achievement ticks, save backups — went grey as "not
installed".

Three pieces:

* `pair_moves` (pure) decides which new folder is PROBABLY which vanished
  game. Conservative: the exe file name must match, a generic exe name
  (`Game.exe` — every RPG Maker game) also needs the titles to agree with no
  differing number (a sequel is not a rename), and a move into ANOTHER linked
  folder needs the titles to agree too. Only `folder-*` games take part —
  never a launcher game, whose path is the launcher's to report.
* `move_game` re-points the OLD row at the new folder in one transaction. The
  id stays, so everything filed under it stays attached and nothing is copied,
  duplicated or re-numbered. The new path is pinned like a Re-link (it is the user's
  decision), and paths that pointed INSIDE the old folder (an exe the user chose, a
  save folder, a play action, a sidekick) follow it.
* `leave_notices` is how an automatic scan, which opens no pop-up, still asks:
  one notice per pair, which opens the question when clicked.
"""
from __future__ import annotations

import difflib
import json
import ntpath
import os
import re
import sqlite3
from datetime import datetime, timezone
from sqlite3 import Connection

from app import notices
from app.db import games_repo
from app.scanner import clean_title, normalize_path

NOTICE_KIND = "moved"

# Exe names that say nothing about WHICH game they start. Every RPG Maker game
# ships Game.exe; NW.js games ship nw.exe.
GENERIC_EXES = frozenset({
    "game", "start", "launch", "launcher", "play", "run", "main", "app", "nw",
    "player", "client", "setup", "gamelauncher",
})
SAME_TITLE = 0.75      # a generic exe, or a move between linked folders
ANY_TITLE = 0.5        # a game's own exe moving between linked folders


class MoveRefused(ValueError):
    """The move can't be made; the message is for the user."""


def _key(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def _numbers(s) -> set[str]:
    return set(re.findall(r"\d+", str(s or "")))


def _exe(path) -> str:
    return ntpath.basename(str(path or "")).lower()


def _title_match(cand: dict, game: dict) -> float:
    """How alike the names are, 0..1, against the user's title AND the old folder's
    own cleaned name, because the user's title may be the one Fix match chose."""
    new = _key(cand.get("title"))
    olds = (game.get("title"),
            clean_title(ntpath.basename(str(game.get("install_dir") or ""))))

    def alike(old: str) -> float:
        r = difflib.SequenceMatcher(None, new, old).ratio()
        # "Rakuen" -> "Rakuen Deluxe": one name whole inside the other
        if min(len(new), len(old)) >= 4 and (new in old or old in new):
            r = max(r, SAME_TITLE)
        return r
    return max((alike(_key(o)) for o in olds if _key(o)), default=0.0)


def _score(cand: dict, game: dict) -> float | None:
    """None when the pair is not likely enough to ask about; otherwise a score
    (higher = more likely) used to settle who gets an old game when two new
    folders both look like it."""
    exe = _exe(cand.get("exe_path"))
    if not exe or exe != _exe(game.get("exe_path")):
        return None
    t = _title_match(cand, game)
    same_root = cand.get("provider") == game.get("provider")
    if exe.removesuffix(".exe") in GENERIC_EXES:
        if t < SAME_TITLE or _numbers(cand.get("title")) != _numbers(game.get("title")):
            return None
    elif not same_root and t < ANY_TITLE:
        return None
    return t + (1.0 if same_root else 0.0)


def pair_moves(candidates, gone) -> dict[str, int]:
    """{candidate provider_game_id: id of the vanished game it probably is}.

    Each old game is offered for at most one new folder and each new folder
    for at most one old game; the best-scoring pairs claim first."""
    scored = []
    for c in candidates:
        for g in gone:
            s = _score(c, g)
            if s is not None:
                scored.append((s, c["provider_game_id"], g["id"]))
    pairs: dict[str, int] = {}
    taken: set[int] = set()
    for _, pgid, gid in sorted(scored, key=lambda x: -x[0]):
        if pgid not in pairs and gid not in taken:
            pairs[pgid] = gid
            taken.add(gid)
    return pairs


def gone_folder_games(conn: Connection, *, is_dir=os.path.isdir) -> list[dict]:
    """The user's folder games whose folder is no longer on the disk."""
    rows = conn.execute(
        "SELECT id, provider, title, install_dir, exe_path, cover_path,"
        f" {games_repo.PLAYTIME_SQL} FROM games"
        " WHERE provider LIKE 'folder-%' AND install_dir IS NOT NULL"
        " AND install_dir != ''").fetchall()
    return [dict(r) for r in rows if not is_dir(r["install_dir"])]


def offer(conn: Connection, candidates: list[dict], *,
          is_dir=os.path.isdir) -> None:
    """Mark each new-folder candidate that is probably a vanished game with
    `same_as` — what the question shows about the old entry."""
    if not candidates:
        return
    gone = gone_folder_games(conn, is_dir=is_dir)
    if not gone:
        return
    by_id = {g["id"]: g for g in gone}
    pairs = pair_moves(candidates, gone)
    for c in candidates:
        g = by_id.get(pairs.get(c["provider_game_id"]))
        if g:
            c["same_as"] = {
                "id": g["id"], "title": g["title"], "cover_path": g["cover_path"],
                "install_dir": g["install_dir"],
                "playtime_secs": games_repo.effective_playtime(g)}


def carried(path, old_dir: str, new_dir: str):
    """`path` moved along with its folder: anything inside `old_dir` is the
    same thing inside `new_dir`; anything else is left exactly as it was."""
    if not path or not old_dir or "://" in str(path):
        return path
    # normcase only folds case and slashes, so `full` and `p` line up
    # character for character and the tail keeps the user's own spelling
    full = os.path.abspath(str(path))
    p, old = os.path.normcase(full), normalize_path(old_dir).rstrip("\\/")
    if p == old:
        return new_dir
    if p.startswith(old + os.sep):
        return new_dir.rstrip("\\/") + os.sep + full[len(old) + 1:]
    return path


def _carried_json(raw, old_dir, new_dir) -> str | None:
    """play_actions / sidekicks: a JSON list of {target, …}."""
    try:
        items = json.loads(raw or "[]")
    except ValueError:
        return raw
    if not isinstance(items, list):
        return raw
    for it in items:
        if isinstance(it, dict) and not it.get("is_uri"):
            it["target"] = carried(it.get("target"), old_dir, new_dir)
    return json.dumps(items)


def move_game(conn: Connection, game_id: int, cand: dict, *,
              is_file=os.path.isfile) -> dict:
    """Re-point folder game `game_id` at the new folder `cand` (a scan
    candidate: provider, provider_game_id, install_dir, exe_path). One
    transaction; raises MoveRefused (nothing changed) when it can't be done."""
    game = games_repo.get_game(conn, game_id)
    if game is None:
        raise MoveRefused("That game isn't in your library any more.")
    if not str(game.get("provider") or "").startswith("folder-"):
        raise MoveRefused("Only games from your own folders can be moved.")
    old_dir, new_dir = game.get("install_dir") or "", cand["install_dir"]
    exe = cand["exe_path"]
    if "exe_path" in games_repo.locked_set(conn, game_id):
        chosen = carried(game.get("exe_path"), old_dir, new_dir)
        if chosen and chosen != game.get("exe_path") and is_file(chosen):
            exe = chosen               # the exe the user picked, in its new place
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    locks = sorted(games_repo.locked_set(conn, game_id) | games_repo.PATH_LOCKS)
    try:
        conn.execute(
            "UPDATE games SET provider = ?, provider_game_id = ?, install_dir = ?,"
            " exe_path = ?, installed = 1, install_size_bytes = NULL,"
            " play_actions = ?, sidekicks = ?, user_locked = ?, updated_at = ?"
            " WHERE id = ?",
            (cand["provider"], cand["provider_game_id"], new_dir, exe,
             _carried_json(game.get("play_actions"), old_dir, new_dir),
             _carried_json(game.get("sidekicks"), old_dir, new_dir),
             json.dumps(locks), now, game_id))
        row = conn.execute("SELECT save_path FROM save_backups WHERE game_id = ?",
                           (game_id,)).fetchone()
        if row:
            conn.execute("UPDATE save_backups SET save_path = ? WHERE game_id = ?",
                         (carried(row["save_path"], old_dir, new_dir), game_id))
        conn.execute("UPDATE notices SET seen_at = ? WHERE kind = ? AND seen_at IS"
                     " NULL AND substr(ref, 1, instr(ref, '>') - 1) = ?",
                     (now, NOTICE_KIND, str(game_id)))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        raise MoveRefused("That folder is already in your library as its own "
                          "game.") from None
    except Exception:
        conn.rollback()
        raise
    return games_repo.get_game(conn, game_id)


def settle(conn: Connection, provider_game_id: str) -> None:
    """The user answered about this folder another way (added it as a new game):
    its question is no longer waiting in the bell."""
    # compared, not LIKE'd: a folder name is full of `_`, which LIKE reads as
    # "any character"
    conn.execute("UPDATE notices SET seen_at = ? WHERE kind = ? AND seen_at IS"
                 " NULL AND substr(ref, instr(ref, '>') + 1) = ?",
                 (datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  NOTICE_KIND, provider_game_id))
    conn.commit()


def leave_notices(conn: Connection, candidates: list[dict]) -> int:
    """One notice per offered pair — once ever (UNIQUE(kind, ref)), so an
    automatic scan every few hours asks once, not every cycle."""
    n = 0
    for c in candidates:
        same = c.get("same_as")
        if not same:
            continue
        folder = ntpath.basename(str(c.get("install_dir") or "").rstrip("\\/"))
        n += notices.add(
            conn, NOTICE_KIND, f"{same['id']}>{c['provider_game_id']}",
            title=f"{same['title']} — renamed folder?",
            body=f"orbit found a new folder, {folder}. Click to check whether "
                 "it's the same game.",
            image=_media(same.get("cover_path")))
    return n


def _media(path):
    """A notice's image is painted as-is (`<img src>`), so a cover stored as
    `covers/12.jpg` is handed over as the URL the media route serves."""
    if not path:
        return None
    s = str(path)
    return s if s.startswith("http") else "/media/" + s.lstrip("/")
