// Release calendar (wave 4) — the month ahead of the wishlist + upcoming
// games from followed studios. Data: wishlist rows already carry
// release_date (wave 2); studio releases via /api/studios/upcoming.
import { mediaUrl, WIDTHS } from "../game-art.js";
import { getWishlist, getStudiosUpcoming, openExternal } from "../api.js";
import { appChoice } from "../dialogs.js";
import { icon } from "../icons.js";
import { replaceHash } from "../router.js";
import { esc, localIso } from "../text.js";
import { bucketByDate, monthCells, monthLabel, monthName, shiftMonth,
         nextMonthWithEvents } from "../calendar-derive.js";

// How many release tiles one day shows before the rest fold into "+N more". A
// cell is 96px tall; four tiles in it would be too thin to read a title.
const MAX_TILES = 3;

export async function gatherEvents() {
  const [items, up] = await Promise.all([
    getWishlist().catch(() => []),
    getStudiosUpcoming().catch(() => ({ upcoming: [] })),
  ]);
  const events = [];
  for (const it of items) {
    if (it.release_date && !it.owned) {
      events.push({ date: it.release_date, title: it.title, kind: "wishlist",
                    cover: mediaUrl(it.cover_path, WIDTHS.card) || null,
                    href: `#/wl-game/${it.id}` });
    }
  }
  for (const u of (up.upcoming || [])) {
    events.push({ date: u.date, title: u.name, kind: "studio",
                  company: u.company, cover: u.cover_url,
                  url: `https://store.steampowered.com/search/?term=${encodeURIComponent(u.name)}` });
  }
  return events;
}

// One release: into the app (a wishlist game's page) or out to the store.
function openEvent(e) {
  if (!e) return;
  if (e.href) location.hash = e.href;
  else if (e.url) openExternal(e.url).catch(() => {});
}

export async function renderCalendar(view, rest = []) {
  // The machine's own today — `toISOString()` is the UTC date, which for the
  // first hour or two after local midnight is still yesterday: the calendar
  // opened on LAST month on the 1st and ringed the wrong day (V2-06).
  // The month you browsed to lives in the HASH (`#/calendar/2026-10`), the way
  // the Store keeps its tab (router.js `replaceHash`): Back from a release used
  // to rebuild this view from scratch and drop you on today's month again (QA
  // r31 P09). The sidebar's plain `#/calendar` still opens on today.
  let ym = /^\d{4}-\d{2}$/.test(rest[0] || "") ? rest[0] : localIso().slice(0, 7);
  const goMonth = (next) => { ym = next; replaceHash(`calendar/${ym}`); paint(); };
  const { loadingPane } = await import("../loading.js");
  view.innerHTML = loadingPane("Reading your release dates…");
  const events = await gatherEvents();
  if (!view.isConnected) return;
  const byDate = bucketByDate(events);

  // r7-calendar-empty: an empty month used to be thirty-one empty boxes with a
  // line apologising for them. Point at the next month that actually holds
  // something instead — with the game's art, so it's a thing to look forward
  // to rather than a void. Only when there IS something ahead; otherwise the
  // plain grid still draws (an honest "nothing scheduled" beats a fake promise).
  const emptyJump = (dir) => {
    const hit = nextMonthWithEvents(ym, byDate, dir);
    if (!hit) return "";
    const e = hit.event;
    const when = monthName(hit.ym, ym);
    // forward = something to look forward to; backward = there's nothing ahead
    // at all, so point at the most recent one instead of promising a future
    const line = dir > 0
      ? `The next one you're waiting for is <b>${esc(e.title)}</b>, in ${esc(when)}.`
      : `Nothing ahead either — the last one was <b>${esc(e.title)}</b>, in ${esc(when)}.`;
    return `<div class="cal-empty">
      <div class="cal-empty-month">${esc(monthLabel(ym))}</div>
      <h2>Nothing lands this month</h2>
      <p>${line}</p>
      ${e.cover ? `<img class="cal-empty-art" src="${esc(e.cover)}" alt="">` : ""}
      <button id="cal-jump" class="ghost" data-ym="${esc(hit.ym)}">${
        dir > 0 ? "Jump to" : "Back to"} ${esc(when)}</button>
    </div>`;
  };

  // A release tile. Two on one day used to sit EXACTLY on top of each other (each
  // was `position: absolute; inset: 0`): the later one hid the earlier, and the
  // earlier could not be reached at all (V2-07). They share the cell now.
  // A real `href`, so Tab stops on it and Enter opens it (it had none, and the
  // keyboard could not reach a single release — QA r31 P09). The click handler
  // still decides where it goes: a studio release leaves for the store through
  // openExternal, never by navigating the app's own window to a website.
  const tile = (e, i, iso) => `
    <a class="cal-ev" href="${esc(e.href || e.url || "#")}" data-iso="${iso}" data-i="${i}"
       data-tip="${esc(e.title)}${e.company ? ` — new from ${esc(e.company)}` : " — on your wishlist"}">
      ${e.cover ? `<img loading="lazy" src="${esc(e.cover)}" alt="">` : ""}
      <i>${esc(e.title)}</i>
      ${e.kind === "studio" ? `<b class="cal-studio">${esc(e.company || "studio")}</b>` : ""}
    </a>`;

  const dayTiles = (evs, iso) => {
    if (!evs.length) return "";
    // more than fit: the last slot becomes "+N more" rather than a fourth sliver
    const shown = evs.length > MAX_TILES ? evs.slice(0, MAX_TILES - 1) : evs;
    const more = evs.length - shown.length;
    return `<div class="cal-evs${evs.length > 1 ? " multi" : ""}">${shown.map((e, i) => tile(e, i, iso)).join("")}${more
      ? `<button class="cal-more" data-iso="${iso}"
           data-tip="${esc(evs.slice(shown.length).map((e) => e.title).join(" · "))}">+${more} more</button>`
      : ""}</div>`;
  };

  const paint = () => {
    const cells = monthCells(ym);
    const jump = emptyJump(1) || emptyJump(-1);
    const todayIso = localIso();
    view.innerHTML = `
      <header id="topbar">
        <button id="back" class="icon-btn">${icon("back")}</button>
        <h1 class="view-title">Release calendar</h1>
        <span class="spacer"></span>
        <span class="cal-nav">
        ${ym === todayIso.slice(0, 7) ? "" : `<button id="cal-today" class="ghost">Today</button>`}
        <button id="cal-prev" class="icon-btn" data-tip="Previous month">${icon("back", { size: 16 })}</button>
        <b id="cal-month" class="cal-month">${monthLabel(ym)}</b>
        <button id="cal-next" class="icon-btn" data-tip="Next month" data-tip-side="left" style="transform:scaleX(-1)">${icon("back", { size: 16 })}</button>
        </span>
      </header>
      ${jump}
      <div class="cal-wrap">
      <div class="cal-grid"${jump ? ' hidden' : ''}>
        ${["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map(
          (d) => `<div class="cal-dow">${d}</div>`).join("")}
        ${cells.map((c) => {
          if (!c) return `<div class="cal-cell empty"></div>`;
          const evs = byDate[c.iso] || [];
          const today = c.iso === todayIso;
          return `<div class="cal-cell${today ? " today" : ""}${evs.length ? " has-ev" : ""}">
            <span class="cal-day">${c.day}</span>
            ${dayTiles(evs, c.iso)}
          </div>`;
        }).join("")}
      </div>
      </div>
      <p class="hint" style="padding:0 var(--page-pad)">Wishlist games on their release
        day, plus upcoming games from studios you love (drawn from what you
        play most — unfollow on a studio's page).</p>`;
    view.querySelector("#back").addEventListener("click", () => history.back());
    view.querySelector("#cal-prev").addEventListener("click", () => goMonth(shiftMonth(ym, -1)));
    view.querySelector("#cal-next").addEventListener("click", () => goMonth(shiftMonth(ym, 1)));
    // Today is the plain route — the sidebar's link, which always means "now"
    view.querySelector("#cal-today")?.addEventListener("click", () => {
      ym = localIso().slice(0, 7);
      replaceHash("calendar");
      paint();
    });
    view.querySelector("#cal-jump")?.addEventListener("click", (ev) => {
      goMonth(ev.currentTarget.dataset.ym);
    });
    view.querySelectorAll(".cal-ev").forEach((a) => {
      a.addEventListener("click", (ev) => {
        ev.preventDefault();
        openEvent((byDate[a.dataset.iso] || [])[Number(a.dataset.i)]);
      });
    });
    // "+N more": every release of that day, in the app's own picker
    view.querySelectorAll(".cal-more").forEach((b) => {
      b.addEventListener("click", async () => {
        const evs = byDate[b.dataset.iso] || [];
        const day = Number(b.dataset.iso.slice(8));
        const picked = await appChoice({
          title: `${day} ${monthLabel(ym)}`,
          message: `${evs.length} releases on this day`,
          options: evs.map((e, i) => ({ label: e.title, value: String(i) })),
        });
        if (picked != null && picked !== "__cancel") openEvent(evs[Number(picked)]);
      });
    });
  };
  paint();
}
