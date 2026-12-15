"""Battle.net (Blizzard) installed-game detection.

Blizzard has no per-game registry like GOG; we read the Windows uninstall
entries published by "Blizzard Entertainment" and cross-reference a static
table of products (data, not user-facing categories). Launch opens the
Battle.net client to the game via its protocol URI.

`PRODUCTS` is the ONE table both halves of Battle.net read: this detector and
the account sync (`app/sync/battlenet_sync.py`). They used to keep two, with
different ids for Hearthstone (`hs_beta` / `wtcg`) and Heroes of the Storm
(`heroes` / `hero`) and no Diablo IV on the sync side — so the same game was
listed twice, once installed and once owned, and one row never carried both.
"""
from __future__ import annotations

import os
import sys
from typing import NamedTuple

from app.providers.base import (DetectedGame, Provider,
                                only_what_is_on_disk)


class Product(NamedTuple):
    id: str                      # lowercase code: the provider_game_id BOTH halves write
    code: str | None             # the Battle.net launch code, spelled as Battle.net spells it
    name: str                    # the title on the card
    title_id: str                # what the account API calls it (see below)
    aliases: tuple = ()          # other spellings of `name` an uninstall entry may use
    comes_with: str | None = None  # id of the product whose account includes this one


# Blizzard's titleId is the ASCII bytes of the launch code read as one number
# (b"WTCG" -> 1465140039, b"Hero" -> 1214607983, b"WoW" -> 5730135) — true of
# every entry below that the account API has been seen to send. Diablo IV's is
# derived the same way and has not yet been seen in a real capture: if it is
# wrong the entry is inert, and the sync logs the unknown id it did get.
PRODUCTS = (
    Product("pro", "Pro", "Overwatch", "5272175"),
    Product("wow", "WoW", "World of Warcraft", "5730135"),
    # A "Game Version" under World of Warcraft (Nov 2026), played on the WoW
    # subscription: the account list never names it, so a WoW account brings it.
    # Blizzard hasn't published the code; community launch scripts use WoWF.
    Product("wowf", "WoWF", "World of Warcraft: Forever", "1466914630",
            ("WoW Forever",), comes_with="wow"),
    Product("d3", "D3", "Diablo III", "17459"),
    Product("fen", "Fen", "Diablo IV", "4613486"),
    Product("s2", "S2", "StarCraft II", "21298"),
    Product("s1", "S1", "StarCraft Remastered", "21297", ("StarCraft",)),
    Product("wtcg", "WTCG", "Hearthstone", "1465140039"),
    Product("hero", "Hero", "Heroes of the Storm", "1214607983"),
    Product("w3", "W3", "Warcraft III Reforged", "22323"),
    Product("osi", "OSI", "Diablo II Resurrected", "5198665"),
    Product("wlby", "WLBY", "Crash Bandicoot 4", "1464615513",
            ("Crash Bandicoot 4: It's About Time",)),
    Product("odin", "ODIN", "Call of Duty: Modern Warfare", "1329875278"),
    Product("vipr", "VIPR", "Call of Duty: Black Ops 4", "1447645266"),
    Product("zeus", "ZEUS", "Call of Duty: Black Ops Cold War", "1514493267"),
    Product("rtro", "RTRO", "Blizzard Arcade Collection", "1381257807"),
    # Owned on the account but not started through Battle.net: no launch code,
    # and the row id stays the number the account reports (existing rows).
    Product("1146311730", None, "Destiny 2", "1146311730"),
)

# The ids the DETECTOR wrote before the table was shared (Battle.net's product
# uids, not its launch codes) -> the id both halves write now. A library that
# already holds a row under the old id has it folded by
# `scan_service.fold_renamed_ids` before the next scan.
LEGACY_IDS = {"hs_beta": "wtcg", "heroes": "hero", "fenris": "fen"}

# id -> canonical name (kept: the sync and the tests import this view)
PRODUCT_CODES = {p.id: p.name for p in PRODUCTS if p.code}


def _norm(name: str) -> str:
    return "".join(c for c in name.lower() if c.isalnum())


_BY_ID = {p.id: p for p in PRODUCTS}
_BY_TITLE_ID = {p.title_id: p for p in PRODUCTS}
# uninstall DisplayName (normalised) -> product, launchable ones only: a
# product with no launch code must not turn a detected install into a card
# with nothing to start
_BY_NAME = {_norm(n): p for p in PRODUCTS if p.code for n in (p.name, *p.aliases)}


def product_for_id(product_id) -> Product | None:
    return _BY_ID.get(product_id)


def product_for_title_id(title_id) -> Product | None:
    return _BY_TITLE_ID.get(str(title_id))


def products_on_account(product: Product) -> tuple:
    """`product` plus every product its account includes (WoW -> WoW Forever)."""
    return (product, *(p for p in PRODUCTS if p.comes_with == product.id))


def launch_uri_for(product: Product | None) -> str | None:
    return f"battlenet://{product.code}" if product and product.code else None


def read_blizzard_uninstall_entries() -> list[dict]:
    """Uninstall entries whose Publisher is Blizzard Entertainment.

    Each dict: key_name, display_name, install_location. Injected in tests.
    """
    if sys.platform != "win32":
        return []  # registry detection is Windows-only
    import winreg
    out: list[dict] = []
    root = r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"
    try:
        base = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root)
    except OSError:
        return []
    with base:
        i = 0
        while True:
            try:
                sub = winreg.EnumKey(base, i)
            except OSError:
                break
            i += 1
            try:
                with winreg.OpenKey(base, sub) as k:
                    def val(name):
                        try:
                            return winreg.QueryValueEx(k, name)[0]
                        except OSError:
                            return None
                    if val("Publisher") != "Blizzard Entertainment":
                        continue
                    out.append({"key_name": sub,
                                "display_name": val("DisplayName"),
                                "install_location": val("InstallLocation")})
            except OSError:
                continue
    return out


def code_for(display_name: str) -> str | None:
    """The shared id (`provider_game_id`) of the product an uninstall
    DisplayName names, or None for a Blizzard title the table doesn't know."""
    product = _BY_NAME.get(_norm(display_name or ""))
    return product.id if product else None


class BattleNetProvider(Provider):
    id = "battlenet"
    display_name = "Battle.net"
    legacy_ids = LEGACY_IDS

    def __init__(self, reader=read_blizzard_uninstall_entries, find_exe=None,
                 is_dir=os.path.isdir):
        self._reader = reader
        self._find_exe = find_exe
        self._is_dir = is_dir

    def _exe_in(self, folder):
        if self._find_exe is not None:
            return self._find_exe(folder)
        from app import scanner
        return scanner.best_exe_in(folder)

    def detect_installed(self) -> list[DetectedGame]:
        games: list[DetectedGame] = []
        for entry in self._reader():
            name = entry.get("display_name")
            if not name:
                continue
            if _norm(name) == "battlenet":
                continue          # the launcher itself is not a game
            product = _BY_NAME.get(_norm(name))
            # No product (Sea of Thieves, anything Blizzard adds after this
            # table) used to mean no launch URI and no exe: a card whose Play
            # button could only ever error. Fall back to the game's own exe,
            # the same way a scanned folder does.
            exe = None if product else self._exe_in(entry.get("install_location"))
            games.append(DetectedGame(
                provider_game_id=(product.id if product
                                  else entry.get("key_name") or name),
                title=product.name if product else name,
                install_dir=entry.get("install_location"),
                exe_path=exe,
                launch_uri=launch_uri_for(product),
            ))
        return only_what_is_on_disk(games, is_dir=self._is_dir)
