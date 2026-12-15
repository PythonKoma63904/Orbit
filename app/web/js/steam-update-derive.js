// The words on the "Update waiting" chip beside Play and on its couch pill
// Pure, Node-tested (tests/js/steam-update-derive.test.mjs).
// The answer comes from GET /api/games/<id>/steam-update, which reads Steam's
// own content log (app/providers/steam_updates.py) and says `{}` whenever it
// is unsure; this only turns `{waiting: true, bytes}` into words.
import { formatSize } from "./storage-derive.js";

/** "Update waiting · 9.1 GB", "Update waiting" without a size, or null —
 *  null means show nothing, and anything but an explicit `waiting: true` is
 *  null (a missing chip beats a wrong one). */
export function updateWaitingLabel(u) {
  if (u?.waiting !== true) return null;
  return u.bytes > 0 ? `Update waiting · ${formatSize(u.bytes)}` : "Update waiting";
}
