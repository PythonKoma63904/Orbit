// Couch's Wallpaper (nav-wallpaper): the Wallpaper room's
// wall — the games that have a picture on this PC, as art — with its four
// filters (wallpaper-derive WALL_FILTERS / wallGames: the same rules the desktop
// room uses). A on a game asks the server which screens it can go on, and the
// list is wallpaper-derive's screenLines (the same words as the couch menu's
// "Set as wallpaper"). The server makes the picture; this page only asks.
import { getWallpaperWall, getWallpaperScreens, setWallpaper } from "../../api.js";
import { WALL_FILTERS, wallGames, doneTitle, doneBody, screenLines } from "../../wallpaper-derive.js";
import { mediaUrl, WIDTHS } from "../../game-art.js";
import { showToast } from "../../toast.js";
import { couchError } from "../parts.js";
import { shelfPage } from "./shelf-page.js";

export function install(c) {
  const tabs = () => WALL_FILTERS.map(([id, label]) => ({ id, label }));

  async function pick(g) {
    let data;
    try { data = await getWallpaperScreens(g.id); }
    catch (err) { couchError("Couldn't read your screens", err); return; }
    if (!data.art || !data.screens?.length) {
      couchError("Couldn't set the wallpaper",
                 { message: data.art_error || "orbit can't see any screens right now." });
      return;
    }
    const set = async (target) => {
      c.closeList();
      try {
        const res = await setWallpaper(g.id, target);
        showToast({ title: doneTitle(res.title, res.set), body: doneBody(res.set), icon: "monitor" });
      } catch (err) { couchError("Couldn't set the wallpaper", err); }
    };
    c.openList({
      heading: `Set ${g.title} as wallpaper`,
      items: [
        ...screenLines(data, { pick: (s) => set(s.id), span: () => set("span") }),
        { label: "Back", do: () => c.closeList() },
      ],
    });
  }

  return [shelfPage(c, {
    kind: "wallpaper",
    features: ["nav-wallpaper"],
    tabs,
    unreachable: "Couldn't reach the Wallpaper room right now.",
    // GET /api/wallpaper/wall answers { games: [{id, path}] } — the desktop reads the same.
    fetch: () => getWallpaperWall().then((r) => new Map((r.games || []).map((x) => [x.id, x.path]))),
    view(_c, tab, art) {
      const games = wallGames(c.all, art, tab);
      return {
        head: `${games.length} ${games.length === 1 ? "picture" : "pictures"} you can make a wallpaper from`,
        rows: [{ label: WALL_FILTERS.find(([k]) => k === tab)?.[1] || "All",
          items: games.map((g) => ({ id: g.id, title: g.title, game: g,
            art: mediaUrl(art.get(g.id), WIDTHS.cover) || null })) }],
        empty: "No game has a picture on this PC yet, so there is nothing to make a wallpaper from.",
      };
    },
    open(_c, card) { pick(card.game); },
  })];
}
