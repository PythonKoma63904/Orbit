// Art picker overlay (design round 3, reworked round 4): pick artwork for a
// folder or collection. Two sources in one grid:
//   • YOUR downloaded art (filtered live by the search box)
//   • the web (SteamGridDB) — searched for WHATEVER you type, on click only
// Round 4: the search box now DRIVES the web fetch (before, "find more
// art" only ever searched the folder/collection name — typing "Helldivers 2"
// did nothing). Example chips seed the box; you can type any game or theme.
import { icon } from "./icons.js";
import { esc } from "./text.js";

// A few example searches to seed the box (suggestions to click were asked for,
// while still being able to type your own). Kept game/theme-ish on purpose.
const EXAMPLES = ["Helldivers 2", "Cyberpunk", "Elden Ring", "Halo",
                  "Minecraft", "Animated", "Cinematic"];

/**
 * openArtPicker({title, sub, choices, kind, searchTerm}) -> value | null
 *   choices    [{src, label, value}] — the user's local art
 *   kind       "cover" | "hero" (tile shape + SGDB search kind)
 *   searchTerm seeds the search box (folder/collection name)
 * Resolves to the chosen value — a local media path or an https URL.
 */
export function openArtPicker({ title, sub = "", choices = [],
                                kind = "cover", searchTerm = "" }) {
  return new Promise((resolve) => {
    document.getElementById("art-picker")?.remove();
    const ov = document.createElement("div");
    ov.id = "art-picker";
    ov.className = "overlay";
    ov.innerHTML = `
      <div class="modal ap-modal">
        <h2>${esc(title)}</h2>
        ${sub ? `<p class="hint ap-sub">${esc(sub)}</p>` : ""}
        <div class="ap-searchrow">
          <input class="ap-search" value="${esc(searchTerm)}"
            placeholder="Filter your art, or type a game to search the web…">
          <button class="ap-go">${icon("search", { size: 15 })} Search the web</button>
        </div>
        <div class="ap-examples">${EXAMPLES.map((t) =>
          `<button class="ap-chip" data-t="${esc(t)}">${esc(t)}</button>`).join("")}</div>
        <div class="ap-scroll">
          <p class="ap-group ap-yours-label">Your artwork</p>
          <div class="ap-grid ${kind === "hero" ? "ap-heroes" : "ap-covers"}" data-role="yours"></div>
          <p class="ap-group ap-web-label" hidden>From the web</p>
          <div class="ap-grid ${kind === "hero" ? "ap-heroes" : "ap-covers"}" data-role="web" hidden></div>
          <p class="ap-status" hidden></p>
        </div>
        <div class="row dlg-row">
          <button class="ghost ap-cancel">Cancel</button>
        </div>
      </div>`;
    const yoursGrid = ov.querySelector('[data-role="yours"]');
    const webGrid = ov.querySelector('[data-role="web"]');
    const webLabel = ov.querySelector(".ap-web-label");
    const status = ov.querySelector(".ap-status");
    const search = ov.querySelector(".ap-search");
    const done = (v) => { ov.remove(); resolve(v); };

    const tile = (c) => {
      const f = document.createElement("figure");
      f.dataset.t = (c.label || "").toLowerCase();
      f.innerHTML = `<img loading="lazy" src="${esc(c.src)}" alt="">`
        + (c.label ? `<figcaption>${esc(c.label)}</figcaption>` : "");
      f.addEventListener("click", () => done(c.value));
      return f;
    };
    yoursGrid.replaceChildren(...choices.map(tile));
    if (!choices.length) {
      ov.querySelector(".ap-yours-label").textContent =
        "No local artwork yet — search the web below.";
    }

    // live filter of the user's OWN art as the box changes
    const applyFilter = () => {
      const q = search.value.trim().toLowerCase();
      for (const f of yoursGrid.children)
        f.style.display = !q || f.dataset.t.includes(q) ? "" : "none";
    };
    search.addEventListener("input", applyFilter);

    // web search — for whatever's in the box (round 4)
    let seq = 0;
    const runWebSearch = async () => {
      const q = search.value.trim();
      if (!q) { search.focus(); return; }
      const mine = ++seq;
      status.hidden = false;
      status.textContent = `Searching the web for “${q}”…`;
      webLabel.hidden = true; webGrid.hidden = true; webGrid.replaceChildren();
      try {
        const r = await fetch(`/api/artsearch?q=${encodeURIComponent(q)}&kind=${kind}`);
        const list = await r.json();
        if (mine !== seq) return;                       // a newer search won
        if (!r.ok) throw new Error(list.error || "search failed");
        if (!list.length) {
          status.textContent = `No web art found for “${q}”.`;
          return;
        }
        webGrid.replaceChildren(...list.map((a) =>
          tile({ src: a.thumb || a.url, label: "", value: a.url })));
        webLabel.hidden = false; webGrid.hidden = false; status.hidden = true;
      } catch (err) {
        if (mine === seq) status.textContent = `${err.message} — try again.`;
      }
    };
    ov.querySelector(".ap-go").addEventListener("click", runWebSearch);
    search.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); runWebSearch(); }
    });
    for (const chip of ov.querySelectorAll(".ap-chip")) {
      chip.addEventListener("click", () => {
        search.value = chip.dataset.t;
        applyFilter();
        runWebSearch();
      });
    }

    ov.querySelector(".ap-cancel").addEventListener("click", () => done(null));
    ov.addEventListener("click", (e) => { if (e.target === ov) done(null); });
    ov.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { e.stopPropagation(); done(null); }
    });
    document.body.append(ov);
    search.focus();
    search.select();
  });
}
