// The couch's on-screen keyboard, lifted out of search so a prompt or
// "add a game" can type with the same one . A clean,
// strictly-aligned grid keyboard with a letters page + a symbols page; the
// function row toggles the page + space/⌫/done. Controller shortcuts (search's
// map): A type · X ⌫ · Y space · RT symbols · B close.
// Moved verbatim out of views/fullscreen.js .
import { esc } from "../text.js";

const KB_LETTERS = [
  "qwertyuiop".split(""),
  "asdfghjkl".split(""),
  "zxcvbnm".split(""),
  ["#+=", "space", "⌫", "done"],
];
const KB_SYMBOLS = [
  "1234567890".split(""),
  "-/:;()&@\"".split(""),
  ".,?!'+#%".split(""),
  ["abc", "space", "⌫", "done"],
];
const KB_FN = new Set(["space", "⌫", "done", "#+=", "abc"]);
const kbLabel = (k) => k === "space" ? "Space" : k === "done" ? "Done" : k;

/** The rows of one page ("letters" | "symbols"). */
export const kbRows = (page) => (page === "symbols" ? KB_SYMBOLS : KB_LETTERS);

/** The keyboard's markup; `focus` is {row, col} or null when it hasn't the focus. */
export function keyboardHTML(page, focus) {
  return `<div class="fs-keyboard" id="fs-keyboard">${kbRows(page).map((row, r) => `
        <div class="fs-kbrow" data-row="${r}">${row.map((k, c) =>
          `<button class="fs-key${KB_FN.has(k) ? " fn" : ""}${k === "space" ? " space" : ""}${focus && r === focus.row && c === focus.col ? " focus" : ""}"
             data-r="${r}" data-c="${c}">${esc(kbLabel(k))}</button>`).join("")}</div>`).join("")}</div>`;
}
