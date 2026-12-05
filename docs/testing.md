# Testing

Run everything:

```powershell
.\.venv\Scripts\python -m pytest
```

There is no pytest configuration file; `tests/conftest.py` holds the shared
fixtures (the empty root `conftest.py` only anchors the rootdir). At the top
of each run, `pytest_report_header` warns when Node or headless Edge is
missing, because whole families of tests then skip.

## Layout

`tests/` holds about 205 `test_*.py` files plus helpers:

| Helper | Purpose |
|---|---|
| `tests/conftest.py` | Autouse fixtures: keep pytest's exception hooks, make the real wallpaper setter raise, pin the Windows region to DE. |
| `tests/node_suites.py` | Runs one `tests/js/*.test.mjs` file with `node`; a suite that ran zero tests fails. |
| `tests/cdp_driver.py` | A stdlib Chrome DevTools Protocol driver for headless Edge (`find_edge()`, `Browser`). |
| `tests/css_sources.py` | `resolve()` — the full CSS cascade (manifest imports in order + `motion.css`). |
| `tests/ui_sources.py` | Helpers for scanning the JS/HTML sources. |
| `tests/lock_probe.py` | Detects a write transaction held across a network call. |
| `tests/wallpaper_fake.py` | `FakeDesktop` for wallpaper tests. |

### Families

- **Backend unit tests** — most files. Network, registry, clock and
  process list are injected (constructor or function arguments, or entries in
  `app.config`), so tests never touch the internet or the real PC. Many use
  `create_app(tmp_path)` and Flask's test client.
- **Node suites** — `tests/js/*.test.mjs` (41 files), each wrapped by a
  `tests/test_*_js.py` that calls `node_suites.run`. They cover the pure
  front-end modules (`*-derive.js`, `fs-input.js`, `filters.js`, `money.js`,
  …). Each is a self-contained script; no npm packages.
- **Static guards** — tests that read source files and enforce project rules:
  `test_js_hygiene.py` (see [web-ui.md](web-ui.md#css)),
  `test_css_manifest.py`, `test_card_hover_clearance.py`,
  `test_card_glow.py`, `test_settings_schema.py`,
  `test_region_guards.py`, and others.
- **Headless-Edge UI nets** — `tests/test_ui_*.py` (26 files) start a real
  server on a throwaway data dir with outbound fetchers stubbed, then drive
  headless Edge over CDP:
  - `test_ui_interaction.py` — every route renders with no JS errors; every
    dialog's Escape path resolves its promise;
  - `test_ui_design_consistency.py` — alignment and cascade invariants;
  - `test_ui_rendering.py` — what is actually painted (light, clipping,
    fit);
  - `test_ui_window_sizes.py` — layouts across window widths and heights;
  - plus per-feature files (couch, wallpaper, restore, settings writes, …).
  If Edge is not installed they skip with a reason explaining what to check
  by hand.

### Running subsets

```powershell
.\.venv\Scripts\python -m pytest tests/test_watcher.py -q
.\.venv\Scripts\python -m pytest -k "not test_ui_" -q     # skip the browser nets
node tests/js/fs-input.test.mjs                             # one Node suite directly
```

### What the suite cannot check

Motion feel, real controllers, multi-monitor/HDR output, the tray and
global hotkeys need a person with the real app. The packaged build is checked
separately by `packaging/smoke_test.py`.

## Conventions visible in the tests

- Dependency injection everywhere instead of mocking frameworks.
- A test server always uses a temporary data directory, never the real
  `%APPDATA%` folder.
- UI seeds use enough games (with `owned = 1` and varied `last_played_at`)
  to fill walls and overflow shelves.
