// The screenshot / save-picture lightbox the game page opens (a layer).
// Moved verbatim out of views/fullscreen.js .
import { esc } from "../../text.js";

export function install(c) {
  const { view, root } = c;

  function openShot(src) {
    if (!src) return;
    let lb = view.querySelector("#fs-shotbox");
    if (!lb) { lb = document.createElement("div"); lb.id = "fs-shotbox"; lb.className = "fs-shotbox"; root.appendChild(lb); }
    lb.innerHTML = `<img src="${esc(src)}" alt="">`;
    lb.hidden = false;
    c.stack.push({ kind: "shot", layer: true });
    lb.onclick = closeShot;
    c.renderActbar(); root.focus();
  }
  function closeShot() {
    const lb = view.querySelector("#fs-shotbox");
    if (lb) lb.hidden = true;
    c.stack.drop("shot");
    c.renderActbar(); root.focus();
  }

  Object.assign(c, { openShot });

  return [{
    kind: "shot",
    layer: true,
    modal: true,             // A and B both close it, before anything else is asked
    features: [],
    render: () => {},
    onDir: () => true,
    onSelect() { closeShot(); },
    onBack() { closeShot(); return true; },
    hints: (_c, _e, h, GLY) => h("back", GLY.back, "Close"),
  }];
}
