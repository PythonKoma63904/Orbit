// "What has changed since your last backup" — pure, Node-tested (mirrors
// wishlist-price-derive.js). The server counts what is in the library now and
// reads the counts the newest zip's manifest recorded; this turns the two into
// the one line the Backup screen shows. No DOM, no network.
//
// Every field can legitimately be missing, and that is the whole difficulty:
// a backup made before orbit recorded counts can still say WHEN it was made,
// so the honest answer there is the date and an admission — never a made-up
// "0 new games", which reads as "you are up to date" when nothing was compared.
import { formatDate } from "./text.js";

const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

/** status -> one plain sentence.
 *  status = { backup: {created_at, games, collections, settings} | null,
 *             now: {games, collections, settings}, added_since: n|null } */
export function backupDiffLine(status) {
  const b = status && status.backup;
  if (!b) {
    return "No backup yet — nothing here has been saved to a zip.";
  }
  const when = formatDate(b.created_at);
  const since = when ? `your last backup (${when})` : "your last backup";
  const now = (status.now || {});
  const parts = [];

  // New games: counted by their own added dates when orbit knows when the
  // backup was made, so a legacy manifest that recorded no counts still gets
  // a real number.
  const added = num(status.added_since);
  const wasGames = num(b.games), nowGames = num(now.games);
  if (added !== null && added > 0) parts.push(plural(added, "new game", "new games"));
  if (added !== null && wasGames !== null && nowGames !== null) {
    const gone = wasGames + added - nowGames;
    if (gone > 0) parts.push(plural(gone, "game gone", "games gone"));
  } else if (added === null && wasGames !== null && nowGames !== null) {
    const d = nowGames - wasGames;
    if (d > 0) parts.push(plural(d, "new game", "new games"));
    if (d < 0) parts.push(plural(-d, "game gone", "games gone"));
  }

  const dc = delta(b.collections, now.collections);
  if (dc !== null && dc > 0) parts.push(plural(dc, "new collection", "new collections"));
  if (dc !== null && dc < 0) parts.push(plural(-dc, "collection gone", "collections gone"));

  if (b.settings && now.settings && b.settings !== now.settings) {
    parts.push("settings changed");
  }

  if (parts.length) return `Since ${since}: ${parts.join(", ")}.`;

  // Nothing to report — but only say "nothing changed" when something was
  // actually compared.
  const compared = (added !== null) || (wasGames !== null && nowGames !== null)
    || dc !== null || (b.settings && now.settings);
  return compared
    ? `Nothing has changed since ${since}.`
    : `Your last backup was made ${when || "some time ago"}. It doesn't record `
      + "what was in it, so orbit can't say what has changed since.";
}

/** What a finished restore says. The page reloads right after it (that is
 *  what puts the restored theme, sidebar and Home on screen), so this is the
 *  only account the user gets of what came back — and of what deliberately did not.
 *  result = the /api/backup/import answer; asked = whether "Also restore my
 *  settings" was ticked. */
export function restoreDoneLine(result, asked) {
  const r = result || {};
  const games = num(r.games);
  const its = games === 1 ? "its" : "their";
  const what = games === null ? "Restored your library"
    : `Restored ${plural(games, "game", "games")}`;
  let line = r.settings_restored
    ? `${what} with ${its} artwork and your settings.`
    : `${what} with ${its} artwork.`;
  if (!r.settings_restored) {
    line += asked
      ? " This backup had no settings in it, so yours stayed as they were."
      : " Your settings stayed as they were.";
  }
  const back = num(r.save_snapshots), lost = num(r.save_snapshots_failed);
  if (back) line += ` ${plural(back, "save-game snapshot",
    "save-game snapshots")} came back too.`;
  if (lost) line += ` ${plural(lost, "save-game snapshot",
    "save-game snapshots")} couldn't be put back — orbit's log says why.`;
  if (r.restart_needed) line += " Restart orbit once so the restored hotkeys work.";
  return line;
}

function num(v) {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

function delta(was, now) {
  const a = num(was), b = num(now);
  return a === null || b === null ? null : b - a;
}
