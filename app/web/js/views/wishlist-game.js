// In-app detail page for a wishlist entry — design round 3 (approved):
// the TRAILER is the page (autoplay muted, 16:9, front and center); a few
// seconds in the key art blooms in underneath; around it the price + CTAs,
// quick stat tiles, About, "why it's on your list" and every screenshot —
// one screen answers "do I still want this?". Fail-soft: no trailer → the
// key art fills the frame instead.
import { mediaUrl, WIDTHS } from "../game-art.js";
import { wishlistGame, deleteWishlistItem, openExternal, getWishlist,
         getWishlistPriceHistory, patchWishlistItem } from "../api.js";
import { priceSeries, priceStats, saleVerdict,
         hasEnoughHistory } from "../wishlist-price-derive.js";
import { sparklineSVG } from "../wishlist-spark.js";
import { appAlert, appConfirm } from "../dialogs.js";
import { icon } from "../icons.js";
import { revealOnScroll } from "../reveal.js";
import { playTrailer } from "../trailer.js";
import { esc, cssUrl, formatDate } from "../text.js";
import { providerLabel } from "../labels.js";
import { askAlertPrice, alertSummary, alertState, alertMoney,
         alertPausedTip } from "../wishlist-alert.js";
import { fmtMoney, regionCurrency } from "../money.js";

export async function renderWishlistGame(view, params) {
  const id = Number(params[0]);
  const { loadingPane } = await import("../loading.js");
  view.innerHTML = loadingPane();
  let g;
  try { g = await wishlistGame(id); } catch { location.hash = "#/wishlist"; return; }
  // the wishlist row itself (tier, alert, source) for "why it's on your list"
  let item = null;
  try { item = (await getWishlist()).find((i) => i.id === id) || null; }
  catch { /* the panel just stays quieter */ }
  // a year of prices for the history panel (DB only — no network)
  let series = [];
  try {
    const { history } = await getWishlistPriceHistory();
    series = priceSeries((history || {})[String(id)] || []);
  } catch { /* no panel, rather than a broken one */ }

  const localCover = mediaUrl(g.cover_path, WIDTHS.cover) || null;
  const art = g.hero_url || g.cover_url || localCover;
  const genres = g.genres || [];
  const year = g.release_date ? new Date(g.release_date).getFullYear() : "";
  const meta = [year, genres.slice(0, 2).join(" · "), g.developer]
    .filter(Boolean).map(esc).join(" · ");
  const shots = g.screenshots || [];
  const video = (g.videos || [])[0];
  const eur = (c) => fmtMoney(c);
  const p = g.price || {};
  const hl = p.history_low_cents;

  const tiles = [
    // IGDB's `rating` is its users + critics blend; the critics alone are a
    // different number (`critics_rating`), so this tile may not say "Critic".
    g.rating ? `<div class="tile"><b>${Math.round(g.rating)} / 100</b><span>Rating</span></div>` : "",
    g.release_date ? `<div class="tile"><b>${esc(formatDate(g.release_date))
      }</b><span>Released</span></div>` : "",
    g.developer ? `<div class="tile"><b>${esc(g.developer)}</b><span>Developer</span></div>` : "",
    // ONLY the real historical low: falling back to today's price labelled
    // "best price ever seen" told the user to buy a game sitting at full price
    // whenever the history lookup hiccuped.
    hl != null
      ? `<div class="tile"><b>${eur(hl)}</b><span>Best price ever seen</span></div>` : "",
  ].filter(Boolean).join("");

  // w3-price-history + w3-sale-memory. The chart lives HERE at rest rather
  // than on the grid's covers: this page is already an information page with
  // panels, and it is where "do I still want this?" is actually being asked.
  // Below the floor (MIN_POINTS / MIN_SPAN_DAYS) the whole panel is absent —
  // not an empty frame, not a two-point line (design rule: a near-empty section
  // is hidden, not shown empty).
  const enoughHistory = hasEnoughHistory(series);
  const stats = priceStats(series);
  const verdict = saleVerdict(p.cents, series, { fmt: fmtMoney });
  const target = alertState(item) === "on" ? item.alert_below_cents : null;
  const historyPanel = enoughHistory ? `<div class="wlg2-panel wlg2-history">
      <h4>Price over the last year</h4>
      <div class="wl-hist-row">
        ${sparklineSVG(series, { width: 420, height: 76, targetCents: target })}
        <div class="wl-hist-read">
          <div class="wl-spark-legend">
            <span class="wl-spark-key low">Lowest ${eur(stats.low)}</span>
            <span>Highest ${eur(stats.high)}</span>
            ${target != null
              ? `<span class="wl-spark-key target">Your price ${eur(target)}</span>`
              : ""}
          </div>
          ${verdict ? `<p class="wl-verdict-line ${verdict.kind}">${
            esc(verdict.text)}</p>` : ""}
        </div>
      </div>
    </div>` : "";

  const whyBits = item ? [
    item.source && item.source !== "manual"
      ? `imported from ${esc(providerLabel(item.source))}` : "added by you",
    item.tier === "someday" ? "Someday tier" : "Must-have tier",
    // a row with no price of the user's own is NOT silent: the tier's default rules
    // still alert (V2-01) — the page used to claim the opposite
    alertSummary(item),
    item.owned ? "already in your library" : "",
  ].filter(Boolean).join(" · ") : "";

  view.innerHTML = `
  <div class="wlg2">
    ${art ? `<div class="wlg2-art" style="background-image:url('${cssUrl(art)}')"></div>` : ""}
    <div class="wlg2-inner">
      <header class="game-top">
        <button id="back" class="back-pill">${icon("back", { size: 16 })} Back</button>
        <span class="chip wl-chip">${icon("heart", { fill: true, size: 13 })} On your wishlist</span>
      </header>
      <div class="wlg2-title">
        <h1>${esc(g.title)}</h1>
        ${meta ? `<span class="wlg2-meta">${meta}</span>` : ""}
      </div>
      <div class="wlg2-frame">
        ${art
          ? `<div class="wlg2-novid" style="background-image:url('${cssUrl(art)}')"></div>`
          : `<div class="wlg2-novid"></div>`}
      </div>
      <div class="wlg2-cta">
        <button id="buy" class="play-big">${icon("external")} Open store</button>
        <button id="bell" class="ghost">${icon("bell", { size: 15 })}
          ${alertState(item) === "on"
            ? `Alerting below ${alertMoney(item)}`
            : alertState(item) === "paused"
              ? `Alert paused - set a new price (was ${alertMoney(item)})`
              : "Set your own alert price"}</button>
        <button id="remove" class="ghost">${icon("x", { size: 15 })} Remove</button>
        ${p.cents != null ? `<div class="wlg2-price">
            ${p.regular_cents && p.regular_cents > p.cents
              ? `<s>${eur(p.regular_cents)}</s>` : ""}
            <b>${eur(p.cents)}</b>
            <span>${p.cut ? `−${p.cut}%` : "best price"}${p.shop ? ` at ${esc(p.shop)}` : ""}</span>
            <button id="rematch" class="wlg2-rematch"
              data-tip="Forget this price match and search again">this isn't the
              right game</button>
          </div>` : ""}
      </div>
      ${tiles ? `<div class="wlg2-tiles">${tiles}</div>` : ""}
      ${historyPanel}
      <div class="wlg2-grid">
        ${g.summary ? `<div class="wlg2-panel"><h4>About</h4>
          <p>${esc(g.summary)}</p></div>` : ""}
        ${whyBits ? `<div class="wlg2-panel"><h4>Why it's on your list</h4>
          <p>${whyBits}</p></div>` : ""}
      </div>
      ${shots.length ? `<div class="wlg2-shots">${shots.map((s) =>
        `<img loading="lazy" src="${esc(s)}" alt="">`).join("")}</div>` : ""}
      ${!g.summary && !shots.length && !video
        ? `<p class="hint">No extra details found yet${g.igdb_id ? ""
            : " — re-add it from the Add box and pick the matching game to load metadata"}.</p>` : ""}
    </div>
  </div>`;

  view.querySelector("#back").addEventListener("click", () => history.back());
  // The trailer plays over the art in the frame: Steam's own when its store
  // link names one, the YouTube id otherwise, and the art stays when neither
  // starts (trailer.js — YouTube's "not a bot" wall never shows).
  const frame = view.querySelector(".wlg2-frame");
  if (frame) playTrailer(frame, { owner: `wishlist/${id}`, youtube: video ?? null,
                                  stillWanted: () => view.isConnected });
  view.querySelector("#rematch")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget;
    btn.disabled = true;
    btn.textContent = "looking again…";
    try {
      const { rematchWishlistPrice } = await import("../api.js");
      const fresh = await rematchWishlistPrice(id);
      renderWishlistGame(view, params);
      if (fresh && fresh.last_price_cents == null) {
        appAlert("Forgotten. I couldn't find a confident match this time —"
          + " the next price check will try again.");
      }
    } catch (e) {
      btn.disabled = false;
      appAlert(e.message);
    }
  });
  view.querySelector("#buy").addEventListener("click", async () => {
    try { await openExternal(g.url); } catch (e) { appAlert(e.message); }
  });
  view.querySelector("#bell").addEventListener("click", async () => {
    // the same prompt, hint and validation as the card's bell (V2-01); `item`
    // can be null when the wishlist list failed to load, so build the row it needs
    const picked = await askAlertPrice({ id, title: g.title,
      alert_below_cents: item?.alert_below_cents ?? null,
      alert_active: item?.alert_active, alert_currency: item?.alert_currency,
      last_price_cents: item?.last_price_cents ?? null });
    if (!picked) return;                           // cancelled / not a price
    try {
      await patchWishlistItem(id, { alert_below_cents: picked.cents });
      renderWishlistGame(view, params);
    } catch (e) { appAlert(e.message); }
  });
  view.querySelector("#remove").addEventListener("click", async () => {
    if (!await appConfirm(`Remove "${g.title}" from your wishlist?`,
                          { yes: "Remove", danger: true })) return;
    try { await deleteWishlistItem(id); location.hash = "#/wishlist"; }
    catch (e) { appAlert(e.message); }
  });
  revealOnScroll([...view.querySelectorAll(".wlg2-panel, .wlg2-tiles")]);
}
