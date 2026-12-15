// /couch-preview.html — the couch's live preview for the layout chooser
// The real couch, parked on Home with the user's library and art,
// drawn by the engine in preview mode (no side effects: no fullscreen, no
// pad, keys or taps, no trailers, sound, attract, dialog host or localStorage).
// It reads the user's preferences (a GET) and exposes `window.couchPreview.setShell`,
// which the chooser calls when a layout card is picked.
import { getSettings } from "./api.js";
import { loadPrefs } from "./couch-prefs.js";
import { renderCouch } from "./couch/engine.js";

const shell = new URLSearchParams(location.search).get("shell") || "rail";
// no patchSettings and no storage: this only READS the couch preferences
await loadPrefs({ getSettings });
renderCouch(document.getElementById("view"), { preview: true, shell });
