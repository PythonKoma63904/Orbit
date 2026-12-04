"""A stand-in desktop for every wallpaper test and screenshot server.

The real one (`app.wallpaper.WindowsDesktop`) changes the wallpaper of the PC
the tests run on — which is the developer's own desk. Nothing under tests/ may
reach it: `conftest._never_the_real_wallpaper` makes it raise, and everything
that needs a desktop gets one of these instead.

`TWO_SCREEN_DESK` is a two-screen desk as `WindowsDesktop.screens()` reads
it: a 4K screen at 150% on the left (main, `BIG`) and a 1440p screen at 100%
on the right (`SIDE`), top edges aligned.
"""

BIG = r"\\?\DISPLAY#ACM2701#5&1a2b3c4d&0&UID4355#{e6f07b5f-ee97-4a90-b076-33f57bf4eaa7}"
SIDE = r"\\?\DISPLAY#ACM2401#5&1a2b3c4d&0&UID4353#{e6f07b5f-ee97-4a90-b076-33f57bf4eaa7}"

TWO_SCREEN_DESK = [
    {"id": BIG, "name": "ACME 27Q OLED", "x": 0, "y": 0, "w": 3840, "h": 2160,
     "scale": 1.5, "primary": True},
    {"id": SIDE, "name": "ACME 24G", "x": 3840, "y": 0, "w": 2560, "h": 1440,
     "scale": 1.0, "primary": False},
]


class FakeDesktop:
    def __init__(self, screens=None, current=None, fail_on=None):
        self._screens = [dict(s) for s in (screens if screens is not None
                                           else TWO_SCREEN_DESK)]
        self.walls = dict(current or {s["id"]: r"C:\Windows\Web\old.jpg"
                                      for s in self._screens})
        self.calls = []                 # every set(), in order
        self.fail_on = fail_on          # a monitor id whose set() raises

    def screens(self):
        return [dict(s) for s in self._screens]

    def current(self, monitor_id):
        return self.walls.get(monitor_id, "")

    def set(self, monitor_id, path):
        if monitor_id == self.fail_on:
            raise OSError("Windows said no")
        self.calls.append((monitor_id, path))
        self.walls[monitor_id] = path
