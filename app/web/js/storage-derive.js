// What the "Free up space" page prints and draws — pure, Node-tested
// (tests/js/storage-derive.test.mjs). No DOM. The one import is game-signals'
// lastPlayedMax, so "quiet for N months" reads the same account-aware date as
// every other page (couch's Storage page says the same words).

import { lastPlayedMax } from "./game-signals.js";

/** Bytes → "731 MB" / "52.3 GB" / "—" (never measured) / "<1 MB" / "0 MB".
 *
 *  The page's old formatter was `Math.max(1, Math.round(bytes / 1e6))`, which
 *  rounded EVERY size up to a megabyte: a measured 0-byte install read "1 MB"
 *  (V2-17). */
export function formatSize(bytes) {
  if (bytes == null) return "—";
  if (!(bytes > 0)) return "0 MB";
  const mb = Math.round(bytes / 1e6);
  if (mb >= 1000) return `${(bytes / 1e9).toFixed(1)} GB`;   // 999.9 MB is a gigabyte
  if (mb < 1 && bytes < 5e5) return "<1 MB";
  return `${Math.max(1, mb)} MB`;
}

/** A bar's width, 0–100: its share of the biggest row.
 *
 *  0 when there is nothing to compare with. The page used `biggest || 1`, so a
 *  library whose biggest measured row was 0 divided by ONE and drew a 5 MB game
 *  as a bar 500,000% wide. Something real always gets a visible sliver. */
export function barPercent(bytes, biggest) {
  if (!(bytes > 0) || !(biggest > 0)) return 0;
  return Math.min(100, Math.max(2, Math.round((100 * bytes) / biggest)));
}

/** {total, biggest, unmeasured} over the page's rows.
 *
 *  A row that shares another row's folder measures the SAME bytes, so it counts
 *  for nothing here — in the total, as the biggest, or as "missing". The biggest
 *  is the largest measured row wherever it sits (it used to be the first
 *  unshared row, which only worked while the server happened to sort by size). */
export function storageStats(games) {
  let total = 0, biggest = 0, unmeasured = 0;
  for (const g of games || []) {
    if (g.shares_folder_with) continue;
    const bytes = g.install_size_bytes;
    if (bytes == null) { unmeasured++; continue; }
    total += bytes;
    if (bytes > biggest) biggest = bytes;
  }
  return { total, biggest, unmeasured };
}

/** "never played" · "played recently" · "quiet for 3 weeks" · "quiet for 2 months".
 *  Account hours count (lastPlayedMax), so a Steam-only game is never "never
 *  played" just because orbit didn't time it. */
export function quietPhrase(g, now = Date.now()) {
  const last = lastPlayedMax(g);
  if (!last) return "never played";
  const days = (now - new Date(last)) / 86400000;
  if (days > 90) return `quiet for ${Math.round(days / 30)} months`;
  if (days > 21) return `quiet for ${Math.round(days / 7)} weeks`;
  return "played recently";
}
