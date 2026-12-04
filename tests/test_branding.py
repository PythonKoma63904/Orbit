from app import branding, config


def test_app_name_is_orbit():
    assert branding.APP_NAME == "orbit"


def test_app_id_set_and_startup_helper_safe():
    assert branding.APP_ID and isinstance(branding.APP_ID, str)
    # the taskbar-identity helper must never raise (real call on Windows, no-op
    # elsewhere) — it runs before anything else at startup.
    from app.__main__ import _set_windows_app_id
    _set_windows_app_id()


def test_data_folder_name_unchanged():
    # The data dir must stay "Universal Library" so existing libraries are not
    # orphaned by the rebrand. This guard fails loudly if anyone renames it.
    base = config.get_data_dir()
    assert base.name == "Universal Library"
