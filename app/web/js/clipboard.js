// Putting text on the clipboard — the ONE way orbit does it.
//
// `navigator.clipboard.writeText` needs a focused document, which a button
// click in orbit's window is. If Windows still refuses, the text goes in an
// orbit box to copy by hand (never a native prompt). Resolves true once it is
// on the clipboard or the user pressed OK on the box, false if they cancelled.
//
// Reading the clipboard is NOT done here: WebView2 would raise its own
// permission prompt and only answer while orbit has focus — the API key
// assistant asks the server instead (POST /api/clipboard/key).
import { appPrompt } from "./dialogs.js";

export async function copyText(text, {
  title = "Copy this",
  label = "orbit couldn't reach the clipboard. Select it and press Ctrl+C:",
} = {}) {
  try { await navigator.clipboard.writeText(text); return true; }
  catch {
    const r = await appPrompt({ title, label, value: text });
    return r != null;
  }
}
