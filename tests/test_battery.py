"""The PC's own battery beside couch mode's clock."""
from app import battery
from app.server import create_app


def _status(flag, percent, ac=0):
    return lambda: {"ACLineStatus": ac, "BatteryFlag": flag,
                    "BatteryLifePercent": percent, "SystemStatusFlag": 0,
                    "BatteryLifeTime": 0, "BatteryFullLifeTime": 0}


def test_no_system_battery_means_no_battery():
    # a desktop: Windows says "no system battery" and a meaningless 255 %
    assert battery.read(_status(128, 255, ac=1))["present"] is False
    # the flag decides, even when the percent looks like a real one
    assert battery.read(_status(128, 100, ac=1))["present"] is False
    assert battery.read(_status(255, 64))["present"] is False


def test_an_unknown_battery_is_not_shown():
    assert battery.read(_status(255, 255))["present"] is False
    # a flag that looks fine but no percent: never a guessed number
    assert battery.read(_status(1, 255))["present"] is False

    def broken():
        raise OSError("no such call here")
    assert battery.read(broken) == {"present": False, "percent": None,
                                    "charging": False}


def test_percent_and_charging_come_from_the_status():
    assert battery.read(_status(1, 64)) == {"present": True, "percent": 64,
                                            "charging": False}
    assert battery.read(_status(2 | 8, 12, ac=1)) == {
        "present": True, "percent": 12, "charging": True}
    # full and plugged in: on mains, not draining
    assert battery.read(_status(1, 100, ac=1))["charging"] is True


def test_the_route_reads_the_injected_battery(tmp_path):
    app = create_app(tmp_path)
    app.config["BATTERY"] = _status(4, 15)
    body = app.test_client().get("/api/battery").get_json()
    assert body == {"present": True, "percent": 15, "charging": False}
    app.config["BATTERY"] = _status(128, 255, ac=1)
    assert app.test_client().get("/api/battery").get_json()["present"] is False
