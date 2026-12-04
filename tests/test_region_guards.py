"""Tripwires for r27 ("follow Windows"): the next store or price screen cannot
quietly go back to Germany's euros.

Both walk the SOURCE, comments stripped (prose about the old behaviour is not
the old behaviour), and both state what they exempt and why."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
JS = APP / "web" / "js"


def _code(path, js=False):
    text = path.read_text(encoding="utf-8")
    text = re.sub(r'"""(?:.|\n)*?"""', "", text)
    text = re.sub(r"/\*(?:.|\n)*?\*/", "", text)
    pat = r"(?<![:\"'])//.*$" if js else r"^\s*#.*$|\s#\s.*$"
    return re.sub(pat, "", text, flags=re.M)


# a Python source may not ask a store for one fixed country
HARD_COUNTRY = re.compile(
    r"""cc=(?:de|us|gb)\b|country=(?:DE|US|GB)\b|market=(?:DE|US|GB)\b|"cc":\s*"[a-z]{2}"|"country":\s*"[A-Z]{2}\""""
    r"""|\bCOUNTRY\s*=\s*["'][A-Z]{2}["']""", re.I)
# exempt, with the reason it is not a price question:
EXEMPT_PY = {
    # IGDB-style metadata (genres, DLC names, trailers, controller support) from
    # Steam's appdetails - no price is read from it, and a fixed store keeps the
    # cached metadata identical for everyone.
    "store_meta.py",
    # Epic's LIBRARY catalogue lookup of the games the user owns; not a price either.
    "epic_sync.py",
    # the one place the default is defined
    "region.py",
}


def test_no_store_request_names_a_fixed_country():
    bad = []
    for path in APP.rglob("*.py"):
        if "__pycache__" in path.parts or path.name in EXEMPT_PY:
            continue
        for m in HARD_COUNTRY.finditer(_code(path)):
            bad.append(f"{path.relative_to(ROOT)}: {m.group(0)}")
    assert not bad, ("a store asked for a fixed country - ask for "
                     "`region.current(settings)['country']` instead:\n" + "\n".join(bad))


# a price is written by money.js and nowhere else: a currency sign glued to a
# number (`€${...}`, `${...} €`) or a cents value turned into text by hand
HAND_PRICE = re.compile(r"[€£$]\$\{|\}\s*€|€\d|/\s*100\)\.toFixed\(")
# not prices: wishlist-alert's input parser and the save-input hint text
EXEMPT_JS = {"money.js", "wishlist-alert.js", "wishlist-price-derive.js"}


def test_no_screen_writes_a_price_by_hand():
    bad = []
    for path in JS.rglob("*.js"):
        if path.name in EXEMPT_JS:
            continue
        for line in _code(path, js=True).splitlines():
            if HAND_PRICE.search(line):
                bad.append(f"{path.relative_to(ROOT)}: {line.strip()[:90]}")
    assert not bad, ("a price was formatted by hand - use fmtMoney from "
                     "js/money.js (it knows the region's currency):\n" + "\n".join(bad))
