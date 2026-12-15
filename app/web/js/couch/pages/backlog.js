// Couch's Backlog: THE pile — the games the user
// plans to play or is playing — not a filtered wall. The rules are the desktop's
// backlog-derive: pileGames (what is in the pile), applyMood (the MOODS chips),
// sortPile (PILE_SORTS). LB/RB walk the moods (Everything first); RT changes the
// order, and the head line says which one is on.
import { pileGames, sortPile, PILE_SORTS, MOODS, applyMood, backlogPool } from "../../backlog-derive.js";
import { gameCard } from "./game-card.js";
import { shelfPage } from "./shelf-page.js";

const ALL = { id: "all", label: "Everything" };
let sortId = "best";            // the order the user picked this session (RT), kept across visits

const sortWord = (id) => PILE_SORTS.find((s) => s.id === id)?.label || "Best first";

export function install(c) {
  return [shelfPage(c, {
    kind: "backlog",
    features: ["nav-backlog"],
    tabs: () => [ALL, ...MOODS.map((m) => ({ id: m.id, label: m.label }))],
    view(_c, tab) {
      // the SAME pool as the desktop Backlog: store copies merged unless the user
      // turned merging off (backlog-derive backlogPool, one derivation)
      const pile = pileGames(backlogPool(c.all, c.display ?? {}));
      const mood = tab === "all" ? "" : tab;
      const list = sortPile(applyMood(pile, mood), sortId);
      return {
        head: `${list.length} ${list.length === 1 ? "game" : "games"} in the pile · ${sortWord(sortId)} · RT changes the order`,
        rows: [{ label: tab === "all" ? "Your backlog" : MOODS.find((m) => m.id === tab)?.label || "", items: list.map((g) => gameCard(g)) }],
        empty: pile.length
          ? "Nothing in the pile fits that mood."
          : "Your pile is empty. Games you plan to play, or are playing, land here.",
      };
    },
    open(c2, card) { c2.openCouchDetail(card.game); },
    symbols: {
      label: () => `Order: ${sortWord(sortId)}`,
      run() {
        const i = PILE_SORTS.findIndex((s) => s.id === sortId);
        sortId = PILE_SORTS[(i + 1) % PILE_SORTS.length].id;
      },
    },
  })];
}
