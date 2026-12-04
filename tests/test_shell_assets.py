import pytest

from app.server import create_app


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path)
    return app.test_client()


def test_title_is_orbit(client):
    html = client.get("/").get_data(as_text=True)
    assert "<title>orbit</title>" in html


def test_brand_shows_orbit_wordmark(client):
    html = client.get("/").get_data(as_text=True)
    assert 'id="brand-logo"' in html          # new inline living logo
    assert ">orbit<" in html                   # wordmark text
    assert "Universal<br>Library" not in html  # old two-line name is gone


def test_connections_not_in_sidebar(client):
    html = client.get("/").get_data(as_text=True)
    # Connections is reached via Settings now, not the sidebar footer.
    assert 'href="#/settings/connections"' not in html


def test_motion_css_linked_and_served(client):
    html = client.get("/").get_data(as_text=True)
    assert "/css/motion.css" in html
    assert client.get("/css/motion.css").status_code == 200


def test_favicon_served(client):
    assert client.get("/favicon.svg").status_code == 200
