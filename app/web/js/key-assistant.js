// The API key assistant: ONE component,
// used by Settings → General and the welcome wizard's keys step.
//
// A card per service — its name, the `.ds` on/off pill, one line of what it
// brings, its boxes, ONE button and ONE status line that says only the step
// is on. The button opens the service's page in the browser (IGDB: after
// putting the redirect link Twitch insists on on the clipboard) and arms a
// watch: orbit asks the server what the user copies (POST /api/clipboard/key — the
// page itself cannot read the clipboard without WebView2's native permission
// prompt, and only while orbit has focus, which is exactly when the user is NOT
// copying a key) and puts a key in its own box. Whose key it is, and which box,
// is api-keys-derive.js and nowhere else.
//
// A key is never stored, logged or shown anywhere but in its own box.
import { clipboardKey, openExternal } from "./api.js";
import { copyText } from "./clipboard.js";
import { appChoice } from "./dialogs.js";
import { icon } from "./icons.js";
import { esc } from "./text.js";
import { KEY_SERVICES, WATCH_MINUTES, buttonLabel, placeKey, serviceOf, stillMissing,
         statusLine } from "./api-keys-derive.js";

const POLL_MS = 1000;
const WATCH_MS = WATCH_MINUTES * 60_000;
// shown as dots, as these boxes always were; the Client ID is not a secret
const MASKED = new Set(["igdb_client_secret", "sgdb_api_key", "itad_api_key"]);
const SERVICE_OF_FIELD = Object.fromEntries(Object.entries(KEY_SERVICES)
  .flatMap(([id, s]) => s.fields.map((f) => [f, id])));

// The one watch on the page. It does NOT rest with idle.js while it runs: the user
// arms it on purpose and spends that time in the browser, i.e. with orbit in
// the background — exactly what idle.js calls "away". It is bounded instead:
// ten minutes without a recognised key, the last box filled, Stop, or its
// page leaving ends it.
let watch = null;

// Bound ONCE, at module level (a listener bound per render stacks per visit):
// coming back to orbit's window is the moment a key was most likely just
// copied, so the current watch asks at once instead of within the second.
addEventListener("focus", () => watch?.poke());

function startWatch(root, heard, ended) {
  watch?.stop();
  let since = null, timer = 0, busy = false, again = false, live = true;
  let quietUntil = Date.now() + WATCH_MS;
  const me = {
    stop() { live = false; clearTimeout(timer); if (watch === me) watch = null; },
    heardSomething() { quietUntil = Date.now() + WATCH_MS; },
    poke: tick,
    get live() { return live; },
  };
  async function tick() {
    clearTimeout(timer);
    if (!live) return;
    if (!root.isConnected) { me.stop(); return; }           // its page went
    if (Date.now() > quietUntil) { me.stop(); ended("timeout"); return; }
    if (busy) { again = true; return; }
    busy = true;
    try {
      const r = await clipboardKey(since);
      const token = since === null ? null : r.token;         // the first answer is the baseline
      if (live) since = r.seq;
      if (live && token) heard(token);
    } catch { /* orbit busy or restarting: the next tick asks again */ }
    busy = false;
    if (!live) return;
    if (again) { again = false; tick(); return; }
    timer = setTimeout(tick, POLL_MS);
  }
  watch = me;
  tick();
  return me;
}

function cardHTML(id, values, ids) {
  const s = KEY_SERVICES[id];
  const box = (f) => `
      <label class="ka-field"><span>${esc(s.labels[f])}</span>
        <input data-key="${f}"${ids[f] ? ` id="${esc(ids[f])}"` : ""}
          type="${MASKED.has(f) ? "password" : "text"}" value="${esc(values[f] || "")}"
          autocomplete="off" spellcheck="false"></label>`;
  return `
    <div class="ka-card" data-service="${id}">
      <div class="ka-head"><span class="ka-name">${esc(s.name)}</span><span class="ds"></span></div>
      <p class="ka-what">${esc(s.brings)}</p>
      <div class="ka-fields">${s.fields.map(box).join("")}</div>
      <div class="ka-foot"><button type="button" class="ka-go"></button></div>
      <p class="ka-status" aria-live="polite"></p>
    </div>`;
}

/**
 * Render the cards into `root` and run them.
 *   services  which cards, in order ("igdb" | "sgdb" | "itad")
 *   values    the saved settings, for the boxes' starting values
 *   ids       optional element id per settings key (the surfaces' old ids)
 *   onFill    (field, value) => Promise<truthy> — called for every recognised
 *             key; a truthy answer means it was saved, a throw is said on the card
 * Returns { values() } — the boxes, trimmed, by settings key.
 */
export function mountKeyAssistant(root, { services = ["igdb", "sgdb", "itad"],
                                          values = {}, ids = {}, onFill = null } = {}) {
  root.innerHTML = `<div class="ka">${services.map((id) => cardHTML(id, values, ids)).join("")}</div>`;
  const fields = services.flatMap((id) => KEY_SERVICES[id].fields);
  const input = (f) => root.querySelector(`[data-key="${f}"]`);
  const current = () => Object.fromEntries(fields.map((f) => [f, input(f).value.trim()]));
  const said = {};             // per card: { last, saved, timedOut, warn }
  const placed = new Set();    // boxes filled or confirmed during this watch
  let armed = null;            // the card whose button started the running watch
  let mine = null;             // that watch

  function paint(id) {
    const s = KEY_SERVICES[id];
    const card = root.querySelector(`.ka-card[data-service="${id}"]`);
    const values = current();
    const on = s.fields.every((f) => values[f]);
    const listening = armed === id;
    card.classList.toggle("on", on);
    card.classList.toggle("armed", listening);
    const pill = card.querySelector(".ds");
    pill.className = `ds ${on ? "on" : "off"}`;
    pill.textContent = on ? "connected" : "not set up";
    const go = card.querySelector(".ka-go");
    // the way in is the accent button; a service that is set up, or a watch
    // already running, gets the quiet one
    go.classList.toggle("ghost", on || listening);
    go.innerHTML = `${icon(listening ? "x" : "external")}<span>${esc(buttonLabel(id,
      { armed: listening }))}</span>`;
    const st = said[id] || {};
    const line = card.querySelector(".ka-status");
    line.textContent = st.warn || statusLine(id, { armed: listening, timedOut: st.timedOut,
      placed, values, last: st.last, saved: st.saved });
    line.classList.toggle("warn", !!st.warn);
  }
  const paintAll = () => services.forEach(paint);

  function cue(box) {
    box.classList.remove("ka-got");
    void box.offsetWidth;            // restart the one-shot animation
    box.classList.add("ka-got");
  }

  function finish(why) {
    const id = armed;
    armed = null;
    mine = null;
    if (!id) return;
    if (why === "timeout") said[id] = { timedOut: true };
    paint(id);
  }

  // A recognised key — copied while a watch runs, or pasted into any box.
  // What the watch hears counts only for the card that was pressed (`only`); a
  // paste goes wherever its shape says (api-keys-derive.js placeKey).
  let asking = false;
  const waiting = [];          // keys heard while the question is open, in order
  function take(token, into = null) {
    if (asking) { waiting.push([token, into]); return true; }
    const spot = placeKey(token, current(), placed, { into, only: into ? null : armed });
    if (spot?.ask) { ask(token, spot.ask); return true; }
    if (!spot || !input(spot.field)) return false;    // nobody's, or not on this screen
    place(spot, token);
    return true;
  }

  // Twitch's ID and secret look alike, and with an ID already in its box a
  // new value can be either: the user is asked, never guessed for.
  async function ask(token, [first, second]) {
    asking = true;
    const s = KEY_SERVICES[SERVICE_OF_FIELD[first]];
    let pick = null;
    try {
      pick = await appChoice({
        title: `${s.labels[first]} or ${s.labels[second]}?`,
        message: `orbit saw a new ${s.via ?? s.name} value you copied. Which one is it?`,
        options: [{ label: s.labels[first], value: first, kind: "primary" },
                  { label: s.labels[second], value: second, kind: "ghost" }],
        cancel: "Neither",
      });
    } finally { asking = false; }
    if (root.isConnected && (pick === first || pick === second) && input(pick)) {
      place({ field: pick, unchanged: false }, token);
    }
    while (!asking && waiting.length && root.isConnected) take(...waiting.shift());
  }

  function place(spot, token) {
    const id = SERVICE_OF_FIELD[spot.field];
    const box = input(spot.field);
    placed.add(spot.field);
    if (mine?.live) mine.heardSomething();
    if (!spot.unchanged) box.value = token;
    cue(box);
    const st = said[id] = { last: spot, saved: false };
    paint(id);
    if (onFill) {
      Promise.resolve(onFill(spot.field, token)).then((ok) => {
        if (said[id] === st && root.isConnected) { st.saved = !!ok; paint(id); }
      }).catch((err) => {
        if (said[id] !== st || !root.isConnected) return;
        st.warn = `${KEY_SERVICES[id].labels[spot.field]} not saved: ${err.message}`;
        paint(id);
      });
    }
    // the card that was pressed says "is ready": the watch is over (one rule with
    // the status line — a paste into another card never ends it)
    if (armed === id && !stillMissing(id, { placed, values: current(), last: spot })) {
      mine?.stop();
      finish("done");
    }
  }

  function arm(id) {
    const prev = armed;
    if (!mine?.live) {
      placed.clear();
      mine = startWatch(root, (token) => take(token), (why) => finish(why));
    }
    armed = id;
    said[id] = {};
    if (prev && prev !== id) paint(prev);
    paint(id);
  }

  let opening = false;
  root.addEventListener("click", async (e) => {
    const go = e.target.closest?.(".ka-go");
    if (!go || opening) return;
    const id = go.closest(".ka-card").dataset.service;
    if (armed === id && mine?.live) {                  // "Stop listening"
      mine.stop();
      armed = null;
      mine = null;
      said[id] = {};
      paint(id);
      return;
    }
    const s = KEY_SERVICES[id];
    opening = true;
    try {
      // copied BEFORE the browser opens: writeText needs orbit's window focused
      if (s.copy && !await copyText(s.copy, { title: "Copy the redirect link",
        label: "orbit couldn't reach the clipboard. Select the link and press Ctrl+C:" })) return;
      try { await openExternal(s.page); }
      catch (err) { said[id] = { warn: err.message }; paint(id); return; }
      if (root.isConnected) arm(id);
    } finally { opening = false; }
  });

  // Pasted into any box: a recognised key goes to ITS box (a SteamGridDB key
  // pasted into the IGDB box lands in SteamGridDB's); anything else pastes as
  // normal — including a key with no box on THIS screen (an IsThereAnyDeal key
  // in the wizard), so the default is only stopped once a box took it.
  // Bound on the root, so it leaves with the page.
  root.addEventListener("paste", (e) => {
    const box = e.target.closest?.("[data-key]");
    const text = e.clipboardData?.getData("text");
    if (box && serviceOf(text) && take(text.trim(), box.dataset.key)) e.preventDefault();
  });
  root.addEventListener("input", (e) => {
    const f = e.target.dataset?.key;
    if (f) paint(SERVICE_OF_FIELD[f]);
  });

  paintAll();
  return { values: current };
}
