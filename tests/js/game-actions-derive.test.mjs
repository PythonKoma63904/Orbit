// Unit tests for app/web/js/game-actions-derive.js (every gp-* action, in the
// desktop game page's words). Run directly:
// `node tests/js/game-actions-derive.test.mjs`, or via pytest
// (test_game_actions_derive_js.py). game-signals.js is inlined as a data: URL.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "../..");
const read = (p) => readFileSync(join(root, p), "utf8");
const dataUrl = (s) => "data:text/javascript," + encodeURIComponent(s);
const sig = dataUrl(read("app/web/js/game-signals.js"));
const A = await import(dataUrl(read("app/web/js/game-actions-derive.js")
  .replace("./game-signals.js", sig)));
const { effectiveSecs } = await import(sig);
const features = JSON.parse(read("tests/fixtures/couch-features.json"));

// The desktop's words for a game: its page, the card menu, the now-playing
// dock, the key box — as a person reads them (entities decoded).
const desktop = ["views/game.js", "context-menu.js", "card-actions.js", "taskbar.js",
  "key-redeem.js", "tag-editor.js", "refund-derive.js", "wallpaper-picker.js"]
  .map((f) => read(`app/web/js/${f}`)).join("\n").replace(/&amp;/g, "&");
const ICONS = new Set([...read("app/web/js/icons.js").matchAll(/^ {2}(\w+):/gm)].map((m) => m[1]));

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const base = { id: 7, title: "Hades", provider: "steam", installed: true, owned: true,
  favorite: false, completion_status: "playing", user_rating: 4, cover_path: "c.jpg",
  install_dir: "D:/Games/Hades", total_playtime_secs: 3600, account_playtime_secs: 7200,
  play_actions: JSON.stringify([{ name: "Map editor", path: "edit.exe" }]) };
const full = { canRepair: true, refund: { left: "x" }, storePage: "https://store",
  saves: { config: { save_path: "C:/s" }, snapshots: [{ name: "2026-12-01" }] } };
const byId = (g, ctx) => Object.fromEntries(A.gameActions(g, ctx).map((a) => [a.id, a]));

t("every gp-* feature of the 80 has at least one action", () => {
  const gp = features.groups.find((g) => g.id === "gp").items.map((i) => i.id);
  assert.equal(gp.length, 26);
  const have = new Set(A.gameActions({ ...base, provider: "manual" }, full).map((a) => a.feature));
  for (const id of gp) assert.ok(have.has(id), `${id} has no action`);
  for (const f of have) assert.ok(gp.includes(f), `${f} is not a gp-* feature`);
});

t("every action has an id, a known group, a real icon and a kind", () => {
  const groups = A.GROUPS.map((g) => g.id);
  const all = A.gameActions({ ...base, provider: "manual" }, full);
  assert.equal(new Set(all.map((a) => a.id)).size, all.length, "an action id is used twice");
  for (const a of all) {
    assert.ok(groups.includes(a.group), `${a.id}: group ${a.group}`);
    assert.ok(ICONS.has(a.icon), `${a.id}: icon "${a.icon}" is not in icons.js`);
    assert.ok(["do", "choice", "prompt", "page", "handoff"].includes(a.kind), a.id);
    assert.equal(typeof a.enabled, "boolean");
    if (!a.enabled) assert.ok(a.why, `${a.id} is greyed out without saying why`);
  }
});

t("every label is the desktop's own word for it", () => {
  const states = [[base, full], [{ ...base, installed: false, provider: "manual", hidden: true,
    favorite: true }, {}], [base, { nowPlaying: true }], [{ ...base, installed: false, owned: false }, {}]];
  for (const [g, ctx] of states) for (const a of A.gameActions(g, ctx)) {
    if (a.fromData) continue;   // a launch action is named by the user
    assert.ok(desktop.includes(a.label), `${a.id}: "${a.label}" is not the desktop's word`);
    for (const o of a.options || [])
      if (typeof o.label === "string" && !/^★+$/.test(o.label) && !["restore_save", "status"].includes(a.id))
        assert.ok(desktop.includes(o.label) || a.id === "hours",
          `${a.id}: option "${o.label}" is not the desktop's word`);
  }
});

t("the big button is Play, Install, greyed Play, or End session while it runs", () => {
  assert.equal(byId(base).play.enabled, true);
  assert.equal(byId({ ...base, installed: false }).install.label, "Install");
  const p = byId({ ...base, installed: false, owned: false }).play;
  assert.equal(p.enabled, false);
  assert.equal(p.why, "Not installed on this PC");
  const end = byId(base, { nowPlaying: true });
  assert.equal(end.end.label, "End session");
  assert.ok(!end.play);
});

t("favourite, hide and status say what they will do, and write the desktop's field", () => {
  assert.equal(byId(base).favorite.label, "Add to favorites");
  assert.equal(byId({ ...base, favorite: true }).favorite.label, "Remove from favorites");
  assert.equal(byId({ ...base, favorite: true }).favorite.value, false);
  assert.equal(byId(base).hide.label, "Hide game");
  assert.equal(byId({ ...base, hidden: true }).hide.label, "Unhide game");
  const st = byId(base).status;
  assert.equal(st.field, "completion_status");
  assert.equal(st.value, "playing");
  assert.deepEqual(st.options.map((o) => o.value),
    ["unset", "plan", "playing", "beaten", "completed", "abandoned"]);
  assert.equal(byId(base).rating.field, "user_rating");
  assert.equal(byId(base).hours.field, "playtime_pick");
});

t("hours: no choice with one source; with several, All added up first and summed", () => {
  assert.equal(A.hoursPickOptions({ total_playtime_secs: 60 }), null);
  const opts = A.hoursPickOptions(base);
  assert.deepEqual(opts.map((o) => o.value), ["", "orbit", "account"]);
  assert.equal(opts[0].secs, effectiveSecs({ ...base, playtime_pick: null }));
  assert.equal(byId({ ...base, account_playtime_secs: null }).hours.enabled, false);
  // a pick the user made stays offered so they can take it back
  assert.ok(A.hoursPickOptions({ playtime_pick: "manual" }));
  const imp = A.hoursPickOptions({ total_playtime_secs: 5,
    playtime_sources: [{ source: "galaxy:xbox", secs: 99 }] });
  assert.deepEqual(imp.map((o) => o.value), ["", "orbit", "galaxy:xbox"]);
});

t("the desktop's hours choice and status words are built here (views/game.js imports them)", () => {
  const game = read("app/web/js/views/game.js");
  assert.ok(/import \{[^}]*hoursPickOptions[^}]*\} from "\.\.\/game-actions-derive\.js"/.test(game),
    "views/game.js builds its own hours choice again");
  // the status words are the desktop's because the desktop draws them from here
  assert.ok(/import \{[^}]*COMPLETION_LABELS[^}]*\} from "\.\.\/game-actions-derive\.js"/.test(game),
    "views/game.js has its own status words again");
  assert.ok(!/options\.push\(\["orbit"/.test(game), "views/game.js builds its own hours choice again");
});

t("repair, folder, store page and wallpaper grey out with a reason", () => {
  const off = byId({ ...base, installed: false, install_dir: null, cover_path: null }, {});
  assert.equal(off.repair.enabled, false);
  assert.equal(off.repair.why, "Not installed on this PC");
  assert.equal(byId(base, {}).repair.why, "Its launcher doesn't let other apps start a repair");
  assert.equal(off.folder.enabled, false);
  assert.equal(off.store_page.enabled, false);
  assert.equal(off.wallpaper.enabled, false);
});

t("saves: set up when there is none; back up, restore, stop when there is", () => {
  assert.ok(byId(base, {}).setup_backup);
  const on = byId(base, full);
  assert.ok(on.backup_now && on.stop_backup && !on.setup_backup);
  assert.deepEqual(on.restore_save.options, [{ value: "2026-12-01", label: "2026-12-01" }]);
  assert.equal(byId(base, { saves: { config: {}, snapshots: [] } }).restore_save.enabled, false);
});

t("launch actions: one per play action, then the editor as a hand-off", () => {
  const a = byId(base);
  assert.equal(a["launch:0"].label, "Map editor");
  assert.equal(a["launch:0"].index, 0);
  assert.equal(a.launch_options.kind, "handoff");
  assert.equal(a.launch_options.hint, "Finish this on the desktop");
  assert.equal(byId({ ...base, play_actions: "not json" })["launch:0"], undefined);
});

t("uninstall only when installed; delete only for a game the user added by hand", () => {
  assert.ok(byId(base).uninstall && !byId(base).delete);
  assert.ok(byId({ ...base, provider: "manual", installed: false }).delete);
  assert.ok(!byId({ ...base, installed: false }).uninstall);
  assert.ok(byId({ ...base, provider: "manual" }).delete.danger);
});

t("refund shows only while refundable", () => {
  assert.ok(byId(base, { refund: { left: "1 day" } }).refund);
  assert.ok(!byId(base, {}).refund);
});

t("X on a game page: Bands jumps to Manage, Rail and Guide open the More sheet", () => {
  assert.equal(A.xOnGamePage("bands").id, "manage");
  assert.equal(A.xOnGamePage("bands").group, "manage");
  assert.equal(A.xOnGamePage("rail").id, "more");
  assert.equal(A.xOnGamePage("guide").id, "more");
});

t("the More sheet holds every action, by tab, in tab order", () => {
  const sheet = A.moreSheet(base, full);
  assert.deepEqual(sheet.map((s) => s.id), A.GROUPS.map((g) => g.id));
  assert.equal(sheet.flatMap((s) => s.actions).length, A.gameActions(base, full).length);
  assert.ok(A.tabActions(base, full, "manage").every((a) => a.group === "manage"));
});

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall game-actions-derive tests passed");
