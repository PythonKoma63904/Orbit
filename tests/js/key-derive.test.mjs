// Unit tests for app/web/js/key-derive.js — "Paste a key": which
// store a key's shape names, and where each store redeems one.
// Run: `node tests/js/key-derive.test.mjs` or via pytest (test_key_derive_js.py).
// Every key below is made up.
import assert from "node:assert/strict";
import { fileURLToPath, pathToFileURL } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const { parseKey, maskKey, STORES, ANY_STORE } = await import(pathToFileURL(
  join(here, "../../app/web/js/key-derive.js")).href);

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

t("XXXXX-XXXXX-XXXXX is a Steam key", () => {
  assert.deepEqual(parseKey("7XK2P-AB3CD-9QWER"), { key: "7XK2P-AB3CD-9QWER", stores: ["steam"] });
  assert.deepEqual(parseKey("  7XK2P-AB3CD-9QWER \n", { pasted: true }).stores, ["steam"]);
  assert.deepEqual(parseKey("ABCDE-FGHIJ-KLMNO").stores, ["steam"]);   // letters only happen
});

t("five groups of five could be Steam or Microsoft, so it asks", () => {
  assert.deepEqual(parseKey("AB1CD-EF2GH-IJ3KL-MN4OP-QR5ST").stores, ["steam", "microsoft"]);
});

t("18 characters without dashes is a GOG code", () => {
  assert.deepEqual(parseKey("GX5B7YWNHFJLRENE3H").stores, ["gog"]);
});

t("any other key-like shape asks which store, from every store", () => {
  for (const k of ["AB12-CD34-EF56-GH78", "AB1-CD23-EF45-GH67-IJ89",
                   "AB12C-DE34F-GH56I-JK78L", "AB12CD34EF56GH78"]) {
    assert.deepEqual(parseKey(k)?.stores, ANY_STORE, k);
  }
});

t("typed in lower case it is still a key; PASTED in lower case it is not", () => {
  assert.equal(parseKey("7xk2p-ab3cd-9qwer").key, "7XK2P-AB3CD-9QWER");
  assert.equal(parseKey("hello-world-again", { pasted: true }), null);
  assert.equal(parseKey("7xk2p-ab3cd-9qwer", { pasted: true }), null);
});

t("things that are not keys are left alone", () => {
  for (const s of ["", "hello", "2026-12-06", "C:\\Games\\Portal 2", "https://example.com/a-b-c",
                   "52E74574-1EB1-48A9-B903-E32848FDDD0D",        // a uuid
                   "123-4567-8901", "1234567890123456",            // numbers only
                   "ABCDEFGHIJKLMNOPQR",                           // 18 letters, no digit
                   "AB12-CD34", "A".repeat(60), null, undefined]) {
    assert.equal(parseKey(s, { pasted: true }), null, String(s));
  }
});

t("Steam and GOG get the key in the link; the rest a page, or none (Ubisoft)", () => {
  assert.equal(STORES.steam.url("7XK2P-AB3CD-9QWER"),
               "https://store.steampowered.com/account/registerkey?key=7XK2P-AB3CD-9QWER");
  assert.equal(STORES.gog.url("GX5B7YWNHFJLRENE3H"), "https://www.gog.com/redeem/GX5B7YWNHFJLRENE3H");
  assert.equal(STORES.steam.fills && STORES.gog.fills, true);
  for (const id of ["epic", "battlenet", "microsoft"]) {
    assert.ok(!STORES[id].fills, id);
    assert.ok(!STORES[id].url("SECRET-KEY-1").includes("SECRET"), `${id} must not carry the key`);
  }
  assert.equal(STORES.ubisoft.url, null);
  for (const id of ANY_STORE) assert.ok(STORES[id].how && STORES[id].name, id);
});

t("the mask keeps the first group so the user can tell which key it is", () => {
  assert.equal(maskKey("7XK2P-AB3CD-9QWER"), "7XK2P-•••••-•••••");
  assert.equal(maskKey("GX5B7YWNHFJLRENE3H"), "GX5B" + "•".repeat(14));
});

if (failed) { console.error(`${failed} failed`); process.exit(1); }
console.log("all key-derive tests passed");
