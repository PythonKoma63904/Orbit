"""Frozen entry point for orbit (PyInstaller build).

Mirrors `python -m app`: PyInstaller runs this script as the bundled exe's
top level, and it simply hands off to the normal app entry point so the
source and frozen launch paths stay identical.
"""
import multiprocessing

from app.__main__ import main

if __name__ == "__main__":
    multiprocessing.freeze_support()  # frozen-app hygiene: no relaunch loops
    main()
