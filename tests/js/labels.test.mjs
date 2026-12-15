import assert from "node:assert";
import { providerLabel, registerSources, isCustomSource, hoursSourceLabel,
         launcherLabel, hoursReporter } from "../../app/web/js/labels.js";

// built-in launcher labels still win
assert.equal(providerLabel("steam"), "Steam");

// custom sources resolve to their registered (editable) name
registerSources({ "folder-abc": "My Games" });
assert.equal(providerLabel("folder-abc"), "My Games");
assert.equal(isCustomSource("folder-abc"), true);

// any folder- id counts as custom even before a name is registered
assert.equal(isCustomSource("folder-zzz"), true);
assert.equal(isCustomSource("steam"), false);

// unknown ids fall back to capitalized
assert.equal(providerLabel("weird"), "Weird");

// where a game's hours came from
assert.equal(hoursSourceLabel("orbit", "steam"), "Timed by orbit");
assert.equal(hoursSourceLabel("account", "steam"), "Steam account");
assert.equal(hoursSourceLabel("galaxy:xbox", "epic"), "Xbox · GOG Galaxy");
assert.equal(hoursSourceLabel("galaxy:epic", "epic"), "Epic Games · GOG Galaxy");
// a game added to Galaxy by hand is just Galaxy's own number
assert.equal(hoursSourceLabel("galaxy:galaxy", "galaxy"), "GOG Galaxy");
assert.equal(providerLabel("galaxy"), "GOG Galaxy");
assert.equal(providerLabel("psn"), "PlayStation");

// The hours the user typed are a source of their own, and the "hours by
// launcher" view names each row by its launcher and each reading by who read it
assert.equal(hoursSourceLabel("manual", "steam"), "Added by you");
assert.equal(launcherLabel("orbit"), "Timed by orbit");
assert.equal(launcherLabel("you"), "Added by you");
assert.equal(launcherLabel("xbox"), "Xbox");
assert.equal(launcherLabel("folder-abc"), "My Games");
assert.equal(hoursReporter("galaxy:xbox"), "GOG Galaxy");
assert.equal(hoursReporter("other:xbox"), "Other");

console.log("labels.test.mjs OK");
