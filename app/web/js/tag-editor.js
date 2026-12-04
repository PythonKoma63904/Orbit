// Reusable tag chip editor. Renders a game's tags as removable colored chips +
// an "add tag" popover (pick an existing tag or type a new name → creates it).
import { getTags, createTag, getGameTags, setGameTags } from "./api.js";
import { appAlert } from "./dialogs.js";
import { onViewGone } from "./router.js";
import { esc } from "./text.js";

const DEFAULT_COLORS = ["#8b5cf6", "#22c55e", "#ef4444", "#f59e0b",
  "#3b82f6", "#ec4899", "#14b8a6", "#a3a3a3"];

// The editor on screen owns exactly ONE document listener. The game page is
// re-drawn into the same #view after every edit, so each draw mounts a new
// editor over the old one's detached nodes — and a listener that only removed
// itself on some LATER click (the old version) stacked up until one happened.
let removeOutsideClick = null;

export async function mountTagEditor(el, gameId) {
  if (!el) return;
  let mine = await getGameTags(gameId).catch(() => []);
  let all = await getTags().catch(() => []);
  // the page was left, or re-drawn, while those loaded: there is no editor to
  // mount and nothing to bind a listener for
  if (!el.isConnected) return;

  async function save(ids) {
    try {
      mine = await setGameTags(gameId, ids);
      all = await getTags().catch(() => all);
    } catch (err) {
      // a failed save used to be an unhandled rejection: the chip just didn't
      // change and nothing said why (FE-18)
      appAlert(err.message);
    }
    if (el.isConnected) render();
  }

  function render() {
    const chips = mine.map((t) =>
      `<span class="tag-chip" style="--tag:${esc(t.color)}">${esc(t.name)}
        <button class="tag-x" data-id="${t.id}" data-tip="Remove">×</button></span>`).join("");
    el.innerHTML = `${chips}
      <span class="tag-add-wrap">
        <button class="tag-add" data-tip="Add tag">+ tag</button>
        <div class="tag-pop" hidden>
          <input class="tag-input" type="text" placeholder="Find or create a tag…">
          <ul class="tag-options"></ul>
        </div>
      </span>`;

    for (const x of el.querySelectorAll(".tag-x")) {
      x.addEventListener("click", () =>
        save(mine.filter((t) => t.id !== Number(x.dataset.id)).map((t) => t.id)));
    }
    const pop = el.querySelector(".tag-pop");
    const input = el.querySelector(".tag-input");
    const opts = el.querySelector(".tag-options");
    el.querySelector(".tag-add").addEventListener("click", (ev) => {
      ev.stopPropagation();
      pop.hidden = !pop.hidden;
      if (!pop.hidden) { input.value = ""; renderOptions(); input.focus(); }
    });

    function renderOptions() {
      const q = input.value.trim().toLowerCase();
      const have = new Set(mine.map((t) => t.id));
      const matches = all.filter((t) => !have.has(t.id)
        && t.name.toLowerCase().includes(q));
      const exact = all.some((t) => t.name.toLowerCase() === q);
      opts.innerHTML = matches.map((t) =>
        `<li><button class="tag-opt" data-id="${t.id}" style="--tag:${esc(t.color)}">${esc(t.name)}</button></li>`).join("")
        + (q && !exact
          ? `<li><button class="tag-opt tag-new">Create &ldquo;${esc(input.value.trim())}&rdquo;</button></li>` : "");
      for (const b of opts.querySelectorAll(".tag-opt[data-id]")) {
        b.addEventListener("click", () =>
          save([...mine.map((t) => t.id), Number(b.dataset.id)]));
      }
      const mk = opts.querySelector(".tag-new");
      if (mk) mk.addEventListener("click", async () => {
        // a double-click used to create the tag twice (the second try failed on
        // the name, or worse made a duplicate) — the first click disarms it
        if (mk.disabled) return;
        mk.disabled = true;
        const color = DEFAULT_COLORS[all.length % DEFAULT_COLORS.length];
        try {
          const t = await createTag(input.value.trim(), color);
          await save([...mine.map((x) => x.id), t.id]);
        } catch (err) {
          appAlert(err.message);
          mk.disabled = false;
        }
      });
    }
    input.addEventListener("input", renderOptions);
  }

  // ONE document listener per editor on screen: the previous mount's goes first,
  // and this one goes when the page does (router.onViewGone) — not on "some later
  // click", which on a page nobody clicks again was never.
  removeOutsideClick?.();
  const closeOnOutsideClick = (ev) => {
    const wrap = el.querySelector(".tag-add-wrap");
    const pop = el.querySelector(".tag-pop");
    if (wrap && pop && !wrap.contains(ev.target)) pop.hidden = true;
  };
  document.addEventListener("click", closeOnOutsideClick);
  // idempotent: the next mount AND the page leaving may both ask for it
  let removed = false;
  const remove = () => {
    if (removed) return;
    removed = true;
    document.removeEventListener("click", closeOnOutsideClick);
  };
  removeOutsideClick = remove;
  onViewGone(el, () => {
    remove();
    if (removeOutsideClick === remove) removeOutsideClick = null;
  });
  render();
}
