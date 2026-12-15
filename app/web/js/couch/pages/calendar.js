// Couch's Calendar (nav-calendar): the release calendar as
// art — the unowned games on the wishlist with a date, and the upcoming games
// from the studios the user follows. The events are calendar-derive `eventsOf` (the
// desktop's own derivation); the windows are `upcomingWindow` and a date sort.
// A on a wishlist release opens its wishlist page; a studio's release is a store
// page, so it is a hand-off line.
import { getWishlist, getStudiosUpcoming } from "../../api.js";
import { eventsOf, upcomingWindow } from "../../calendar-derive.js";
import { formatDate, localIso } from "../../text.js";
import { showToast } from "../../toast.js";
import { HANDOFF } from "../../game-actions-derive.js";
import { blip } from "../parts.js";
import { shelfPage } from "./shelf-page.js";

export const CALENDAR_TABS = [
  { id: "soon", label: "Next 60 days" },
  { id: "all", label: "Everything dated" },
];

const wishId = (ev) => Number(String(ev.href || "").split("/").pop()) || null;

function eventCard(ev) {
  const who = ev.kind === "studio" ? (ev.company || "From a studio you follow") : "On your wishlist";
  return { id: wishId(ev), title: ev.title, ev, art: ev.cover || null,
           note: `${formatDate(ev.date) || ev.date} · ${who}` };
}

export function install(c) {
  return [shelfPage(c, {
    kind: "calendar",
    features: ["nav-calendar"],
    tabs: () => CALENDAR_TABS,
    unreachable: "Couldn't reach your wishlist or the studios right now.",
    // Both answers are needed for the calendar, so either failing is a failure
    // (never a calendar with its studio half silently missing).
    fetch: () => Promise.all([getWishlist(), getStudiosUpcoming()])
      .then(([items, up]) => eventsOf(items, up)),
    view(_c, tab, events) {
      const today = localIso(new Date());
      const list = tab === "soon"
        ? upcomingWindow(events, today, { days: 60, cap: 200 })
        : [...events].filter((e) => e.date).sort((a, b) => a.date.localeCompare(b.date));
      return {
        head: tab === "soon" ? "Releases in the next 60 days" : "Every dated release",
        rows: [{ label: tab === "soon" ? "Coming up" : "Dated", items: list.map(eventCard) }],
        empty: "Nothing dated on your wishlist, and no studio releases in view.",
      };
    },
    open(c2, card) {
      if (card.ev.kind === "wishlist" && card.id != null) {
        blip("select");
        c2.openScreen({ kind: "wishlist-game", id: card.id });
        c2.renderStage();
        return;
      }
      showToast({ title: HANDOFF, body: "Studio releases open in the store, from the desktop.", icon: "calendar" });
    },
  })];
}
