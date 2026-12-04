// The Wallpaper room (r25-wp-room, concept 2 of the four approved):
// "A page of its own: your two screens drawn to scale on top, a wall of every
// banner you own underneath. Drag a picture onto a screen. Drop it in the gap
// between them and it covers both screens as one scene."
//
// Built on what the game page's picker already is (wallpaper-picker.js): the
// same /api/wallpaper/screens map drawn to scale (wallpaper-derive.js
// screenMap), the same per-screen crop preview and softness pills, the same
// POST and the same Undo. What is new here is only the wall and the ways to
// get a picture from it onto a screen:
//   · DRAG — pointer events, not HTML5 drag and drop: a ghost of the tile
//     follows the pointer and whatever `[data-drop]` is under it is the
//     target (a screen id, or "span" for the ring round the screens);
//   · CLICK — click a picture to pick it up, then click a screen (or "Both
//     screens"). Works with a keyboard too: Enter picks, focus moves to the
//     screens, Enter sets, Esc puts the picture down.
// Everything about the picture itself — which part lands where, how soft it
// will look, what goes on screen — is the server's (app/wallpaper.py).
import { getGames, getWallpaperScreens, getWallpaperWall, setWallpaper,
         undoWallpaper } from "../api.js";
import { appAlert } from "../dialogs.js";
import { mediaUrl, WIDTHS } from "../game-art.js";
import { effectiveSecs } from "../game-signals.js";
import { icon } from "../icons.js";
import { errorPane, loadingPane } from "../loading.js";
import { onViewGone } from "../router.js";
import { esc, cssUrl, formatPlaytime } from "../text.js";
import { showToast } from "../toast.js";
import { offerUndo } from "../undo-bar.js";
import { screenMap, artPreview, qualityPill, hintText, spanHint, doneTitle,
         doneBody, mapHeight, WALL_FILTERS, wallGames, wallCounts, firstFilter,
         nowLabel, screenMarks } from "../wallpaper-derive.js";

const PAD = 18;        // the drop ring round the screens: "cover both"
const GAP = 26;        // the bezel gap on the map — wide enough to drop into
const DRAG_AFTER = 6;  // px of travel before a press becomes a drag

let lastFilter = null; // remembered across visits, not across launches

const REST = "Drag a picture onto a screen — or into the space round them to "
  + "cover both. No mouse? Click a picture, then a screen.";
const DRAGGING = "Drop it on a screen — or anywhere round them to cover both "
  + "screens as one picture.";

function tileHTML(g, path) {
  const hrs = formatPlaytime(effectiveSecs(g));
  return `<button class="wpr-tile" data-id="${g.id}" aria-label="${esc(g.title)}">
    <img class="wpr-tile-art" src="${esc(mediaUrl(path, WIDTHS.home))}" alt=""
      loading="lazy" decoding="async" draggable="false">
    ${g.logo_path
      ? `<img class="wpr-tile-logo" src="${esc(mediaUrl(g.logo_path, WIDTHS.logo))}"
           alt="" loading="lazy" draggable="false">`
      : `<span class="wpr-tile-title">${esc(g.title)}</span>`}
    ${hrs ? `<span class="wpr-tile-hrs">${esc(hrs)}</span>` : ""}
  </button>`;
}

function screenHTML(s, n) {
  return `<button class="wp-screen wpr-screen" data-drop="${esc(s.id)}"
      aria-label="Screen ${n}: ${esc(s.name)}">
    <span class="wp-art"></span>
    <span class="wp-name"><span class="wp-name-txt">${esc(s.name)}</span>${
      s.primary ? '<span class="wp-pill wp-main">main</span>' : ""}</span>
    <span class="wp-pill wp-q now"></span>
  </button>`;
}

export async function renderWallpaper(view) {
  view.innerHTML = loadingPane("Looking at your screens…");
  let desk, wall, games;
  try {
    [desk, wall, games] = await Promise.all(
      [getWallpaperScreens(), getWallpaperWall(), getGames()]);
  } catch (err) {
    if (!view.isConnected) return;
    view.innerHTML = errorPane(`orbit couldn't open the Wallpaper room. ${err.message}`);
    view.querySelector("[data-retry]")
      ?.addEventListener("click", () => renderWallpaper(view));
    return;
  }
  if (!view.isConnected) return;
  let screens = desk.screens || [];
  if (!screens.length) {
    view.innerHTML = errorPane("orbit can't see any screens right now.");
    view.querySelector("[data-retry]")
      ?.addEventListener("click", () => renderWallpaper(view));
    return;
  }
  const art = new Map((wall.games || []).map((w) => [w.id, w.path]));
  const byId = new Map(games.map((g) => [g.id, g]));
  const counts = wallCounts(games, art);
  let filter = lastFilter && counts[lastFilter] ? lastFilter : firstFilter(counts);
  const many = screens.length > 1;

  view.innerHTML = `
    <header id="topbar">
      <h1 class="view-title">Wallpaper</h1>
      <span class="segmented wpr-filters">${WALL_FILTERS.map(([k, label]) => `
        <button data-f="${k}" class="${k === filter ? "active" : ""}">${esc(label)}
          <span class="wpr-count">${counts[k]}</span></button>`).join("")}</span>
    </header>
    <div class="wpr">
      <section class="wpr-desk">
        <div class="wp-map wpr-map"${many ? ' data-drop="span"' : ""}>
          ${screens.map((s, i) => screenHTML(s, i + 1)).join("")}
        </div>
        <div class="wpr-bar">
          <p class="wpr-hint" aria-live="polite">${esc(REST)}</p>
          ${many ? `<button class="ghost wpr-both" data-drop="span">${icon("layers", { size: 15 })}
            ${screens.length === 2 ? "Both screens" : "All screens"}</button>` : ""}
        </div>
      </section>
      <div class="wpr-wall"><div class="wpr-grid"></div></div>
    </div>`;

  const root = view.querySelector(".wpr");
  const deskEl = view.querySelector(".wpr-desk");
  const map = view.querySelector(".wpr-map");
  const hint = view.querySelector(".wpr-hint");
  const grid = view.querySelector(".wpr-grid");
  const both = view.querySelector(".wpr-both");
  const screenEls = () => [...map.querySelectorAll(".wpr-screen")];
  const say = (text) => { hint.textContent = text; };
  let picked = null;      // the game picked up by a click, waiting for a screen
  let busy = false;       // a picture is being made and set
  let press = null;       // { id, tile, x, y, pointerId } from pointerdown
  let dragging = null;    // { id, tile, ghost, dx, dy, target } once it travelled
  let swallowClick = false;

  // ---- the wall ----
  const fillWall = () => {
    const list = wallGames(games, art, filter);
    grid.innerHTML = list.length
      ? list.map((g) => tileHTML(g, art.get(g.id))).join("")
      : `<p class="hint wpr-empty">${art.size
          ? "Nothing here yet — try another filter above."
          : "None of your games has a picture on this PC yet. Refresh metadata "
            + "from a game's ⋯ menu to fetch one."}</p>`;
    if (picked) grid.querySelector(`.wpr-tile[data-id="${picked}"]`)?.classList.add("picked");
    markTiles();
  };
  // "Screen 1" / "Screen 2" / "Both" on the picture that is on a screen now
  // (qa30-wp-marks). At REST, not on hover: it answers "which one is up there?",
  // and a mark that only shows under the pointer would have the user hovering
  // over hundreds of banners to find it. It is on one or two tiles at most, small, in
  // the corner the gradient already darkens — the art stays the content.
  const markTiles = () => {
    const marks = screenMarks(screens);
    for (const t of grid.querySelectorAll(".wpr-tile")) {
      const m = marks.get(Number(t.dataset.id));
      let chip = t.querySelector(".wpr-tile-on");
      if (!m) { chip?.remove(); continue; }
      if (!chip) {
        chip = document.createElement("span");
        chip.className = "wpr-tile-on";
        t.append(chip);
      }
      chip.innerHTML = `${icon("monitor", { size: 12 })}${esc(m.label)}`;
      chip.dataset.tip = m.tip;
    }
  };
  view.querySelector(".wpr-filters").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-f]");
    if (!b || b.dataset.f === filter) return;
    filter = lastFilter = b.dataset.f;
    for (const x of view.querySelectorAll(".wpr-filters button"))
      x.classList.toggle("active", x === b);
    fillWall();
    view.querySelector(".wpr-wall").scrollTop = 0;
  });

  // ---- what each screen shows: now, or the cut a picture would get ----
  const previews = new Map();         // game id -> Promise<screens payload>
  const preview = (id) => {
    if (!previews.has(id)) {
      previews.set(id, getWallpaperScreens(id).catch((err) => {
        previews.delete(id);
        throw err;
      }));
    }
    return previews.get(id);
  };
  // `show` = null (what is on the desk now) | { id, which: "fit" | "span" }
  let show = null;
  const paint = async () => {
    const want = show;
    const els = screenEls();
    if (!want) {
      els.forEach((el, i) => {
        const now = screens[i].now;
        const a = el.querySelector(".wp-art"), q = el.querySelector(".wp-q");
        const file = now?.file ? `/api/wallpaper/file/${now.file}` : "";
        a.style.backgroundImage = file ? `url('${cssUrl(file)}')` : "";
        a.style.backgroundSize = "cover";
        a.style.backgroundPosition = "center";
        q.textContent = now ? `Now: ${nowLabel(now)}` : nowLabel(now);
        q.className = "wp-pill wp-q now";
        el.classList.toggle("own", !now?.file);   // user's own picture: orbit can't show it
      });
      return;
    }
    let data;
    try { data = await preview(want.id); } catch { return; }
    if (show !== want || !view.isConnected) return;     // moved on meanwhile
    if (!data.art) return;
    const src = mediaUrl(data.art.path, WIDTHS.hero);
    els.forEach((el, i) => {
      const s = data.screens.find((x) => x.id === screens[i].id);
      const fit = s && (want.which === "span" ? s.span : s.fit);
      if (!fit) return;
      const p = artPreview(fit.box, data.art, el.offsetWidth);
      const a = el.querySelector(".wp-art"), q = el.querySelector(".wp-q");
      el.classList.remove("own");
      a.style.backgroundImage = `url('${cssUrl(src)}')`;
      a.style.backgroundSize = p.size;
      a.style.backgroundPosition = p.position;
      const pill = qualityPill(fit);
      q.textContent = pill.text;
      q.className = `wp-pill wp-q${pill.soft ? " soft" : ""}`;
    });
  };
  const setShow = (next) => {
    if (show?.id === next?.id && show?.which === next?.which) return;
    show = next;
    paint();
  };

  // ---- drawn to scale at the room there is ----
  const layout = () => {
    const w = map.clientWidth;             // the desk minus its page padding
    const maxH = Math.max(130, Math.min(340, Math.round(view.clientHeight * 0.36)));
    const h = mapHeight(screens, w, maxH, PAD);
    map.style.height = `${h}px`;
    const rects = screenMap(screens, w - 2 * PAD, h - 2 * PAD, GAP);
    const els = screenEls();
    rects.forEach((r, i) => Object.assign(els[i].style, {
      left: `${r.left + PAD}px`, top: `${r.top + PAD}px`,
      width: `${r.width}px`, height: `${r.height}px` }));
    paint();
  };
  // Next frame, not inside the callback: `layout()` sets the map's height,
  // which resizes the desk this observer watches — the "ResizeObserver loop
  // completed with undelivered notifications" error on every window resize
  // (QA r31 P10; the shelves' same fix is strip-nav.js).
  let queued = false;
  const ro = new ResizeObserver(() => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; if (view.isConnected) layout(); });
  });
  ro.observe(deskEl);
  ro.observe(view);
  // the ghost lives on <body>; leaving mid-drag must not strand it there
  onViewGone(view, () => { ro.disconnect(); dragging?.ghost.remove(); });
  fillWall();
  layout();

  // ---- picking up (the click path) ----
  const holdingLine = () => `${byId.get(picked)?.title || "This game"} — now click `
    + `the screen it goes on${many ? ", or Both screens" : ""}. Esc puts it back.`;
  const pick = (id, { keyboard = false } = {}) => {
    grid.querySelector(".wpr-tile.picked")?.classList.remove("picked");
    picked = picked === id ? null : id;
    root.classList.toggle("holding", !!picked);
    if (!picked) { setShow(null); say(REST); return; }
    grid.querySelector(`.wpr-tile[data-id="${id}"]`)?.classList.add("picked");
    setShow({ id, which: "fit" });
    say(holdingLine());
    if (keyboard) screenEls()[0]?.focus();
  };
  const drop = () => { if (picked) pick(picked); };

  // ---- setting it ----
  const refreshNow = async () => {
    try {
      const fresh = await getWallpaperScreens();
      if (!view.isConnected) return;
      const now = new Map(fresh.screens.map((s) => [s.id, s.now]));
      screens = screens.map((s) => ({ ...s, now: now.get(s.id) ?? null }));
      markTiles();
      if (!show) paint();
    } catch { /* the toast already said what happened */ }
  };
  const setOn = async (id, target) => {
    if (busy) return;
    busy = true;
    root.classList.add("busy");
    say("Making the picture for your screens…");
    try {
      const res = await setWallpaper(id, target);
      showToast({ title: doneTitle(res.title, res.set), body: doneBody(res.set),
                  icon: "monitor" });
      offerUndo("Wallpaper changed", async () => {
        await undoWallpaper();
        showToast({ title: "Your old wallpaper is back", icon: "monitor" });
        refreshNow();
      }, { onError: (err) => appAlert(err.message, { title: "Wallpaper" }) });
      picked = null;
      grid.querySelector(".wpr-tile.picked")?.classList.remove("picked");
      root.classList.remove("holding");
      show = null;
      await refreshNow();
      paint();
      say(REST);
    } catch (err) {
      say(picked ? holdingLine() : REST);   // still picked up: another screen can be tried
      appAlert(err.message, { title: "Wallpaper" });
    } finally {
      busy = false;
      root.classList.remove("busy");
    }
  };

  // screens + "Both screens": a click sets whatever is picked up
  const aim = (target) => {
    if (busy) return;
    if (!picked) {
      say("Pick a picture from the wall below first — or drag one onto a screen.");
      return;
    }
    setOn(picked, target);
  };
  screenEls().forEach((el, i) => {
    const s = screens[i];
    el.addEventListener("click", (e) => { e.stopPropagation(); aim(s.id); });
    const point = () => {
      if (!picked || dragging) return;
      setShow({ id: picked, which: "fit" });
      preview(picked).then((d) => {
        const fit = d.screens.find((x) => x.id === s.id)?.fit;
        if (fit && picked && !dragging) say(hintText(s, fit));
      }).catch(() => {});
    };
    el.addEventListener("mouseenter", point);
    el.addEventListener("focus", point);
  });
  if (both) {
    both.addEventListener("click", () => aim("span"));
    const on = () => {
      if (!picked || dragging) return;
      map.classList.add("span");
      setShow({ id: picked, which: "span" });
      preview(picked).then((d) => {
        if (picked && !dragging) say(spanHint(d.screens));
      }).catch(() => {});
    };
    const off = () => {
      if (dragging) return;
      map.classList.remove("span");
      if (picked) setShow({ id: picked, which: "fit" });
    };
    both.addEventListener("mouseenter", on);
    both.addEventListener("focus", on);
    both.addEventListener("mouseleave", off);
    both.addEventListener("blur", off);
  }

  // ---- dragging ----
  const targetAt = (x, y) => {
    const el = document.elementFromPoint(x, y)?.closest("[data-drop]");
    return el && view.contains(el) ? el.dataset.drop : null;
  };
  const light = (target) => {
    if (dragging.target === target) return;
    dragging.target = target;
    for (const el of screenEls()) el.classList.toggle("drop", el.dataset.drop === target);
    map.classList.toggle("span", target === "span");
    both?.classList.toggle("drop", target === "span");
    if (!target) { setShow(null); say(DRAGGING); return; }
    const s = screens.find((x) => x.id === target);
    setShow({ id: dragging.id, which: target === "span" ? "span" : "fit" });
    preview(dragging.id).then((d) => {
      if (!dragging || dragging.target !== target) return;
      if (target === "span") { say(spanHint(d.screens)); return; }
      const fit = d.screens.find((x) => x.id === target)?.fit;
      if (fit) say(hintText(s, fit));
    }).catch(() => {});
  };
  const endDrag = (commit) => {
    const d = dragging;
    dragging = null;
    d.ghost.remove();
    d.tile.classList.remove("lifted");
    root.classList.remove("dragging");
    for (const el of screenEls()) el.classList.remove("drop");
    map.classList.remove("span");
    both?.classList.remove("drop");
    if (commit && d.target) { setOn(d.id, d.target); return; }
    setShow(picked ? { id: picked, which: "fit" } : null);
    say(picked ? holdingLine() : REST);
  };
  grid.addEventListener("pointerdown", (e) => {
    const tile = e.target.closest(".wpr-tile");
    if (!tile || e.button !== 0 || busy) return;
    press = { id: Number(tile.dataset.id), tile, x: e.clientX, y: e.clientY,
              pointerId: e.pointerId };
  });
  grid.addEventListener("pointermove", (e) => {
    if (!press || press.dead || e.pointerId !== press.pointerId) return;
    if (!dragging) {
      if (Math.hypot(e.clientX - press.x, e.clientY - press.y) < DRAG_AFTER) return;
      if (picked) pick(picked);              // a new picture in hand puts the old one down
      const r = press.tile.getBoundingClientRect();
      const ghost = press.tile.cloneNode(true);
      ghost.className = "wpr-tile wpr-ghost";
      ghost.removeAttribute("data-id");
      ghost.setAttribute("aria-hidden", "true");
      Object.assign(ghost.style, { width: `${r.width}px`, height: `${r.height}px` });
      document.body.append(ghost);
      dragging = { id: press.id, tile: press.tile, ghost, target: undefined,
                   dx: press.x - r.left, dy: press.y - r.top };
      try { press.tile.setPointerCapture(e.pointerId); } catch { /* gone */ }
      press.tile.classList.add("lifted");
      root.classList.add("dragging");
      preview(press.id).catch(() => {});      // start cutting the preview now
      light(null);
    }
    dragging.ghost.style.transform =
      `translate(${e.clientX - dragging.dx}px, ${e.clientY - dragging.dy}px) scale(.86) rotate(-2deg)`;
    light(targetAt(e.clientX, e.clientY));
  });
  const release = (e, commit) => {
    if (!press || e.pointerId !== press.pointerId) return;
    const { dead } = press;
    press = null;
    if (!dragging && !dead) return;
    // the click this press ends in is the drop (or the cancelled drag), not a
    // pick — and only that one
    swallowClick = true;
    setTimeout(() => { swallowClick = false; }, 0);
    if (dragging) endDrag(commit);
  };
  grid.addEventListener("pointerup", (e) => release(e, true));
  grid.addEventListener("pointercancel", (e) => release(e, false));
  grid.addEventListener("click", (e) => {
    const tile = e.target.closest(".wpr-tile");
    if (swallowClick) { swallowClick = false; return; }
    if (!tile || busy) return;
    pick(Number(tile.dataset.id), { keyboard: e.detail === 0 });
  });

  root.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (dragging) {
      // Still held: moving on must not start another drag, and letting go
      // over the same picture must not pick it (QA r31 P10) — the release
      // still swallows the click it ends in.
      press.dead = true;
      endDrag(false);
      e.stopPropagation();
      return;
    }
    if (picked) {
      const back = grid.querySelector(".wpr-tile.picked");
      drop();
      back?.focus({ preventScroll: true });
      e.stopPropagation();
    }
  });
}
