// The "Exit couch mode?" prompt — B on Home. Moved verbatim out of
// views/fullscreen.js.
//
// Important: it is driven by the ONE shared gamepad poll (engine.js,
// via onBack/onSelect), NOT its own rAF loop. The old design ran a second poll
// with its own gpPrev; a rAF-ordering race let the B that cancelled the dialog
// ALSO read as a fresh "back" in the shell poll and immediately re-open it
// ("decline re-prompts"). One edge-detector ⇒ one B-press is one transition.
//
// It is a LAYER on the stage stack, so it lives inside `.fs2` and goes the
// way every layer goes: `hideLayers()` takes it down with the rest when a
// screen replaces the stage. It used to be a <body> child that only its own
// two buttons removed — a tab press reset the stack under it and left it
// painted, with A then opening a game behind "Exit couch mode?"; Esc → Home →
// Esc made a second one with the same id, and Cancel only ever removed the
// first.

export function install(c) {
  const { view, root } = c;
  let exitConfirmTimer = 0;
  function openExitConfirm() {
    if (c.at("exit")) return;
    removeExitPrompt();
    c.stack.push({ kind: "exit", layer: true });
    const el = document.createElement("div");
    el.className = "couch-offer";
    el.id = "fs-exit-confirm";
    el.setAttribute("data-test", "exit-confirmation");
    el.innerHTML = `<span>Exit couch mode?</span>
      <button id="fs-exit-yes" class="primary">Exit <kbd data-gly="select">${c.GLY.select}</kbd></button>
      <button id="fs-exit-no">Cancel <kbd data-gly="back">${c.GLY.back}</kbd></button>`;
    root.appendChild(el);
    el.querySelector("#fs-exit-yes").addEventListener("click", () => { closeExitConfirm(); c.exit(); });
    el.querySelector("#fs-exit-no").addEventListener("click", () => closeExitConfirm());
    exitConfirmTimer = setTimeout(() => closeExitConfirm(), 10000);   // auto-dismiss
    c.renderActbar();
  }
  // The prompt's DOM and its timer, without touching the stack — for callers
  // that are replacing the stack anyway (hideLayers, teardown).
  function removeExitPrompt() {
    clearTimeout(exitConfirmTimer);
    view.querySelectorAll("#fs-exit-confirm").forEach((el) => el.remove());
  }
  function closeExitConfirm() {
    // `drop`, not `pop`: this also fires from the 10s auto-dismiss, by which
    // time a mouse could have opened something over the prompt.
    c.stack.drop("exit");
    removeExitPrompt();
    c.renderActbar();
    root.focus();
  }

  Object.assign(c, { openExitConfirm, removeExitPrompt, closeExitConfirm });

  return [{
    kind: "exit",
    layer: true,
    modal: true,             // A exits, B stays — before anything else is asked
    features: ["sys-exit"],
    render: () => {},
    onDir: () => true,
    onSelect() { closeExitConfirm(); c.exit(); },
    onBack() { closeExitConfirm(); return true; },
    hints: (_c, _e, h, GLY) => h("select", GLY.select, "Exit to desktop") + h("back", GLY.back, "Stay in couch"),
  }];
}
