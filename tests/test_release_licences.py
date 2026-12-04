"""The open-source release's paper trail (round 27).

orbit is GPL-3.0. Shipping it means shipping: the licence, a notice for every
component that rides along, the licence text each notice names, the ffmpeg
source offer, and none of the build tooling that got bundled by accident.
Each of those used to be a sentence in a roadmap; these make them break a
build instead.
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
NOTICES = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
SPEC = (ROOT / "packaging" / "orbit.spec").read_text(encoding="utf-8")
ISS = (ROOT / "packaging" / "orbit.iss").read_text(encoding="utf-8")

# In requirements-lock.txt but NOT in the installed app: test runner, build
# tool and its helpers. Everything else in the lock ships and needs a notice.
NOT_SHIPPED = {"altgraph", "iniconfig", "pefile", "pluggy", "pygments",
               "pyinstaller", "pyinstaller-hooks-contrib", "pytest",
               "pywin32-ctypes"}

# A table row of the notices: "| Flask | 3.1.3 | ..." (same-line spaces only,
# or one row's trailing pipe would swallow the next row's first cell).
ROW = re.compile(r"^\|[ \t]*\**([^|*\n]+?)\**[ \t]*\|[ \t]*([^|\s]+)[ \t]*\|",
                 re.M)


def _norm(name):
    return re.sub(r"[-_.]+", "-", name.strip()).lower()


def _locked():
    out = {}
    for line in (ROOT / "requirements-lock.txt").read_text().splitlines():
        m = re.match(r"([A-Za-z0-9_.-]+)==(\S+)", line.strip())
        if m:
            out[_norm(m.group(1))] = m.group(2)
    return out


def test_the_licence_is_the_unmodified_gpl3():
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert text.lstrip().startswith("GNU GENERAL PUBLIC LICENSE")
    assert "Version 3, 29 June 2007" in text
    assert "END OF TERMS AND CONDITIONS" in text
    assert len(text.strip()) > 34000      # the full text, not a summary


def test_every_shipped_package_has_a_notice_with_its_version():
    rows = {_norm(n): v for n, v in ROW.findall(NOTICES)}
    missing = [f"{n} {v}" for n, v in _locked().items()
               if n not in NOT_SHIPPED and rows.get(n) != v]
    assert not missing, ("THIRD_PARTY_NOTICES.md has no row (with the locked "
                         "version) for: " + ", ".join(missing))


def test_every_licence_a_notice_names_is_in_the_folder():
    named = set(re.findall(r"`(licenses/[^`\s]+)`", NOTICES))
    named |= set(re.findall(r"`(app/web/fonts/OFL\.txt)`", NOTICES))
    assert named, "the notices reference no licence files at all"
    for rel in named:
        if rel.endswith("/") or "<" in rel:
            assert (ROOT / rel.split("<")[0]).is_dir(), rel
        else:
            assert (ROOT / rel).is_file(), f"{rel} is named but missing"


def test_every_shipped_package_has_its_licence_file_in_the_folder():
    shipped = [n for n in _locked() if n not in NOT_SHIPPED]
    # proxy_tools publishes no licence file; the notice says so.
    lacking = [n for n in shipped if n != "proxy-tools" and not any(
        (ROOT / "licenses" / "third-party" / n).glob("*"))]
    assert not lacking, f"no licence text under licenses/third-party/: {lacking}"


def test_the_ffmpeg_notice_carries_the_gpl_source_offer():
    assert "GPL-3.0" in NOTICES and "essentials" in NOTICES
    assert "ffmpeg.org/releases/ffmpeg-7.1" in NOTICES
    assert "github.com/GyanD/codexffmpeg" in NOTICES


def test_the_fonts_ship_their_ofl_text_and_copyright_lines():
    ofl = (ROOT / "app" / "web" / "fonts" / "OFL.txt").read_text(encoding="utf-8")
    assert "SIL OPEN FONT LICENSE Version 1.1" in ofl
    assert "The Inter Project Authors" in ofl
    assert "The Space Grotesk Project Authors" in ofl


def test_build_tools_and_opencvs_video_dll_stay_out_of_the_build():
    m = re.search(r"excludes\s*=\s*\[([^\]]*)\]", SPEC)
    assert m, "orbit.spec has no excludes list"
    ex = m.group(1)
    assert '"PyInstaller"' in ex and '"webview.__pyinstaller"' in ex
    assert "opencv_videoio_ffmpeg" in SPEC and "a.binaries" in SPEC


def test_the_installer_shows_the_licence():
    assert re.search(r"^LicenseFile=\.\.\\LICENSE\s*$", ISS, re.M)


def test_no_real_steam_id_lives_in_the_tests():
    """Fixtures use made-up ids (the base Valve adds is public arithmetic)."""
    ok_prefixes = ("7656119000000", "7656119800000", "76561197960265728",
                   "76561197960278073")
    bad = []
    for path in list((ROOT / "tests").rglob("*.py")) + list((ROOT / "app").rglob("*.py")):
        for sid in re.findall(r"\b7656119\d{10}\b",
                              path.read_text(encoding="utf-8", errors="ignore")):
            if not sid.startswith(ok_prefixes):
                bad.append(f"{path.name}: {sid}")
    assert not bad, bad


def test_embedded_store_client_ids_say_where_they_come_from():
    for rel in ("epic_sync", "gog_sync", "xbox_sync"):
        src = (ROOT / "app" / "sync" / f"{rel}.py").read_text(encoding="utf-8")
        head = src[:src.index("CLIENT_ID =")]
        assert "PUBLIC" in "\n".join(head.splitlines()[-8:]), (
            f"{rel}: client id has no provenance comment")
    ubi = (ROOT / "app" / "sync" / "ubisoft_sync.py").read_text(encoding="utf-8")
    assert "Public, not an orbit secret" in ubi
