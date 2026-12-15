// The API key assistant's arithmetic (plan 2026-12-08-api-key-assistant):
// which service a copied key belongs to, which box it goes in, and the ONE
// line that says which step the user is on. Pure — no DOM, no fetch — so
// tests/js/api-keys-derive.test.mjs can pin every rule.
//
// Shapes come from the user's own working keys (length and character class
// only; the values were never printed): a Twitch Client ID and Client Secret
// are both 30 lower-case letters and digits, a SteamGridDB key 32 hex, an
// IsThereAnyDeal key 40 hex. The three lengths differ, so a copied key names
// its own service. The two Twitch values share one shape, so ORDER tells them
// apart (placeKey). The server only ever hands the page one key-shaped word
// (POST /api/clipboard/key); deciding whose it is happens here and nowhere else.

export const KEY_SERVICES = {
  igdb: {
    name: "IGDB",
    via: "Twitch",
    page: "https://dev.twitch.tv/console/apps/create",
    copy: "https://localhost",       // the OAuth redirect Twitch insists on; IGDB never uses it
    shape: /^[a-z0-9]{30}$/,
    fields: ["igdb_client_id", "igdb_client_secret"],
    labels: { igdb_client_id: "Client ID", igdb_client_secret: "Client Secret" },
    how: { igdb_client_id: "copy the Client ID.",
           igdb_client_secret: "press New Secret and copy it." },
    brings: "Game details, covers and screenshots, Fix match and the series checklist.",
    // The words of Twitch's own form (Name, OAuth Redirect URLs + Add,
    // Category, Client Type), because they are what the user is looking at.
    start: "On Twitch: any name, paste the link into OAuth Redirect URLs and "
      + "press Add, any category, Client Type Confidential, Create — then "
      + "Manage and copy the Client ID.",
    // Both boxes already full: "New Secret" copied first would read as a new
    // app's ID (placeKey's last rule), so this step asks for the ID first.
    again: "Open your app with Manage, copy its Client ID first, then press "
      + "New Secret and copy that.",
  },
  sgdb: {
    name: "SteamGridDB",
    page: "https://www.steamgriddb.com/profile/preferences/api",
    shape: /^[0-9a-f]{32}$/,
    fields: ["sgdb_api_key"],
    labels: { sgdb_api_key: "API key" },
    how: { sgdb_api_key: "copy your API key." },
    brings: "Covers, backgrounds, logos and icons.",
    start: "Log in with Steam if it asks, generate a key if there's none, then copy it.",
  },
  itad: {
    name: "IsThereAnyDeal",
    // IsThereAnyDeal answers automated fetches 403, so this is the page the
    // app has always linked rather than a deeper one nobody could check.
    page: "https://isthereanydeal.com/apps/",
    shape: /^[0-9a-f]{40}$/,
    fields: ["itad_api_key"],
    labels: { itad_api_key: "API key" },
    how: { itad_api_key: "copy the API key." },
    brings: "Cheapest-key prices and Epic sales. Optional.",
    start: "Register an app if you have none, then copy its API key.",
  },
};

/** How long a watch listens without recognising anything (key-assistant.js). */
export const WATCH_MINUTES = 10;

const clean = (text) => String(text ?? "").trim();
const filled = (v) => clean(v) !== "";

/** "igdb" | "sgdb" | "itad" | null — exact shapes, after trimming. */
export function serviceOf(text) {
  const t = clean(text);
  for (const [id, s] of Object.entries(KEY_SERVICES)) if (s.shape.test(t)) return id;
  return null;
}

/**
 * Which box a recognised key goes in: `{ field, unchanged }`, or null when it
 * is nobody's key.
 *   values  the boxes as they are now, by settings key
 *   placed  the boxes filled or confirmed during THIS watch
 *   into    the box it was pasted into, if any — a key of that box's own
 *           service lands there; a key of another service goes to its own box
 */
export function placeKey(text, values = {}, placed = [], { into = null, only = null } = {}) {
  const t = clean(text);
  const id = serviceOf(t);
  // `only`: what the LISTENING heard counts only for the service whose button
  // the user pressed. A git commit hash is 40 hex — an IsThereAnyDeal key's exact
  // shape — and an MD5 or a dash-less UUID is SteamGridDB's; copied while
  // Twitch listens, they used to overwrite (and save over) a working key.
  // A paste (`into`) is the user's own deliberate act and is never restricted.
  if (!id || (only && id !== only)) return null;
  const { fields } = KEY_SERVICES[id];
  const same = fields.find((f) => clean(values[f]) === t);
  if (same) return { field: same, unchanged: true };
  if (into && fields.includes(into)) return { field: into, unchanged: false };
  if (fields.length === 1) return { field: fields[0], unchanged: false };
  // Twitch's ID and secret share one shape, so ORDER decides — and where order
  // can't, the user is asked instead of guessed for (`{ ask }`). Once either box was
  // placed or confirmed this watch, a new value is the secret: the ID never
  // changes for an app, and New Secret can be pressed again. A fresh start
  // (empty ID box) begins with the ID, as the steps say. But with an ID
  // already there and nothing placed yet, a new value is EITHER a new secret
  // for that app (the natural way to replace a revoked one) OR a new app's
  // ID — guessing the ID saved the new secret as the Client ID.
  const [idField, secretField] = fields;
  const done = new Set(placed);
  if (done.has(idField) || done.has(secretField)) return { field: secretField, unchanged: false };
  if (!filled(values[idField])) return { field: idField, unchanged: false };
  return { ask: [idField, secretField] };
}

/** The button's words. */
export function buttonLabel(id, { armed = false } = {}) {
  if (armed) return "Stop listening";
  const s = KEY_SERVICES[id];
  return `Open ${s.via ?? s.name}${s.copy ? " — copies the redirect link" : ""}`;
}

/**
 * The box still to fill after `last` (a { field } just placed or confirmed),
 * or undefined when the service is ready. A box BEFORE the one just filled
 * counts if it holds anything (the user had the ID already and copied a new
 * secret); a box AFTER it must be filled this watch (a new ID makes the old
 * secret stale). The status line says it; key-assistant.js ends the watch on
 * it — one rule, so "is ready" and "stopped listening" can't disagree.
 */
export function stillMissing(id, { placed = [], values = {}, last }) {
  const s = KEY_SERVICES[id];
  const done = new Set(placed);
  const at = s.fields.indexOf(last.field);
  return s.fields.find((f, i) => !done.has(f) && (i > at || !filled(values[f])));
}

/**
 * The one status line under a service: the step the user is on, and only that.
 *   armed     this card's button started the watch that is running
 *   timedOut  the watch it started ended after WATCH_MINUTES of nothing
 *   placed    boxes filled or confirmed during this watch
 *   values    the boxes as they are now
 *   last      the fill this line is about: { field, unchanged }
 *   saved     that fill was saved too (Settings saves a recognised key at once)
 */
export function statusLine(id, { armed = false, timedOut = false, placed = [],
                                 values = {}, last = null, saved = false } = {}) {
  const s = KEY_SERVICES[id];
  if (last) {
    const missing = stillMissing(id, { placed, values, last });
    const verb = last.unchanged ? "already filled in" : saved ? "saved" : "filled in";
    return `${s.labels[last.field]} ${verb} — ${missing ? `now ${s.how[missing]}`
      : `${s.name} is ready.`}`;
  }
  if (armed) return s.again && s.fields.every((f) => filled(values[f])) ? s.again : s.start;
  if (timedOut) {
    return `Stopped listening after ${WATCH_MINUTES} minutes — press Open `
      + `${s.via ?? s.name} to carry on.`;
  }
  return "";
}
