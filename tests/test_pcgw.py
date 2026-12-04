"""PCGamingWiki lookup (wave 5): cargo parsing, appid-first resolution,
cache, fail-soft."""
from app import pcgw

PAYLOAD = {"cargoquery": [{"title": {"Page": "Cyberpunk 2077",
                                     "Steam AppID": "1091500"}}]}


def test_parse_page():
    assert pcgw.parse_page(PAYLOAD) == "Cyberpunk 2077"
    assert pcgw.parse_page({"cargoquery": []}) is None
    assert pcgw.parse_page(None) is None


def test_page_for_by_appid_cached():
    pcgw.reset_cache()
    calls = []

    def get(url):
        calls.append(url)
        return PAYLOAD

    out = pcgw.page_for(appid="1091500", get=get)
    assert out == {"page": "Cyberpunk 2077",
                   "url": "https://www.pcgamingwiki.com/wiki/Cyberpunk_2077"}
    assert "Steam_AppID" in calls[0]
    pcgw.page_for(appid="1091500", get=get)
    assert len(calls) == 1                      # cached


def test_page_for_by_title_and_failsoft():
    pcgw.reset_cache()
    assert pcgw.page_for(title="Cyberpunk 2077",
                         get=lambda u: PAYLOAD)["page"] == "Cyberpunk 2077"
    pcgw.reset_cache()
    assert pcgw.page_for(
        title="X", get=lambda u: (_ for _ in ()).throw(OSError)) is None
    assert pcgw.page_for(title="") is None
