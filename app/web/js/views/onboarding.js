// First-run welcome wizard: welcome → metadata keys → first scan → library.
// Skippable at any step. Gated by the top-level `onboarded` setting (app.js).
import { getSettings, patchSettings, scanProviders } from "../api.js";
import { icon } from "../icons.js";
import { mountKeyAssistant } from "../key-assistant.js";

export async function renderOnboarding(view) {
  let s = {};
  try { s = await getSettings(); } catch { /* defaults */ }
  let step = 0;
  let keyCards = null;         // step 1's API key assistant (js/key-assistant.js)

  async function finish() {
    try { await patchSettings({ onboarded: true }); } catch { /* non-fatal */ }
    location.hash = "#/library";
  }

  function stepHtml() {
    if (step === 0) return `
      <div class="ob-brand">orbit</div>
      <h1>Welcome to orbit</h1>
      <p>One library for every game you own — detected automatically, dressed up
        with art, and yours to organize.</p>
      <div class="row">
        <button id="ob-start">Get started</button>
        <button id="ob-skip" class="ghost">Skip setup</button>
      </div>`;
    if (step === 1) return `
      <h1>Covers &amp; game details</h1>
      <p>Your Steam games already get their covers from Steam on this PC — no
        keys needed. These two free keys add game details, and covers for your
        other stores. Either one works on its own, and orbit fills each one in
        the moment you copy it. Or skip and add them later in Settings.</p>
      <div id="ob-keys"></div>
      <div class="row">
        <button id="ob-keys-next">Save &amp; continue</button>
        <button id="ob-keys-skip" class="ghost">Skip</button>
      </div>`;
    return `
      <h1>Find your games</h1>
      <p>Scan your launchers (Steam, Epic, GOG, Battle.net, Xbox, Ubisoft
        Connect) to fill your library. You can add your own folders later in Settings.</p>
      <div class="row"><button id="ob-scan">${icon("refresh")} Scan my launchers</button></div>
      <p id="ob-scan-status" class="hint"></p>
      <label class="check-row"><input type="checkbox" id="ob-auto-update"
        ${s.auto_update ? "checked" : ""}>
        <span>Update orbit automatically
          <span class="hint">New versions come from orbit's page on GitHub and
          install when you close orbit. Change it any time in Settings →
          Automation.</span></span></label>
      <div class="row"><button id="ob-finish">Finish — open my library</button></div>`;
  }

  function render() {
    view.innerHTML = `<div class="welcome"><div class="welcome-card">${stepHtml()}</div></div>`;
    const keysAt = view.querySelector("#ob-keys");
    // ITAD stays out of first-run: prices are not what a new library needs
    keyCards = keysAt && mountKeyAssistant(keysAt, { services: ["igdb", "sgdb"], values: s,
      ids: { igdb_client_id: "ob-igdb-id", igdb_client_secret: "ob-igdb-secret",
             sgdb_api_key: "ob-sgdb" } });
    view.querySelector("#ob-start")?.addEventListener("click", () => { step = 1; render(); });
    view.querySelector("#ob-skip")?.addEventListener("click", finish);
    view.querySelector("#ob-keys-skip")?.addEventListener("click", () => { step = 2; render(); });
    view.querySelector("#ob-keys-next")?.addEventListener("click", async () => {
      // Only the fields the user filled in. Sending all three wrote EMPTY keys over
      // saved ones whenever the wizard showed for someone who had them.
      const typed = Object.fromEntries(Object.entries(keyCards.values())
        .filter(([, v]) => v));
      try {
        if (Object.keys(typed).length) s = await patchSettings(typed);
      } catch { /* non-fatal — they can fix it in Settings */ }
      step = 2; render();
    });
    view.querySelector("#ob-scan")?.addEventListener("click", async (ev) => {
      // Captured BEFORE the await: `ev.currentTarget` is null afterwards, and
      // the `finally` below used to throw on it after every single scan.
      const btn = ev.currentTarget;
      const st = view.querySelector("#ob-scan-status");
      st.textContent = "Scanning…";
      btn.disabled = true;
      try {
        await scanProviders();
        // Without keys the only art is what Steam keeps on this PC (the scan
        // copies it); saying more than that sent the user looking for
        // covers that were never coming, so say exactly that much.
        const keys = (s.igdb_client_id && s.igdb_client_secret) || s.sgdb_api_key;
        st.textContent = keys
          ? "Done! Covers and details are fetching in the background."
          : "Done! Your Steam games already have their covers from Steam. Add "
            + "your free IGDB or SteamGridDB keys in Settings → General for game "
            + "details, and covers for your other stores.";
      } catch (err) { st.textContent = err.message; }
      finally { btn.disabled = false; }
    });
    // Off unless the user ticks it. Saved the moment it changes, so it holds
    // whichever way the wizard is left.
    view.querySelector("#ob-auto-update")?.addEventListener("change", async (ev) => {
      try {
        s = await patchSettings({ auto_update: ev.target.checked });
      } catch { ev.target.checked = !ev.target.checked; }
    });
    view.querySelector("#ob-finish")?.addEventListener("click", finish);
  }
  render();
}
