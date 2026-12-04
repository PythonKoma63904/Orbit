"""The app's CSS, in cascade order — one place, because three guards read it.

`app/web/css/app.css` is a manifest of `@import`s into `css/surfaces/`; the
browser inlines them where they sit, so the manifest order IS the cascade.
Anything that greps the CSS has to read the same thing the browser does, or it
is only as wide as the one file it happens to open — a trap already hit
twice (the `title=` ban walked only `app/web/js` for two rounds and let
`index.html` keep a Windows tooltip through two "finished" sweeps).

`resolve()` also refuses to silently skip anything: an import naming a file
that isn't there, or a file in `surfaces/` that nothing imports, raises. A
surface nobody imports is dead CSS; a surface nobody GREPS is an unguarded one.
"""
from __future__ import annotations

import pathlib
import re

_IMPORT = re.compile(r"""^@import\s+["']([^"']+)["']""", re.M)


def resolve(css_dir: pathlib.Path) -> str:
    """Every stylesheet the page loads, concatenated in cascade order.

    app.css's imports inlined where they sit, then motion.css — which is linked
    after app.css in index.html and wins every tie.
    """
    css_dir = pathlib.Path(css_dir)
    out, imported = [], set()
    manifest = (css_dir / "app.css").read_text(encoding="utf-8")
    for rel in _IMPORT.findall(manifest):
        path = css_dir / rel
        if not path.exists():
            raise FileNotFoundError(
                f"app.css imports {rel!r}, which does not exist — the page is "
                "loading less CSS than this manifest claims")
        imported.add(path.resolve())
        out.append(path.read_text(encoding="utf-8"))
    stray = sorted(p.name for p in (css_dir / "surfaces").glob("*.css")
                   if p.resolve() not in imported)
    if stray:
        raise AssertionError(
            f"surfaces/ holds {stray}, which app.css never imports. Either add "
            "the @import line (in the position the cascade needs) or delete the "
            "file — an unimported surface is CSS that ships to nobody and that "
            "no guard in this suite reads.")
    out.append((css_dir / "motion.css").read_text(encoding="utf-8"))
    return "\n".join(out)
