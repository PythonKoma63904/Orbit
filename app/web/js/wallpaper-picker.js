// "Set as wallpaper" — the game page's picker (concept 1 of four approved,
// r25-wp-button: "a Set as wallpaper button on every game page, beside Play.
// It opens a small map of your two screens, you click the one you want").
//
// A map of the user's screens drawn to scale, each already showing the cut of this
// game's picture it would get; point at one and it lights up with an honest
// line about sharpness, click it and it is set. "Across both screens" puts one
// picture over all of them, cut to line up at the bezel. Everything about the
// picture is decided by the server (app/wallpaper.py) and the arithmetic of the
// map lives in wallpaper-derive.js; this file only draws and wires.
//
// It is the one dialog (dialogs.js `appPanel`): a screen on the map is a
// `<button data-v="<screen id>">`, so Esc, the backdrop, the global Esc
// handler and focus-return all work exactly as everywhere else.
import { appAlert, appPanel } from "./dialogs.js";
import { getWallpaperScreens, setWallpaper, undoWallpaper } from "./api.js";
import { showToast } from "./toast.js";
import { offerUndo } from "./undo-bar.js";
import { mediaUrl, WIDTHS } from "./game-art.js";
import { esc, cssUrl } from "./text.js";
import { screenMap, artPreview, qualityPill, hintText, spanHint, doneTitle,
         doneBody } from "./wallpaper-derive.js";

const TITLE = "Set as wallpaper";
const MAP_H = 170;
const RESTING_HINT = "Point at a screen to see how it will look, click to set it.";

function tileHTML(s) {
  const pill = qualityPill(s.fit);
  return `<button class="wp-screen" data-v="${esc(s.id)}"
      aria-label="Set on ${esc(s.name)}">
    <span class="wp-art"></span>
    <span class="wp-name"><span class="wp-name-txt">${esc(s.name)}</span>${
      s.primary ? '<span class="wp-pill wp-main">main</span>' : ""}</span>
    ${pill ? `<span class="wp-pill wp-q${pill.soft ? " soft" : ""}">${esc(pill.text)}</span>` : ""}
  </button>`;
}

/** Open the picker for `game`. `onBusy(true|false)` brackets the slow part
 *  (making a 4K picture takes a second or two) so the caller can say so. */
export async function openWallpaperPicker(game, { onBusy } = {}) {
  let data;
  try { data = await getWallpaperScreens(game.id); }
  catch (err) { appAlert(err.message, { title: TITLE }); return; }
  if (!data.screens?.length) {
    appAlert("orbit can't see any screens right now.", { title: TITLE });
    return;
  }
  if (!data.art) {
    appAlert(data.art_error || "This game has no picture on this PC yet.", { title: TITLE });
    return;
  }
  const { screens, art } = data;
  const src = mediaUrl(art.path, WIDTHS.hero);
  const many = screens.length > 1;
  const pending = appPanel({
    title: TITLE,
    modalClass: "wp-modal",
    bodyHTML: `
      <p class="wp-sub">${esc(game.title)} · ${art.w} × ${art.h} picture</p>
      <div class="wp-map" style="height:${MAP_H}px">${screens.map(tileHTML).join("")}</div>
      <p class="wp-hint">${RESTING_HINT}</p>`,
    buttons: many ? [{ label: screens.length === 2 ? "Across both screens"
                                                   : "Across all screens",
                       value: "span", kind: "primary" }] : [],
  });

  const dlg = document.getElementById("app-dialog");
  const map = dlg.querySelector(".wp-map");
  const hint = dlg.querySelector(".wp-hint");
  const tiles = new Map([...map.querySelectorAll(".wp-screen")]
    .map((el, i) => [screens[i].id, { el, s: screens[i] }]));

  // Each tile shows `which` crop of the picture (fit = its own, span = its
  // piece of the one picture across all screens) — and the pill tells the
  // truth about THAT crop: the 1440p screen is sharp on its own and 1.3x in a span.
  const paint = (which) => {
    for (const { el, s } of tiles.values()) {
      const fit = which === "span" ? s.span : s.fit;
      const artEl = el.querySelector(".wp-art");
      if (!fit) continue;
      const pill = qualityPill(fit), pillEl = el.querySelector(".wp-q");
      pillEl.textContent = pill.text;
      pillEl.classList.toggle("soft", pill.soft);
      const p = artPreview(fit.box, art, el.offsetWidth);
      artEl.style.backgroundImage = `url('${cssUrl(src)}')`;
      artEl.style.backgroundSize = p.size;
      artEl.style.backgroundPosition = p.position;
    }
  };
  // Drawn to scale at the width the dialog really has — measured, not
  // guessed, and again if the window changes while it is open.
  const layout = () => {
    const rects = screenMap(screens, map.clientWidth, MAP_H, 12);
    for (const r of rects) {
      Object.assign(tiles.get(r.id).el.style, {
        left: `${r.left}px`, top: `${r.top}px`,
        width: `${r.width}px`, height: `${r.height}px` });
    }
    paint(map.classList.contains("span") ? "span" : "fit");
  };
  const ro = new ResizeObserver(layout);
  ro.observe(map);
  layout();

  for (const { el, s } of tiles.values()) {
    const show = () => { hint.textContent = hintText(s, s.fit); };
    el.addEventListener("mouseenter", show);
    el.addEventListener("focus", show);
    el.addEventListener("mouseleave", () => { hint.textContent = RESTING_HINT; });
  }
  const across = dlg.querySelector('.dlg-row [data-v="span"]');
  if (across) {
    const on = () => { map.classList.add("span"); paint("span"); hint.textContent = spanHint(screens); };
    const off = () => { map.classList.remove("span"); paint("fit"); hint.textContent = RESTING_HINT; };
    across.addEventListener("mouseenter", on);
    across.addEventListener("focus", on);
    across.addEventListener("mouseleave", off);
    across.addEventListener("blur", off);
  }

  const target = await pending;
  ro.disconnect();
  if (!target) return;
  onBusy?.(true);
  try {
    const res = await setWallpaper(game.id, target);
    showToast({ title: doneTitle(res.title, res.set), body: doneBody(res.set),
                icon: "monitor" });
    offerUndo("Wallpaper changed", async () => {
      await undoWallpaper();
      showToast({ title: "Your old wallpaper is back", icon: "monitor" });
    }, { onError: (err) => appAlert(err.message, { title: TITLE }) });
  } catch (err) {
    appAlert(err.message, { title: TITLE });
  } finally {
    onBusy?.(false);
  }
}
