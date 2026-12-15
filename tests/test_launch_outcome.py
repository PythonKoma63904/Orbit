"""What became of a Play press — app/launch_outcome.py.

Every answer is a fact orbit saw; the unknown says so. Steam's lines below are
Real lines from a content_log (anonymised: only AppIDs,
public game folders and times remain), replayed through the real
SteamUpdates reader — the one reader of that log.
"""
from datetime import datetime
from pathlib import Path

import pytest

from app import db, launch_outcome
from app.launch_outcome import (BUSY_SECS, SUCCESSOR_SECS, WINDOW_SECS,
                                LaunchOutcomes, Proc, explain)
from app.playtime.watcher import HANDOFF_MAX_SECS
from app.providers.steam_updates import SteamUpdates

ROOT = Path(__file__).resolve().parent.parent
FOLDER = r"C:\Steam\steamapps\common\Celeste"
GAME = {"id": 7, "title": "Celeste", "provider": "steam",
        "provider_game_id": "7351042", "install_dir": FOLDER}
STEAM_LINK = "steam://rungameid/7351042"
# Play pressed at 16:00:30 local time, the second before Steam's own lines
PLAY_AT = datetime(2026, 3, 10, 16, 0, 30).timestamp()

# real: Play on a game with an update waiting — Steam updates it first, then
# starts it 18 s later (the App Running line)
UPDATE_THEN_RUN = """\
[2026-03-10 16:00:31] AppID 7351042 state changed : Update Required,Update Queued,Update Optional,
[2026-03-10 16:00:31] AppID 7351042 scheduler finished : staying in schedule (result No Error, state 0x1a)
[2026-03-10 16:00:31] AppID 7351042 state changed : Update Required,Update Queued,Update Optional,Update Running,
[2026-03-10 16:00:31] AppID 7351042 App update changed : Running Update,
[2026-03-10 16:00:33] AppID 7351042 App update changed : Running Update,Verifying Installed,
[2026-03-10 16:00:33] AppID 7351042 update started : download 0/209715200, store 0/0, reuse 0/0, delta 0/0, stage 0/314572800
[2026-03-10 16:00:33] AppID 7351042 state changed : Update Required,Update Queued,Update Optional,Update Running,Update Started,
[2026-03-10 16:00:33] AppID 7351042 App update changed : Running Update,Downloading,Staging,
"""
UPDATE_DONE = """\
[2026-03-10 16:00:55] AppID 7351042 App update changed : Running Update,Committing,
[2026-03-10 16:00:55] AppID 7351042 state changed : Fully Installed,Update Queued,Update Running,
[2026-03-10 16:00:55] AppID 7351042 App update changed : None
[2026-03-10 16:00:55] AppID 7351042 state changed : Fully Installed,Update Queued,
[2026-03-10 16:00:55] AppID 7351042 state changed : Fully Installed,
[2026-03-10 16:01:13] AppID 7351042 state changed : Fully Installed,App Running,
"""
# real: an update waiting for days — Steam's latest word, written long before
DELAYED = ("[2026-03-08 16:14:18] AppID 7351042 state changed : Update Required,"
           "Fully Installed,Prefetching Info, (Update delayed for 10708 secs)\n"
           "[2026-03-08 16:14:19] AppID 7351042 state changed : Update Required,"
           "Fully Installed,Update Queued,\n")


class PC:
    """The processes, their exit codes and the clocks the detector reads."""

    def __init__(self, tmp_path, log=""):
        self.procs = []                    # Proc
        self.codes = {}                    # pid -> exit code once it is gone
        self.m, self.w = 1000.0, PLAY_AT
        self.signed_in = True
        self.opened, self.closed = [], []
        self.outcomes = []
        root = tmp_path / "Steam"
        (root / "logs").mkdir(parents=True)
        (root / "steamapps").mkdir()
        self.log = root / "logs" / "content_log.txt"
        self.log.write_text(log, encoding="utf-8")
        self.steam = SteamUpdates(lambda: root)
        self.det = LaunchOutcomes(
            processes=lambda: list(self.procs),
            open_process=self._open, exit_code=self._code,
            close=self.closed.append,
            steam_state=self.steam.state,
            steam_signed_in=lambda: self.signed_in,
            on_outcome=lambda gid, o: self.outcomes.append(o),
            mono=lambda: self.m, wall=lambda: self.w)

    def _open(self, pid):
        self.opened.append(pid)
        return ("h", pid)

    def _code(self, handle):
        return self.codes.get(handle[1])

    def start(self, pid, exe, created=None):
        self.procs.append(Proc(pid, exe, Path(exe).name.lower(),
                               self.w if created is None else created))

    def die(self, pid, code):
        self.procs = [p for p in self.procs if p.pid != pid]
        self.codes[pid] = code

    def launcher(self, name="steam.exe"):
        self.start(1, r"C:\Steam\\" + name, created=PLAY_AT - 3600)

    def play(self, game=GAME, link=STEAM_LINK, via="couch", **kw):
        self.det.begin(game, link=link, via=via, **kw)

    def wait(self, secs, step=1.0):
        for _ in range(int(secs / step)):
            self.m += step
            self.w += step
            self.det.tick()
            if self.outcomes:
                return self.outcomes[-1]
        return None

    def append_log(self, text):
        with open(self.log, "a", encoding="utf-8") as f:
            f.write(text)


@pytest.fixture
def pc(tmp_path):
    return PC(tmp_path)


def test_a_game_that_lives_past_the_handoff_window_started(pc):
    pc.launcher()
    pc.play()
    pc.wait(3)
    pc.start(500, FOLDER + r"\Celeste.exe")
    got = pc.wait(HANDOFF_MAX_SECS + 5)
    assert got["state"] == "started" and got["failed"] is False
    assert pc.det.take() == {}             # nothing to hand over


def test_a_game_already_running_when_play_is_pressed_started(pc):
    pc.start(500, FOLDER + r"\Celeste.exe", created=PLAY_AT - 600)
    pc.play()
    assert pc.wait(2)["state"] == "started"


def test_a_process_that_dies_with_an_error_code_crashed(pc):
    pc.launcher()
    pc.play()
    pc.wait(4)
    pc.start(500, FOLDER + r"\Celeste.exe")
    pc.wait(3)
    pc.die(500, 0xC0000005)                # an access violation
    got = pc.wait(SUCCESSOR_SECS + 3)
    assert got["state"] == "crashed" and got["failed"] is True
    assert got["exit_code"] == 0xC0000005
    assert "0xC0000005" in got["message"]
    assert "3 seconds after it started" in got["message"]
    assert got["repair"] is False          # not offered unless repairable
    assert pc.closed == [("h", 500)]       # every handle given back


def test_a_stub_that_hands_over_to_the_game_is_not_a_crash(pc):
    pc.launcher()
    pc.play()
    pc.start(400, FOLDER + r"\launcher_stub.exe")
    pc.wait(4)
    pc.die(400, 1)                         # even a stub that exits non-zero
    pc.wait(10)
    pc.start(500, FOLDER + r"\Celeste.exe")    # its game follows in time
    got = pc.wait(HANDOFF_MAX_SECS + 5)
    assert got["state"] == "started"


def test_steam_updating_it_is_launcher_busy(tmp_path):
    pc = PC(tmp_path, UPDATE_THEN_RUN)
    pc.launcher()
    pc.play()
    assert pc.wait(BUSY_SECS - 2) is None  # a short flip is not "busy" yet
    got = pc.wait(5)
    assert got["state"] == "busy" and got["failed"] is True
    assert got["message"] == "Steam is updating Celeste before it can start."
    assert "press Play again" in got["next"]


def test_an_update_that_finishes_and_starts_the_game_is_not_busy(tmp_path):
    pc = PC(tmp_path, UPDATE_THEN_RUN + UPDATE_DONE)
    pc.launcher()
    pc.play()
    pc.start(500, FOLDER + r"\Celeste.exe")
    assert pc.wait(HANDOFF_MAX_SECS + 5)["state"] == "started"


def test_an_old_waiting_line_is_never_called_busy(tmp_path):
    """Days-old "Update Queued" is not Steam updating it NOW: at the end of
    the window that is "couldn't tell why", never a made-up update."""
    pc = PC(tmp_path, DELAYED)
    pc.launcher()
    pc.play()
    got = pc.wait(WINDOW_SECS + 2)
    assert got["state"] == "nothing"
    assert "couldn't tell why" in got["message"]


def test_an_update_still_running_from_before_play_is_busy_at_the_end(tmp_path):
    # Play pressed 20 minutes into a download: Steam writes no new state line
    pc = PC(tmp_path, UPDATE_THEN_RUN)
    pc.w = PLAY_AT + 20 * 60
    pc.launcher()
    pc.play()
    assert pc.wait(WINDOW_SECS + 2)["state"] == "busy"


def test_a_launcher_that_is_not_running_says_so(pc):
    pc.play()
    got = pc.wait(WINDOW_SECS + 2)
    assert got["state"] == "no_launcher"
    assert got["message"] == "Celeste didn't start: Steam isn't running."
    assert got["next"] == "Open Steam, then press Play again."


def test_steam_with_nobody_signed_in_says_so(pc):
    pc.launcher()
    pc.signed_in = False
    pc.play()
    got = pc.wait(WINDOW_SECS + 2)
    assert got["state"] == "signin"
    assert "nobody is signed in" in got["message"]
    # unreadable is not "signed out"
    pc.signed_in = None
    pc.play()
    pc.outcomes.clear()
    assert pc.wait(WINDOW_SECS + 2)["state"] == "nothing"


def test_nothing_at_all_says_it_couldnt_tell_why(pc):
    pc.launcher()
    pc.play()
    got = pc.wait(WINDOW_SECS + 2)
    assert got["state"] == "nothing" and got["failed"] is True
    assert got["message"] == "Celeste didn't start, and orbit couldn't tell why."
    # a clean exit with nothing after: what it saw, and still no reason
    pc.outcomes.clear()
    pc.play()
    pc.start(500, FOLDER + r"\Celeste.exe")
    pc.wait(2)
    pc.die(500, 0)
    got = pc.wait(WINDOW_SECS + 2)
    assert got["state"] == "nothing"
    assert got["message"] == ("Celeste opened and closed again by itself, and "
                              "orbit couldn't tell why.")


def test_a_game_orbit_cannot_watch_gets_no_answer(pc):
    pc.play({"id": 8, "title": "Halo", "provider": "xbox", "install_dir": ""},
            link="ms-xbl-0:launch")
    assert pc.det.get(8)["state"] == "none"
    assert pc.wait(WINDOW_SECS + 2) is None


def test_the_couch_answer_is_handed_over_once(pc):
    pc.play(via=None)                      # a desktop Play: nothing to hand over
    pc.wait(WINDOW_SECS + 2)
    assert pc.det.take() == {}
    pc.outcomes.clear()
    pc.play()
    got = pc.wait(WINDOW_SECS + 2)
    assert pc.det.take() == got
    assert pc.det.take() == {}
    assert pc.det.get(7) == got            # the game page can still read it


def test_crash_words_offer_a_repair_only_where_one_exists():
    got = explain("crashed", "Hades", exit_code=1, secs=4, repairable=True)
    assert got["repair"] is True and "error code 1)" in got["message"]
    assert explain("nothing", "Hades")["repair"] is False


def test_the_words_never_guess():
    """No answer may name a cause orbit did not see."""
    for state in ("busy", "no_launcher", "signin", "crashed", "nothing"):
        for launcher in (None, "steam", "epic"):
            words = explain(state, "X", launcher=launcher, exit_code=5,
                            secs=3)
            text = (words["message"] + " " + words["next"]).lower()
            for guess in ("probably", "maybe", "might", "likely", "driver",
                          "antivirus", "reconnect"):
                assert guess not in text, (state, launcher, guess)


def test_the_route_answers_and_hands_over_once(tmp_path, monkeypatch):
    from app.server import create_app
    app = create_app(tmp_path)
    conn = db.connect(tmp_path / "library.db")
    conn.execute(
        "INSERT INTO games (id, title, sort_title, provider, provider_game_id,"
        " install_dir, launch_uri, installed, owned, added_at, updated_at)"
        " VALUES (7, 'Celeste', 'celeste', 'steam', '7351042', ?, ?, 1, 1,"
        " '2026-01-01', '2026-01-01')", (FOLDER, STEAM_LINK))
    conn.commit()
    conn.close()
    monkeypatch.setattr("app.api.routes.launch_game", lambda g, **kw: True)
    clock = {"m": 0.0}
    det = LaunchOutcomes(processes=lambda: [], open_process=lambda p: None,
                         exit_code=lambda h: None, close=lambda h: None,
                         steam_signed_in=lambda: None,
                         mono=lambda: clock["m"])
    app.config["LAUNCH_OUTCOMES"] = det
    client = app.test_client()
    assert client.get("/api/games/7/launch-outcome").get_json()["state"] == "none"
    client.post("/api/games/7/launch", json={"via": "couch"})
    assert client.get("/api/games/7/launch-outcome").get_json()["state"] == "watching"
    clock["m"] = WINDOW_SECS + 1
    det.tick()
    got = client.get("/api/games/7/launch-outcome").get_json()
    assert got["state"] == "no_launcher" and got["title"] == "Celeste"
    assert client.post("/api/launch-outcome/take").get_json() == got
    assert client.post("/api/launch-outcome/take").get_json() == {}


def test_steams_log_has_one_reader():
    src = (ROOT / "app" / "launch_outcome.py").read_text(encoding="utf-8")
    assert "content_log" not in src and "open(" not in src


def test_the_desktop_dialog_reads_the_same_answer():
    """One derivation: the desktop's "Couldn't start" dialog shows the
    detector's own words through repair.js launchFailed — no second wording."""
    repair = (ROOT / "app/web/js/repair.js").read_text(encoding="utf-8")
    game = (ROOT / "app/web/js/views/game.js").read_text(encoding="utf-8")
    follow = repair.split("export function followLaunch", 1)[1]
    assert "getLaunchOutcome" in follow and "launchFailed(" in follow
    assert "isAsleep()" in follow
    assert "o.message" in follow and "o.next" in follow
    assert "followLaunch(g)" in game


def test_the_real_steam_sign_in_is_never_read_by_a_test():
    assert launch_outcome.steam_signed_in_real() is None
