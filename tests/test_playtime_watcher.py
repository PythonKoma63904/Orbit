

def test_no_process_scan_when_nothing_is_being_watched():
    """The loop ran psutil.process_iter over every process on the machine every
    5 seconds whether or not a game was being tracked — ~17,000 full
    enumerations a day, each opening a handle per process and catching
    AccessDenied for the protected ones, to answer a question nobody asked.
    """
    from app.playtime.watcher import PlaytimeWatcher
    calls = []

    def counting_paths():
        calls.append(1)
        return []

    w = PlaytimeWatcher(on_session_end=lambda *a: None,
                        process_paths=counting_paths)
    w.tick()
    w.tick()
    assert calls == [], (
        "the watcher enumerated OS processes with nothing tracked")

    w.track(1, r"C:\Games\Thing")      # now there is something to look for
    w.tick()
    assert len(calls) == 1, "a tracked game must still be polled"
