// Global "+ Add game" modal (sidebar footer) — manual/standalone games.
// The Title field autocompletes against IGDB so you can pick the right game
// (GOG-style) instead of typing the exact name; picking one force-matches its
// metadata. Typing your own name and saving works with no keys configured.
import { addManualGame, metadataSearch, pickFile } from "./api.js";
import { isRiotExe } from "./riot-hint.js";
import { esc } from "./text.js";

export function initAddGame() {
  const overlay = document.getElementById("addgame-modal");
  const field = (id) => document.getElementById(id);
  const suggest = document.getElementById("ag-suggest");
  let selectedIgdbId = null;
  let searchTimer = null;
  // FE-20: every title search is numbered, and only the newest may paint. A
  // slow older one used to land after a newer one and overwrite its results —
  // or after a pick, and pop the list open again under the chosen title.
  // Anything that ends the current search (a pick, a cleared field, leaving
  // the field, opening the dialog) moves the number on.
  let searchSeq = 0;

  const closeSuggest = () => { suggest.hidden = true; };

  // Show a Riot-Client note when the chosen exe is a League/VALORANT game —
  // they can't be run from their game exe directly (orbit routes them through
  // the Riot Client), so the user knows what to link and to install it.
  const updateRiotHint = () => {
    const hint = field("ag-riot-hint");
    if (isRiotExe(field("ag-exe").value.trim())) {
      hint.innerHTML = "Riot game detected — orbit will launch it through the "
        + "<b>Riot Client</b> automatically. Point at the game's .exe (e.g. "
        + "<b>League of Legends.exe</b>), not the Riot Client, and make sure "
        + "Riot Client is installed.";
      hint.hidden = false;
    } else {
      hint.hidden = true;
    }
  };

  document.getElementById("add-game").addEventListener("click", () => {
    for (const id of ["ag-title", "ag-exe", "ag-dir"]) field(id).value = "";
    field("ag-error").textContent = "";
    field("ag-riot-hint").hidden = true;
    selectedIgdbId = null;
    searchSeq++;
    closeSuggest();
    overlay.hidden = false;
    field("ag-title").focus();
  });
  field("ag-exe").addEventListener("input", updateRiotHint);
  field("ag-cancel").addEventListener("click", () => { overlay.hidden = true; });
  // O10: a click on the backdrop closes it, like every other overlay (Esc and
  // Cancel already did). Only a click that STARTED on the backdrop, though: a
  // drag that selects text in a field and is released outside the dialog is a
  // click on the overlay too, and would throw away what was typed.
  let downOnBackdrop = false;
  overlay.addEventListener("mousedown", (e) => { downOnBackdrop = e.target === overlay; });
  overlay.addEventListener("click", (e) => {
    if (e.target === overlay && downOnBackdrop) overlay.hidden = true;
    downOnBackdrop = false;
  });

  field("ag-title").addEventListener("input", () => {
    selectedIgdbId = null;             // a manual edit drops any prior pick
    clearTimeout(searchTimer);
    const seq = ++searchSeq;
    const q = field("ag-title").value.trim();
    if (q.length < 2) { closeSuggest(); return; }
    searchTimer = setTimeout(async () => {
      let results = [];
      try { results = await metadataSearch(q); }
      catch { if (seq === searchSeq) closeSuggest(); return; }  // no keys / offline → just type freely
      if (seq !== searchSeq) return;     // a newer search (or a pick) owns the list now
      if (!results.length) { closeSuggest(); return; }
      suggest.replaceChildren(...results.slice(0, 6).map((r) => {
        const li = document.createElement("li");
        const year = r.year ? new Date(r.year * 1000).getFullYear() : "";
        li.innerHTML = `${r.cover_url
            ? `<img src="${esc(r.cover_url)}" alt="">` : '<span class="noart"></span>'}
          <span>${esc(r.name)}</span>${year ? `<i>${year}</i>` : ""}`;
        li.addEventListener("mousedown", (ev) => {  // mousedown beats blur
          ev.preventDefault();
          field("ag-title").value = r.name;
          selectedIgdbId = r.igdb_id;
          searchSeq++;
          closeSuggest();
        });
        return li;
      }));
      suggest.hidden = false;
    }, 350);
  });
  field("ag-title").addEventListener("blur",
    () => setTimeout(() => { searchSeq++; closeSuggest(); }, 150));

  field("ag-browse").addEventListener("click", async () => {
    try {
      const r = await pickFile();
      if (r.path) { field("ag-exe").value = r.path; updateRiotHint(); }
    } catch (err) {
      field("ag-error").textContent = err.message; // browser mode: paste path
    }
  });

  // FE-6: one game per click. A double-click sent two POSTs before the first
  // answered, and the same game was added twice; the button stays disabled until
  // the server has replied either way.
  field("ag-save").addEventListener("click", async () => {
    const save = field("ag-save");
    if (save.disabled) return;
    save.disabled = true;
    try {
      const game = await addManualGame({
        title: field("ag-title").value.trim(),
        exe_path: field("ag-exe").value.trim(),
        install_dir: field("ag-dir").value.trim() || undefined,
        igdb_id: selectedIgdbId ?? undefined,
      });
      overlay.hidden = true;
      location.hash = `#/game/${game.id}`;
    } catch (err) {
      field("ag-error").textContent = err.message;
    } finally {
      save.disabled = false;
    }
  });
}
