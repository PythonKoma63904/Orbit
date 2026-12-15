// Couch's Storage (nav-storage): what the installs take up,
// as the art of each game. The numbers are storage-derive's (formatSize,
// storageStats) and the quiet line is storage-derive's quietPhrase — the same
// words the desktop's "Free up space" page prints. Biggest and Quietest are two
// orders of the same list. Measuring is the desktop's (a long read, not a pad
// button), so the page says so and does not start it.
import { getStorage } from "../../api.js";
import { formatSize, storageStats, quietPhrase } from "../../storage-derive.js";
import { lastPlayedMax } from "../../game-signals.js";
import { mediaUrl, WIDTHS } from "../../game-art.js";
import { gameCard } from "./game-card.js";
import { shelfPage } from "./shelf-page.js";
import { showToast } from "../../toast.js";

export const STORAGE_TABS = [
  { id: "big", label: "Biggest" },
  { id: "quiet", label: "Quietest" },
];

// Biggest first (unmeasured last); Quietest is the one not opened for longest.
export function storageOrder(rows, tab) {
  const list = [...(rows || [])];
  if (tab === "quiet") {
    return list.sort((a, b) => String(lastPlayedMax(a) || "").localeCompare(String(lastPlayedMax(b) || "")));
  }
  return list.sort((a, b) => (b.install_size_bytes ?? -1) - (a.install_size_bytes ?? -1));
}

export function install(c) {
  return [shelfPage(c, {
    kind: "storage",
    features: ["nav-storage"],
    tabs: () => STORAGE_TABS,
    unreachable: "Couldn't read your installs right now.",
    fetch: () => getStorage().then((r) => r.games || []),
    view(_c, tab, rows) {
      const stats = storageStats(rows);
      const count = `${rows.length} ${rows.length === 1 ? "install" : "installs"}`;
      // Nothing measured yet: say so, rather than "0 MB" for a library of installs.
      const head = stats.unmeasured === rows.length
        ? `${count} — none measured yet. Measure them on the desktop's Storage page.`
        : `${formatSize(stats.total)} across ${count}`
          + (stats.biggest ? ` · the biggest is ${formatSize(stats.biggest)}` : "");
      const items = storageOrder(rows, tab).map((r) => {
        const game = c.allGames?.find((g) => g.id === r.id) || null;
        return { id: r.id, title: r.title, game,
          art: mediaUrl(r.cover_path || r.background_path, WIDTHS.cover) || null,
          note: `${r.install_size_bytes == null ? "not measured" : formatSize(r.install_size_bytes)} · ${quietPhrase(r)}` };
      });
      return { head, rows: [{ label: tab === "quiet" ? "Quietest first" : "Biggest first", items }],
        empty: "No installs on this PC yet." };
    },
    open(_c, card) {
      if (card.game) { _c.openCouchDetail(card.game); return; }
      showToast({ title: "Not in your library", body: "Open it from the desktop's Storage page." });
    },
  })];
}
