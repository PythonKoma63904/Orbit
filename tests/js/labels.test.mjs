import assert from "node:assert";
import { providerLabel, registerSources, isCustomSource }
  from "../../app/web/js/labels.js";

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

console.log("labels.test.mjs OK");
