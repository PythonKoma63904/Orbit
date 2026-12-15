"""Is this PC a Windows gaming handheld?

One cheap question, asked once per session: the SMBIOS strings Windows keeps
under `HKLM\\HARDWARE\\DESCRIPTION\\System\\BIOS` — the very values WMI's
Win32_ComputerSystem (Manufacturer/Model) and Win32_BaseBoard (Product) report,
read with stdlib `winreg` in well under a millisecond instead of starting WMI
(or PowerShell) for a second.

It answers from a list of KNOWN devices, never from "has a battery and a
touchscreen": every handheld here reports chassis type 30 (Tablet), which a
Surface does too, and a laptop has a battery. A device this list does not know
is a desktop until the user says otherwise — Settings → Automation → Couch mode,
`handheld: auto | handheld | desktop` (a THIS-PC setting a restore keeps).

The strings, and where each came from, are listed below.
"""
from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

# (vendor pattern on the manufacturer, ((pattern on the model strings, name), …))
# The model patterns run over product name, family, version, SKU and board, in
# order — the more specific name first ("Legion Go S" before "Legion Go").
_RULES = (
    (r"micro-star|\bmsi\b",
     ((r"\bclaw\b|\bms-1t(?:41|42|52|91|8k)\b", "MSI Claw"),)),
    (r"\blenovo\b",
     ((r"\b83(?:l3|n6|q2|q3)\b|legion go s\b", "Lenovo Legion Go S"),
      (r"\b83n[01]\b|legion go 2\b", "Lenovo Legion Go 2"),
      (r"\b83e1\b|legion go\b", "Lenovo Legion Go"))),
    (r"\basus",
     ((r"xbox ally x\b|rc7[34]xa", "ROG Xbox Ally X"),
      (r"xbox ally\b|rc73ya", "ROG Xbox Ally"),
      (r"rog ally x\b|rc72la", "ASUS ROG Ally X"),
      (r"rog ally\b|rc71l", "ASUS ROG Ally"))),
    (r"^valve\b", ((r"\bjupiter\b|\bgalileo\b", "Steam Deck"),)),
)
# Who owns each device's extra buttons, and which back buttons that app can
# turn into a keyboard key — Settings says this beside the "Open couch mode"
# hotkey. None = not confirmed;
# Settings then just says "a back button".
EXTRA_BUTTONS = {
    "MSI Claw": ("MSI Center M", "M1 or M2"),
    "Lenovo Legion Go": ("Legion Space", "Y1, Y2 or Y3"),
    "Lenovo Legion Go 2": ("Legion Space", None),
    "Lenovo Legion Go S": ("Legion Space", "Y1 or Y2"),
    "ASUS ROG Ally": ("Armoury Crate SE", "M1 or M2"),
    "ASUS ROG Ally X": ("Armoury Crate SE", "M1 or M2"),
    "ROG Xbox Ally": ("Armoury Crate SE", "M1 or M2"),
    "ROG Xbox Ally X": ("Armoury Crate SE", "M1 or M2"),
    "Steam Deck": ("Steam's controller settings", "L4, L5, R4 or R5"),
}
_MODEL_FIELDS = ("SystemProductName", "SystemFamily", "SystemVersion",
                 "SystemSKU", "BaseBoardProduct")
SETTINGS = ("auto", "handheld", "desktop")


def read_bios() -> dict:
    """The BIOS strings as Windows keeps them. Raises OSError off Windows or
    when the key is missing — `detect` turns that into "not a handheld"."""
    import winreg
    out = {}
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                        r"HARDWARE\DESCRIPTION\System\BIOS") as key:
        for name in ("SystemManufacturer", "BaseBoardManufacturer",
                     *_MODEL_FIELDS):
            try:
                out[name] = winreg.QueryValueEx(key, name)[0]
            except OSError:
                pass
    return out


def identify(bios: dict) -> str | None:
    """The handheld these strings describe ("Lenovo Legion Go"), or None."""
    bios = bios or {}
    maker = " ".join(str(bios.get(k) or "") for k in
                     ("SystemManufacturer", "BaseBoardManufacturer")).lower()
    model = " | ".join(str(bios.get(k) or "") for k in _MODEL_FIELDS).lower()
    for vendor, models in _RULES:
        if re.search(vendor, maker.strip()):
            for pattern, name in models:
                if re.search(pattern, model):
                    return name
    return None


_UNSET = object()
_device = _UNSET


def detect(read=read_bios) -> str | None:
    """`identify(read())`, worked out once per session — the hardware does not
    change under a running orbit. A registry that can't be read is a desktop."""
    global _device
    if _device is _UNSET:
        try:
            _device = identify(read())
        except Exception:
            logger.debug("couldn't read the BIOS strings", exc_info=True)
            _device = None
        if _device:
            logger.info("this PC is a handheld: %s", _device)
    return _device


def forget() -> None:
    """Drop the cached answer (tests)."""
    global _device
    _device = _UNSET


def is_handheld(setting, device) -> bool:
    """The user's override wins; `auto` (or anything unreadable) follows the detector."""
    if setting == "handheld":
        return True
    if setting == "desktop":
        return False
    return bool(device)


def starts_in_couch(settings, device) -> bool:
    """Does orbit open straight in couch mode on this PC? A
    handheld (the user's `handheld` override wins), the user's `display.couch.handheldStart`
    switch on, and the first-run wizard done — the wizard always comes first."""
    settings = settings or {}
    couch = (settings.get("display") or {}).get("couch") or {}
    return (is_handheld(settings.get("handheld"), device)
            and bool(couch.get("handheldStart", True))
            and bool(settings.get("onboarded")))


def extras(device) -> dict | None:
    """{app, buttons} for a known device's extra buttons, else None."""
    if device not in EXTRA_BUTTONS:
        return None
    app, buttons = EXTRA_BUTTONS[device]
    return {"app": app, "buttons": buttons}
