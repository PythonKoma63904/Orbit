"""Steam live store-extras: parsers + cached, fail-soft fetch (keyless public
endpoints). Shapes match what was verified live against a real appid."""
from app import store_meta

PLAYERS = {"response": {"player_count": 3717, "result": 1}}

REVIEWS = {"success": 1, "query_summary": {
    "review_score": 9, "review_score_desc": "Overwhelmingly Positive",
    "total_positive": 119167, "total_negative": 5137, "total_reviews": 124304}}

DETAILS = {"9131314": {"success": True, "data": {
    "name": "Pocket Comet",
    "metacritic": {"score": 82, "url": "https://metacritic/x"},
    "recommendations": {"total": 107382},
    "screenshots": [
        {"id": 0, "path_thumbnail": "t0.jpg", "path_full": "f0.jpg"},
        {"id": 1, "path_thumbnail": "t1.jpg", "path_full": "f1.jpg"}],
    "movies": [{"id": 1, "name": "Trailer", "thumbnail": "th.jpg"}],
    "dlc": [9384005, 9289019],
    "release_date": {"coming_soon": False, "date": "Mar 14, 2023"},
}}}


def test_parse_players():
    assert store_meta.parse_players(PLAYERS) == 3717
    assert store_meta.parse_players({"response": {}}) is None
    assert store_meta.parse_players({}) is None


def test_parse_reviews():
    r = store_meta.parse_reviews(REVIEWS)
    assert r["desc"] == "Overwhelmingly Positive"
    assert r["total"] == 124304
    assert r["positive"] == 119167
    assert r["percent"] == 96  # round(119167/124304*100)
    assert store_meta.parse_reviews({"success": 0}) is None
    assert store_meta.parse_reviews({"success": 1,
        "query_summary": {"total_reviews": 0}}) is None  # no reviews → nothing


def test_parse_appdetails():
    d = store_meta.parse_appdetails(DETAILS, 9131314)
    assert d["metacritic"] == 82
    assert d["recommendations"] == 107382
    assert d["screenshots"] == ["f0.jpg", "f1.jpg"]
    assert d["dlc_appids"] == [9384005, 9289019]
    assert d["release_date"] == "Mar 14, 2023"
    assert store_meta.parse_appdetails({"9131314": {"success": False}}, 9131314) == {}
    assert store_meta.parse_appdetails({}, 9131314) == {}


def test_fetch_assembles_and_caches():
    calls = {"p": 0, "r": 0, "d": 0}

    def players_get(appid):
        calls["p"] += 1
        return PLAYERS

    def reviews_get(appid):
        calls["r"] += 1
        return REVIEWS

    def details_get(appid):
        calls["d"] += 1
        return DETAILS

    store_meta.reset_cache()
    e = store_meta.fetch_store_extras(
        9131314, players_get=players_get, reviews_get=reviews_get,
        details_get=details_get)
    assert e["players"] == 3717
    assert e["review"]["percent"] == 96
    assert e["metacritic"] == 82
    assert e["screenshots"] == ["f0.jpg", "f1.jpg"]
    assert e["dlc_appids"] == [9384005, 9289019]
    # cached within TTL: a second call does not re-fetch
    store_meta.fetch_store_extras(
        9131314, players_get=players_get, reviews_get=reviews_get,
        details_get=details_get)
    assert calls == {"p": 1, "r": 1, "d": 1}


def test_fetch_failsoft_per_field():
    def boom(appid):
        raise RuntimeError("offline")

    store_meta.reset_cache()
    e = store_meta.fetch_store_extras(
        99, players_get=boom, reviews_get=lambda a: REVIEWS, details_get=boom)
    assert e["players"] is None        # this field failed, others survive
    assert e["review"]["percent"] == 96
    assert e["metacritic"] is None
    assert e["screenshots"] == []
    assert e["dlc_appids"] == []


def _dlc_detail(appid):
    return {str(appid): {"success": True, "data": {
        "name": f"DLC {appid}", "type": "dlc",
        "header_image": f"https://img/{appid}.jpg"}}}


def test_resolve_dlc_names_and_art():
    store_meta.reset_cache()
    out = store_meta.resolve_dlc([101, 202], get=_dlc_detail)
    assert out == [
        {"appid": 101, "name": "DLC 101", "image": "https://img/101.jpg",
         "store_url": "https://store.steampowered.com/app/101/"},
        {"appid": 202, "name": "DLC 202", "image": "https://img/202.jpg",
         "store_url": "https://store.steampowered.com/app/202/"}]


def test_resolve_dlc_failsoft_skips_bad_ones():
    def get(appid):
        if appid == 2:
            raise RuntimeError("down")
        return _dlc_detail(appid)

    store_meta.reset_cache()
    out = store_meta.resolve_dlc([1, 2, 3], get=get)
    assert [d["appid"] for d in out] == [1, 3]  # the failing one is dropped


def test_resolve_dlc_caps_count():
    store_meta.reset_cache()
    out = store_meta.resolve_dlc(list(range(1, 20)), get=_dlc_detail, limit=6)
    assert len(out) == 6


def test_app_name_from_appdetails_and_failsoft():
    store_meta.reset_cache()
    assert store_meta.app_name(101, get=_dlc_detail) == "DLC 101"
    assert store_meta.app_name(
        5, get=lambda a: (_ for _ in ()).throw(OSError)) is None


def test_demo_appid_found_missing_and_failsoft():
    store_meta.reset_cache()

    def with_demo(appid):
        return {str(appid): {"success": True, "data": {
            "name": f"G{appid}", "demos": [{"appid": 999}]}}}

    assert store_meta.demo_appid(1, get=with_demo) == 999
    assert store_meta.demo_appid(2, get=_dlc_detail) is None   # no demos key
    assert store_meta.demo_appid(
        3, get=lambda a: (_ for _ in ()).throw(OSError)) is None


# ---- controller support ---------------------------------------------------

def _ctrl_details(controller=None, cats=None, appid="570"):
    data = {}
    if controller is not None:
        data["controller_support"] = controller
    if cats is not None:
        data["categories"] = [{"id": c, "description": ""} for c in cats]
    return {appid: {"success": True, "data": data}}


def test_parse_controller_full_via_field():
    assert store_meta.parse_controller_support(
        _ctrl_details(controller="full")["570"]["data"]) == "full"


def test_parse_controller_full_via_category_28():
    assert store_meta.parse_controller_support(
        _ctrl_details(cats=[28, 2])["570"]["data"]) == "full"


def test_parse_controller_partial_via_category_18():
    assert store_meta.parse_controller_support(
        _ctrl_details(cats=[18])["570"]["data"]) == "partial"


def test_parse_controller_none_when_steam_data_but_no_flag():
    assert store_meta.parse_controller_support(
        _ctrl_details(cats=[2, 22])["570"]["data"]) == "none"


def test_parse_controller_none_block_is_unknown():
    assert store_meta.parse_controller_support(None) is None


def test_fetch_controller_support_fetches_and_caches():
    store_meta.reset_cache()
    calls = []

    def fake(appid):
        calls.append(appid)
        return _ctrl_details(controller="full")

    assert store_meta.fetch_controller_support(570, get=fake) == "full"
    assert store_meta.fetch_controller_support(570, get=fake) == "full"  # cached
    assert calls == [570]


def test_fetch_controller_support_failsoft():
    store_meta.reset_cache()

    def boom(appid):
        raise OSError("offline")

    assert store_meta.fetch_controller_support(570, get=boom) is None


# ---- stores audit S21 / S24 -------------------------------------------------

def test_a_failed_appdetails_call_is_not_cached_as_no_demo():
    """`demo_appid` cached "no demo" for 30 minutes even when the call FAILED, so
    an offline moment hid every demo chip for half an hour."""
    store_meta.reset_cache()
    calls = []

    def down(appid):
        calls.append(appid)
        raise OSError("offline")

    assert store_meta.demo_appid(7, get=down, now=lambda: 0) is None
    assert store_meta.demo_appid(7, get=down, now=lambda: 1) is None
    assert len(calls) == 2, "a failure is retried, not remembered"
    with_demo = lambda a: {str(a): {"success": True, "data": {"demos": [{"appid": 99}]}}}
    assert store_meta.demo_appid(7, get=with_demo, now=lambda: 2) == 99
    store_meta.reset_cache()


def test_a_real_answer_of_no_demo_is_still_cached():
    store_meta.reset_cache()
    calls = []

    def no_demo(appid):
        calls.append(appid)
        return {str(appid): {"success": True, "data": {"name": "G"}}}

    for t in (0, 5):
        assert store_meta.demo_appid(8, get=no_demo, now=lambda t=t: t) is None
    assert calls == [8]
    store_meta.reset_cache()


def test_the_three_extras_are_fetched_at_the_same_time():
    """players + reviews + appdetails were three sequential 8 s requests inside
    one handler (24 s worst case); they do not depend on each other. A barrier
    that needs all three inside at once cannot be passed sequentially."""
    import threading
    barrier = threading.Barrier(3, timeout=2)

    def meet(payload):
        def get(appid):
            barrier.wait()
            return payload
        return get

    store_meta.reset_cache()
    e = store_meta.fetch_store_extras(
        9131314, players_get=meet(PLAYERS), reviews_get=meet(REVIEWS),
        details_get=meet(DETAILS))
    assert e["players"] == 3717 and e["review"]["percent"] == 96
    assert e["metacritic"] == 82
    store_meta.reset_cache()


def test_dlc_cards_stop_resolving_when_the_requests_time_is_spent():
    store_meta.reset_cache()
    t = {"v": 0.0}
    asked = []

    def get(appid):
        asked.append(appid)
        t["v"] += 4
        return _dlc_detail(appid)

    out = store_meta.resolve_dlc(list(range(1, 7)), get=get, clock=lambda: t["v"],
                                 budget=5)
    assert asked == [1, 2] and [d["appid"] for d in out] == [1, 2]
    store_meta.reset_cache()
