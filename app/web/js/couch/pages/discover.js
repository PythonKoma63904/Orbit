// Couch's Discover: what to play. Four tabs,
// each a shelf of art — and every rule is the desktop's own derive module:
//   Pick for me — recommend.js (the user's top genres, unplayed, not hidden)
//   Tonight     — players-derive (the party size set on Home, until 6 am)
//   Resume      — resume-derive (the game left off, away 14+ days)
//   Game Pass   — the catalog (an unofficial source; it can be unreachable)
// A on a library game opens its page; A on a Game Pass card is a hand-off,
// because adding a game to the wishlist is the desktop's own write.
import { getGamepassCatalog } from "../../api.js";
import { recommend } from "../../recommend.js";
import { tonightGames, tonightCount } from "../../players-derive.js";
import { resumeCandidate } from "../../resume-derive.js";
import { tonight } from "./home.js";
import { gameCard } from "./game-card.js";
import { HANDOFF } from "../../game-actions-derive.js";
import { showToast } from "../../toast.js";
import { shelfPage } from "./shelf-page.js";

export const DISCOVER_TABS = [
  { id: "pick", label: "Pick for me" },
  { id: "tonight", label: "Tonight" },
  { id: "resume", label: "Resume" },
  { id: "gamepass", label: "Game Pass" },
];

export function install(c) {
  return [shelfPage(c, {
    kind: "discover",
    features: ["nav-discover"],
    tabs: () => DISCOVER_TABS,
    unreachable: "Couldn't reach the Game Pass catalog right now — it's an unofficial source.",
    fetch: (_c, tab) => (tab === "gamepass" ? getGamepassCatalog().then((r) => r.games || []) : null),
    view(_c, tab, data) {
      if (tab === "pick") {
        const { genre, list } = recommend(c.all);
        return { head: genre ? `Unplayed, in ${genre} — your top genre` : "Nothing new to suggest yet",
          rows: [{ label: "Pick for me", items: list.map((g) => gameCard(g)) }],
          empty: "Play a few games and orbit can suggest what's next." };
      }
      if (tab === "tonight") {
        const n = tonightCount(tonight.get(), Date.now());
        const list = n ? tonightGames(c.all, n) : [];
        return { head: n ? `Tonight, ${n} of you` : "Set a party size on Home's Tonight row",
          rows: [{ label: "Tonight", items: list.map((g) => gameCard(g)) }],
          empty: n ? "Nothing in your library takes that many players." : "" };
      }
      if (tab === "resume") {
        const pick = resumeCandidate(c.all);
        return { head: pick ? `Last played ${pick.daysAgo} days ago` : "",
          rows: [{ label: "Pick up where you left off", items: pick ? [gameCard(pick.game)] : [] }],
          empty: "Nothing to pick up — you have played everything recently." };
      }
      const games = data || [];
      return { head: "Game Pass for PC — the catalog as Microsoft lists it",
        rows: [{ label: "Game Pass for PC", items: games.map((g) => ({ id: null, title: g.title,
          art: g.cover || null, note: "Game Pass", handoff: true })) }],
        empty: "The catalog is empty right now." };
    },
    open(c, card) {
      if (card.game) { c.openCouchDetail(card.game); return; }
      showToast({ title: HANDOFF, body: "Add it to your wishlist from Discover on the desktop.", icon: "dice" });
    },
  })];
}
