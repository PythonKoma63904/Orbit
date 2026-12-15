// A library game as an art card for the shelf pages: the
// cover, the title under it, and a note. ONE card shape for Discover, Backlog,
// Storage and Wallpaper, so the four cannot drift apart. The card carries the
// game itself, so A and X can open its page.
import { mediaUrl, WIDTHS } from "../../game-art.js";

export function gameCard(g, note = null) {
  return { id: g.id, title: g.title, game: g, note,
    art: mediaUrl(g.cover_path || g.background_path, WIDTHS.cover) || null };
}
