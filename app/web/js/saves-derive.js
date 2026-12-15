// What each tile of a game page's "Your saves" row says .
// Pure: the server reads the saves (app/save_pictures.py); this words them.
// Tested by tests/js/saves-derive.test.mjs.
import { formatPlaytime, formatDateTime } from "./text.js";

/** {title, facts} for one save from GET /api/games/<id>/saves.
 *  title: the name the save gives itself, else its level and life path
 *  (Cyberpunk 2077), else "Autosave"/"Save". facts: "Autosave" when the
 *  title doesn't already say it, the time played, then when it was saved. */
export function saveCaption(s) {
  const level = Number.isFinite(s?.level) && s.level > 0 ? `Level ${s.level}` : null;
  const who = [level, s?.life_path].filter(Boolean).join(" · ");
  const title = s?.label || who || (s?.auto ? "Autosave" : "Save");
  const played = formatPlaytime(s?.playtime_secs);
  const facts = [
    s?.auto && title !== "Autosave" ? "Autosave" : null,
    s?.label && who ? who : null,
    played ? `${played} played` : null,
    formatDateTime(s?.saved_at),
  ].filter(Boolean);
  return { title, facts: facts.join(" · ") };
}

/** The picture of one save at `width` px. The name goes in the QUERY,
 *  escaped whole, so a "#" or "/" in the save's name can never become part of
 *  the path; the server fences it to the save folder anyway. */
export function savePictureUrl(gameId, name, width) {
  return `/api/games/${Number(gameId)}/saves/picture?name=${
    encodeURIComponent(name)}&w=${Number(width)}`;
}
