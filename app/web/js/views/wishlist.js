import { mediaUrl, WIDTHS } from "../game-art.js";
import { appAlert, appConfirm, appPrompt, appChoice } from "../dialogs.js";
import { addWishlistItem, applyWishlistArt, deleteWishlistItem, getWishlist,
         getWishlistDemos, getWishlistGamepass, importWishlists,
         getSettings, getWishlistPriceHistory, metadataSearch, openExternal,
         patchWishlistItem, saveDisplay, wishlistArtOptions } from "../api.js";
import { icon } from "../icons.js";
import { sourceBadge } from "../brands.js";
import { revealOnScroll } from "../reveal.js";
import { spinner, loadingPane, errorPane } from "../loading.js";
import { esc } from "../text.js";
import { coverFallback } from "../cover-fallback.js";
import { providerLabel } from "../labels.js";
import { sortWishlist, WISHLIST_SORTS } from "../wishlist-sort.js";
import { attachHoverCard, hoverCardHTML } from "../hover-card.js";
import { priceSeries, priceStats, saleVerdict, hasEnoughHistory,
         sparkGeometry } from "../wishlist-price-derive.js";
import { sparklineSVG } from "../wishlist-spark.js";
import { askAlertPrice, alertState, alertMoney, alertPausedTip } from "../wishlist-alert.js";
import { fmtMoney, currencySymbol, regionCurrency } from "../money.js";

function priceLine(item) {
  if (item.last_price_cents == null) return "";
  const cut = item.last_price_cut ? `−${item.last_price_cut}% ` : "";
  // The chip shares its row with the ▶ Demo pill, so it shows the two things
  // that matter — the cut and the price. The shop name goes on the WRAPPING
  // card, not on the chip: orbit's tooltip is a `::after` with its own width,
  // and on a chip this small that pseudo-element inflates the element's
  // measured width — which tripped the round-7 guard that watches for a
  // truncated price. A tip that only repeats the visible text is noise anyway.
  const price = `${cut}${fmtMoney(item.last_price_cents, item.currency)}`;
  return `<span class="wl-price${item.last_price_cut ? " on-sale" : ""}">`
    + `${price}</span>`;
}

function card(item, onEdit, onRemove, onArt, onBell, onTier) {
  const el = document.createElement("article");
  el.className = "poster wl-card";
  el.dataset.wlid = item.id;
  const bellOn = alertState(item) === "on";
  const someday = item.tier === "someday";
  // The card's hover surface is the RICH one (attachHoverCard, below), not a
  // `data-tip`: a year of prices is a picture plus three lines, which is the
  // exact split the two hover surfaces are divided on. Deliberately NOT both —
  // `attachTipCard(document.body)` routes every [data-tip] through the same
  // singleton card, so a card carrying both attributes has two attachments
  // racing for one node and the loser cancels the winner's dwell.
  // overlay zones (rule: nothing may overlap): source badge
  // top-left · "in library" chip under it · actions top-right (hover) ·
  // price bottom-left ABOVE the tier chip · tier bottom-left · demo/GP
  // chips bottom-right (wave 3 code appends those).
  el.innerHTML = `
    ${item.cover_path
      ? `<img class="poster-art" loading="lazy" src="${mediaUrl(item.cover_path, WIDTHS.cover)}" alt="">`
      : coverFallback(item.title, item.source ? providerLabel(item.source) : "", "poster-art")}
    ${sourceBadge(item.source === "manual" || !item.source ? "manual" : item.source)}
    ${item.owned ? `<span class="chip owned-chip">${icon("check", { size: 13 })} in library</span>` : ""}
    <span class="wl-actions">
      <button class="wl-bell${bellOn ? " on" : ""}" data-tip="${bellOn
        ? `Alerting below ${alertMoney(item)} — click to change`
        : alertState(item) === "paused" ? alertPausedTip(item, regionCurrency())
        : "Alert me below a price of my own…"}">${icon("bell", { size: 16 })}</button>
      <button class="wl-art" data-tip="Change art">${icon("image", { size: 16 })}</button>
      <button class="wl-edit" data-tip="Edit">${icon("edit", { size: 16 })}</button>
      <button class="wl-remove" data-tip="Remove">${icon("x", { size: 16 })}</button>
    </span>
    ${priceLine(item)}
    <button class="wl-tier${someday ? " someday" : ""}" data-tip="${someday
      ? "Someday — alerts only at an all-time low. Click for Must-have."
      : "Must-have — full price alerts. Click for Someday (all-time-low only)."}">
      ${someday ? "Someday" : "★ Must"}</button>
    <button class="poster-play">${icon("external", { size: 15 })} Open</button>`;
  const open = async () => {
    try { await openExternal(item.url); } catch (err) { appAlert(err.message); }
  };
  // the card opens the in-app detail (metadata); the "Open" button opens the store
  el.addEventListener("click", () => { location.hash = `#/wl-game/${item.id}`; });
  const stop = (fn) => (ev) => { ev.stopPropagation(); fn(); };
  el.querySelector(".poster-play").addEventListener("click", stop(open));
  el.querySelector(".wl-edit").addEventListener("click", stop(() => onEdit(item)));
  el.querySelector(".wl-remove").addEventListener("click", stop(() => onRemove(item)));
  el.querySelector(".wl-art").addEventListener("click", stop(() => onArt(item)));
  el.querySelector(".wl-bell").addEventListener("click", stop(() => onBell(item)));
  el.querySelector(".wl-tier").addEventListener("click", stop(() => onTier(item)));
  return el;
}

export async function renderWishlist(view) {
  view.innerHTML = loadingPane("Loading your wishlist…");
  // Requested in round 14. The ORDER is a derived value and lives in
  // wishlist-sort.js with a Node suite, not inline here; the choice is stored
  // beside every other display preference so it survives leaving the page.
  let raw, settings;
  try {
    [raw, settings] = await Promise.all([
      getWishlist(),
      getSettings().catch(() => ({})),
    ]);
  } catch (err) {
    // The router swallows a view's rejected promise, so without this the
    // "Loading your wishlist…" pane stayed on screen for good (V2-12).
    if (!view.isConnected) return;
    view.innerHTML = errorPane(`Couldn't load your wishlist. ${err.message}`);
    view.querySelector("[data-retry]")
      ?.addEventListener("click", () => renderWishlist(view));
    return;
  }
  if (!view.isConnected) return;               // user moved on while it loaded
  const display = settings.display ?? {};
  let sortKey = display.wishlist_sort || "added";
  const items = sortWishlist(raw, sortKey);
  view.innerHTML = `
    <header id="topbar">
      <h1 class="view-title">Wishlist</h1>
      <span class="spacer"></span>
      ${raw.length > 1 ? `<label class="sort-wrap">Sort by
        <select id="wl-sort">${WISHLIST_SORTS.map(([k, label]) =>
          `<option value="${k}"${k === sortKey ? " selected" : ""}>${label}</option>`).join("")}
        </select></label>` : ""}
      <label id="wl-budget" class="wl-budget" hidden
        data-tip="Combine current sale prices into the best haul for a budget">
        What fits <input id="wl-budget-in" inputmode="decimal"
          placeholder="20"> ${currencySymbol()}?<span id="wl-budget-sum"></span></label>
      <button id="wl-import" class="ghost" data-tip="Pull your Steam and GOG wishlists in (one-way — your accounts are never changed)">${icon("download", { size: 15 })} Import</button>
      <button id="wl-gamepass" class="ghost">Browse Game Pass</button>
      <button id="wl-add">${icon("plus")} Add</button>
    </header>
    <section id="grid"></section>
    <p id="empty" ${items.length ? "hidden" : ""}>Games you want to install
      or buy — each card opens its link in your browser.</p>
    <div id="wl-art-modal" class="overlay" hidden>
      <div class="modal art-modal">
        <h2>Choose a cover</h2>
        <ul id="wl-art-grid" class="art-grid kind-cover"></ul>
        <p id="wl-art-hint" class="hint"></p>
        <button id="wl-art-close" class="ghost">Close</button>
      </div>
    </div>
    <div id="wl-modal" class="overlay" hidden>
      <div class="modal">
        <h2 id="wl-modal-title">Add to wishlist</h2>
        <label>Title <input id="wl-title" placeholder="Game name" autocomplete="off"></label>
        <ul id="wl-suggest" class="ag-suggest" hidden></ul>
        <label>Link <input id="wl-url"
          placeholder="https://store.steampowered.com/…"></label>
        <p id="wl-error" class="hint"></p>
        <div class="row">
          <button id="wl-save">Save</button>
          <button id="wl-cancel" class="ghost">Cancel</button>
        </div>
      </div>
    </div>`;

  let editing = null; // wishlist item being edited, or null = adding
  let pickedIgdbId = null, pickedCover = null;  // from the title autocomplete
  view.querySelector("#wl-gamepass").addEventListener("click",
    () => { location.hash = "#/discover/gamepass"; });
  const modal = view.querySelector("#wl-modal");
  const suggest = view.querySelector("#wl-suggest");
  const closeSuggest = () => { suggest.hidden = true; };
  const openModal = (item) => {
    editing = item;
    pickedIgdbId = null; pickedCover = null;
    closeSuggest();
    view.querySelector("#wl-modal-title").textContent =
      item ? "Edit wishlist entry" : "Add to wishlist";
    view.querySelector("#wl-title").value = item?.title ?? "";
    view.querySelector("#wl-url").value = item?.url ?? "";
    view.querySelector("#wl-error").textContent = "";
    modal.hidden = false;
  };

  // Title autocomplete — preview matching games (IGDB) so you pick the right
  // one and its cover, instead of risking wrong art from a fuzzy title guess.
  const titleEl = view.querySelector("#wl-title");
  let searchTimer = null;
  titleEl.addEventListener("input", () => {
    pickedIgdbId = null; pickedCover = null;   // a manual edit drops the pick
    clearTimeout(searchTimer);
    const q = titleEl.value.trim();
    if (q.length < 2) { closeSuggest(); return; }
    searchTimer = setTimeout(async () => {
      let results = [];
      try { results = await metadataSearch(q); }
      catch { closeSuggest(); return; }       // no keys / offline → type freely
      if (!results.length) { closeSuggest(); return; }
      suggest.replaceChildren(...results.slice(0, 6).map((r) => {
        const li = document.createElement("li");
        const year = r.year ? new Date(r.year * 1000).getFullYear() : "";
        li.innerHTML = `${r.cover_url
            ? `<img src="${esc(r.cover_url)}" alt="">` : '<span class="noart"></span>'}
          <span>${esc(r.name)}</span>${year ? `<i>${year}</i>` : ""}`;
        li.addEventListener("mousedown", (ev) => {   // mousedown beats blur
          ev.preventDefault();
          titleEl.value = r.name;
          pickedIgdbId = r.igdb_id;
          // upscale the small autocomplete thumb to a crisp cover
          pickedCover = r.cover_url
            ? r.cover_url.replace("t_cover_small", "t_cover_big") : null;
          const urlEl = view.querySelector("#wl-url");
          if (!urlEl.value.trim()) {
            urlEl.value = "https://store.steampowered.com/search/?term="
              + encodeURIComponent(r.name);
          }
          closeSuggest();
        });
        return li;
      }));
      suggest.hidden = false;
    }, 350);
  });
  titleEl.addEventListener("blur", () => setTimeout(closeSuggest, 150));

  const artModal = view.querySelector("#wl-art-modal");
  const openArtChooser = async (item) => {
    const grid = view.querySelector("#wl-art-grid");
    const hint = view.querySelector("#wl-art-hint");
    grid.innerHTML = "";
    hint.textContent = "Looking for art…";
    artModal.hidden = false;
    try {
      const options = await wishlistArtOptions(item.id);
      hint.textContent = options.length ? "" : "Nothing found for this title.";
      grid.replaceChildren(...options.map((opt) => {
        const li = document.createElement("li");
        const btn = document.createElement("button");
        btn.innerHTML = `<img loading="lazy" src="${esc(opt.thumb)}" alt="">`;
        btn.addEventListener("click", async () => {
          hint.innerHTML = `${spinner()} Downloading…`;
          try { await applyWishlistArt(item.id, opt.url); renderWishlist(view); }
          catch (err) { hint.textContent = err.message; }
        });
        li.append(btn);
        return li;
      }));
    } catch (err) { hint.textContent = err.message; }
  };
  view.querySelector("#wl-art-close").addEventListener("click", () => {
    artModal.hidden = true;
  });

  // Per-game "alert me below €X". The prompt, its one-sentence hint and
  // the validation are shared with the detail page (js/wishlist-alert.js) — they
  // used to be two copies that told the user two different things (V2-01). An empty
  // answer drops the user's own price and leaves the tier's default rules; it does NOT
  // switch alerts off.
  const editBell = async (item) => {
    const picked = await askAlertPrice(item);
    if (!picked) return;                           // cancelled / not a price
    try {
      await patchWishlistItem(item.id, { alert_below_cents: picked.cents });
      renderWishlist(view);
    } catch (err) { appAlert(err.message); }
  };

  // ★ Must ↔ Someday (wave 1): Someday games only alert at an all-time low
  const toggleTier = async (item) => {
    try {
      await patchWishlistItem(item.id,
        { tier: item.tier === "someday" ? "must" : "someday" });
      renderWishlist(view);
    } catch (err) { appAlert(err.message); }
  };

  view.querySelector("#wl-sort")?.addEventListener("change", async (ev) => {
    sortKey = ev.target.value;
    // Remember it the way the library remembers its own sort. Fail-soft: a
    // settings write that doesn't land must not cost the user the reorder
    // already on screen.
    saveDisplay({ wishlist_sort: sortKey })
      .catch(() => {});
    renderWishlist(view);
  });

  view.querySelector("#grid").replaceChildren(...items.map((it) =>
    card(it, openModal, async (item) => {
      if (!await appConfirm(`Remove "${item.title}" from the wishlist?`,
                            { yes: "Remove", danger: true })) return;
      try { await deleteWishlistItem(item.id); renderWishlist(view); }
      catch (err) { appAlert(err.message); }
    }, openArtChooser, editBell, toggleTier)));
  revealOnScroll([...view.querySelector("#grid").children]);   // cards cascade in

  // wave 3: "€X tonight" — pure arithmetic over on-sale rows, no network
  const onSale = items.filter((i) => !i.owned && (i.last_price_cut || 0) > 0
                                     && i.last_price_cents > 0);
  if (onSale.length) {
    // Typing a budget filters the CARDS (S4 — no text box): the best
    // haul keeps an accent ring, everything else fades. The small sum next
    // to the input shows what the lit cards cost together.
    view.querySelector("#wl-budget").hidden = false;
    const sum = view.querySelector("#wl-budget-sum");
    view.querySelector("#wl-budget-in").addEventListener("input", async (ev) => {
      const cards = [...view.querySelectorAll("#grid .wl-card")];
      const euros = Number(ev.target.value.replace(",", "."));
      if (!Number.isFinite(euros) || euros <= 0) {
        cards.forEach((el) => el.classList.remove("wl-dim", "wl-pick"));
        sum.textContent = "";
        return;
      }
      const { pickHaul } = await import("../budget.js");
      const r = pickHaul(onSale.map((i) => ({
        id: i.id, title: i.title, cents: i.last_price_cents })), Math.round(euros * 100));
      const picked = new Set(r.picked.map((p) => String(p.id)));
      cards.forEach((el) => {
        el.classList.toggle("wl-pick", picked.has(el.dataset.wlid));
        el.classList.toggle("wl-dim", !picked.has(el.dataset.wlid));
      });
      // what is left of the budget too (qa30-budget-left): the sum alone left
      // the user doing the subtraction to see whether one more game would fit
      sum.textContent = r.picked.length
        ? ` = ${fmtMoney(r.totalCents)} · ${fmtMoney(r.leftCents)} left`
        : " — nothing fits yet";
    });
  }

  // w3-price-history / w3-sale-memory: a year of prices per card, fail-soft
  // and applied after first paint like every other decoration here.
  //
  // It lands on the HOVER card, not on the cover. The screen is for the
  // artwork (design rule) and this poster already carries six overlay zones —
  // a permanent seventh strip of chart across every cover is the gimmick
  // panel that loses to real art. What DOES earn a permanent spot is the
  // one-word verdict, and only when the game is actually on sale.
  const grid = view.querySelector("#grid");
  const byId = new Map(items.map((i) => [String(i.id), i]));
  let historyById = {};
  attachHoverCard(grid, ".wl-card", (el) => {
    const it = byId.get(el.dataset.wlid);
    if (!it) return "";
    const series = priceSeries(historyById[el.dataset.wlid] || []);
    const enough = hasEnoughHistory(series);
    const verdict = saleVerdict(it.last_price_cents, series, { fmt: fmtMoney });
    const { low } = priceStats(series);
    const rows = [];
    if (it.last_price_cents != null) {
      rows.push({ icon: icon("tag", { size: 13 }),
                  text: fmtMoney(it.last_price_cents, it.currency)
                    + (it.last_price_shop ? ` at ${it.last_price_shop}` : "") });
    }
    if (enough && low != null) {
      rows.push({ icon: icon("trendingDown", { size: 13 }),
                  text: `Lowest in a year: ${fmtMoney(low)}` });
    }
    if (alertState(it) === "on") {
      rows.push({ icon: icon("bell", { size: 13 }),
                  text: `Your price: ${alertMoney(it)}` });
    }
    return hoverCardHTML({
      title: it.title,
      body: verdict ? verdict.text : "",
      bodyMuted: verdict?.kind === "worse",
      rows,
      // no chart below the floor — a two-point line is worse than no line
      extra: enough
        ? sparklineSVG(series, { targetCents: alertState(it) === "on" ? it.alert_below_cents : null })
        : "",
    });
  });
  getWishlistPriceHistory().then(({ history }) => {
    if (!history) return;
    historyById = history;
    grid.querySelectorAll(".wl-card").forEach((el) => {
      const it = byId.get(el.dataset.wlid);
      if (!it || !(it.last_price_cut > 0)) return;
      const v = saleVerdict(it.last_price_cents,
                            priceSeries(history[el.dataset.wlid] || []));
      if (!v) return;
      // The at-rest signal is a STATE ON THE PRICE CHIP, not a seventh chip.
      // This poster is 180px wide (140px in small mode) and already carries
      // six overlay zones; a new pill on the bottom row would sit beside the
      // tier chip with ~20px to spare at 180px and overlap it outright at
      // 140px. That is the round-7 defect — a chip inflating a neighbour until
      // the PRICE truncated — invited back in. A class costs no width at all,
      // and the sentence ("It was cheaper in Dec 2025 — €5.05") is one hover
      // away on the card that has room for it.
      el.querySelector(".wl-price")?.classList.add(`v-${v.kind}`);
    });
  }).catch(() => {});
  getWishlistGamepass().then(({ flags }) => {
    if (!flags) return;
    grid.querySelectorAll(".wl-card").forEach((el) => {
      if (flags[el.dataset.wlid]) {
        const b = document.createElement("span");
        b.className = "wl-gp";
        b.textContent = "On Game Pass";
        el.append(b);
      }
    });
  }).catch(() => {});
  getWishlistDemos().then(({ demos }) => {
    if (!demos) return;
    grid.querySelectorAll(".wl-card").forEach((el) => {
      const demo = demos[el.dataset.wlid];
      if (!demo) return;
      const b = document.createElement("button");
      b.className = "wl-demo";
      b.textContent = "▶ Demo";
      b.dataset.tip = "This game has a free demo — opens its Steam page";
      b.addEventListener("click", (ev) => {
        ev.stopPropagation();
        const it = items.find((i) => String(i.id) === el.dataset.wlid);
        openExternal(`https://store.steampowered.com/app/${it?.source_id || demo}/`)
          .catch(() => {});
      });
      el.append(b);
      // Reserve exactly what this pill takes, not a guess. The price had a
      // hard-coded `calc(100% - 90px)` and needed 93px in the 90 it was left,
      // so "−50% €10.00" rendered "−50% €10…" — a WRONG NUMBER, which is the
      // same defect round 7 spent a batch on from the other direction. A
      // number is never the thing that may be ellipsised, so the room comes
      // from measuring the neighbour (the house pattern: compute in JS, hand
      // CSS a px value) and a wider label — "Game Pass" — cannot break it.
      // pill width + its own 8px right offset + a 6px gap. Nothing more: at
      // 180px a card holding the widest price this app can print ("−75%
      // €123.45", 99px) and a "▶ Demo" pill has 5px to spare in total, so a
      // generous guess spends room the number needs.
      el.style.setProperty("--wl-side-reserve",
                           `${Math.ceil(b.getBoundingClientRect().width) + 14}px`);
    });
  }).catch(() => {});

  view.querySelector("#wl-import").addEventListener("click", async (ev) => {
    const btn = ev.currentTarget;
    const label = btn.innerHTML;
    btn.disabled = true;
    btn.textContent = "Importing…";
    try {
      const res = await importWishlists();
      const n = (res.steam || 0) + (res.gog || 0);
      // an entry the store wouldn't tell us about is NOT "already known" —
      // saying so hid a rate-limited import behind "nothing new"
      const failed = res.unresolved
        ? ` ${res.unresolved} couldn't be looked up — try again later.` : "";
      appAlert(n
        ? `Imported ${n} game${n === 1 ? "" : "s"} from your Steam/GOG wishlists`
          + ` (${res.skipped} already known).${failed}`
        : (res.skipped || res.unresolved)
          ? `Nothing new — ${res.skipped} wishlist game${res.skipped === 1 ? " is" : "s are"}`
            + ` already here or in your library.${failed}`
          : "Nothing imported — connect Steam or GOG in Settings → Connections first.");
      renderWishlist(view);
    } catch (err) {
      appAlert(err.message);
      btn.disabled = false;
      btn.innerHTML = label;                // not stuck on "Importing…" (V2-18)
    }
  });

  view.querySelector("#wl-add").addEventListener("click", () => openModal(null));
  view.querySelector("#wl-cancel").addEventListener("click", () => { modal.hidden = true; });
  view.querySelector("#wl-save").addEventListener("click", async () => {
    const body = { title: view.querySelector("#wl-title").value.trim(),
                   url: view.querySelector("#wl-url").value.trim() };
    try {
      if (editing) await patchWishlistItem(editing.id, body);
      else await addWishlistItem({ ...body,
        ...(pickedCover ? { cover_url: pickedCover } : {}),
        ...(pickedIgdbId ? { igdb_id: pickedIgdbId } : {}) });
      renderWishlist(view);
    } catch (err) { view.querySelector("#wl-error").textContent = err.message; }
  });
}
