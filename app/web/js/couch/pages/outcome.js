// "Why didn't that start?" in couch.
// A Play pressed in couch that did not start brings couch back to the front
// (app/couch_return.py), which dispatches `orbit:launch-outcome` on the page.
// The answer is plain words and what to do next — a couch layer, never the
// desktop's dialog. orbit's answer is the one derivation (launch_outcome.explain).
//
// The listener is bound ONCE, here, at module level (a listener bound
// per render stacks on every visit). It reaches whichever couch is mounted through
// `handler`, which install() sets and teardown clears. Nothing else reads it.
import { takeLaunchOutcome } from "../../api.js";
import { esc } from "../../text.js";

let handler = null;
window.addEventListener("orbit:launch-outcome", () => handler?.());

export function install(c) {
  const { root } = c;

  // Dismiss: the layer goes, the DOM with it (a prompt that outlives its stack
  // entry is the bug that left it open).
  function close() {
    c.stack.drop("outcome");
    root.querySelectorAll("#fs-outcome").forEach((el) => el.remove());
    c.renderActbar();
    root.focus();
  }

  function show(o) {
    close();
    c.stack.push({ kind: "outcome", layer: true, modal: true, outcome: o });
    const el = document.createElement("div");
    el.id = "fs-outcome";
    el.className = "fs-outcome";
    el.setAttribute("data-test", "launch-outcome");
    el.innerHTML = `<div class="fs-outcome-card" role="alertdialog" aria-labelledby="fs-outcome-h">
      <h2 id="fs-outcome-h">Didn't start</h2>
      <p class="fs-outcome-msg">${esc(o.message || "")}</p>
      ${o.next ? `<p class="fs-outcome-next"><b>What to do next</b>${esc(o.next)}</p>` : ""}
      <button type="button" class="primary" id="fs-outcome-ok">OK <kbd data-gly="back">${c.GLY.back}</kbd></button>
    </div>`;
    root.appendChild(el);
    el.querySelector("#fs-outcome-ok").addEventListener("click", () => close());
    c.renderActbar();
  }

  // The newest failed answer of a couch Play, handed over once (takeLaunchOutcome
  // answers {} when there is none). A started game says nothing here.
  async function pick() {
    if (c.preview) return;
    let o;
    try { o = await takeLaunchOutcome(); } catch { return; }
    if (o && o.failed) show(o);
  }

  handler = pick;
  c.onTeardown(() => { if (handler === pick) handler = null; });
  // The event can land before this couch is drawn (orbit brings couch forward
  // first): take what is already waiting, once, as the couch opens.
  pick();

  return [{
    kind: "outcome",
    layer: true,
    modal: true,
    features: [],
    render: () => {},
    onDir: () => true,
    onSelect() { close(); return true; },
    onBack() { close(); return true; },
    hints: (_c, _e, h, GLY) => h("back", GLY.back, "OK"),
  }];
}
