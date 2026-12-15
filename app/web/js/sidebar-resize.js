// Drag the sidebar wider or narrower.
//
// `--sidebar-w` is already the single source for the rail's width AND for the
// left offset of the fixed hero, the now-playing dock and the topbar
// (the token table in the surface stylesheets), so the whole app follows one
// number. That is what makes this a stored value rather than a refactor: set
// the custom property and everything that reads it moves together.
//
// The width is written to `display.sidebar_w` so it survives a restart, and
// saved once on RELEASE — not on every mousemove. Dragging fires hundreds of
// events, and the colour picker already taught this codebase what a PUT per
// step does to the settings file (app/atomic.py's docstring). The keyboard is
// the same: a held arrow key is a drag, so it saves once the keys go quiet.
// Only `sidebar_w` / `wall_only` are sent — never a `display` read earlier,
// which is how a resize used to undo a toggle made in Settings (FE-4).
import { saveDisplay } from "./api.js";
import { icon } from "./icons.js";
import { applyWallOnly, wallOnly } from "./theme.js";
import { navStyle } from "./topbar.js";

const MIN = 180;      // below this the count pills collide with the labels
const MAX = 420;      // beyond this the rail is eating the artwork
const DEFAULT = 230;
// ...and never more than this share of the WINDOW. 420px at the 960px minimum
// left the covers 540 (O14); orbit is used tiled and snapped, so the cap
// follows the window and is re-applied when it is resized.
const MAX_SHARE = 0.3;
const KEY_SAVE_MS = 600;

/** The widest the rail may be in a window this wide (pure, for the tests). */
export function maxWidthFor(windowWidth) {
  return Math.max(MIN, Math.min(MAX, Math.round(windowWidth * MAX_SHARE)));
}
const clamp = (n) => Math.max(MIN, Math.min(maxWidthFor(window.innerWidth),
                                             Math.round(n)));

// The width the user chose. What is DRAWN may be less while the window is small —
// growing the window back brings the user's width back, and only a drag changes it.
let wanted = DEFAULT;

function setWidth(px) {
  document.documentElement.style.setProperty("--sidebar-w", `${clamp(px)}px`);
}

/** Apply the stored width at boot. Safe to call before the sidebar exists. */
export function applyStoredSidebarWidth(display) {
  const w = Number(display?.sidebar_w);
  if (Number.isFinite(w) && w > 0) { wanted = w; setWidth(w); }
}

/** Add the drag handle. Idempotent — a second call is a no-op. */
export function mountSidebarResizer() {
  const rail = document.getElementById("sidebar");
  if (!rail || rail.querySelector(".sb-grip")) return;

  const grip = document.createElement("div");
  grip.className = "sb-grip";
  // No `title=` (native tooltips are banned); [data-tip] would be clipped by the rail's own
  // overflow, so the affordance is the cursor and the hover line.
  grip.setAttribute("role", "separator");
  grip.setAttribute("aria-label", "Drag to resize the sidebar");
  grip.tabIndex = 0;
  rail.appendChild(grip);

  let dragging = false;
  let keyTimer = 0;

  const drawn = () => parseInt(getComputedStyle(document.documentElement)
    .getPropertyValue("--sidebar-w"), 10);

  const move = (ev) => {
    if (!dragging) return;
    ev.preventDefault();
    setWidth(ev.clientX);
  };

  // pointercancel too: Windows cancels a pointer when a touch turns into a
  // scroll or the window loses capture, and without it the drag never ended —
  // the page stayed unselectable and dead to clicks (`sb-resizing`) (FE-15).
  const stop = () => {
    if (!dragging) return;
    dragging = false;
    document.body.classList.remove("sb-resizing");
    window.removeEventListener("pointermove", move);
    window.removeEventListener("pointerup", stop);
    window.removeEventListener("pointercancel", stop);
    save();
  };

  function save() {
    clearTimeout(keyTimer);
    const px = drawn();
    if (!Number.isFinite(px)) return;
    wanted = px;
    saveDisplay({ sidebar_w: px })
      .catch(() => { /* the width on screen is already applied */ });
  }

  grip.addEventListener("pointerdown", (ev) => {
    ev.preventDefault();
    dragging = true;
    // While dragging, kill text selection and pointer-events on the content —
    // otherwise the cursor picks up game titles and the drag stutters over
    // any iframe (the Home trailer) it crosses.
    document.body.classList.add("sb-resizing");
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", stop);
    window.addEventListener("pointercancel", stop);
  });

  // Double-click snaps back, which is the standard escape hatch for a rail
  // dragged somewhere silly.
  grip.addEventListener("dblclick", () => { setWidth(DEFAULT); save(); });

  // Keyboard, because the rail is reachable by Tab and a drag is not.
  grip.addEventListener("keydown", (ev) => {
    const step = ev.key === "ArrowLeft" ? -16 : ev.key === "ArrowRight" ? 16 : 0;
    if (!step) return;
    ev.preventDefault();
    setWidth((drawn() || DEFAULT) + step);
    // one save once the keys go quiet — a held arrow used to PUT per repeat
    clearTimeout(keyTimer);
    keyTimer = setTimeout(save, KEY_SAVE_MS);
  });

  // Bound once for the window's life (this whole function runs once).
  window.addEventListener("resize", () => setWidth(wanted));

  mountWallOnly();
}

/**
 * Wall-only mode: the whole rail goes, and TWO ways back that do not need it.
 *
 * A switch that hides its own way back is a trap, so the escape hatch is built
 * outside the sidebar (on <body>, since the sidebar is `display: none`) and is
 * drawn for as long as the mode is on — not revealed on hover, which is the
 * same trap wearing a delay. Ctrl+B is the second way, and Settings →
 * Appearance → Sidebar is the third.
 *
 * Called once, from mountSidebarResizer, which app.js calls once at boot — so
 * the keydown below is bound once for the life of the window, never per view
 * (test_leaving_a_view_leaves_no_listener_behind).
 */
function mountWallOnly() {
  if (document.getElementById("wall-only-out")) return;
  const out = document.createElement("button");
  out.id = "wall-only-out";
  out.hidden = !wallOnly();          // boot already applied the stored value
  out.dataset.tip = "Show the sidebar (Ctrl+B)";
  out.setAttribute("aria-label", "Show the sidebar");
  out.innerHTML = icon("chevronRight", { size: 13 });
  document.body.append(out);
  out.addEventListener("click", () => setWallOnly(false));

  document.addEventListener("keydown", (ev) => {
    if (!(ev.ctrlKey || ev.metaKey) || ev.altKey) return;
    if ((ev.key || "").toLowerCase() !== "b") return;
    // Couch mode has no sidebar to toggle, and it owns the whole window.
    if (document.body.classList.contains("fs-active")) return;
    // With the top bar there is no rail for wall-only to take away.
    if (navStyle() === "topbar") return;
    ev.preventDefault();
    setWallOnly(!wallOnly());
  });
}

/** Flip the mode, live, and remember it. Exported for Settings' own switch. */
export function setWallOnly(on) {
  applyWallOnly(on);
  saveDisplay({ wall_only: !!on })
    .catch(() => { /* the window on screen is already right */ });
}
