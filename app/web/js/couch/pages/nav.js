// The nav layer (`kind: "nav"`): the way around that View opens over the
// stage, in every layout. A LAYER on the stack, so the stage under it is never
// repainted. Two kinds of shell open it:
//   · Rail and Bands DRAW their own panel (`shell.navEl`, `shell.navSelect`):
//     this page moves the focus through the rows they drew (`data-focus`, so a
//     rebuilt panel keeps its place) and answers A; B is the engine's.
//   · Guide's "Everything" is driven HERE (`shell.navPlaces`, `renderNav`,
//     `placeReachable`, `goPlace`): this page loads the places' live lines,
//     keeps the focus as an index, owns A and B, and a place Guide has no
//     screen for says "Finish this on the desktop" and stays open.
import { getTags, getViews, getWishlist, getNotices, getUpdate, getSettings } from "../../api.js";

const KEY = "[data-focus]";

/** Paint the focus on the panel's rows and keep the focused one in view. The
 *  list scrolls by hand (never scrollIntoView, which would scroll .fs2 too). */
export function paintNavFocus(panel, focus) {
  const rows = [...panel.querySelectorAll(KEY)];
  for (const r of rows) r.classList.toggle("focus", r.dataset.focus === focus);
  const el = rows.find((r) => r.dataset.focus === focus);
  const list = el?.offsetParent;
  if (!el || !list) return;
  const pad = 12;   // scroll-padding: the focus ring is never cut at the edge
  if (el.offsetTop - pad < list.scrollTop) list.scrollTop = Math.max(0, el.offsetTop - pad);
  else if (el.offsetTop + el.offsetHeight + pad > list.scrollTop + list.clientHeight)
    list.scrollTop = el.offsetTop + el.offsetHeight + pad - list.clientHeight;
}

export function install(c) {
  const drives = () => typeof c.shell.navPlaces === "function";   // Guide
  const panel = () => c.shell.navEl?.(c) || null;                 // Rail, Bands
  const rows = () => (panel() ? [...panel().querySelectorAll(KEY)] : []);

  function openNav() {
    if (c.at("nav")) { closeNav(); return; }                  // View again closes it
    // one layer at a time: View does nothing while another layer (a question,
    // the exit prompt, Quick access) is up
    if (c.at("exit") || c.stack.top().layer) return;
    const entry = c.stack.push({ kind: "nav", layer: true, focus: 0, note: "", data: null });
    c.renderActbar();
    c.shell.renderNav(c, entry);
    loadData(entry);
  }
  function closeNav() {
    const ov = c.view.querySelector("#fs-nav-ov");
    if (ov) ov.hidden = true;
    c.stack.drop("nav");
    c.renderActbar();
    c.root.focus();
  }
  // loadData is also what Bands' map calls: the one read of tags, views, the
  // wishlist (its counts) and the notices behind every place's line.
  Object.assign(c, { openNav, closeNav, loadNavData: loadData });

  // The lines need the tags, saved views, the wishlist (sale count), the unseen
  // notices, orbit's update and the sidebar's hidden places. A failed read is
  // an empty answer for THIS opening only — the next View asks again.
  async function loadData(entry) {
    const [tags, views, wishlist, notices, update, settings] = await Promise.all(
      [getTags, getViews, getWishlist, getNotices, getUpdate, getSettings]
        .map((f) => f().catch(() => null)));
    if (c.stack.screen("nav") !== entry) return;             // closed meanwhile
    entry.data = {
      tags: Array.isArray(tags) ? tags : [],
      views: Array.isArray(views) ? views : [],
      wishlist: Array.isArray(wishlist) ? wishlist : [],
      notices: (notices?.unseen || []).length,
      update: !!update?.can_install,
      navPrefs: settings?.display?.nav ?? {},
    };
    c.shell.renderNav(c, entry);
  }

  return [{
    kind: "nav",
    layer: true,
    features: [],
    // Guide's drawer owns A and B; a panel a shell drew leaves B to the engine.
    get modal() { return drives(); },
    render: (_c, entry) => { if (drives()) c.shell.renderNav(c, entry); },
    onDir(_c, dir) {
      const e = c.stack.top();
      if (drives()) {
        const n = c.shell.navPlaces(c, e).length;
        if (dir === "up") e.focus = Math.max(0, e.focus - 1);
        if (dir === "down") e.focus = Math.min(n - 1, e.focus + 1);
        e.note = "";
        c.shell.renderNav(c, e);
        return true;
      }
      const list = rows();
      if (dir === "up" || dir === "down") {
        const i = Math.max(0, list.findIndex((r) => r.dataset.focus === e.focus));
        const next = dir === "up" ? Math.max(0, i - 1) : Math.min(list.length - 1, i + 1);
        e.focus = list[next]?.dataset.focus ?? e.focus;
      }
      if (panel()) paintNavFocus(panel(), e.focus);
      return true;
    },
    onSelect() {
      const e = c.stack.top();
      if (drives()) {
        const d = c.shell.navPlaces(c, e)[e.focus];
        if (!d) return;
        if (!c.shell.placeReachable(d)) {
          e.note = "Finish this on the desktop.";
          c.shell.renderNav(c, e);
          return;
        }
        closeNav();
        c.shell.goPlace(d);
        return;
      }
      const el = rows().find((r) => r.dataset.focus === e.focus);
      if (el) c.shell.navSelect(c, el);
    },
    onBack() { if (drives()) { closeNav(); return true; } return false; },
    hints: (_c, _e, h, GLY) => drives()
      ? h("select", GLY.select, "Open") + h("back", GLY.back, "Close")
      : h("select", GLY.select, "Open") + h(null, "↕", "Move") + h("back", GLY.back, "Close"),
  }];
}
