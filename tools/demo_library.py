"""Build a made-up orbit library for screenshots and demos.

    python tools/demo_library.py <out_dir>               build it (or rebuild it)
    python tools/demo_library.py <out_dir> --serve 8790  build, then serve it

The library belongs to nobody: ~60 well-known PC games, an invented player with
invented playtime, sessions, favourites, statuses, achievements and a wishlist.
Everything is written through orbit's own migrations and repos, so the data dir
is exactly what the app would have made.

A few of the games belong to a series (Fallout, Tomb Raider, The Witcher,
Hades), tagged the way an IGDB match tags them, so orbit groups them into
series collections by itself. The rest of each series - the games this player
does NOT own - is what IGDB would answer for "The full series"; the demo has no
IGDB key, so `--serve` answers that one question from `SERIES` below (public
facts: names, release years, Steam art) and nothing else. The library also
ships a folder of empty stand-in game folders (`drive/EA Games`, an .exe
each) for the "link a game folder" demo; when that folder is linked, its
games get the public Steam facts and art the build saved for them - what a
metadata key fetches a moment later (`DemoFolderMeta`).

The Store's purple key-icon line - the cheapest price across shops - needs an
IsThereAnyDeal key. `--serve` stands in for ITAD for that one question with
PUBLIC prices from CheapShark (key-less, US dollars, which is the demo's
region), answered in ITAD's own shapes so orbit's parser and its "does it beat
the sale?" rule run unchanged (`DemoDeals`). The only key involved is the
placeholder `DEMO_ITAD_KEY`, which never leaves the process.

Facts and art are PUBLIC Steam store data, fetched by appid without a key or an
account: store details (summary, developer, release date, controller support,
multiplayer), the library cover / hero / logo / screenshots from Steam's CDN,
each game's public achievement list, and the current store price for the
wishlist rows. A year of price history behind each price (the hover chart) is
invented, like the player: the real one needs an IsThereAnyDeal key.
Downloads are cached in `<out_dir>-cache` beside the output, so
a rebuild is offline and identical apart from dates, which are relative to
today so the library always looks lived-in.

Safety: it refuses the real data dir and any folder it did not make itself
(a `.orbit-demo` marker), and `--serve` swaps every seam that reaches this PC -
the store detectors, account sync, the captures folders and the desktop
wallpaper (a FakeDesktop) - so nothing on this machine is read or changed.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import random
import shutil
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import achievements, config, db, orbit_achievements, scanner  # noqa: E402
from app.db import collections_repo, games_repo, tags_repo, wishlist_repo  # noqa: E402
from app.providers.base import DetectedGame  # noqa: E402
from app.store_meta import parse_controller_support  # noqa: E402
from app.sync.base import OwnedGame  # noqa: E402

MARKER = ".orbit-demo"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
CDN = "https://shared.akamai.steamstatic.com/store_item_assets/"
ACH_CDN = "https://cdn.akamai.steamstatic.com/steamcommunity/public/images/apps/{appid}/{name}"
SEED = 2077

# --------------------------------------------------------------------------
# The library. hours = time tracked by orbit over the last year (as sessions),
# window = (from, to) in days ago when those sessions happened, pre = hours the
# store account already had before that. status: unset | plan | playing |
# beaten | completed | abandoned. hltb = time to beat (main, extra, full) h.
# --------------------------------------------------------------------------


def G(title, appid, provider, genres, hours=0, window=None, status="unset",
      fav=False, hltb=None, rating=None, pre=0, installed=True, mean=2.0,
      ach=None):
    return dict(title=title, appid=appid, provider=provider, genres=genres,
                hours=hours, window=window, status=status, fav=fav, hltb=hltb,
                rating=rating, pre=pre, installed=installed, mean=mean, ach=ach)


RPG, ADV, SHOOT, PLAT, INDIE = ("Role-playing (RPG)", "Adventure", "Shooter",
                                "Platform", "Indie")
HACK, STRAT, SIM, PUZ, CARD = ("Hack and slash/Beat 'em up", "Strategy",
                               "Simulator", "Puzzle", "Card & Board Game")
TBS, RTS = "Turn-based strategy (TBS)", "Real Time Strategy (RTS)"

GAMES = [
    G("Hades II", 1145350, "steam", [RPG, HACK, INDIE], 48, (75, 1), "playing", True, (28, 60, 140), 94, ach=0.46),
    G("Baldur's Gate 3", 1086940, "steam", [RPG, STRAT, TBS, ADV], 110, (330, 150), "beaten", True, (70, 115, 165), 96, pre=12, ach=0.62),
    G("Elden Ring", 1245620, "steam", [RPG, ADV], 70, (365, 280), "completed", True, (58, 100, 133), 95, pre=40, ach=1.0),
    G("Cyberpunk 2077", 1091500, "gog", [SHOOT, RPG, ADV], 48, (240, 170), "beaten", False, (25, 60, 105), 88, pre=30),
    G("Red Dead Redemption 2", 1174180, "steam", [SHOOT, ADV], 0, None, "abandoned", False, (50, 82, 175), 93, pre=85),
    G("Portal 2", 620, "steam", [PLAT, PUZ, SHOOT], 0, None, "completed", True, (9, 14, 22), 95, pre=22),
    G("Celeste", 504230, "steam", [PLAT, INDIE], 14, (200, 185), "beaten", False, (8, 20, 38), 91, mean=1.2, ach=0.5),
    G("Hollow Knight", 367520, "steam", [PLAT, ADV, INDIE], 38, (160, 120), "completed", True, (27, 42, 63), 90, ach=0.86),
    G("Stardew Valley", 413150, "steam", [SIM, RPG, INDIE], 25, (365, 2), "unset", True, (53, 95, 165), 90, pre=60, mean=1.5, ach=0.6),
    G("Deep Rock Galactic", 548430, "steam", [SHOOT, INDIE], 24, (365, 6), "unset", False, None, 88, pre=70, mean=1.6, ach=0.4),
    G("Sekiro: Shadows Die Twice", 814380, "steam", [ADV, HACK], 0, None, "plan", False, (30, 41, 70), 91),
    G("God of War", 1593500, "steam", [ADV, HACK], 26, (110, 90), "beaten", False, (21, 32, 51), 93, ach=0.75),
    G("Ghost of Tsushima Director's Cut", 2215430, "steam", [ADV, RPG], 0, None, "plan", False, (25, 43, 62), 90),
    G("Horizon Forbidden West", 2420110, "steam", [RPG, ADV, SHOOT], 8, (60, 50), "unset", False, (30, 60, 90), 87),
    G("Half-Life: Alyx", 546560, "steam", [SHOOT, ADV, PUZ], 0, None, "beaten", False, (12, 15, 21), 93, pre=15),
    G("Terraria", 105600, "steam", [PLAT, RPG, ADV, INDIE], 12, (300, 280), "unset", False, (52, 100, 200), 89, pre=210, mean=2.5),
    G("Dave the Diver", 1868140, "steam", [SIM, ADV, INDIE], 27, (140, 115), "completed", False, (28, 37, 50), 90, mean=1.5),
    G("Lies of P", 1627720, "steam", [RPG, ADV, HACK], 34, (52, 20), "beaten", True, (30, 39, 54), 88, ach=0.7),
    G("Armored Core VI: Fires of Rubicon", 1888160, "steam", [SHOOT, SIM], 0, None, "plan", False, (23, 37, 62), 87),
    G("Persona 5 Royal", 1687950, "steam", [RPG, TBS], 18, (270, 250), "unset", False, (100, 130, 160), 95),
    G("Final Fantasy VII Rebirth", 2909400, "steam", [RPG, ADV], 0, None, "plan", False, (47, 78, 118), 92),
    G("Balatro", 2379780, "steam", [CARD, STRAT, INDIE], 45, (300, 1), "unset", True, (12, 40, 140), 90, mean=0.8, ach=0.55),
    G("Vampire Survivors", 1794680, "steam", [RPG, INDIE], 16, (330, 300), "beaten", False, (15, 30, 95), 86, mean=0.7),
    G("Black Myth: Wukong", 2358720, "steam", [RPG, ADV, HACK], 0, None, "plan", False, (38, 52, 70), 81),
    G("Helldivers 2", 553850, "steam", [SHOOT], 30, (320, 4), "unset", False, None, 82, mean=1.8),
    G("No Man's Sky", 275850, "steam", [SIM, ADV, SHOOT], 0, None, "unset", False, (33, 78, 145), 80, pre=40, installed=False),
    G("Satisfactory", 526870, "steam", [SIM, STRAT, INDIE], 0, None, "plan", False, (55, 115, 220), 90),
    G("Factorio", 427520, "steam", [SIM, STRAT, INDIE], 0, None, "unset", False, (60, 100, 290), 93, pre=120),
    G("Subnautica", 264710, "steam", [ADV, SIM, INDIE], 0, None, "beaten", False, (31, 44, 60), 87, pre=32),
    G("Inscryption", 1092790, "steam", [CARD, PUZ, INDIE], 15, (230, 215), "beaten", False, (12, 15, 22), 89, mean=1.4, ach=0.8),
    G("Dead Cells", 588650, "steam", [PLAT, HACK, INDIE], 0, None, "unset", False, (19, 35, 100), 89, pre=48),
    G("Slay the Spire", 646570, "steam", [CARD, STRAT, INDIE], 8, (60, 30), "unset", True, (11, 40, 110), 90, pre=95, mean=0.9),
    G("Hades", 1145360, "steam", [RPG, HACK, INDIE], 0, None, "completed", True, (22, 47, 95), 93, pre=70),
    G("Monster Hunter Wilds", 2246340, "steam", [RPG, HACK], 22, (250, 225), "unset", False, (20, 47, 110), 85),
    G("Resident Evil 4", 2050650, "steam", [SHOOT, ADV], 17, (25, 12), "beaten", False, (16, 22, 35), 92),
    G("Kingdom Come: Deliverance II", 1771300, "steam", [RPG, ADV], 0, None, "plan", False, (55, 90, 120), 89, installed=False),
    G("The Witcher 3: Wild Hunt", 292030, "gog", [RPG, ADV], 0, None, "completed", True, (51, 103, 173), 94, pre=130),
    G("Disco Elysium - The Final Cut", 632470, "gog", [RPG, ADV, INDIE], 31, (180, 160), "beaten", False, (22, 33, 45), 92),
    G("Outer Wilds", 753640, "epic", [PUZ, ADV, SIM, INDIE], 20, (130, 118), "completed", True, (17, 23, 30), 91),
    G("Control", 870780, "epic", [SHOOT, ADV], 0, None, "beaten", False, (11, 18, 29), 85, pre=18),
    G("Death Stranding Director's Cut", 1850570, "epic", [SHOOT, ADV], 0, None, "plan", False, (40, 60, 106), 85),
    G("Hogwarts Legacy", 990080, "epic", [RPG, ADV], 9, (15, 8), "playing", False, (26, 46, 71), 84),
    G("Assassin's Creed Valhalla", 2208920, "ubisoft", [RPG, ADV], 0, None, "abandoned", False, (61, 95, 145), 82, pre=60),
    G("Prince of Persia: The Lost Crown", 2751000, "ubisoft", [PLAT, ADV], 23, (95, 70), "beaten", False, (20, 27, 33), 87),
    G("Anno 1800", 916440, "ubisoft", [STRAT, SIM, RTS], 0, None, "plan", False, None, 84),
    G("Diablo IV", 2344520, "battlenet", [RPG, HACK], 30, (210, 3), "unset", False, (25, 55, 150), 86, mean=2.2),
    G("Forza Horizon 5", 1551360, "xbox", ["Racing", "Sport"], 22, (300, 10), "unset", True, (16, 45, 135), 92, mean=1.3),
    G("Sea of Thieves", 1172620, "xbox", [ADV, SIM], 15, (190, 150), "unset", False, None, 84, mean=2.5),
    G("Starfield", 1716740, "xbox", [RPG, SHOOT, ADV], 12, (290, 280), "abandoned", False, (33, 85, 160), 79),
    G("Indiana Jones and the Great Circle", 2677660, "xbox", [ADV, SHOOT, PUZ], 0, None, "plan", False, (15, 25, 40), 87),
    G("Hi-Fi Rush", 1817230, "xbox", [HACK, "Music", ADV], 11, (45, 38), "beaten", False, (11, 16, 30), 89, mean=1.6),
    G("Ori and the Will of the Wisps", 1057090, "xbox", [PLAT, ADV], 0, None, "completed", False, (11, 15, 20), 90, pre=14),
    G("Mass Effect Legendary Edition", 1328670, "folder", [RPG, SHOOT], 0, None, "plan", False, (88, 120, 170), 88),
    G("It Takes Two", 1426210, "folder", [PLAT, ADV, PUZ], 14, (100, 80), "beaten", False, (12, 14, 18), 91, mean=2.3),
    # three series, so orbit has something to group (SERIES below); last, so
    # the invented year of everything above stays as it was
    G("Fallout 4", 377160, "steam", [SHOOT, RPG], 26, (150, 100), "beaten", False, (28, 81, 150), 87, pre=140, mean=2.4),
    G("Fallout: New Vegas", 22380, "steam", [SHOOT, RPG], 0, None, "completed", True, (27, 58, 127), 90, pre=95),
    G("Fallout 3", 22300, "steam", [SHOOT, RPG], 0, None, "beaten", False, (22, 47, 100), 89, pre=60, installed=False),
    G("Tomb Raider", 203160, "steam", [SHOOT, ADV], 0, None, "beaten", False, (12, 18, 22), 86, pre=19),
    G("Rise of the Tomb Raider", 391220, "steam", [SHOOT, ADV], 0, None, "beaten", False, (15, 25, 37), 88, pre=28),
    G("Shadow of the Tomb Raider", 750920, "steam", [SHOOT, ADV, PUZ], 16, (200, 170), "unset", False, (15, 26, 39), 84, mean=1.8),
    G("The Witcher 2: Assassins of Kings", 20920, "gog", [RPG, ADV], 0, None, "beaten", False, (24, 33, 48), 88, pre=36, installed=False),
]

# Series, the way IGDB lists a franchise: every game in it, in release order,
# with the year it first came out and its Steam appid (the art). The games this
# player owns are in GAMES and get tagged with the franchise; the others are
# what "The full series" shows as missing. The id is invented (IGDB's own needs
# a key); orbit only uses it to tell one series from another.
SERIES = {
    "Fallout": (9001, [
        ("Fallout", 1997, 38400), ("Fallout 2", 1998, 38410),
        ("Fallout Tactics: Brotherhood of Steel", 2001, 38420), ("Fallout 3", 2008, 22300),
        ("Fallout: New Vegas", 2010, 22380), ("Fallout 4", 2015, 377160),
        ("Fallout Shelter", 2015, 588430), ("Fallout 76", 2018, 1151340)]),
    "Tomb Raider": (9002, [
        ("Tomb Raider", 1996, 224960), ("Tomb Raider II", 1997, 225300),
        ("Tomb Raider III", 1998, 225320), ("Tomb Raider: The Last Revelation", 1999, 224980),
        ("Tomb Raider: Chronicles", 2000, 225000),
        ("Tomb Raider: The Angel of Darkness", 2003, 225020), ("Tomb Raider: Legend", 2006, 7000),
        ("Tomb Raider: Anniversary", 2007, 8000), ("Tomb Raider: Underworld", 2008, 8140),
        ("Lara Croft and the Guardian of Light", 2010, 35130), ("Tomb Raider", 2013, 203160),
        ("Lara Croft and the Temple of Osiris", 2014, 289690), ("Lara Croft GO", 2015, 540840),
        ("Rise of the Tomb Raider", 2015, 391220), ("Shadow of the Tomb Raider", 2018, 750920),
        ("Tomb Raider I-III Remastered", 2024, 2478970)]),
    "The Witcher": (9003, [
        ("The Witcher", 2007, 20900), ("The Witcher 2: Assassins of Kings", 2011, 20920),
        ("The Witcher 3: Wild Hunt", 2015, 292030),
        ("Thronebreaker: The Witcher Tales", 2018, 973760),
        ("Gwent: The Witcher Card Game", 2018, 1284410)]),
    "Hades": (9004, [("Hades", 2020, 1145360), ("Hades II", 2025, 1145350)]),
}
# A folder of games no launcher reports (the EA app has no connector): empty
# stand-in folders with an .exe each, for linking a game folder in Settings.
# folder: (exe, Steam appid for its public facts and art, genres)
EA_FOLDER = {"Battlefield 1": ("bf1.exe", 1238840, [SHOOT]),
             "Dead Space": ("Dead Space.exe", 1693980, [SHOOT, ADV]),
             "Mirrors Edge Catalyst": ("MirrorsEdgeCatalyst.exe", 1233570, [PLAT, ADV]),
             "Need for Speed Unbound": ("NeedForSpeedUnbound.exe", 1846380, ["Racing"]),
             "STAR WARS Jedi Survivor": ("JediSurvivor.exe", 1774580, [ADV, HACK])}

# IGDB-style themes and keywords (what the Stats playstyle radar reads)
THEMES = {
    "Hades II": "Action, Fantasy | roguelike", "Hades": "Action, Fantasy | roguelike",
    "Baldur's Gate 3": "Fantasy, Drama, Romance | co-op", "Elden Ring": "Action, Fantasy, Open world | pvp, co-op",
    "Cyberpunk 2077": "Action, Science fiction, Open world", "Red Dead Redemption 2": "Action, Drama, Open world, Historical",
    "Portal 2": "Science fiction, Comedy | co-op", "Celeste": "Action, Drama", "Hollow Knight": "Action, Fantasy | metroidvania",
    "Stardew Valley": "Sandbox | co-op", "Deep Rock Galactic": "Action, Science fiction | co-op",
    "Sekiro: Shadows Die Twice": "Action, Fantasy, Historical", "God of War": "Action, Fantasy, Drama",
    "Ghost of Tsushima Director's Cut": "Action, Historical, Open world, Stealth", "Horizon Forbidden West": "Action, Science fiction, Open world",
    "Half-Life: Alyx": "Action, Science fiction", "Terraria": "Action, Fantasy, Sandbox, Survival | exploration",
    "Dave the Diver": "Comedy | exploration", "Lies of P": "Action, Fantasy", "Armored Core VI: Fires of Rubicon": "Action, Science fiction, Warfare | pvp",
    "Persona 5 Royal": "Fantasy, Drama", "Final Fantasy VII Rebirth": "Action, Fantasy, Drama, Open world",
    "Balatro": "Party | roguelike", "Vampire Survivors": "Action, Fantasy | roguelike", "Black Myth: Wukong": "Action, Fantasy",
    "Helldivers 2": "Action, Science fiction, Warfare | co-op", "No Man's Sky": "Science fiction, Sandbox, Survival, Open world | exploration",
    "Satisfactory": "Science fiction, Sandbox | co-op", "Factorio": "Science fiction, Sandbox, Survival", "Subnautica": "Science fiction, Survival, Open world | exploration",
    "Inscryption": "Horror, Mystery", "Dead Cells": "Action, Fantasy | roguelike, metroidvania", "Slay the Spire": "Fantasy | roguelike",
    "Monster Hunter Wilds": "Action, Fantasy, Open world | co-op", "Resident Evil 4": "Action, Horror, Survival",
    "Kingdom Come: Deliverance II": "Historical, Drama, Open world", "The Witcher 3: Wild Hunt": "Action, Fantasy, Drama, Open world",
    "Disco Elysium - The Final Cut": "Drama, Mystery", "Outer Wilds": "Science fiction, Mystery, Open world | exploration",
    "Control": "Action, Science fiction, Mystery", "Death Stranding Director's Cut": "Action, Science fiction, Open world",
    "Hogwarts Legacy": "Fantasy, Open world", "Assassin's Creed Valhalla": "Action, Historical, Open world, Stealth",
    "Prince of Persia: The Lost Crown": "Action, Fantasy | metroidvania", "Anno 1800": "Historical, Business",
    "Diablo IV": "Action, Fantasy, Horror | co-op, pvp", "Forza Horizon 5": "Open world | pvp, competitive",
    "Sea of Thieves": "Fantasy, Open world | co-op, pvp", "Starfield": "Science fiction, Open world | exploration",
    "Indiana Jones and the Great Circle": "Action, Historical, Stealth", "Hi-Fi Rush": "Action, Comedy",
    "Ori and the Will of the Wisps": "Fantasy, Drama | metroidvania", "Mass Effect Legendary Edition": "Action, Science fiction, Drama, Romance",
    "It Takes Two": "Comedy, Drama | co-op",
    "Fallout 4": "Action, Science fiction, Open world, Survival | exploration",
    "Fallout: New Vegas": "Action, Science fiction, Open world", "Fallout 3": "Action, Science fiction, Open world, Survival",
    "Tomb Raider": "Action, Survival", "Rise of the Tomb Raider": "Action, Survival | exploration",
    "Shadow of the Tomb Raider": "Action, Stealth | exploration", "The Witcher 2: Assassins of Kings": "Action, Fantasy, Drama",
}

WISHLIST = [  # (title, appid, tier, alert-below dollars)
    ("Clair Obscur: Expedition 33", 1903340, "must", 39.99),
    ("Hollow Knight: Silksong", 1030300, "must", None),
    ("Metaphor: ReFantazio", 2679460, "must", None),
    ("Split Fiction", 2001120, "someday", None),
    ("Final Fantasy VII Remake Intergrade", 1462040, "someday", None),
    ("DOOM: The Dark Ages", 3017860, "must", None),
    ("Avowed", 2457220, "someday", 29.99),
    ("Stellar Blade", 3489700, "someday", None),
    ("South of Midnight", 1934570, "must", None),
    ("Assassin's Creed Shadows", 3159330, "someday", None),
]

COLLECTIONS = {
    "Cozy evenings": ["Stardew Valley", "Dave the Diver", "Balatro", "Outer Wilds",
                      "It Takes Two", "Celeste", "Slay the Spire"],
    "Soulslikes": ["Elden Ring", "Sekiro: Shadows Die Twice", "Lies of P",
                   "Hollow Knight", "Black Myth: Wukong",
                   "Armored Core VI: Fires of Rubicon"],
    "Play with friends": ["Deep Rock Galactic", "Helldivers 2", "Sea of Thieves",
                          "It Takes Two", "Diablo IV", "Monster Hunter Wilds",
                          "Baldur's Gate 3"],
}
TAGS = {  # name: (colour, titles)
    "Masterpiece": ("#e0b84c", ["Elden Ring", "Baldur's Gate 3", "Outer Wilds",
                                "The Witcher 3: Wild Hunt", "Hades", "Portal 2",
                                "Disco Elysium - The Final Cut"]),
    "Couch co-op": ("#5bbf5b", ["It Takes Two", "Stardew Valley", "Sea of Thieves"]),
    "Short & sweet": ("#5aa9ff", ["Celeste", "Inscryption", "Hi-Fi Rush",
                                  "Outer Wilds", "Portal 2"]),
}
PROVIDER_IDS = {  # what each launcher calls a game, for the non-Steam rows
    "Cyberpunk 2077": "1423049311", "The Witcher 3: Wild Hunt": "1495134320",
    "Disco Elysium - The Final Cut": "1771589310", "Outer Wilds": "Hawthorn",
    "Control": "Calluna", "Death Stranding Director's Cut": "Heron",
    "Hogwarts Legacy": "fa4240e57a3c46b39f169041b7811293",
    "Assassin's Creed Valhalla": "13504", "Prince of Persia: The Lost Crown": "15020",
    "Anno 1800": "4553", "Diablo IV": "Fen", "Forza Horizon 5": "Microsoft.624F8B84B80_8wekyb3d8bbwe",
    "Sea of Thieves": "Microsoft.SeaofThieves_8wekyb3d8bbwe",
    "Starfield": "BethesdaSoftworks.ProjectGold_3275kfvn8vcwc",
    "Indiana Jones and the Great Circle": "BethesdaSoftworks.TheGreatCircle_3275kfvn8vcwc",
    "Hi-Fi Rush": "BethesdaSoftworks.HiFiRush_3275kfvn8vcwc",
    "Ori and the Will of the Wisps": "Microsoft.Patagonia_8wekyb3d8bbwe",
    "The Witcher 2: Assassins of Kings": "1207658930",
}
FOLDER_ROOT = r"D:\Games"
DEMO_DESK = [  # the FakeDesktop --serve hands the Wallpaper room: two screens
    {"id": "DEMO-1", "name": "Display 1", "x": 0, "y": 0, "w": 2560, "h": 1440,
     "scale": 1.0, "primary": True},
    {"id": "DEMO-2", "name": "Display 2", "x": 2560, "y": 0, "w": 1920, "h": 1080,
     "scale": 1.0, "primary": False},
]


# ---------------------------------------------------------------- downloads

class Fetcher:
    """GET with a disk cache: a rebuild never asks the network twice."""

    def __init__(self, cache: Path):
        self.cache = cache

    def _get(self, url: str) -> bytes:
        for attempt in range(4):
            try:
                req = urllib.request.Request(url, headers=UA)
                with urllib.request.urlopen(req, timeout=30) as r:
                    return r.read()
            except Exception as exc:  # 429s and blips: back off, then give up
                if attempt == 3 or getattr(exc, "code", 0) in (403, 404):
                    raise
                print(f"  retry {url[:80]} ({exc})")
                time.sleep(3 * (attempt + 1))
        raise RuntimeError("unreachable")

    def json(self, name: str, url: str):
        path = self.cache / "json" / f"{name}.json"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(self._get(url))
            time.sleep(0.35)          # be polite to the store API
        return json.loads(path.read_text(encoding="utf-8"))

    def file(self, rel: str, url: str) -> Path | None:
        path = self.cache / "img" / rel
        if not path.exists():
            try:
                data = self._get(url)
            except Exception as exc:
                print(f"  could not fetch {url} ({exc})")
                return None
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + ".part")   # a killed run leaves no half file
            tmp.write_bytes(data)
            tmp.replace(path)
        return path

    def files(self, pairs) -> list:
        """Many `file()`s at once — hundreds of achievement icons, for one."""
        pairs = list(pairs)
        with ThreadPoolExecutor(8) as pool:        # one download per file
            got = dict(zip(dict(pairs), pool.map(lambda p: self.file(*p), dict(pairs).items())))
        return [got[rel] for rel, _ in pairs]


def appdetails(f: Fetcher, appid: int) -> dict:
    d = f.json(f"details_{appid}",
               f"https://store.steampowered.com/api/appdetails?appids={appid}"
               "&cc=us&l=english")
    return (d.get(str(appid)) or {}).get("data") or {}


def store_assets(f: Fetcher, appid: int) -> dict:
    q = {"ids": [{"appid": appid}],
         "context": {"language": "english", "country_code": "US"},
         "data_request": {"include_assets": True, "include_screenshots": True}}
    d = f.json(f"assets_{appid}",
               "https://api.steampowered.com/IStoreBrowseService/GetItems/v1/"
               "?input_json=" + urllib.parse.quote(json.dumps(q)))
    items = (d.get("response") or {}).get("store_items") or [{}]
    return items[0]


def asset_url(item: dict, *names: str) -> str | None:
    a = item.get("assets") or {}
    for n in names:
        if a.get(n):
            return CDN + a["asset_url_format"].replace("${FILENAME}", a[n])
    return None


def screenshot_urls(item: dict, n: int = 5) -> list[str]:
    s = item.get("screenshots") or {}
    shots = (s.get("all_ages_screenshots") or []) + (
        s.get("mature_content_screenshots") or [])
    return [CDN + x["filename"] for x in sorted(shots, key=lambda x: x.get("ordinal", 0))[:n]]


# ------------------------------------------------------------------- facts

def release_iso(text: str | None) -> str | None:
    for fmt in ("%b %d, %Y", "%d %b, %Y", "%B %d, %Y", "%b %Y"):
        try:
            return datetime.strptime((text or "").strip(), fmt).date().isoformat()
        except ValueError:
            continue
    return None


def multiplayer_of(details: dict) -> tuple[str, int]:
    """(multiplayer, coop) in orbit's own domain, from Steam's categories."""
    cats = {c.get("id") for c in details.get("categories") or []}
    lan = bool(cats & {47, 48})
    online = bool(cats & {1, 9, 36, 38, 49})
    mp = ("lan_online" if lan and online else "lan" if lan
          else "online" if online else "none")
    return mp, int(bool(cats & {9, 24, 38, 39, 48}))


# ---------------------------------------------------------------- sessions

class Calendar:
    """Evenings and weekends, one game at a time — an invented player's year."""

    def __init__(self, rng: random.Random, today):
        self.rng, self.today, self.busy = rng, today, {}

    def place(self, days_back: int, secs: int):
        day = self.today - timedelta(days=days_back)
        weekend = day.weekday() >= 5
        lo, hi = (10 * 60, 21 * 60) if weekend else (18 * 60, 22 * 60 + 30)
        start = self.rng.randint(lo, hi)
        end = start + secs // 60
        if end > 26 * 60:                   # nobody plays past 2 am here
            return None
        taken = self.busy.setdefault(days_back, [])
        if any(start < e + 15 and s < end + 15 for s, e in taken):
            return None
        taken.append((start, end))
        local = datetime.combine(day, datetime.min.time()).astimezone()
        begin = local + timedelta(minutes=start)
        return begin, begin + timedelta(seconds=secs)


def plan_sessions(g: dict, cal: Calendar, rng: random.Random) -> list[tuple]:
    if not g["hours"] or not g["window"]:
        return []
    far, near = g["window"]
    left = g["hours"] * 3600
    out = []
    tries = 0
    while left > 900 and tries < 5000:
        tries += 1
        mean = g["mean"] * 3600
        secs = int(min(max(rng.gauss(mean, mean * 0.4), 1200), 5 * 3600, left))
        slot = cal.place(rng.randint(near, far), secs)
        if slot is None:
            continue
        out.append(slot)
        left -= secs
    return sorted(out)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


# -------------------------------------------------------------- the build

def guard(out: Path) -> None:
    live = Path(os.environ.get("APPDATA", "")) / "Universal Library"
    if out.resolve() == live.resolve():
        sys.exit("refusing: that is orbit's real data folder")
    if out.exists() and any(out.iterdir()) and not (out / MARKER).exists():
        sys.exit(f"refusing: {out} is not empty and was not made by this script")


def build(out: Path, cache: Path) -> None:
    guard(out)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    (out / MARKER).write_text("made by tools/demo_library.py\n", encoding="utf-8")
    config.ensure_data_layout(out)
    media = out / "media"
    f = Fetcher(cache)
    rng = random.Random(SEED)
    now = datetime.now(timezone.utc)
    cal = Calendar(rng, datetime.now().date())

    print(f"fetching store facts and art for {len(GAMES)} games (cached in {cache})")
    for g in GAMES:
        g["details"] = appdetails(f, g["appid"])
        g["item"] = store_assets(f, g["appid"])
        art = {"cover": asset_url(g["item"], "library_capsule", "library_capsule_2x"),
               "hero": asset_url(g["item"], "library_hero_2x", "library_hero"),
               "logo": f"{CDN}steam/apps/{g['appid']}/logo.png",   # unhashed; not in the asset list
               "header": asset_url(g["item"], "header")}
        art = {k: u for k, u in art.items() if u}
        shots = screenshot_urls(g["item"])
        got = f.files([(f"{g['appid']}/{k}{Path(urllib.parse.urlparse(u).path).suffix}", u)
                       for k, u in art.items()]
                      + [(f"{g['appid']}/ss{i}.jpg", u) for i, u in enumerate(shots, 1)])
        g["files"] = dict(zip(art, got))
        g["shots"] = [p for p in got[len(art):] if p]
        missing = [k for k in ("cover", "hero", "logo") if not g["files"].get(k)]
        if missing:
            print(f"  {g['title']}: no {', '.join(missing)}")

    conn = db.connect(out / "library.db")
    db.migrate(conn)

    # sessions first, so the account totals below can include them
    for g in GAMES:
        g["sessions"] = plan_sessions(g, cal, rng)
    folder_id = scanner.source_id_for_path(FOLDER_ROOT)

    def pid(g):
        if g["provider"] == "steam":
            return str(g["appid"])
        if g["provider"] == "folder":
            return scanner.normalize_path(Path(FOLDER_ROOT) / g["title"])
        return PROVIDER_IDS[g["title"]]

    def provider(g):
        return folder_id if g["provider"] == "folder" else g["provider"]

    by_provider: dict[str, list] = {}
    for g in GAMES:
        by_provider.setdefault(provider(g), []).append(g)
    for prov, games in by_provider.items():
        if prov != folder_id:
            owned = []
            for g in games:
                tracked = sum(int((e - s).total_seconds()) for s, e in g["sessions"])
                last = (iso(g["sessions"][-1][1]) if g["sessions"] else
                        iso(now - timedelta(days=rng.randint(400, 1400))) if g["pre"]
                        else None)
                owned.append(OwnedGame(
                    provider_game_id=pid(g), title=g["title"],
                    playtime_secs=tracked + g["pre"] * 3600, last_played_at=last,
                    store_url=(f"https://store.steampowered.com/app/{g['appid']}/"
                               if prov == "steam" else None)))
            games_repo.upsert_owned(conn, prov, owned)
        detected = [DetectedGame(
            provider_game_id=pid(g), title=g["title"],
            install_dir=(str(Path(FOLDER_ROOT) / g["title"]) if prov == folder_id
                         else rf"D:\Library\{g['title']}"),
            exe_path=(str(Path(FOLDER_ROOT) / g["title"] / "game.exe")
                      if prov == folder_id else None),
            launch_uri=(f"steam://rungameid/{g['appid']}" if prov == "steam" else None),
            updated_at=iso(now - timedelta(days=rng.randint(1, 60), hours=rng.randint(0, 23))))
            for g in games if g["installed"]]
        if prov == folder_id:
            games_repo.add_detected_games(conn, prov, detected)
        else:
            games_repo.upsert_detected(conn, prov, detected)

    ids = {}
    for g in GAMES:
        row = conn.execute("SELECT id FROM games WHERE provider = ? AND provider_game_id = ?",
                           (provider(g), pid(g))).fetchone()
        gid = ids[g["title"]] = g["id"] = row["id"]
        d = g["details"]
        # orbit's own media layout: media/<kind>/<id>.<ext>, screenshots/<id>/n
        rels = {}
        for kind, folder, key in (("cover", "covers", "cover_path"),
                                  ("hero", "backgrounds", "background_path"),
                                  ("logo", "logos", "logo_path")):
            src = g["files"].get(kind)
            if src:
                rel = f"{folder}/{gid}{src.suffix}"
                (media / folder).mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, media / rel)
                rels[key] = rel
        for n, src in enumerate(g["shots"], 1):
            dest = media / "screenshots" / str(gid) / f"{n}.jpg"
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
        mp, coop = multiplayer_of(d)
        meta = {
            "summary": html.unescape(d.get("short_description") or "") or None,
            "genres": g["genres"],
            "themes": [t.strip() for t in THEMES.get(g["title"], "").split("|")[0].split(",") if t.strip()],
            "keywords": [t.strip() for t in (THEMES.get(g["title"], "").split("|") + [""])[1].split(",") if t.strip()],
            "developer": (d.get("developers") or [None])[0],
            "publisher": (d.get("publishers") or [None])[0],
            "release_date": release_iso((d.get("release_date") or {}).get("date")),
            "rating": g["rating"],
            "critics_rating": (d.get("metacritic") or {}).get("score"),
            "multiplayer": mp, "coop": coop,
            "controller_support": parse_controller_support(d),
            # what an IGDB match writes: the franchise(s) the game belongs to
            "franchises": [{"id": fid, "name": name, "kind": "franchise"}
                           for name, (fid, members) in SERIES.items()
                           if any(t == g["title"] for t, _, _ in members)],
        }
        games_repo.apply_metadata(conn, gid, meta, rels, "auto")
        if g["hltb"]:
            games_repo.set_hltb(conn, gid, *(h * 3600 for h in g["hltb"]))
        if g["status"] != "unset":
            games_repo.set_completion(conn, gid, g["status"])
        if g["fav"]:
            games_repo.set_favorite(conn, gid, True)
        for s, e in g["sessions"]:
            games_repo.record_session(conn, gid, iso(s), iso(e),
                                      int((e - s).total_seconds()))

    # when each game joined the library: the old ones long ago, the rest spread
    for g in GAMES:
        first = g["sessions"][0][0] if g["sessions"] else None
        added = (first - timedelta(days=rng.randint(1, 20)) if first and not g["pre"]
                 else now - timedelta(days=rng.randint(370, 900)) if g["pre"]
                 else now - timedelta(days=rng.randint(2, 200)))
        conn.execute("UPDATE games SET added_at = ? WHERE id = ?", (iso(added), g["id"]))
    conn.commit()

    print("achievements")
    for g in GAMES:
        if g["ach"]:
            achievements_for(conn, f, media, g, rng)

    # orbit's own badges, earned over the year rather than all "just now" (the
    # Achievements page would otherwise file them on first view and toast each)
    got = orbit_achievements.evaluate(orbit_achievements.gather_facts(conn))
    earned = [d["api_name"] for d in orbit_achievements.DEFINITIONS if d["api_name"] in got]
    ends = sorted(e for g in GAMES for _, e in g["sessions"])
    achievements.record_unlocks(conn, 0, earned, "orbit", {
        name: int(ends[min(len(ends) - 1, (i + 1) * len(ends) // (len(earned) + 1))].timestamp())
        for i, name in enumerate(earned)})

    for name, titles in COLLECTIONS.items():
        c = collections_repo.create_collection(conn, name)
        collections_repo.add_games(conn, c["id"], [ids[t] for t in titles if t in ids])
    for name, (colour, titles) in TAGS.items():
        t = tags_repo.create_tag(conn, name, colour)
        tags_repo.add_tag_to_games(conn, t["id"], [ids[x] for x in titles if x in ids])

    print("wishlist")
    for n, (title, appid, tier, alert) in enumerate(WISHLIST, 1):
        d = appdetails(f, appid)
        item = store_assets(f, appid)
        row = wishlist_repo.add_item(conn, title, f"https://store.steampowered.com/app/{appid}/")
        fields = {"tier": tier}
        src = f.file(f"{appid}/cover.jpg", asset_url(item, "library_capsule"))
        if src:
            rel = f"wishlist/{n}.jpg"
            shutil.copyfile(src, media / rel)
            fields["cover_path"] = rel
        if alert:
            fields |= {"alert_below_cents": round(alert * 100), "alert_currency": "USD"}
        wishlist_repo.update_item(conn, row["id"], fields)
        price = d.get("price_overview") or {}
        conn.execute(
            "UPDATE wishlist SET source = 'steam', source_id = ?, release_date = ?,"
            " last_price_cents = ?, last_regular_cents = ?, last_price_cut = ?,"
            " last_price_shop = 'Steam', last_price_url = ?, last_checked_at = ?,"
            " price_currency = ? WHERE id = ?",
            (str(appid), release_iso((d.get("release_date") or {}).get("date")),
             price.get("final"), price.get("initial"), price.get("discount_percent") or 0,
             f"https://store.steampowered.com/app/{appid}/", iso(now),
             price.get("currency") or "USD", row["id"]))
        conn.commit()
        released = release_iso((d.get("release_date") or {}).get("date"))
        if price.get("initial") and released:
            wishlist_repo.save_price_history(
                conn, row["id"], price_history(rng, price, released, now), synced_at=iso(now))
    conn.close()

    print("series")
    owned = {g["appid"] for g in GAMES}     # by appid: a reboot shares a title
    series = {}
    for name, (fid, members) in SERIES.items():
        rows = []
        for title, year, appid in members:
            cover = None
            if appid not in owned:          # an owned game's art is already in
                src = f.file(f"{appid}/cover.jpg",
                             asset_url(store_assets(f, appid), "library_capsule"))
                if src:
                    (media / "series").mkdir(exist_ok=True)
                    shutil.copyfile(src, media / "series" / f"{appid}.jpg")
                    cover = f"/media/series/{appid}.jpg"
            # the shape IGDBClient.games_in_franchise answers with
            rows.append({"igdb_id": appid, "name": title, "year": year,
                         "cover_url": cover, "rating_count": 100,
                         "steam_appid": str(appid),
                         "store_url": f"https://store.steampowered.com/app/{appid}/"})
        series[str(fid)] = rows
    (out / "series.json").write_text(json.dumps(series, indent=1), encoding="utf-8")
    folder_meta = {}
    for folder, (exe, appid, genres) in EA_FOLDER.items():
        game = out / "drive" / "EA Games" / folder
        game.mkdir(parents=True)
        (game / exe).write_bytes(b"")      # never run: the demo launches nothing
        # what a metadata key fetches for it once the folder is linked
        d, item = appdetails(f, appid), store_assets(f, appid)
        art = {"cover_path": asset_url(item, "library_capsule", "library_capsule_2x"),
               "background_path": asset_url(item, "library_hero_2x", "library_hero"),
               "logo_path": f"{CDN}steam/apps/{appid}/logo.png"}
        rels = {}
        for key, url in art.items():
            src = url and f.file(f"{appid}/{key.split('_')[0]}"
                                 f"{Path(urllib.parse.urlparse(url).path).suffix}", url)
            if src:
                rel = f"folder-art/{appid}/{src.name}"
                (out / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, out / rel)
                rels[key] = rel
        mp, coop = multiplayer_of(d)
        folder_meta[folder] = {"art": rels, "meta": {
            "summary": html.unescape(d.get("short_description") or "") or None,
            "genres": genres,
            "developer": (d.get("developers") or [None])[0],
            "publisher": (d.get("publishers") or [None])[0],
            "release_date": release_iso((d.get("release_date") or {}).get("date")),
            "critics_rating": (d.get("metacritic") or {}).get("score"),
            "multiplayer": mp, "coop": coop,
            "controller_support": parse_controller_support(d)}}
    (out / "folder_meta.json").write_text(json.dumps(folder_meta, indent=1),
                                          encoding="utf-8")

    settings = config.load_settings(out)
    settings.update(onboarded=True, store_region="US",
                    scan_roots=[{"id": folder_id, "path": FOLDER_ROOT,
                                 "name": "Games", "enabled": True}])
    settings["auto_scan"]["on_start"] = False
    settings["wallpaper"].update(rotate=False, follow_play=False)
    config.save_settings(out, settings)
    hours = sum(g["hours"] for g in GAMES)
    print(f"done: {len(GAMES)} games, {sum(len(g['sessions']) for g in GAMES)} "
          f"sessions (~{hours} h), {len(WISHLIST)} wishlist rows -> {out}")


STEAM_SALES = [(3, 13, 7), (6, 25, 14), (9, 29, 5), (11, 25, 7), (12, 19, 14)]  # (month, day, days)


def price_history(rng, price: dict, released: str, now: datetime) -> list[dict]:
    """A year of Steam price events for one wishlist row — INVENTED, like the
    player: the real history comes from IsThereAnyDeal, which needs a key.
    The full price, cut for Steam's seasonal sales and a few publisher weeks
    at depths that grow with the game's age (not every one), ending on
    today's real snapshot."""
    regular, final = price["initial"], price.get("final") or price["initial"]
    born = datetime.fromisoformat(released).replace(tzinfo=timezone.utc)
    start = max(born, now - timedelta(days=380))
    out = [{"at": iso(start), "cents": regular, "cut": 0, "shop": "Steam"}]
    sales = [(datetime(y, m, d, 17, tzinfo=timezone.utc), days)
             for y in (now.year - 1, now.year) for m, d, days in STEAM_SALES]
    sales += [(now - timedelta(days=rng.randint(30, 360)), 7) for _ in range(3)]  # publisher weeks
    taken = []
    for begin, days in sorted(sales):
        end = begin + timedelta(days=days)
        if begin <= start + timedelta(days=20) or end >= now - timedelta(days=6):
            continue
        if rng.random() < 0.15 or any(begin < e and b < end for b, e in taken):
            continue
        taken.append((begin, end))
        age = (begin - born).days / 365
        cut = rng.choice([10, 15, 20] if age < .5 else [20, 25, 33, 35] if age < 1.2
                         else [33, 40, 50, 60])
        out += [{"at": iso(begin), "cents": round(regular * (100 - cut) / 100),
                 "cut": cut, "shop": "Steam"},
                {"at": iso(end), "cents": regular, "cut": 0, "shop": "Steam"}]
    if final < regular:                    # on sale today: the snapshot's own cut
        out.append({"at": iso(now - timedelta(days=rng.randint(1, 4))), "cents": final,
                    "cut": price.get("discount_percent") or 0, "shop": "Steam"})
    return out


def achievements_for(conn, f: Fetcher, media: Path, g: dict, rng) -> None:
    """The game's public list, laid out the way Steam's schema + player answers
    are, through orbit's own parser — with an invented player's unlocks."""
    appid = g["appid"]
    rows = (f.json(f"ach_{appid}",
                   "https://api.steampowered.com/IPlayerService/GetGameAchievements/v1/"
                   f"?appid={appid}&language=english").get("response") or {}
            ).get("achievements") or []
    if not rows:
        return
    url = lambda name: ACH_CDN.format(appid=appid, name=name) if name else ""  # noqa: E731
    schema = {"game": {"availableGameStats": {"achievements": [
        {"name": r["internal_name"], "displayName": r["localized_name"],
         "description": r.get("localized_desc", ""), "hidden": int(r.get("hidden", False)),
         "icon": url(r["icon"]), "icongray": url(r["icon_gray"])} for r in rows]}}}
    rarity = {r["internal_name"]: float(r.get("player_percent_unlocked") or 0) for r in rows}
    # the commonest first: a player who is part-way through has those
    ranked = sorted(rows, key=lambda r: -rarity[r["internal_name"]] + rng.uniform(-6, 6))
    got = ranked[:round(len(rows) * g["ach"])]
    ends = sorted(e for _, e in g["sessions"]) or [datetime.now(timezone.utc)]
    times = {}
    for i, r in enumerate(got):            # rarer ones later in the year
        at = ends[min(len(ends) - 1, int(i * len(ends) / max(1, len(got))))]
        times[r["internal_name"]] = int(at.timestamp())
    player = {"playerstats": {"achievements": [
        {"apiname": k, "achieved": 1, "unlocktime": v} for k, v in times.items()]}}
    data = achievements.parse_achievements(schema, player, rarity)
    achievements.set_cached(conn, g["id"], data)
    achievements.record_unlocks(conn, g["id"], list(times), "steam", times)

    key = lambda u: f"ach/{appid}/{Path(u).name}"  # noqa: E731
    f.files([(key(i["icon"]), i["icon"]) for i in data["items"] if i["icon"]])

    def opener(u):                          # icons come out of the cache
        class R:
            def read(self, _p=f.file(key(u), u)):
                return _p.read_bytes() if _p else b""
        return R()
    for item in data["items"]:              # a few lists name no picture at all
        achievements.cache_icon(media, g["id"], item["api_name"], item["icon"], opener=opener)
    print(f"  {g['title']}: {data['unlocked']}/{data['total']}")


# ------------------------------------------------------------------ serving

class DemoSeries:
    """Stands in for IGDB for ONE question - which games make up a series (a
    series page's "The full series") - answered from SERIES as the build wrote
    it to series.json. orbit's own route still drops the owned games and
    orders the rest."""

    def __init__(self, path: Path):
        self.series = (json.loads(path.read_text(encoding="utf-8"))
                       if path.exists() else {})     # a demo dir built before series

    def games_in_franchise(self, franchise_id, name=""):
        return list(self.series.get(str(franchise_id), []))

    games_in_collection = games_in_franchise


class DemoFolderMeta:
    """Stands in for the metadata keys at ONE moment: when linking the demo's
    own `drive` folder adds its games (POST /api/folders/confirm queues them
    with the worker), they get the public Steam facts and art the build saved
    in folder_meta.json - what an IGDB or SteamGridDB key fetches a few seconds
    later. Everything else is the real worker's, which the demo never starts."""

    def __init__(self, out: Path, worker):
        self.out, self.worker = out, worker
        path = out / "folder_meta.json"
        self.meta = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def __getattr__(self, name):
        return getattr(self.worker, name)

    def enqueue_unmatched(self, respect_strikes: bool = False) -> int:
        conn = db.connect(self.out / "library.db")
        try:
            rows = conn.execute("SELECT id, title FROM games WHERE cover_path IS NULL"
                                ).fetchall()
            for row in rows:
                m = self.meta.get(row["title"])
                if not m:
                    continue
                rels = {}
                for key, src in m["art"].items():   # orbit's layout: media/<kind>/<id>.<ext>
                    folder = {"cover_path": "covers", "background_path": "backgrounds",
                              "logo_path": "logos"}[key]
                    rel = f"{folder}/{row['id']}{Path(src).suffix}"
                    (self.out / "media" / folder).mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(self.out / src, self.out / "media" / rel)
                    rels[key] = rel
                games_repo.apply_metadata(conn, row["id"], m["meta"], rels, "auto")
        finally:
            conn.close()
        return 0


CHEAPSHARK = "https://www.cheapshark.com/api/1.0/"
# CheapShark asks automated clients to say who they are; a name, no contact
CHEAPSHARK_UA = {"User-Agent": "orbit-demo-library/1.0 (README demo recorder)"}
DEMO_ITAD_KEY = "demo-placeholder-not-a-real-key"


class DemoDeals:
    """Stands in for IsThereAnyDeal for ONE question - the cheapest price
    across shops for the Steam games on screen (the purple key-icon line on
    Store and Home deal cards, POST /api/store/prices) - with PUBLIC prices
    from CheapShark (key-less; US dollars, the demo's region). It answers in
    ITAD's own shapes (/games/lookup/v1, /games/prices/v2), so orbit's parser,
    its lookup cache and its "does it beat the sale?" rule run unchanged.

    CheapShark is strict: a burst of ~50 lookups locked this PC out for an
    hour. So one request per GAP seconds, every appid -> game id answer kept
    on disk beside the demo's downloads (it never changes), and a 429 obeyed
    until its Retry-After. orbit gives the lookups 12 s a request, so a page
    is resolved over a few visits - the recorder warms it before recording."""

    GAP = 1.2

    def __init__(self, cache: Path):
        self.ids_file = cache / "cheapshark-ids.json"
        self.ids = (json.loads(self.ids_file.read_text(encoding="utf-8"))
                    if self.ids_file.exists() else {})
        self.stores: dict | None = None
        self.entries: dict = {}             # CheapShark game id -> ITAD-shaped entry
        self.next_at = self.blocked_until = 0.0
        self.lock = threading.Lock()

    def _get(self, path: str):
        with self.lock:                     # waitress serves on 8 threads
            if time.time() < self.blocked_until:
                raise RuntimeError("CheapShark asked us to wait")
            time.sleep(max(0.0, self.next_at - time.time()))
            self.next_at = time.time() + self.GAP
            req = urllib.request.Request(CHEAPSHARK + path, headers=CHEAPSHARK_UA)
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    return json.load(r)
            except urllib.error.HTTPError as exc:
                if exc.code == 429:
                    wait = int(exc.headers.get("Retry-After") or 600)
                    self.blocked_until = time.time() + wait
                    print(f"  CheapShark: too many requests, quiet for {wait} s")
                raise

    def lookup(self, appid) -> dict:
        appid = str(appid)
        if appid not in self.ids:
            try:
                rows = self._get("games?" + urllib.parse.urlencode({"steamAppID": appid}))
                hit = next((g for g in rows if g.get("steamAppID") == appid), None)
                self.ids[appid] = hit and hit["gameID"]
            except urllib.error.HTTPError as exc:
                if exc.code != 404:         # did not answer: not remembered
                    raise
                self.ids[appid] = None      # CheapShark has never heard of it
            self.ids_file.parent.mkdir(parents=True, exist_ok=True)
            self.ids_file.write_text(json.dumps(self.ids), encoding="utf-8")
        gid = self.ids[appid]
        return {"found": True, "game": {"id": gid}} if gid else {"found": False}

    def prices(self, ids) -> list[dict]:
        if self.stores is None:
            self.stores = {s["storeID"]: s["storeName"] for s in self._get("stores")}
        todo = [i for i in ids if i not in self.entries]
        for n in range(0, len(todo), 25):          # CheapShark's batch limit
            got = self._get("games?" + urllib.parse.urlencode(
                {"ids": ",".join(todo[n:n + 25])}))
            for gid, g in got.items():
                self.entries[gid] = {"id": gid, "deals": [{
                    "shop": {"name": self.stores.get(d["storeID"], "")},
                    "price": {"amount": float(d["price"]), "currency": "USD"},
                    "regular": {"amount": float(d["retailPrice"])},
                    "cut": round(float(d["savings"])),
                    "url": "https://www.cheapshark.com/redirect?dealID=" + d["dealID"]}
                    for d in g.get("deals") or []]}
        return [self.entries[i] for i in ids if i in self.entries]


def demo_scan_root(out: Path):
    """scanner.scan_root, kept inside the demo: its own `drive` folder is
    scanned for real (also through a `subst` drive letter that points there),
    the invented D:\\Games answers with the folder games it was built with,
    and any other path is refused - so "Scan folders" never reads this PC."""
    drive = os.path.normcase(str((out / "drive").resolve()))

    def scan(path, **kw):
        real = os.path.normcase(os.path.realpath(path))
        if real == drive or real.startswith(drive + os.sep):
            return scanner.scan_root(path, **kw)
        if scanner.normalize_path(path) == scanner.normalize_path(FOLDER_ROOT):
            return [DetectedGame(
                provider_game_id=scanner.normalize_path(Path(FOLDER_ROOT) / g["title"]),
                title=g["title"], install_dir=str(Path(FOLDER_ROOT) / g["title"]),
                exe_path=str(Path(FOLDER_ROOT) / g["title"] / "game.exe"))
                for g in GAMES if g["provider"] == "folder" and g["installed"]]
        raise OSError(f"the demo library does not scan {path}")
    return scan


def serve(out: Path, port: int) -> None:
    """The real app over the demo dir, with every seam that reaches this PC
    replaced: no launcher detection, no account sync, no captures folders, a
    FakeDesktop so the Wallpaper room can never change this PC's wallpaper,
    and folder scans kept inside the demo dir. There are no keys: a series
    page's "which games are in this series" (DemoSeries), the linked folder's
    art (DemoFolderMeta) and the Store's cheapest-key line (DemoDeals) get a
    stand-in answer, each scoped to the one request that asks, and nothing else."""
    from flask import has_request_context, request
    from waitress import serve as waitress_serve

    from app import price_compare
    from app.server import create_app
    from tests.wallpaper_fake import FakeDesktop

    def asking(path: str) -> bool:
        return has_request_context() and request.path == path
    app = create_app(out)
    app.config["PROVIDERS"] = []
    app.config["CONNECTORS"] = []
    app.config["CAPTURES_STEAM_ROOT"] = lambda: None
    app.config["CAPTURES_DIR"] = lambda: out / "no-captures"
    app.config["WALLPAPER_DESKTOP"] = FakeDesktop(screens=DEMO_DESK)
    app.config["SCAN_ROOT"] = demo_scan_root(out)
    series = DemoSeries(out / "series.json")
    app.config["IGDB_FACTORY"] = lambda: (
        series if has_request_context() and request.path.startswith("/api/collections/")
        and request.path.endswith("/more") else None)
    app.config["METADATA_WORKER"] = DemoFolderMeta(out, app.config["METADATA_WORKER"])
    app.config["HAS_KEYS"] = lambda: asking("/api/folders/confirm")
    deals = DemoDeals(out.with_name(out.name + "-cache"))
    app.config["ITAD_KEY_GETTER"] = lambda: (
        DEMO_ITAD_KEY if asking("/api/store/prices") else "")
    cheapest = price_compare.cheapest_prices      # the route calls it by name

    def demo_cheapest(appids, **kw):
        if kw.get("country") != "US":     # CheapShark's prices are US dollars
            return {}
        return cheapest(appids, **kw, lookup_get=deals.lookup, prices_post=deals.prices)
    price_compare.cheapest_prices = demo_cheapest
    print(f"serving the demo library on http://127.0.0.1:{port}/")
    waitress_serve(app, host="127.0.0.1", port=port, threads=8)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--serve", type=int, metavar="PORT",
                    help="after building, serve the library on this port")
    ap.add_argument("--no-build", action="store_true",
                    help="serve an already-built demo dir as it is")
    a = ap.parse_args()
    out = a.out_dir.resolve()
    if not a.no_build:
        build(out, out.with_name(out.name + "-cache"))
    elif not (out / MARKER).exists():
        sys.exit("refusing: not a demo dir")
    if a.serve:
        serve(out, a.serve)


if __name__ == "__main__":
    main()
