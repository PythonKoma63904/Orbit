// What couch mode pulls from the API before its first frame, once per couch
// visit: the library, the collections (for Home's Collections row) and
// whether this PC is a handheld. Moved verbatim out of views/fullscreen.js.
import { getGames, getCollections, getHandheld, getTags, getViews, getSettings } from "../api.js";
import { collectionMembers, collectionKeyspec } from "../nav.js";

export async function loadCouchData() {
  // Is this PC a handheld (app/handheld.py, the Settings override on top)?
  // Asked now, beside the library, so a handheld's couch is drawn for touch
  // from its first frame instead of re-laying itself out a moment later.
  const handheldP = getHandheld().catch(() => null);
  // The desktop sidebar's own lists (Rail's panel): tags,
  // and the display.nav switches that hide a place from the sidebar.
  const tagsP = getTags().catch(() => []);
  // Saved views (the wall's `view:<id>` places) and the hidden games (the
  // `hidden` place and its wall) — read once per couch visit, like the library.
  const viewsP = getViews().catch(() => []);
  const hiddenP = getGames(true).catch(() => []);
  const settingsP = getSettings().catch(() => ({}));
  let allGames = [];
  try { allGames = await getGames(); } catch { /* offline → empty */ }
  // C7: collections (Fallout, The Witcher…) for the couch Home "Collections" row.
  let couchColls = [];
  try {
    couchColls = (await getCollections())
      .map((c) => ({ key: collectionKeyspec(c), name: c.name, games: collectionMembers(allGames, c) }))
      .filter((c) => c.games.length)
      .map((c) => ({ ...c, cover: (c.games.find((g) => g.background_path)?.background_path)
        || (c.games.find((g) => g.cover_path)?.cover_path) || null }));
  } catch { /* none / offline */ }
  const handheld = await handheldP;
  const tags = await tagsP;
  const views = (await viewsP) || [];
  const hiddenGames = (await hiddenP) || [];
  const display = (await settingsP).display ?? {};
  const navPrefs = display.nav ?? {};
  return { allGames, couchColls, handheld, tags, views, hiddenGames, navPrefs, display };
}
