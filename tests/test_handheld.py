"""Is this PC a Windows gaming handheld? (r35)

The answer comes from the SMBIOS strings Windows keeps in the registry
(`HKLM\\HARDWARE\\DESCRIPTION\\System\\BIOS`) — the same values WMI's
Win32_ComputerSystem / Win32_BaseBoard report, read without starting WMI.
Every reader here is injected; nothing touches this PC's real registry.

The strings are the ones real units report, as collected by the Linux handheld
projects (Handheld Daemon, InputPlumber, HandheldCompanion)."""
import pytest

from app import backup, config, handheld
from app.server import create_app

# One real-world BIOS block per device family (manufacturer, product, family,
# version, board). Values copied from published dmidecode dumps.
REAL = {
    "MSI Claw": {"SystemManufacturer": "Micro-Star International Co., Ltd.",
                 "SystemProductName": "Claw A1M", "SystemFamily": "Claw",
                 "SystemVersion": "REV:1.0", "BaseBoardProduct": "MS-1T41"},
    # a later Claw whose product string nobody has published: the board says it
    "MSI Claw 8": {"SystemManufacturer": "Micro-Star International Co., Ltd.",
                   "SystemProductName": "To be filled by O.E.M.",
                   "BaseBoardManufacturer": "Micro-Star International Co., Ltd.",
                   "BaseBoardProduct": "MS-1T52"},
    "Lenovo Legion Go": {"SystemManufacturer": "LENOVO", "SystemProductName": "83E1",
                         "SystemFamily": "Legion Go 8APU1",
                         "SystemVersion": "Legion Go 8APU1",
                         "BaseBoardProduct": "LNVNB161216"},
    "Lenovo Legion Go S": {"SystemManufacturer": "LENOVO", "SystemProductName": "83L3",
                           "BaseBoardProduct": "LNVNB161216"},
    "Lenovo Legion Go 2": {"SystemManufacturer": "LENOVO", "SystemProductName": "83N1"},
    "ASUS ROG Ally": {"SystemManufacturer": "ASUSTeK COMPUTER INC.",
                      "SystemProductName": "ROG Ally RC71L_RC71L",
                      "SystemFamily": "ROG Ally", "BaseBoardProduct": "RC71L"},
    "ASUS ROG Ally X": {"SystemManufacturer": "ASUSTeK COMPUTER INC.",
                        "SystemProductName": "ROG Ally X RC72LA_RC72LA",
                        "SystemFamily": "ROG Ally X", "BaseBoardProduct": "RC72LA"},
    "ROG Xbox Ally": {"SystemManufacturer": "ASUSTeK COMPUTER INC.",
                      "SystemProductName": "ROG Xbox Ally RC73YA_RC73YA",
                      "BaseBoardProduct": "RC73YA"},
    "ROG Xbox Ally X": {"SystemManufacturer": "ASUSTeK COMPUTER INC.",
                        "SystemProductName": "ROG Xbox Ally X RC73XA_RC73XA",
                        "BaseBoardProduct": "RC73XA"},
    "Steam Deck": {"SystemManufacturer": "Valve", "SystemProductName": "Galileo"},
}

NOT_HANDHELDS = [
    # a desktop, as Windows reports one
    {"SystemManufacturer": "ASRock",
     "SystemProductName": "B650M Pro RS", "SystemFamily": "To Be Filled By O.E.M."},
    # Lenovo and ASUS make laptops too; a Legion LAPTOP is not a Legion Go
    {"SystemManufacturer": "LENOVO", "SystemProductName": "82JQ",
     "SystemFamily": "Legion 5 Pro 16ACH6H"},
    {"SystemManufacturer": "ASUSTeK COMPUTER INC.",
     "SystemProductName": "ROG Strix G614JV_G614JV", "SystemFamily": "ROG Strix"},
    # an MSI desktop board — "claw" must be the product, not any substring
    {"SystemManufacturer": "Micro-Star International Co., Ltd.",
     "SystemProductName": "MS-7D75", "BaseBoardProduct": "MAG B650 TOMAHAWK"},
    # a Surface is a tablet with a battery and a touchscreen — not a game handheld
    {"SystemManufacturer": "Microsoft Corporation", "SystemProductName": "Surface Pro 9"},
    {},
]


@pytest.mark.parametrize("name", sorted(REAL))
def test_each_handheld_is_named_from_its_bios_strings(name):
    want = name.replace("MSI Claw 8", "MSI Claw")
    assert handheld.identify(REAL[name]) == want


@pytest.mark.parametrize("bios", NOT_HANDHELDS)
def test_a_desktop_or_a_laptop_is_not_a_handheld(bios):
    assert handheld.identify(bios) is None


def test_the_answer_is_read_once_per_session():
    calls = []

    def read():
        calls.append(1)
        return REAL["Lenovo Legion Go"]

    handheld.forget()
    try:
        assert handheld.detect(read) == "Lenovo Legion Go"
        assert handheld.detect(read) == "Lenovo Legion Go"
        assert len(calls) == 1
    finally:
        handheld.forget()


def test_an_unreadable_registry_is_simply_not_a_handheld():
    def boom():
        raise OSError("no such key")

    handheld.forget()
    try:
        assert handheld.detect(boom) is None
    finally:
        handheld.forget()


@pytest.mark.parametrize("setting, device, want", [
    ("auto", "Lenovo Legion Go", True), ("auto", None, False),
    ("handheld", None, True), ("desktop", "ASUS ROG Ally", False),
    ("nonsense", "MSI Claw", True), (None, None, False)])
def test_the_users_override_beats_the_detector(setting, device, want):
    assert handheld.is_handheld(setting, device) is want


# ---- the setting and the API --------------------------------------------------

def test_the_override_is_a_setting_with_three_values(tmp_path):
    s = config.load_settings(tmp_path)
    assert s["handheld"] == "auto"
    for ok in ("auto", "handheld", "desktop"):
        config.apply_patch(s, {"handheld": ok})
        assert s["handheld"] == ok
    with pytest.raises(config.SettingsError):
        config.apply_patch(s, {"handheld": "tablet"})


def test_a_restore_keeps_what_this_pc_is():
    """A backup made on a desktop and restored on a handheld must not tell
    the handheld it is a desktop."""
    here = {**config.DEFAULT_SETTINGS, "handheld": "handheld"}
    theirs = {**config.DEFAULT_SETTINGS, "handheld": "desktop"}
    assert backup.restored_settings(here, theirs)["handheld"] == "handheld"


def test_the_api_says_what_was_detected_and_what_the_user_chose(tmp_path):
    app = create_app(tmp_path)
    app.config["HANDHELD_DETECT"] = lambda: "MSI Claw"
    c = app.test_client()
    claw = {"app": "MSI Center M", "buttons": "M1 or M2"}
    assert c.get("/api/handheld").get_json() == {
        "device": "MSI Claw", "setting": "auto", "handheld": True, "extras": claw}
    c.put("/api/settings", json={"handheld": "desktop"})
    assert c.get("/api/handheld").get_json() == {
        "device": "MSI Claw", "setting": "desktop", "handheld": False, "extras": claw}
    app.config["HANDHELD_DETECT"] = lambda: None
    c.put("/api/settings", json={"handheld": "handheld"})
    got = c.get("/api/handheld").get_json()
    assert got["handheld"] is True and got["extras"] is None


def test_every_device_it_can_name_says_who_owns_its_extra_buttons():
    names = {handheld.identify(b) for b in REAL.values()}
    assert names <= set(handheld.EXTRA_BUTTONS), names - set(handheld.EXTRA_BUTTONS)
