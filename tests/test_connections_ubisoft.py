"""Ubisoft Connect now signs in like the other platforms (account-sync via the
club GraphQL API) AND still detects installed games on a scan. These pin that
the /api/connections payload presents it as an oauth login card while still
carrying the live installed-game count."""
from app.providers.ubisoft import UbisoftProvider
from app.server import create_app


def _with_ubisoft_detector(tmp_path, reader):
    app = create_app(tmp_path)
    app.config["PROVIDERS"] = [p for p in app.config["PROVIDERS"]
                               if p.id != "ubisoft"]
    # the install folders in these tests are made up: say they exist (the
    # detector drops an install whose folder is gone)
    app.config["PROVIDERS"].append(
        UbisoftProvider(reader=reader, is_dir=lambda path: True))
    return app


def test_ubisoft_is_an_oauth_login_card(tmp_path):
    app = _with_ubisoft_detector(tmp_path, lambda: [])
    body = app.test_client().get("/api/connections").get_json()
    ubi = next(c for c in body if c["id"] == "ubisoft")
    assert ubi["auth_kind"] == "oauth"            # logs in like the others now
    assert ubi["display_name"] == "Ubisoft Connect"
    assert ubi["status"] == "disconnected"        # nothing connected yet


def test_ubisoft_card_reports_installed_count(tmp_path):
    app = _with_ubisoft_detector(tmp_path, lambda: [
        {"game_id": "1", "install_dir": "C:/g/Anno 1800/"},
        {"game_id": "2", "install_dir": "C:/g/Far Cry 6/"}])
    body = app.test_client().get("/api/connections").get_json()
    ubi = next(c for c in body if c["id"] == "ubisoft")
    assert ubi["detected"] == 2                    # installed games still surfaced
