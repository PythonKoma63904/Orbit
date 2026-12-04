// Unit tests for the error text app/web/js/api.js hands the UI.
// Run directly: `node tests/js/api.test.mjs`, or via pytest (test_api_js.py).
//
// Every `appAlert(err.message)` in the app shows what api.js throws, verbatim.
// With no JSON body that used to be the HTTP reason phrase ("INTERNAL SERVER
// ERROR"), and a dropped connection showed the browser's "Failed to fetch" —
// neither is a sentence anyone can act on.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const js = (f) => readFileSync(join(here, "../../app/web/js", f), "utf8");
const cacheUrl = "data:text/javascript," + encodeURIComponent(js("games-cache.js"));
const api = await import("data:text/javascript," + encodeURIComponent(
  js("api.js").replace("./games-cache.js", cacheUrl)));

let failed = 0;
async function t(name, fn) {
  try { await fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}
const reply = (body, status, statusText) =>
  async () => new Response(body, { status, statusText });
const messageOf = async (fetcher) => {
  globalThis.fetch = fetcher;
  try { await api.getSettings(); } catch (e) { return e.message; }
  throw new Error("api.getSettings() did not throw");
};

await t("a JSON error comes through word for word", async () => {
  const m = await messageOf(reply(JSON.stringify({ error: "That name is taken." }),
                                  409, "CONFLICT"));
  assert.equal(m, "That name is taken.");
});

await t("a 500 with no JSON body is a sentence, not the reason phrase", async () => {
  const m = await messageOf(reply("<html>boom</html>", 500, "INTERNAL SERVER ERROR"));
  assert.ok(!/INTERNAL SERVER ERROR/i.test(m), m);
  assert.match(m, /500/);
  assert.match(m, /try again/i);
});

await t("a 404 with no JSON body is a sentence too", async () => {
  const m = await messageOf(reply("nope", 404, "NOT FOUND"));
  assert.ok(!/NOT FOUND/.test(m), m);
  assert.match(m, /404/);
});

await t("a JSON body without an error key does not fall back to the reason phrase", async () => {
  const m = await messageOf(reply("{}", 400, "BAD REQUEST"));
  assert.ok(!/BAD REQUEST/.test(m), m);
});

await t("a dropped connection is a sentence, not 'Failed to fetch'", async () => {
  const m = await messageOf(async () => { throw new TypeError("Failed to fetch"); });
  assert.ok(!/Failed to fetch/i.test(m), m);
  assert.match(m, /orbit/i);
  assert.match(m, /try again/i);
});

await t("a good reply is untouched", async () => {
  globalThis.fetch = reply(JSON.stringify({ ok: 1 }), 200, "OK");
  assert.deepEqual(await api.getSettings(), { ok: 1 });
});

// ── settings writes: only what changed, one at a time (FE-4) ─────────────────

// A fake server that merges like config.apply_patch for `display`, answers
// slowly, and records the ORDER bodies arrived in.
function fakeSettingsServer() {
  const state = { display: { sidebar_w: 230, home_excluded: [] } };
  const arrived = [];
  globalThis.fetch = async (url, init = {}) => {
    if (init.method === "PUT") {
      const body = JSON.parse(init.body);
      await new Promise((r) => setTimeout(r, 30 - 10 * arrived.length));
      arrived.push(body);
      Object.assign(state.display, body.display || {});
    }
    return new Response(JSON.stringify(state), { status: 200 });
  };
  return { state, arrived };
}

await t("settings writes reach the server in the order they were made", async () => {
  const { arrived } = fakeSettingsServer();
  // the first answer is the SLOWEST — unqueued, the second would land first
  await Promise.all([api.saveDisplay({ sidebar_w: 300 }),
                     api.saveDisplay({ wall_only: true })]);
  assert.deepEqual(arrived, [{ display: { sidebar_w: 300 } },
                             { display: { wall_only: true } }]);
});

await t("a patch FUNCTION sees the settings as they are when its turn comes", async () => {
  const { state } = fakeSettingsServer();
  // two list additions queued back to back: each must build on the other
  await Promise.all([1, 2].map((id) => api.saveDisplay((d) => (
    { home_excluded: [...d.home_excluded, id] }))));
  assert.deepEqual(state.display.home_excluded, [1, 2]);
});

await t("a failed write rejects itself and never wedges the queue", async () => {
  globalThis.fetch = async () => new Response(JSON.stringify(
    { error: "Quick journal note: no", field: "hotkeys.journal" }), { status: 400 });
  const err = await api.patchSettings({ hotkeys: { journal: "f9" } })
    .then(() => null, (e) => e);
  assert.equal(err?.field, "hotkeys.journal", "the refusal lost its field");
  fakeSettingsServer();
  assert.equal((await api.saveDisplay({ sidebar_w: 280 })).display.sidebar_w, 280);
});

if (failed) { console.error(`\n${failed} test(s) failed`); process.exit(1); }
console.log("\nall api tests passed");
