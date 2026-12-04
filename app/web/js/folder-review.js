// Review pop-up for games found in a linked folder. The user unticks anything
// that isn't a game and can fix a wrong title, then adds the selection. Only
// custom folders use this — launcher scans add silently.
//
// Before the list: a new folder the scan thinks is one of the user's games whose
// folder has gone (renamed or moved — `same_as`, app/folder_moves.py)
// is ASKED about first, one game at a time: "Is this the same game?" Yes
// moves the old entry, with everything on it, to the new folder; No puts the
// folder in the list below as a new game, as before; "Not now" does
// neither, and the next scan asks again.
import { confirmFolderGames, moveFolderGame, scanFolders } from "./api.js";
import { appAlert, appChoice } from "./dialogs.js";
import { mediaUrl, WIDTHS } from "./game-art.js";
import { spinner } from "./loading.js";
import { esc, formatPlaytime } from "./text.js";

function askSameGame(c) {
  const old = c.same_as;
  const played = formatPlaytime(old.playtime_secs);
  return appChoice({
    title: "Is this the same game?",
    items: [{ title: old.title, cover: mediaUrl(old.cover_path, WIDTHS.thumb) || null }],
    message: `orbit can't find it in its folder any more:\n${old.install_dir}\n\n`
      + `It found a new folder that looks like it:\n${c.install_dir}\n\n`
      + "If it's the same game, it moves to the new folder and keeps "
      + (played ? `its ${played} of play, ` : "its ")
      + "notes, tags and everything else.",
    options: [{ label: "Yes, same game", value: "same", kind: "primary" },
              { label: "No, new game", value: "new" }],
    cancel: "Not now",
  });
}

/** Show the review for `candidates` (from /api/folders[/scan]).
 *  Resolves to the number of games now in the library because of it — added,
 *  or moved over to their renamed folder (0 if none / cancelled). */
export async function reviewFolderCandidates(candidates) {
  const rest = [];
  let moved = 0;
  for (const c of candidates || []) {
    if (!c.same_as) { rest.push(c); continue; }
    const answer = await askSameGame(c);
    if (answer === "new") { rest.push(c); continue; }
    if (answer !== "same") continue;          // later: the next scan asks again
    try {
      await moveFolderGame(c.same_as.id, c);
      moved += 1;
    } catch (err) {
      await appAlert(err.message, { title: "Couldn't move it" });
    }
  }
  return moved + await reviewList(rest);
}

/** The bell / toast's way in: an automatic scan noticed a renamed folder, and
 *  clicking its notice scans the folders now and asks. */
export async function askAboutRenamedFolders() {
  const r = await scanFolders();
  if (!(r.candidates || []).length) {
    await appAlert("There's nothing left to check — that folder is already "
      + "sorted out.", { title: "All sorted" });
    return 0;
  }
  return reviewFolderCandidates(r.candidates);
}

function reviewList(candidates) {
  return new Promise((resolve) => {
    if (!candidates || !candidates.length) { resolve(0); return; }
    const overlay = document.createElement("div");
    overlay.className = "overlay";
    overlay.innerHTML = `
      <div class="modal folder-review">
        <h2>Add games from your folder</h2>
        <p class="hint">Found ${candidates.length} game${candidates.length === 1 ? "" : "s"}.
          Untick anything that isn't a game and fix a name if it's wrong, then add.</p>
        <ul class="review-list">
          ${candidates.map((c, i) => `
            <li>
              <input type="checkbox" class="review-pick" data-i="${i}" checked>
              <input class="review-title" data-i="${i}" value="${esc(c.title)}">
              <span class="review-exe" data-tip="${esc(c.exe_path)}">${esc(c.exe_path)}</span>
            </li>`).join("")}
        </ul>
        <p class="review-status hint"></p>
        <div class="row">
          <button class="review-add">Add selected</button>
          <button class="review-cancel ghost">Cancel</button>
        </div>
      </div>`;
    document.body.appendChild(overlay);
    const close = (n) => { overlay.remove(); resolve(n); };
    overlay.querySelector(".review-cancel").addEventListener("click", () => close(0));
    overlay.addEventListener("click", (e) => { if (e.target === overlay) close(0); });
    overlay.querySelector(".review-add").addEventListener("click", async (ev) => {
      // `ev.currentTarget` is null once this handler has awaited — grab the
      // button now, or the catch below threw instead of re-enabling it.
      const btn = ev.currentTarget;
      const picks = [];
      overlay.querySelectorAll(".review-pick").forEach((cb) => {
        if (!cb.checked) return;
        const i = Number(cb.dataset.i);
        const title = overlay.querySelector(`.review-title[data-i="${i}"]`).value.trim();
        picks.push({ ...candidates[i], title: title || candidates[i].title });
      });
      if (!picks.length) { close(0); return; }
      btn.disabled = true;
      overlay.querySelector(".review-status").innerHTML = `${spinner()} Adding…`;
      try {
        const r = await confirmFolderGames(picks);
        close(r.added);
      } catch (err) {
        overlay.querySelector(".review-status").textContent = err.message;
        btn.disabled = false;
      }
    });
  });
}
