// Unit tests for app/web/js/api-keys-derive.js — the API key assistant: which
// service a copied key belongs to, which box it goes in, and the one line that
// says which step the user is on.
// Run: `node tests/js/api-keys-derive.test.mjs` or via pytest
// (test_api_keys_derive_js.py). Every key below is made up.
import assert from "node:assert/strict";
import { fileURLToPath, pathToFileURL } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const { KEY_SERVICES, serviceOf, placeKey, statusLine, buttonLabel } = await import(
  pathToFileURL(join(here, "../../app/web/js/api-keys-derive.js")).href);

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const TWITCH_A = "a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5";        // 30, [a-z0-9]
const TWITCH_B = "z9y8x7w6v5u4t3s2r1q0p9o8n7m6l5";
const TWITCH_C = "0123456789abcdefghijklmnopqrst";
const SGDB = "0123456789abcdef0123456789abcdef";            // 32 hex
const ITAD = "0123456789abcdef0123456789abcdef01234567";    // 40 hex
const EMPTY = { igdb_client_id: "", igdb_client_secret: "", sgdb_api_key: "", itad_api_key: "" };

t("each service names its page, its fields and what it brings", () => {
  assert.equal(KEY_SERVICES.igdb.page, "https://dev.twitch.tv/console/apps/create");
  assert.equal(KEY_SERVICES.igdb.via, "Twitch");
  assert.equal(KEY_SERVICES.igdb.copy, "https://localhost");
  assert.deepEqual(KEY_SERVICES.igdb.fields, ["igdb_client_id", "igdb_client_secret"]);
  assert.equal(KEY_SERVICES.sgdb.page, "https://www.steamgriddb.com/profile/preferences/api");
  assert.deepEqual(KEY_SERVICES.sgdb.fields, ["sgdb_api_key"]);
  assert.equal(KEY_SERVICES.itad.page, "https://isthereanydeal.com/apps/");
  assert.deepEqual(KEY_SERVICES.itad.fields, ["itad_api_key"]);
  for (const [id, s] of Object.entries(KEY_SERVICES)) {
    assert.ok(s.name && s.brings && s.start, id);
    assert.ok(!s.copy || id === "igdb", `${id} copies nothing`);
    for (const f of s.fields) assert.ok(s.labels[f], `${id}.${f} has a label`);
  }
});

t("a copied key names its own service by its shape", () => {
  assert.equal(serviceOf(TWITCH_A), "igdb");
  assert.equal(serviceOf(`  ${TWITCH_A}\r\n`), "igdb");          // trimmed
  assert.equal(serviceOf(SGDB), "sgdb");
  assert.equal(serviceOf(ITAD), "itad");
});

t("anything not exactly a key shape is nobody's", () => {
  for (const s of ["", null, undefined, "https://localhost", "hello world",
                   TWITCH_A.slice(1), TWITCH_A + "x", TWITCH_A.toUpperCase(),
                   `${TWITCH_A} ${TWITCH_B}`, SGDB.slice(1), SGDB + "0",
                   SGDB.replace("a", "g"), ITAD + "0", "a".repeat(64),
                   "abcd-efgh-ijkl-mnop-qrst-uvwx-yz12"]) {
    // 29 and 31 chars, upper case, two words, a non-hex 32, 41 hex …
    assert.equal(serviceOf(s), null, String(s));
  }
  // a 32-char Twitch-alphabet word that is NOT hex is not a SteamGridDB key
  assert.equal(serviceOf("g123456789abcdef0123456789abcdef"), null);
});

t("SteamGridDB and IsThereAnyDeal each have one box", () => {
  assert.deepEqual(placeKey(SGDB, EMPTY, []), { field: "sgdb_api_key", unchanged: false });
  assert.deepEqual(placeKey(ITAD, EMPTY, []), { field: "itad_api_key", unchanged: false });
  assert.deepEqual(placeKey(SGDB, { ...EMPTY, sgdb_api_key: "old" }, []),
                   { field: "sgdb_api_key", unchanged: false });
  assert.equal(placeKey("not a key", EMPTY, []), null);
});

t("a key equal to one already in a box is unchanged on THAT box", () => {
  const v = { ...EMPTY, igdb_client_id: TWITCH_A, igdb_client_secret: TWITCH_B, sgdb_api_key: SGDB };
  assert.deepEqual(placeKey(TWITCH_A, v, []), { field: "igdb_client_id", unchanged: true });
  assert.deepEqual(placeKey(TWITCH_B, v, []), { field: "igdb_client_secret", unchanged: true });
  assert.deepEqual(placeKey(` ${SGDB} `, v, []), { field: "sgdb_api_key", unchanged: true });
});

t("a new app: the first Twitch value is the Client ID, the next the Secret", () => {
  assert.deepEqual(placeKey(TWITCH_A, EMPTY, []), { field: "igdb_client_id", unchanged: false });
  const v = { ...EMPTY, igdb_client_id: TWITCH_A };
  assert.deepEqual(placeKey(TWITCH_B, v, ["igdb_client_id"]),
                   { field: "igdb_client_secret", unchanged: false });
});

t("once the ID is placed or confirmed this watch, every new value is the SECRET", () => {
  // both boxes full from before; the user copies the ID (confirmed) then New Secret twice
  const v = { ...EMPTY, igdb_client_id: TWITCH_A, igdb_client_secret: TWITCH_B };
  assert.deepEqual(placeKey(TWITCH_C, v, ["igdb_client_id"]),
                   { field: "igdb_client_secret", unchanged: false });
  const v2 = { ...v, igdb_client_secret: TWITCH_C };
  assert.deepEqual(placeKey("q".repeat(30), v2, new Set(["igdb_client_id", "igdb_client_secret"])),
                   { field: "igdb_client_secret", unchanged: false });
});

t("nothing placed this watch: an empty ID box takes it; with an ID already there the user is ASKED", () => {
  assert.deepEqual(placeKey(TWITCH_C, { ...EMPTY, igdb_client_secret: TWITCH_B }, []),
                   { field: "igdb_client_id", unchanged: false });
  // IGDB set up, the user presses New Secret and copies ONLY the secret: guessing
  // "a new app's ID" saved the secret as the Client ID
  const ask = { ask: ["igdb_client_id", "igdb_client_secret"] };
  assert.deepEqual(placeKey(TWITCH_C, { ...EMPTY, igdb_client_id: TWITCH_A, igdb_client_secret: TWITCH_B }, []), ask);
  // an old ID with no secret: a new secret, or a NEW app's ID — also asked
  assert.deepEqual(placeKey(TWITCH_C, { ...EMPTY, igdb_client_id: TWITCH_A }, []), ask);
});

t("after the user answered 'Client Secret', the next new value is the secret again", () => {
  const v = { ...EMPTY, igdb_client_id: TWITCH_A, igdb_client_secret: TWITCH_C };
  assert.deepEqual(placeKey("q".repeat(30), v, ["igdb_client_secret"]),
                   { field: "igdb_client_secret", unchanged: false });
});

t("what the LISTENING hears counts only for the service whose button the user pressed", () => {
  const set = { ...EMPTY, sgdb_api_key: SGDB, itad_api_key: ITAD };
  const gitHash = "9f8e7d6c5b4a39281706f5e4d3c2b1a098765432";   // 40 hex, like a commit id
  assert.equal(placeKey(gitHash, set, [], { only: "igdb" }), null, "a commit hash is not an ITAD key");
  assert.equal(placeKey("d41d8cd98f00b204e9800998ecf8427e", set, [], { only: "igdb" }), null,
               "an MD5 is not a SteamGridDB key");
  assert.equal(placeKey(SGDB, EMPTY, [], { only: "igdb" }), null, "not even into an empty box");
  assert.deepEqual(placeKey(TWITCH_A, EMPTY, [], { only: "igdb" }),
                   { field: "igdb_client_id", unchanged: false });
  assert.deepEqual(placeKey(SGDB, EMPTY, [], { only: "sgdb" }),
                   { field: "sgdb_api_key", unchanged: false });
  // a paste is the user's own act: it still goes to its own box
  assert.deepEqual(placeKey(SGDB, EMPTY, [], { into: "igdb_client_id" }),
                   { field: "sgdb_api_key", unchanged: false });
});

t("pasted into one of its own service's boxes, that box wins", () => {
  assert.deepEqual(placeKey(TWITCH_A, EMPTY, [], { into: "igdb_client_secret" }),
                   { field: "igdb_client_secret", unchanged: false });
  // …but a key of ANOTHER service goes to its own box, wherever it was pasted
  assert.deepEqual(placeKey(SGDB, EMPTY, [], { into: "igdb_client_id" }),
                   { field: "sgdb_api_key", unchanged: false });
  // and a value already in the other box is still that box, unchanged
  assert.deepEqual(placeKey(TWITCH_A, { ...EMPTY, igdb_client_id: TWITCH_A }, [], { into: "igdb_client_secret" }),
                   { field: "igdb_client_id", unchanged: true });
});

t("the status line says the step the user is on, and only that", () => {
  const idle = statusLine("igdb", { values: EMPTY });
  assert.equal(idle, "");
  const armed = statusLine("igdb", { armed: true, values: EMPTY });
  // Twitch's own field names, so the user can find where the link goes
  assert.match(armed, /OAuth Redirect URLs.*Add/);
  assert.match(armed, /Client Type Confidential/);
  assert.match(armed, /Client ID/);
  // already set up: the armed step says copy the ID FIRST (so New Secret can't
  // be taken for a new app's ID)
  const again = statusLine("igdb", { armed: true,
    values: { ...EMPTY, igdb_client_id: TWITCH_A, igdb_client_secret: TWITCH_B } });
  assert.notEqual(again, armed);
  assert.match(again, /Client ID.*New Secret/);
  assert.equal(statusLine("igdb", { armed: true, values: EMPTY, placed: ["igdb_client_id"],
    last: { field: "igdb_client_id", unchanged: false } }),
    "Client ID filled in — now press New Secret and copy it.");
  assert.equal(statusLine("igdb", { armed: true, values: EMPTY,
    placed: ["igdb_client_id", "igdb_client_secret"],
    last: { field: "igdb_client_secret", unchanged: false }, saved: true }),
    "Client Secret saved — IGDB is ready.");
  assert.equal(statusLine("igdb", { values: EMPTY, placed: ["igdb_client_id"],
    last: { field: "igdb_client_id", unchanged: true } }),
    "Client ID already filled in — now press New Secret and copy it.");
  assert.equal(statusLine("sgdb", { values: EMPTY, placed: ["sgdb_api_key"],
    last: { field: "sgdb_api_key", unchanged: false } }),
    "API key filled in — SteamGridDB is ready.");
  assert.equal(statusLine("itad", { values: EMPTY, placed: ["itad_api_key"],
    last: { field: "itad_api_key", unchanged: false }, saved: true }),
    "API key saved — IsThereAnyDeal is ready.");
});

t("a secret placed after an ID the user already had is ready; an ID placed before a secret is not", () => {
  // ID box was filled before this watch, the user copies only the (missing) secret
  assert.equal(statusLine("igdb", { values: { ...EMPTY, igdb_client_id: TWITCH_A },
    placed: ["igdb_client_secret"], last: { field: "igdb_client_secret", unchanged: false } }),
    "Client Secret filled in — IGDB is ready.");
  // a NEW ID with an old secret still asks for the new secret
  assert.equal(statusLine("igdb", { values: { ...EMPTY, igdb_client_secret: TWITCH_B },
    placed: ["igdb_client_id"], last: { field: "igdb_client_id", unchanged: false } }),
    "Client ID filled in — now press New Secret and copy it.");
});

t("ten quiet minutes end the watch and say how to carry on", () => {
  const line = statusLine("igdb", { timedOut: true, values: EMPTY });
  assert.match(line, /Stopped listening/);
  assert.match(line, /Open Twitch/);
  assert.match(statusLine("sgdb", { timedOut: true, values: EMPTY }), /Open SteamGridDB/);
});

t("the button names the site, and IGDB's says it copies the link", () => {
  assert.equal(buttonLabel("igdb"), "Open Twitch — copies the redirect link");
  assert.equal(buttonLabel("sgdb"), "Open SteamGridDB");
  assert.equal(buttonLabel("itad"), "Open IsThereAnyDeal");
  assert.equal(buttonLabel("igdb", { armed: true }), "Stop listening");
});

t("no UI string carries an emoji or a URL to read", () => {
  for (const s of Object.values(KEY_SERVICES)) {
    for (const text of [s.brings, s.start, s.again ?? "", ...Object.values(s.how),
                        ...Object.values(s.labels)]) {
      assert.ok(!/https?:|www\./.test(text), text);
      assert.ok(!/\p{Extended_Pictographic}/u.test(text), text);
    }
  }
});

if (failed) { console.error(`${failed} failed`); process.exit(1); }
console.log("all api-keys-derive tests passed");
