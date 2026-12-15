// Unit tests for the three Shelf styles (app/web/js/shelf/styles/{glide,orbit,spines}.js).
// The pure parts only — dims() and layout() — so no DOM is needed. The numbers are the
// design's figures; these tests pin them.
// Run directly: `node tests/js/shelf-styles.test.mjs`, or via pytest
// (test_shelf_styles_js.py).
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const styles = join(here, "../../app/web/js/shelf/styles");
const load = async (name) => (await import(pathToFileURL(join(styles, name)).href)).default;
const GLIDE = await load("glide.js");
const ORBIT = await load("orbit.js");
const SPINES = await load("spines.js");
const orbitAngle = (await import(pathToFileURL(join(styles, "orbit.js")).href)).angle;

const DESK = (w, h) => ({ w, h, top: 0, bot: 0, couch: false });
const COUCH = (w, h) => ({ w, h, top: 74, bot: 62, couch: true });
const DESK_SIZES = [[1920, 1080], [1920, 720], [1280, 1080], [1280, 720], [1024, 1080], [1024, 720]];
const COUCH_SIZES = [[1280, 800], [1280, 720], [1920, 1080], [1536, 864], [1707, 1067]];

let failed = 0;
function t(name, fn) {
  try { fn(); console.log("ok   -", name); }
  catch (e) { failed++; console.error("FAIL -", name, "\n  " + e.message); }
}

const glideD = GLIDE.dims(DESK(1920, 1080));
const orbitD = ORBIT.dims(DESK(1920, 1080));
const spinesD = SPINES.dims(DESK(1920, 1080));
const close = (a, b, eps = 1e-6) => assert.ok(Math.abs(a - b) <= eps, `${a} != ${b}`);

t("glide_mirrors_left_and_right", () => {
  for (const d of [1, 2, 3, 6]) {
    const r = GLIDE.layout(d, glideD), l = GLIDE.layout(-d, glideD);
    // the two sides are mirror images about the centre line
    close(r.tx - glideD.cx + glideD.cw / 2, -(l.tx - glideD.cx + glideD.cw / 2));
    close(r.ry, -l.ry);
    close(r.z, l.z);
    close(r.o, l.o);
    close(r.shade, l.shade);
  }
});

t("glide_first_neighbour_is_at_x1_then_xs_per_step", () => {
  const at = (d) => GLIDE.layout(d, glideD).tx - (glideD.cx - glideD.cw / 2);
  close(at(0), 0);
  close(at(1), glideD.X1);                     // the first neighbour sits at X1
  close(at(2) - at(1), glideD.XS);             // each further cover adds XS
  close(at(5) - at(4), glideD.XS);
  close(glideD.X1, glideD.cw * 0.8);
  close(glideD.XS, glideD.cw * 0.22);
  close(GLIDE.layout(1, glideD).z, -glideD.Z1); // and the first neighbour is pushed back by Z1
  close(GLIDE.layout(3, glideD).z, -glideD.Z1 - 2 * 4); // then 4 px per more
});

t("glide_drops_shade_and_opacity_past_visible", () => {
  const v = glideD.vis;
  close(GLIDE.layout(v, glideD).o, 1);          // inside the window: fully drawn
  assert.ok(GLIDE.layout(v + 0.5, glideD).o < 1, "opacity starts to fall past the window");
  close(GLIDE.layout(v + 1, glideD).o, 0);      // gone one step past it
  close(GLIDE.layout(v + 5, glideD).o, 0);
  // shade grows with distance, so the far covers are the darkest
  let prev = -1;
  for (let d = 0; d <= v; d++) {
    const s = GLIDE.layout(d, glideD).shade;
    assert.ok(s >= prev, `shade fell at distance ${d}`);
    prev = s;
  }
});

t("orbit_ring_wraps_on_the_ring_not_past_it", () => {
  for (const [w, h] of DESK_SIZES) {
    const D = ORBIT.dims(DESK(w, h));
    for (let d = -60; d <= 60; d++) {
      const a = orbitAngle(d, D);
      assert.ok(Math.abs(a) <= 176, `angle ${a} at offset ${d} (${w}x${h}) passes 176`);
    }
    // the far side stops at the clamp, it does not wrap back round to the front
    close(orbitAngle(40, D), 176);
    close(orbitAngle(-40, D), -176);
  }
});

t("orbit_step_is_between_20_and_40_degrees", () => {
  for (const [w, h] of DESK_SIZES.concat(COUCH_SIZES)) {
    const couch = COUCH_SIZES.some(([cw, ch]) => cw === w && ch === h);
    const D = ORBIT.dims(couch ? COUCH(w, h) : DESK(w, h));
    assert.ok(D.step >= 20 && D.step <= 40, `step ${D.step} at ${w}x${h}`);
  }
});

t("spines_pulls_only_the_focused_box", () => {
  const D = SPINES.dims(DESK(1920, 1080));
  assert.ok(SPINES.layout(0, D).z > 0, "the focused box is pulled toward the viewer");
  for (const d of [-4, -1, 1, 4]) {
    assert.ok(SPINES.layout(d, D).z <= 0, `box at offset ${d} is pushed back, not pulled`);
  }
  close(SPINES.layout(0, D).ry, -90);  // the focused box turns to show its cover
  close(SPINES.layout(1, D).ry, 0);    // a neighbour keeps its spine to the viewer
});

t("spines_height_fits_the_stage", () => {
  for (const [w, h] of DESK_SIZES.concat(COUCH_SIZES)) {
    const couch = COUCH_SIZES.some(([cw, ch]) => cw === w && ch === h);
    const B = couch ? COUCH(w, h) : DESK(w, h);
    const D = SPINES.dims(B);
    const start = Math.max(170, Math.min(couch ? 600 : 560, Math.round((h - B.top - B.bot) * 0.6)));
    assert.equal((start - D.ch) % 10, 0, `ch ${D.ch} is not a 10 px step from ${start} at ${w}x${h}`);
    const bottom = D.infoTop + D.labelH + D.scrubH;
    assert.ok(D.ch === 170 || bottom <= h - B.bot + 1,
      `label + scrubber end at ${bottom}, past the stage's ${h - B.bot} at ${w}x${h}`);
  }
});

t("every_style_dims_fit_the_sweep_sizes", () => {
  for (const [Style, name] of [[GLIDE, "glide"], [ORBIT, "orbit"], [SPINES, "spines"]]) {
    for (const [w, h] of DESK_SIZES) {
      const D = Style.dims(DESK(w, h));
      for (const [k, v] of Object.entries(D)) {
        if (typeof v === "number") assert.ok(Number.isFinite(v), `${name} ${k} is ${v} at ${w}x${h}`);
      }
      assert.ok(D.cw > 0 && D.ch > 0, `${name} has no size at ${w}x${h}`);
      assert.ok(D.ch <= h, `${name} cover is taller than the window at ${w}x${h}`);
      assert.ok(Style.visible(D) >= 1, `${name} shows nothing at ${w}x${h}`);
    }
    for (const [w, h] of COUCH_SIZES) {
      const D = Style.dims(COUCH(w, h));
      assert.ok(D.ch > 0 && D.ch <= h - 74 - 62, `${name} cover does not fit the couch stage at ${w}x${h}`);
    }
  }
});

t("every_style_has_a_blurb_matching_the_design", () => {
  assert.equal(GLIDE.blurb, "The cover you're on faces you. The rest fan away on both sides over a glass floor, in full colour. The game's own logo is its title.");
  assert.equal(ORBIT.blurb, "Your games ride a tilted ring, like the two rings in orbit's logo. The one in front is the one you're on, and the whole ring turns.");
  assert.equal(SPINES.blurb, "Games stand on a shelf spine-out, with the logo down the side. The one you pick slides out and turns to show its cover.");
  assert.deepEqual([GLIDE.label, ORBIT.label, SPINES.label], ["Glide", "Orbit", "Spines"]);
  assert.deepEqual([GLIDE.id, ORBIT.id, SPINES.id], ["glide", "orbit", "spines"]);
});

// Every game-supplied string reaches the DOM through esc() (text.js): a title,
// a genre, a summary or a provider written as markup comes out as text.
const SHARED = await import(pathToFileURL(join(styles, "shared.js")).href);
const EVIL = "<img src=x onerror=alert(1)>";
const evil = { id: 7, title: EVIL, genres: [EVIL], summary: EVIL + " A second sentence.", provider: "steam" };
const ESCAPED = "&lt;img src=x onerror=alert(1)&gt;";

t("every style escapes a title and a genre written as markup", () => {
  for (const [name, S, D] of [["glide", GLIDE, glideD], ["orbit", ORBIT, orbitD], ["spines", SPINES, spinesD]]) {
    const html = S.info(evil, D);
    assert.ok(!html.includes("<img src=x"), name + ": a raw <img> reached the info block");
    assert.ok(html.includes(ESCAPED), name + ": the title is not escaped in the info block");
  }
  const orbitHtml = ORBIT.info(evil, DESK(1920, 1080));
  assert.ok(orbitHtml.includes("&lt;img src=x onerror=alert(1)&gt;"), "the genre line is escaped");
  assert.ok(!orbitHtml.includes("<img src=x onerror"), "no raw markup in the Orbit summary either");
});

t("a cover with no art is drawn from the escaped title, never the raw one", () => {
  const html = SHARED.coverHTML(evil, glideD);
  assert.ok(!html.includes("<img src=x"), "the placeholder carries the raw title");
  assert.ok(html.includes(ESCAPED));
});

t("the meta line separates its fields with a dot, not a run-on word", () => {
  const html = SHARED.metaHTML({ id: 1, title: "A", provider: "steam",
    total_playtime_secs: 7200, last_played_at: "2026-01-02T10:00:00Z" });
  // three fields, two separators, each separator sits between two fields
  assert.equal(html.split('<i class="shelf-dot"></i>').length - 1, 2, "two dots between three fields");
  assert.ok(/played<\/span><i class="shelf-dot"><\/i><span>Last played/.test(html), "a dot between \"played\" and \"Last played\"");
  assert.ok(/Last played[^<]*<\/span><i class="shelf-dot"><\/i><span class="shelf-store">/.test(html), "a dot before the store");
});

t("a game never played reads 'Not played yet', never 'Not played played'", () => {
  const html = SHARED.metaHTML({ id: 1, title: "A", provider: "steam" });
  assert.ok(!/played<\/b> played|Not played<\/b>/.test(html), html);
  assert.ok(!html.includes("Last played Never"), html);
  assert.ok(html.includes("Not played yet"), html);
});

t("the meta line never starts or ends on a dot, whatever is missing", () => {
  for (const g of [{ id: 1, title: "A" }, { id: 2, title: "B", provider: "steam" },
                   { id: 3, title: "C", total_playtime_secs: 60 }]) {
    const inner = SHARED.metaHTML(g).replace(/^<div class="meta">|<\/div>$/g, "");
    assert.ok(!inner.startsWith('<i class="dot">') && !inner.endsWith('<i class="shelf-dot"></i>'), inner);
    // a field with nothing in it still gets a dot in front of it, so none may be empty
    assert.ok(!/<span[^>]*><\/span>/.test(inner), `an empty field: ${inner}`);
  }
});

// Every class inside the info block is shelf-* (a bare .meta, .ttl or .store
// collides with other surfaces' rules: the Store page's root is .store).
t("every class inside a style's info block starts with shelf-", () => {
  const bare = [];
  const rich = { id: 3, title: "Mixed <case>", logo: "/media/logo.png", genres: ["RPG", "Indie"], summary: "A game. More.", provider: "steam", playtime_secs: 7200 };
  const plain = { id: 4, title: "Plain", provider: "epic" };
  const cases = [["glide", GLIDE, glideD], ["orbit", ORBIT, orbitD], ["spines", SPINES, spinesD]];
  for (const [name, S, D] of cases) {
    for (const g of [rich, plain]) {
      const html = S.info(g, D);
      for (const m of html.matchAll(/class="([^"]*)"/g)) {
        for (const cls of m[1].split(/\s+/).filter(Boolean)) {
          if (!cls.startsWith("shelf-")) bare.push(`${name}:${g.id}:${cls}`);
        }
      }
    }
  }
  assert.deepEqual(bare, [], "bare class names in the info block");
});

console.log(failed ? `\n${failed} failed` : "\nall shelf style tests passed");
process.exit(failed ? 1 : 0);
