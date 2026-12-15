// What a desktop dialog asks, as couch draws it. Pure, so
// the Node suite can hold it: `questionOf` turns the request dialogs.js
// passes the host into a question couch can paint, and `answerOf` gives back
// the SAME value the desktop dialog would resolve — `__ok` is true (or the
// input's text for a prompt), `__cancel` is null, anything else is the value.

// The colour grid couch offers instead of dialogs.js' hue/strength/brightness
// sliders (a pad cannot drag a slider). Chosen to cover the Looks and the
// accents a cover usually carries; a custom hex stays a desktop thing.
export const SWATCHES = ["#8c6bdf", "#e25555", "#f0a33b", "#e8d13c", "#5cc26b",
  "#3fb6c9", "#4a7de0", "#c95fb8", "#f4f4f4", "#9aa0a6", "#2b2b33", "#000000"];

export function questionOf(req = {}) {
  if (req.kind === "color") {
    return {
      title: req.title || "Pick a colour",
      bodyHTML: "", items: [], preview: null, color: true,
      swatches: SWATCHES,
      buttons: [{ label: "Cancel", value: "__cancel", kind: "ghost" }],
    };
  }
  return {
    title: req.title || "orbit",
    bodyHTML: req.bodyHTML || "",
    items: Array.isArray(req.items) ? req.items : [],
    preview: req.previewSrc || null,
    color: false,
    swatches: null,
    buttons: Array.isArray(req.buttons) ? req.buttons : [],
  };
}

/** The value a dialog resolves for an answer (dialogs.js open()'s rule).
 *  `inputValue` is the text of a prompt's field, or undefined when there is none. */
export function answerOf(v, inputValue) {
  if (v === "__ok") return inputValue !== undefined ? inputValue : true;
  if (v === "__cancel") return null;
  return v;
}
