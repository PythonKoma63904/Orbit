"""Find a game's save folder automatically (digging through the folders by
hand every time is a hassle).

PCGamingWiki pages carry `{{Game data/saves|Windows|...}}` templates in
wikitext. We fetch the page's wikitext once (cached), pull the Windows save
rows, expand the path placeholders ({{p|appdata}}, {{p|game}}, {{p|uid}}…)
against this machine, glob the wildcards and return only folders that
actually exist. Pure parsing/expansion is unit-tested; the fetch is
injected. Fail-soft: anything wrong → [].
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

API = "https://www.pcgamingwiki.com/w/api.php"
CACHE_TTL = 24 * 3600
_CACHE: dict = {}


def reset_cache() -> None:
    _CACHE.clear()


def _get_json(url: str, timeout: int = 10) -> dict:
    req = Request(url, headers={"User-Agent": "orbit/1.0"})
    with urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return json.loads(resp.read().decode("utf-8"))


def parse_save_templates(wikitext: str) -> list[str]:
    """The raw Windows rows out of {{Game data/saves|Windows|<path>}}.
    Line-wise with a greedy tail so nested {{p|...}} templates inside the
    path survive (a lazy match would stop at the inner template's `}}`)."""
    out = []
    for line in (wikitext or "").splitlines():
        m = re.search(r"\{\{Game data/saves\|Windows\|(.*)\}\}\s*$",
                      line.strip(), re.IGNORECASE)
        if m and m.group(1).strip():
            out.append(m.group(1).strip())
    return out


def expand_path(raw: str, *, install_dir: str | None = None,
                steam_root: str | None = None) -> str | None:
    """One PCGW path row -> a Windows path string with placeholders filled
    in ({{p|...}} / {{P|...}}); unknown placeholders and per-user ids become
    ``*`` globs. None when the row isn't a Windows path at all."""
    s = (raw or "").strip()
    if not s:
        return None
    home = str(Path.home())
    repl = {
        "userprofile": home,
        "userprofile\\documents": str(Path.home() / "Documents"),
        "userprofile\\appdata\\locallow": str(
            Path.home() / "AppData" / "LocalLow"),
        "appdata": os.environ.get("APPDATA", home + r"\AppData\Roaming"),
        "localappdata": os.environ.get(
            "LOCALAPPDATA", home + r"\AppData\Local"),
        "programdata": os.environ.get("PROGRAMDATA", r"C:\ProgramData"),
        "public": os.environ.get("PUBLIC", r"C:\Users\Public"),
        "game": install_dir or "",
        "steam": steam_root or "",
        "uid": "*", "steamid": "*", "userid": "*",
    }

    def sub(m):
        key = m.group(1).strip().lower()
        return repl.get(key, "*")

    s = re.sub(r"\{\{[pP]\|([^}]+)\}\}", sub, s)
    s = re.sub(r"\{\{[^}]*\}\}", "*", s)      # any other template -> wildcard
    s = s.replace("<code>", "").replace("</code>", "").strip()
    if not s or ("\\" not in s and "/" not in s):
        return None
    if s.startswith("*"):                     # placeholder we couldn't root
        return None
    return s


def existing_dirs(pattern: str, limit: int = 6) -> list[str]:
    """Expand one path (may contain * wildcards) to existing directories."""
    try:
        p = Path(pattern)
        if "*" not in pattern:
            return [str(p)] if p.is_dir() else []
        # glob relative to the first fixed anchor
        parts = p.parts
        for i, part in enumerate(parts):
            if "*" in part:
                root = Path(*parts[:i]) if i else Path(".")
                rel = str(Path(*parts[i:]))
                return [str(d) for d in root.glob(rel) if d.is_dir()][:limit]
        return []
    except Exception:
        return []


def candidates(*, page: str, install_dir: str | None = None,
               steam_root: str | None = None, get=None,
               now=time.time) -> list[str]:
    """Existing save-folder candidates for a PCGW page name. Cached."""
    if not page:
        return []
    hit = _CACHE.get(page)
    t = now()
    if hit and (t - hit["at"]) < CACHE_TTL:
        wikitext = hit["text"]
    else:
        fetch = get or _get_json
        try:
            data = fetch(f"{API}?action=parse&page={quote(page)}"
                         "&prop=wikitext&format=json")
            wikitext = (((data or {}).get("parse") or {})
                        .get("wikitext") or {}).get("*", "")
        except Exception:
            logger.exception("PCGW wikitext fetch failed for %s", page)
            return []
        _CACHE[page] = {"at": t, "text": wikitext}
    out: list[str] = []
    for row in parse_save_templates(wikitext):
        expanded = expand_path(row, install_dir=install_dir,
                               steam_root=steam_root)
        if not expanded:
            continue
        for d in existing_dirs(expanded):
            if d not in out:
                out.append(d)
    return out[:6]
