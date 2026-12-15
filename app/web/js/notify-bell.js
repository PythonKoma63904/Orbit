// Notification bell: toasts vanish fast — the bell
// in the sidebar header keeps them. The badge counts unread (notices +
// wishlist price drops); the panel lists the recent feed and opening it
// marks everything read. With the "silent" notification style this panel IS
// the only surface; with toasts it's the archive.
import { mediaUrl, WIDTHS } from "./game-art.js";
import { icon } from "./icons.js";
import { esc, formatDate } from "./text.js";
import { fmtMoney } from "./money.js";
import { placeChrome } from "./topbar.js";

let unread = 0;
let panelEl = null;        // the panel, once initBell has built it

// Notices were stored with an emoji at the front of the title ("<gift> Free:
// …") and three freebie notices still carry one. Windows emoji are
// banned in the UI, so every place that PAINTS a notice title goes
// through this — the bell rows and the toasts both. Only a LEADING run goes:
// the monochrome glyphs the UI uses on purpose (★ ✓ → …) are text-presentation
// and are not touched.
const LEADING_EMOJI =
  /^(?:\p{Emoji_Presentation}|\p{Extended_Pictographic}\uFE0F|\p{Emoji_Modifier}|\u200D)+\s*/u;
export const noticeTitle = (title) => String(title ?? "").replace(LEADING_EMOJI, "");

// In the panel an achievement row sits under the "Achievements" heading with
// orbit's trophy on it, so the stored "Achievement unlocked — " prefix said
// nothing — and it filled the row, so 33 rows read the same cut-off words and
// the achievement's NAME was the part lost. The prefix is written
// by app/achievement_poll.py and the orbit-badge route; a toast keeps it.
const rowTitle = (n) => {
  const t = noticeTitle(n.title);
  return n.kind === "achievement" ? t.replace(/^Achievement unlocked\s*[—–-]\s*/, "") : t;
};

/** A "did you rename this game's folder?" notice (kind `moved`, left by an
 *  automatic scan) opens the question in orbit — it has no web page to open.
 *  The toast tick (app.js) and the bell rows both call this one. */
export function askRenamed() {
  if (panelEl) panelEl.hidden = true;
  import("./folder-review.js")
    .then((m) => m.askAboutRenamedFolders())
    .catch(async (err) => {
      const { appAlert } = await import("./dialogs.js");
      appAlert(err.message);
    });
}

/** Close the panel if it is open. True when it was — the global Escape handler
 *  (app.js) asks, so one press closes the top layer and nothing under it. */
export function closeBellPanel() {
  if (!panelEl || panelEl.hidden) return false;
  panelEl.hidden = true;
  return true;
}

export function initBell() {
  const host = document.getElementById("sidebar");   // created in the rail; placeChrome moves it
  if (!host || document.getElementById("bell")) return;
  const btn = document.createElement("button");
  btn.id = "bell";
  btn.dataset.tip = "Notifications";
  btn.innerHTML = `${icon("bell", { size: 16 })}<span id="bell-badge" hidden></span>`;
  host.append(btn);
  placeChrome();                 // the top bar keeps it, when that is the navigation
  const panel = document.createElement("div");
  panel.id = "bell-panel";
  panel.hidden = true;
  // On <body>, NOT in the sidebar. `#sidebar` is a z-index-5 stacking context,
  // so a panel inside it is painted under every page element at z >= 5 — the
  // Backlog's sticky filter bar, the library filter panel (50), the toolbar
  // popovers — wherever the two overlap. The hover card and the dropdown live
  // on <body> for the same reason; the panel is placed from the bell instead.
  document.body.append(panel);
  panelEl = panel;
  const place = () => {
    const r = btn.getBoundingClientRect();
    const w = panel.offsetWidth;
    panel.style.top = `${Math.round(r.bottom + 12)}px`;
    panel.style.left =
      `${Math.round(Math.max(16, Math.min(r.right - w, innerWidth - w - 16)))}px`;
  };

  const paint = () => {
    const b = btn.querySelector("#bell-badge");
    b.hidden = !unread;
    b.textContent = unread > 9 ? "9+" : String(unread);
  };

  const refresh = async () => {
    try {
      const { getNotices, getWishlistDrops } = await import("./api.js");
      const [n, d] = await Promise.all([
        getNotices().catch(() => ({ unseen: [] })),
        getWishlistDrops().catch(() => ({ unseen: [] }))]);
      unread = (n.unseen?.length || 0) + (d.unseen?.length || 0);
      paint();
    } catch { /* transient — next poll */ }
  };

  const openPanel = async () => {
    panel.hidden = false;
    place();
    panel.innerHTML = `<p class="hint">Loading…</p>`;
    let api, hist, drops;
    try {
      api = await import("./api.js");
      [hist, drops] = await Promise.all([
        api.getNoticesHistory().catch(() => ({ notices: [] })),
        api.getWishlistDrops().catch(() => ({ unseen: [] }))]);
    } catch {
      // never leave "Loading…" stuck — say what happened instead
      panel.innerHTML = `<p class="hint">Couldn’t load notifications — try again.</p>`;
      return;
    }
    const { ackAllNotices, ackWishlistDrop, openExternal } = api;
    const rows = [
      ...(drops.unseen || []).map((d) => ({
        title: `${d.title} — ${fmtMoney(d.notified_price_cents ?? 0, d.currency)}`,
      icon: "bell",
        body: d.last_price_shop || "price drop",
        // there is no notified_at column — every price-drop row in the panel
        // showed a blank date. last_checked_at is when we saw this price.
        url: d.last_price_url, unseen: true, at: d.last_checked_at,
        kind: "drop", image: mediaUrl(d.cover_path, WIDTHS.thumb) || null })),
      ...(hist.notices || []).map((n) => ({
        title: rowTitle(n), body: n.body, url: n.url, kind: n.kind,
        image: n.image || null,
        unseen: !n.seen_at, at: n.created_at })),
    ];
    panel.replaceChildren();
    const head = document.createElement("div");
    head.className = "bell-head";
    head.innerHTML = `<b>Notifications</b>`;
    panel.append(head);
    if (!rows.length) {
      const p = document.createElement("p");
      p.className = "hint";
      p.textContent = "Nothing yet — release days, freebies and price drops land here.";
      panel.append(p);
    }
    // Grouped, and told apart at a glance .
    // The picture is the GAME'S own art wherever a notice carries one; what
    // KIND of news it is rides on the border colour — green for free, amber
    // for a price cut — which is a rule, not an invention:
    //   "for the Offers and Deals i would make the Picture the game the Border
    //    indicating What it is: green for free, yellow sale yk what i mean."
    // Achievements get orbit's own trophy on a purple-black tile instead,
    // because an achievement's news is orbit's, not a shop's.
    const GROUPS = [
      ["Achievements", ["achievement"]],
      ["Offers & deals", ["freebie", "freenow", "bundle", "drop"]],
      ["Coming out", ["release"]],
      // A game the user owns or played reached 1.0 — quiet (app.js never
      // toasts it), so it waits here
      ["Out of Early Access", ["early_access"]],
      ["Your folders", ["moved"]],
      ["orbit updates", ["update"]],
    ];
    const seen = new Set();
    const paintRow = (r) => {
      const el = document.createElement("button");
      const tone = r.kind === "freebie" || r.kind === "freenow" ? "free"
        : r.kind === "drop" || r.kind === "bundle" ? "sale"
          : r.kind === "achievement" ? "ach"
            // orbit's own questions wear the accent, not a shop colour
            : r.kind === "moved" || r.kind === "update" ? "folder" : "soon";
      el.className = `bell-item tone-${tone}` + (r.unseen ? " unseen" : "");
      const art = r.kind !== "achievement" && r.image
        ? `<img class="bell-art" loading="lazy" src="${esc(r.image)}" alt="">`
        : `<span class="bell-art bell-glyph">${icon(
          r.kind === "achievement" ? "trophy"
            : r.kind === "update" ? "download"
            : r.kind === "early_access" ? "rocket"
            : tone === "folder" ? "folder"
            : tone === "free" ? "sparkles"
              : tone === "sale" ? "tag" : "calendar", { size: 17 })}</span>`;
      el.innerHTML = `${art}<span class="bell-txt">
          <b>${esc(r.title)}</b>
          ${r.body ? `<span>${esc(r.body)}</span>` : ""}
        </span><time>${formatDate(r.at) ?? ""}</time>`;
      if (r.kind === "moved") {
        el.addEventListener("click", askRenamed);
      } else if (r.kind === "update") {
        el.addEventListener("click", () => {
          import("./update.js").then((m) => m.restartToUpdate()).catch(() => {});
        });
      } else if (r.url?.startsWith("#/")) {
        // a page in orbit (the game that left Early Access), not a website
        el.addEventListener("click", () => {
          panel.hidden = true;
          location.hash = r.url;
        });
      } else if (r.url) {
        el.addEventListener("click",
          () => { openExternal(r.url).catch(() => {}); });
      }
      return el;
    };
    for (const [label, kinds] of GROUPS) {
      const mine = rows.filter((r) => kinds.includes(r.kind));
      if (!mine.length) continue;              // an empty group is not shown
      const h = document.createElement("div");
      h.className = "bell-group";
      h.innerHTML = `${esc(label)}<span>${mine.length}</span>`;
      panel.append(h);
      for (const r of mine.slice(0, 20)) { seen.add(r); panel.append(paintRow(r)); }
    }
    const rest = rows.filter((r) => !seen.has(r)).slice(0, 10);
    if (rest.length) {
      const h = document.createElement("div");
      h.className = "bell-group";
      h.innerHTML = `Everything else<span>${rest.length}</span>`;
      panel.append(h);
      for (const r of rest) panel.append(paintRow(r));
    }
    // opening the panel = read (badge clears; items stay listed)
    ackAllNotices().catch(() => {});
    for (const d of drops.unseen || []) ackWishlistDrop(d.id).catch(() => {});
    unread = 0;
    paint();
  };

  btn.addEventListener("click", () => {
    if (panel.hidden) openPanel();
    else panel.hidden = true;
  });
  document.addEventListener("click", (ev) => {
    if (!panel.hidden && !panel.contains(ev.target)
        && !btn.contains(ev.target)) panel.hidden = true;
  });
  // It no longer lives inside the sidebar, so it no longer vanishes with it:
  // a new page (or couch mode, which hides the sidebar) must not wear it, and
  // a resized window must not leave it where the bell used to be.
  addEventListener("hashchange", () => { panel.hidden = true; });
  addEventListener("resize", () => { if (!panel.hidden) place(); });
  refresh();
  setInterval(refresh, 60000);
}
