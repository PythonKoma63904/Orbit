from app.server import create_app


def test_itad_key_persists_through_settings(tmp_path):
    app = create_app(tmp_path)
    c = app.test_client()
    assert c.get("/api/settings").get_json().get("itad_api_key") == ""   # default present
    c.put("/api/settings", json={"itad_api_key": "MYKEY"})
    assert c.get("/api/settings").get_json()["itad_api_key"] == "MYKEY"
