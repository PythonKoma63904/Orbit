// Couch's wishlist game page: the art, the price in the user's
// region's money, what the alert will do, the verdict and the year's low — and
// the three things the user does here, as a list the pad moves through:
//   Open the store page · Set (or change) a price alert · Take it off the list.
// The desktop's page is views/wishlist-game.js; the words and the endpoints are
// its own (askAlertPrice, patchWishlistItem, deleteWishlistItem).
//
// The fetched data lives on the STACK ENTRY (entry.data), so leaving the page
// drops it: nothing is cached per module, and a failed fetch is shown as failed.
import { wishlistGame, getWishlist, getWishlistPriceHistory, openExternal,
         patchWishlistItem, deleteWishlistItem } from "../../api.js";
import { priceSeries, priceStats, saleVerdict, hasEnoughHistory } from "../../wishlist-price-derive.js";
import { askAlertPrice, alertSummary, alertState, alertMoney } from "../../wishlist-alert.js";
import { fmtMoney } from "../../money.js";
import { esc } from "../../text.js";
import { mediaUrl, WIDTHS } from "../../game-art.js";
import { blip, couchError } from "../parts.js";

export const WG_ACTIONS = ["store", "alert", "remove"];

// What the page reads, in words, from the fetched game and its row.
export function wishGameFacts(g, item, series) {
  g = g || {};                       // no metadata yet: the wishlist row is enough
  const p = g.price || {};
  const low = hasEnoughHistory(series) ? priceStats(series).low : null;
  return {
    title: g.title || item?.title || "",
    meta: [g.release_date ? new Date(g.release_date).getFullYear() : "",
      (g.genres || []).slice(0, 2).join(" · "), g.developer].filter(Boolean).join(" · "),
    price: item?.last_price_cents != null ? fmtMoney(item.last_price_cents, item.currency) : "",
    alert: item ? alertSummary(item) : "",
    verdict: saleVerdict(p.cents ?? item?.last_price_cents, series, { fmt: fmtMoney }),
    low: low != null ? fmtMoney(low) : "",
    alertOn: alertState(item) === "on",
    alertText: item && alertState(item) !== "none" ? alertMoney(item) : "",
  };
}

export function install(c) {
  const { stage, view } = c;

  // The wishlist row is the page; the game's metadata (IGDB) and the price
  // history are extras a missing answer may not take the page down with. A
  // failed wishlist read is "failed"; a row that is gone is "gone".
  async function fetchAll(id) {
    const list = await getWishlist();
    const item = (list || []).find((i) => i.id === id) || null;
    if (!item) return { gone: true, id };
    const [g, hist] = await Promise.all([
      wishlistGame(id).catch(() => null),
      getWishlistPriceHistory().catch(() => ({ history: {} })),
    ]);
    const series = priceSeries((hist.history || {})[String(id)] || []);
    return { g, item, series, id, title: g?.title || item.title };
  }

  // Paint the page from the entry's data; fetch it first when there is none.
  function render(entry = c.stack.stageTop()) {
    stage.className = "fs-stage fs-wishgame";
    if (entry.data === "failed" || entry.data?.gone) {
      stage.innerHTML = `<div class="fs-empty">${entry.data?.gone
        ? "This game is no longer on your wishlist."
        : "Couldn't load this game from your wishlist right now."}</div>`;
      c.renderActbar();
      return;
    }
    if (!entry.data) {
      stage.innerHTML = `<div class="fs-empty">Loading…</div>`;
      c.renderActbar();
      if (!entry.loading) load(entry);
      return;
    }
    const { g, item, series } = entry.data;
    const f = wishGameFacts(g, item, series);
    const art = g?.hero_url || g?.cover_url || mediaUrl(item.cover_path, WIDTHS.cover) || null;
    const labels = { store: "Open the store page", remove: "Take it off my wishlist",
      alert: f.alertOn ? "Change the price alert" : "Set a price alert" };
    entry.focus = Math.min(entry.focus || 0, WG_ACTIONS.length - 1);
    stage.innerHTML = `<div class="fs-wg-body">
      <figure class="fs-wg-art">${art ? `<img src="${esc(art)}" alt="">`
        : `<div class="ph"><span>${esc(f.title)}</span></div>`}</figure>
      <div class="fs-wg-text">
        <h2>${esc(f.title)}</h2>
        ${f.meta ? `<p class="fs-wg-meta">${esc(f.meta)}</p>` : ""}
        ${f.price ? `<p class="fs-wg-price">${esc(f.price)}</p>` : ""}
        ${f.alert ? `<p class="fs-wg-alert">${esc(f.alert)}</p>` : ""}
        ${f.verdict ? `<p class="fs-wg-verdict">${esc(f.verdict)}</p>` : ""}
        ${f.low ? `<p class="fs-wg-low">Lowest in the last year: ${esc(f.low)}</p>` : ""}
        <ul class="fs-wg-actions">${WG_ACTIONS.map((a, i) =>
          `<li class="fs-wg-act${i === entry.focus ? " focus" : ""}" data-act="${a}">${esc(labels[a])}</li>`).join("")}</ul>
      </div></div>`;
    c.washImage(art, true);
    c.renderActbar();
  }

  async function load(entry) {
    entry.loading = true;
    try {
      entry.data = await fetchAll(entry.id);
    } catch {
      entry.data = "failed";
    } finally { entry.loading = false; }
    if (!view.isConnected) return;
    if (c.stack.stageTop() === entry) render(entry);
  }

  const actionsOf = () => WG_ACTIONS;
  function paintFocus(entry) {
    stage.querySelectorAll(".fs-wg-act").forEach((el, i) => el.classList.toggle("focus", i === entry.focus));
    c.renderActbar();
  }

  async function act(entry) {
    const id = actionsOf()[entry.focus || 0];
    const d = entry.data;
    if (!d || d === "failed" || d.gone) return;
    blip("select");
    if (id === "store") {
      if (!d.item.url) return;
      openExternal(d.item.url).catch((err) => couchError("Couldn't open the store page", err));
    } else if (id === "alert") {
      const picked = await askAlertPrice({ id: d.id, title: d.title,
        alert_below_cents: d.item.alert_below_cents ?? null, alert_active: d.item.alert_active,
        alert_currency: d.item.alert_currency, last_price_cents: d.item.last_price_cents ?? null });
      if (!picked) return;
      try {
        await patchWishlistItem(d.id, { alert_below_cents: picked.cents });
        entry.data = null;                  // refetch: the alert line is the row's
        render(entry);
      } catch (err) { couchError("Couldn't set the price alert", err); }
    } else if (id === "remove") {
      c.openList({ heading: `Remove "${d.title}" from your wishlist?`, focus: 1, items: [
        { label: "Remove it", do: async () => {
          c.closeList();
          try {
            await deleteWishlistItem(d.id);
            c.popStage();                   // back to the list it came from
          } catch (err) { couchError("Couldn't take it off your wishlist", err); }
        } },
        { label: "Keep it", do: () => c.closeList() },
      ] });
    }
  }

  return [{
    kind: "wishlist-game",
    features: ["st-wl-game"],
    render: (_c, entry) => render(entry),
    enter(_c, entry) { entry.focus = 0; render(entry); },
    stageGame: () => null,
    onDir(_c, dir, entry = c.stack.stageTop()) {
      if (dir === "up" || dir === "down") {
        const n = WG_ACTIONS.length;
        const was = entry.focus || 0;
        entry.focus = dir === "up" ? Math.max(0, was - 1) : Math.min(n - 1, was + 1);
        if (entry.focus === was && dir === "up") return "edge";
        paintFocus(entry);
        return true;
      }
      return "edge";
    },
    onSelect: (_c) => act(c.stack.stageTop()),
    hints: (_c, _e, h, GLY) => h("select", GLY.select, "Choose") + h(null, "↕", "Move")
      + h("back", GLY.back, "Wishlist") + h("menu", "☰", "Menu"),
  }];
}
