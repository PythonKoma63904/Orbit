import { appAlert, appConfirm, appPrompt, appChoice } from "../dialogs.js";
import { getCollection, getCollectionMore, getGames, getSettings,
         getUserCollection, openExternal, addWishlistItem, getWishlist,
         patchSettings, saveDisplay, setUserCollectionSort,
         updateUserCollectionGames } from "../api.js";
import { renderSidebarNav, refreshSidebarNav } from "../nav.js";
import { icon } from "../icons.js";
import { revealOnScroll } from "../reveal.js";
import { sourceBadge } from "../brands.js";
import { extractAccent } from "../art-color.js";
import { applyArtAccent } from "../theme.js";
import { cardActionsHTML, wireCardActions } from "../card-actions.js";
import { esc, cssUrl, formatPlaytime } from "../text.js";
import { collectionLayout, featureColumns, collectionGenres, COLLECTION_SORTS,
         leadGame, moreLikeThis, seriesWall,
         sortCollectionGames } from "../collection-derive.js";
import { effectiveSecs } from "../game-signals.js";
import { mediaUrl, WIDTHS, focusStyle } from "../game-art.js";

function ownedTile(g) {
  const el = document.createElement("article");
  el.className = "mini-poster";
  el.innerHTML = (g.cover_path
    ? `<img loading="lazy" src="${mediaUrl(g.cover_path, WIDTHS.cover)}"
        style="${focusStyle(g, g.cover_path)}" alt="">`
    : `<div class="ph"><span>${esc(g.title)}</span></div>`)
    + sourceBadge(g.provider)
    + cardActionsHTML(g);
  el.addEventListener("click", () => { location.hash = `#/game/${g.id}`; });
  wireCardActions(el, g);
  return el;
}

// owned cell in the series wall: bright cover + ✓, opens the game
function ownedCell(g) {
  const el = document.createElement("article");
  el.className = "sw-cell own";
  el.innerHTML = (g.cover_path
      ? `<img loading="lazy" src="${mediaUrl(g.cover_path, WIDTHS.cover)}"
          style="${focusStyle(g, g.cover_path)}" alt="">`
      : `<div class="ph"><span>${esc(g.title)}</span></div>`)
    + `<span class="sw-ck">${icon("check", { size: 12 })}</span>`;
  el.addEventListener("click", () => { location.hash = `#/game/${g.id}`; });
  return el;
}

// missing cell: dimmed cover + ＋ Wishlist; clicking the cover opens the store
function missCell(m, wished, onWish) {
  const el = document.createElement("article");
  el.className = "sw-cell miss";
  el.dataset.tip = `${m.name}${m.year ? ` (${m.year})` : ""}`;
  el.innerHTML = (m.cover_url
      ? `<img loading="lazy" src="${esc(m.cover_url)}" alt="">`
      : `<div class="ph"><span>${esc(m.name)}</span></div>`)
    + `<button class="sw-wish${wished ? " on" : ""}" data-tip="Add to wishlist">`
    + `${icon(wished ? "check" : "plus", { size: 13 })}</button>`;
  el.addEventListener("click", () => {
    openExternal(m.store_url).catch((e) => appAlert(e.message));
  });
  el.querySelector(".sw-wish").addEventListener("click", (ev) => {
    ev.stopPropagation();
    if (!ev.currentTarget.classList.contains("on")) onWish(m, el);
  });
  return el;
}

function cap(s) { s = String(s || ""); return s ? s[0].toUpperCase() + s.slice(1) : ""; }

// A big landscape "feature card" — the game as a spotlight. Reuses card-actions
// handlers via the .card-play/.card-install/.card-fav classes (wireCardActions
// finds them by class), restyled as an inline pill in the meta row.
function featureCard(g, caption) {
  const el = document.createElement("article");
  el.className = "coll-feature";
  const bg = g.background_path || g.cover_path;
  const played = formatPlaytime(effectiveSecs(g));   // one house style
  const status = [
    g.installed ? "Installed" : (g.owned ? "Not installed" : ""),
    cap(g.completion_status),
    played ? `${played} played` : "",
  ].filter(Boolean).join("&nbsp;·&nbsp;");
  let genres = []; try { genres = JSON.parse(g.genres || "[]"); } catch { /* [] */ }
  const ownedNotInstalled = !g.installed && g.owned;
  const primary = g.installed
    ? `<button class="card-play" data-tip="Play">${icon("play", { fill: true, size: 15 })} Play</button>`
    : ownedNotInstalled
      ? `<button class="card-install" data-tip="Install">${icon("download", { size: 15 })} Install</button>`
      : "";
  el.innerHTML = `
    <div class="cf-art${bg ? "" : " ph"}"${bg ? ` style="background-image:url('${cssUrl(mediaUrl(bg, WIDTHS.home))}');${
      focusStyle(g, bg, "background-position")}"` : ""}></div>
    <div class="cf-shade"></div>
    <button class="card-fav${g.favorite ? " on" : ""}" data-tip="Favorite" aria-label="Favorite">${icon("heart", { fill: !!g.favorite, size: 15 })}</button>
    <div class="cf-body">
      ${caption ? `<p class="cf-caption">${esc(caption)}</p>` : ""}
      <div class="cf-logo-wrap">${g.logo_path
        ? `<img class="cf-logo" src="${mediaUrl(g.logo_path, WIDTHS.logo)}" alt="${esc(g.title)}">`
        : `<h3 class="cf-title">${esc(g.title)}</h3>`}</div>
      <div class="cf-meta">
        ${status ? `<span class="cf-status">${status}</span>` : ""}
        ${genres[0] ? `<span class="cf-genre">${esc(genres[0])}</span>` : ""}
        ${primary}
      </div>
    </div>`;
  el.addEventListener("click", () => { location.hash = `#/game/${g.id}`; });
  wireCardActions(el, g);
  return el;
}

export async function renderCollection(view, params) {
  const keyspec = params[0];
  const isUser = keyspec.startsWith("user:");
  const { loadingPane } = await import("../loading.js");
  view.innerHTML = loadingPane("Opening the collection…");
  let data;
  try {
    data = isUser ? await getUserCollection(Number(keyspec.slice(5)))
                  : await getCollection(keyspec);
  } catch { location.hash = "#/"; return; }

  // A series reads best in release order — sort a franchise collection's games
  // chronologically (user collections keep their curated/title order).
  if (!isUser) {
    const relTs = (g) => (g.release_date ? Date.parse(g.release_date) : Infinity);
    data.owned.sort((a, b) => relTs(a) - relTs(b));
  }

  // …and a hand-made one opens in the order IT remembers (0027). The server
  // sends "" when the user has never chosen, which sorts by title — the order the
  // query already returned, so nothing moves for a collection the user never touched.
  // Franchise collections have no row to remember anything in and keep their
  // release order, which is the whole point of a series page.
  let sortKey = isUser ? (data.sort || "title") : "";
  if (isUser) data.owned = sortCollectionGames(data.owned, sortKey);

  getGames().then(async (games) => {
    const hidden = await getGames(true).catch(() => []);
    if (!view.isConnected) return;     // the user left before it landed
    renderSidebarNav({
      games, hiddenGames: hidden, active: { kind: "collection", key: keyspec },
      goLibrary: (next) => {
        import("./library.js").then((m) => { m.presetFilter(next); location.hash = "#/library"; });
      },
    });
  });

  // hero = a nice wide banner: the polished key-art (background_path) of the
  // most-played game in the set (its art is the most recognisable). Title is the
  // collection name (no game logo). Falls back to a cover, then the gradient.
  // The user's own pick (settings.collection_covers[keyspec]) wins.
  let coverOverrides = {};
  try { coverOverrides = (await getSettings()).collection_covers ?? {}; }
  catch { /* defaults */ }
  const heroGame = [...data.owned].filter((g) => g.background_path)
      .sort((a, b) => effectiveSecs(b) - effectiveSecs(a))[0]
    || data.owned.find((g) => g.cover_path);
  const ov = coverOverrides[keyspec];
  const heroBg = ov
    ? mediaUrl(ov, WIDTHS.hero)
    : heroGame
      ? mediaUrl(heroGame.background_path || heroGame.cover_path,
                 WIDTHS.hero) : null;

  // Richer hero facts — installed count, the release-year span, hours played.
  const installed = data.owned.filter((g) => g.installed).length;
  const years = data.owned.map((g) => g.release_date
    ? new Date(g.release_date).getFullYear() : null).filter(Boolean);
  const yearSpan = years.length
    ? (Math.min(...years) === Math.max(...years) ? `${Math.min(...years)}`
       : `${Math.min(...years)}–${Math.max(...years)}`) : "";
  const totalSecs = data.owned.reduce((n, g) => n + effectiveSecs(g), 0);
  const genres = collectionGenres(data.owned, 2);
  const facts = [
    `${data.owned.length} ${data.owned.length === 1 ? "game" : "games"}`,
    installed ? `${installed} installed` : null,
    yearSpan,
    totalSecs >= 3600 ? `${formatPlaytime(totalSecs)} played` : null,
    genres.length ? genres.map(esc).join("&nbsp;·&nbsp;") : null,
  ].filter(Boolean).join("&nbsp;·&nbsp;");
  const layout = collectionLayout(data.owned.length);

  view.innerHTML = `
    <div class="collection">
      <div class="coll-hero">
        <div class="coll-hero-bg"${heroBg ? ` style="background-image:url('${cssUrl(heroBg)}');${
          !ov && heroGame ? focusStyle(heroGame, heroGame.background_path || heroGame.cover_path,
                                       "background-position") : ""}"` : ""}></div>
        <div class="coll-hero-shade"></div>
        <button id="back" class="icon-btn coll-back">${icon("back")}</button>
        <div class="coll-hero-content">
          <p class="coll-eyebrow">${isUser ? "Your collection" : "Series"}</p>
          <h1>${esc(data.name)}</h1>
          <p class="coll-sub">${facts}</p>
        </div>
        <span class="coll-editrow">
          ${isUser ? `<button id="coll-addgames" class="ghost coll-addbtn"
            data-tip="Add games to this collection" data-tip-side="left">${icon("plus", { size: 14 })} Add games</button>` : ""}
          <button id="coll-cover" class="ghost"
            data-tip="Pick the banner that tops this page — yours or fetched" data-tip-side="left">Hero banner ▾</button>
          <button id="coll-lead" class="ghost"
            data-tip="Pick which game's box fronts this collection in the sidebar" data-tip-side="left">Lead cover ▾</button>
          ${isUser ? `<button id="coll-pin" class="ghost"
            data-tip="Pinned collections get their own spot at the top of the sidebar" data-tip-side="left"></button>` : ""}
        </span>
      </div>
      ${isUser && data.owned.length > 1 ? `
      <div class="coll-bar">
        <label class="sort-wrap">Sort by
          <select id="coll-sort">${COLLECTION_SORTS.map(([k, label]) =>
            `<option value="${k}"${k === sortKey ? " selected" : ""}>${esc(label)}</option>`).join("")}</select>
        </label>
      </div>` : ""}
      <div id="games"></div>
      <section class="home-row" id="recs-section" hidden>
        <h2>More like this</h2>
        <div class="home-strip" id="recs"></div>
      </section>
      <section class="home-row" id="series-section" hidden>
        <h2>The full series <span class="count" id="series-count"></span></h2>
        <div class="series-wall" id="series-wall"></div>
      </section>
    </div>`;

  view.querySelector("#back").addEventListener("click", () => { history.back(); });

  // Pin/unpin this hand-made collection as its own top-level sidebar section
  // ("Games with Friends"). The ids live in
  // display.pinned_collections; nav.js renders pinned ones under the frame.
  const pinBtn = view.querySelector("#coll-pin");
  if (pinBtn) {
    const collId = Number(keyspec.slice(5));
    const paintPin = (pinned) => {
      pinBtn.textContent = pinned ? "Unpin from sidebar" : "Pin to sidebar";
    };
    let pinnedNow = false;
    getSettings().then((s) => {
      pinnedNow = (s.display?.pinned_collections ?? []).includes(collId);
      paintPin(pinnedNow);
    }).catch(() => paintPin(false));
    pinBtn.addEventListener("click", async () => {
      try {
        // the list is replaced whole, so it is built inside the settings
        // queue from the list as it is then — and nothing else is sent
        await saveDisplay((d) => {
          const ids = new Set(d.pinned_collections ?? []);
          pinnedNow = !ids.has(collId);
          pinnedNow ? ids.add(collId) : ids.delete(collId);
          return { pinned_collections: [...ids] };
        });
        paintPin(pinnedNow);
        refreshSidebarNav();       // the pinned rows ARE the sidebar 
      } catch (e) { appAlert(e.message); }
    });
  }

  // Add games to a hand-made collection FROM the collection
  // page (before, the only way in was the per-game dropdown — users expected a
  // button here). A searchable checkbox list; toggling saves immediately.
  // Two buttons open it: the hero's hover row, and — for an EMPTY collection,
  // where a hover-only button is the one thing a user cannot find — the empty
  // state's own.
  const addBtn = view.querySelector("#coll-addgames");
  const openAddGames = async () => {
    const collId = Number(keyspec.slice(5));
    let all = [];
    try { all = await getGames(); } catch { appAlert("Couldn't load your games."); return; }
    const inColl = new Set(data.owned.map((g) => g.id));
    const ov = document.createElement("div");
    ov.className = "overlay";
    ov.innerHTML = `
      <div class="modal ap-modal gp-modal">
        <h2>Add games to “${esc(data.name)}”</h2>
        <p class="hint ap-sub">Tick a game to add it, untick to remove it — saved as you go.</p>
        <input class="ap-search gp-search" placeholder="Search your library…">
        <div class="ap-scroll gp-list"></div>
        <div class="row dlg-row"><button class="ghost gp-done">Done</button></div>
      </div>`;
    const listEl = ov.querySelector(".gp-list");
    const render = (q = "") => {
      const ql = q.trim().toLowerCase();
      const shown = all.filter((g) => !ql || (g.title || "").toLowerCase().includes(ql))
        .slice(0, 300);
      listEl.replaceChildren(...shown.map((g) => {
        const row = document.createElement("label");
        row.className = "gp-row";
        row.innerHTML = `<input type="checkbox" ${inColl.has(g.id) ? "checked" : ""}>
          ${g.cover_path ? `<img loading="lazy" src="${esc(mediaUrl(g.cover_path, WIDTHS.cover))}" alt="">`
            : `<span class="gp-noart"></span>`}
          <span class="gp-title">${esc(g.title)}</span>`;
        row.querySelector("input").addEventListener("change", async (ev) => {
          const add = ev.target.checked;
          try {
            await updateUserCollectionGames(collId, [g.id], add ? "add" : "remove");
            add ? inColl.add(g.id) : inColl.delete(g.id);
          } catch (e) { appAlert(e.message); ev.target.checked = !add; }
        });
        return row;
      }));
    };
    render();
    ov.querySelector(".gp-search").addEventListener("input",
      (e) => render(e.target.value));
    const close = () => { ov.remove(); renderCollection(view, params); };
    ov.querySelector(".gp-done").addEventListener("click", close);
    ov.addEventListener("click", (e) => { if (e.target === ov) close(); });
    ov.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { e.stopPropagation(); close(); }
    });
    view.append(ov);
    ov.querySelector(".gp-search").focus();
  };
  addBtn?.addEventListener("click", openAddGames);

  // The hero banner AND the lead cover are both
  // pickable — from the members' own art, with an explicit "find more art"
  // fetch (SGDB) that only runs on click. Stored in settings
  // (collection_covers / collection_leads) keyed by keyspec; refetch-proof
  // because they're settings, not metadata.
  const pickArt = async (kind, settingKey, title, sub) => {
    const { openArtPicker } = await import("../edit-art.js");
    const choices = data.owned
      .filter((g) => (kind === "hero"
        ? g.background_path || g.cover_path : g.cover_path))
      .map((g) => {
        const v = kind === "hero"
          ? g.background_path || g.cover_path : g.cover_path;
        return { src: mediaUrl(v, WIDTHS.cover), label: g.title, value: v };
      });
    const picked = await openArtPicker({
      title, sub, choices, kind, searchTerm: data.name });
    if (!picked) return;
    try {
      await patchSettings((s) => ({
        [settingKey]: { ...(s[settingKey] ?? {}), [keyspec]: picked } }));
      renderCollection(view, params);
    } catch (e) { appAlert(e.message); }
  };
  view.querySelector("#coll-cover").addEventListener("click", () =>
    pickArt("hero", "collection_covers", `Hero banner for "${data.name}"`,
            "Tops this collection's page."));
  view.querySelector("#coll-lead").addEventListener("click", () =>
    pickArt("cover", "collection_leads", `Lead cover for "${data.name}"`,
            "Fronts this collection in the sidebar and on Home."));
  const gamesMount = view.querySelector("#games");
  buildGames(gamesMount, data.owned, layout);

  // Re-order in place: the whole-page re-render would drop the hero's artwork
  // back to a fetch and lose the scroll position for a change that only moves
  // the cards. The choice is saved per collection, so it is here next time.
  view.querySelector("#coll-sort")?.addEventListener("change", async (ev) => {
    sortKey = ev.target.value;
    data.owned = sortCollectionGames(data.owned, sortKey);
    gamesMount.replaceChildren();
    buildGames(gamesMount, data.owned, layout);
    try { await setUserCollectionSort(Number(keyspec.slice(5)), sortKey); }
    catch (err) { appAlert(err.message); }
  });

  function buildGames(mount, owned, kind) {
    // A collection with nothing in it — the sidebar's ＋ lands here the
    // moment one is created. It used to say "0 games" over an empty shelf whose
    // only Add button appeared on hover. Say so, and put the button in sight.
    if (kind === "empty") {
      const box = document.createElement("div");
      box.className = "coll-empty";
      box.innerHTML = isUser
        ? `<p>Nothing in this collection yet.</p>
           <button class="ghost coll-empty-add">${icon("plus", { size: 15 })} Add games</button>`
        : "<p>None of this series is in your library right now.</p>";
      box.querySelector(".coll-empty-add")?.addEventListener("click", openAddGames);
      mount.append(box);
      return;
    }
    if (kind === "solo" || kind === "few") {
      const grid = document.createElement("div");
      grid.className = `coll-feature-grid ${kind}`;
      if (kind === "few") grid.style.gridTemplateColumns = `repeat(${featureColumns(owned.length)}, 1fr)`;
      grid.append(...owned.map((g) => featureCard(g)));
      mount.append(grid);
      revealOnScroll([...grid.children]);
      return;
    }
    if (kind === "some") {
      const lead = leadGame(owned);
      const rest = owned.filter((g) => g.id !== lead.id);
      const lg = document.createElement("div");
      lg.className = "coll-feature-grid lead";
      lg.append(featureCard(lead, "Most played in this collection"));
      mount.append(lg);
      revealOnScroll([...lg.children]);
      mountStrip(mount, "In your library", rest);
      return;
    }
    mountStrip(mount, "In your library", owned);            // many
  }

  // append first, THEN arm — see the note in stripSection
  function mountStrip(mount, title, list) {
    const sec = stripSection(title, list);
    mount.append(sec);
    revealOnScroll([sec]);
    return sec;
  }

  function stripSection(title, list) {
    const sec = document.createElement("section");
    sec.className = "home-row";
    sec.innerHTML = `<h2>${esc(title)} <span class="count">${list.length}</span></h2>`;
    const strip = document.createElement("div");
    strip.className = "home-strip";
    strip.append(...list.map(ownedTile));
    sec.append(strip);
    // Arm the ROW, never the cards inside it — the way every other shelf in
    // the app does it. A shelf is a horizontal scroller (it clips), and the
    // armed state translates each card 18px down: armed cards hang 8px past
    // the scroll port, so they render sliced and the shelf grows a phantom
    // 8px of vertical scroll for the length of the reveal.
    //
    // Arming happens in `mountStrip` AFTER the section is in the document
    // Arming a detached node meant the observer fired in the same
    // paint as the insert, so the opacity-0 frame was never rendered and the
    // row just appeared — while "More like this", which is armed in place,
    // faded in properly. Same page, two behaviours.
    return sec;
  }

  // wash the whole collection page in its lead game's colour (scoped to the view);
  // applyArtAccent already no-ops when the "Tint with each game's artwork" setting
  // is off, so this respects that choice automatically.
  if (heroBg) {
    const root = view.querySelector(".collection");
    extractAccent(heroBg).then((rgb) => {
      if (rgb && root.isConnected) applyArtAccent(rgb, root);
    });
  }

  // "More like this" — owned games sharing this collection's genres (local, fast).
  // Only for user (hand-made) collections; a franchise gets the "Missing from this
  // collection" row below instead (the actual rest of the series). Hidden until filled.
  if (isUser) {
    getGames().then((all) => {
      if (!view.isConnected) return;
      const recs = moreLikeThis(data.owned, all, 12);
      if (recs.length) {
        view.querySelector("#recs").append(...recs.map(ownedTile));
        view.querySelector("#recs-section").hidden = false;
        revealOnScroll([...view.querySelector("#recs").children]);
      }
    }).catch(() => {});
  }

  // Franchise collections: the complete series as a cover wall (owned ✓ + missing
  // ＋wishlist), merged + release-ordered. Owned shows instantly; the (slow, IGDB)
  // missing list merges in after.
  if (!isUser) {
    const sec = view.querySelector("#series-section");
    const wall = view.querySelector("#series-wall");
    let wished = new Set();
    // The missing games are drawn only once the user knows what is ALREADY on
    // the wishlist. Both fetches used to race, and when the series list won,
    // a game the user had wished for drew a "+" — and a click added it twice.
    const wishlist = getWishlist()
      .then((w) => new Set(w.map((x) => String(x.title || "").toLowerCase())))
      .catch(() => new Set());
    const draw = (missing) => {
      const cells = seriesWall(data.owned, missing);
      view.querySelector("#series-count").textContent = `${data.owned.length} / ${cells.length}`;
      wall.replaceChildren(...cells.map((c) => c.owned
        ? ownedCell(c.game)
        : missCell(c.game, wished.has((c.game.name || "").toLowerCase()), addToWishlist)));
      revealOnScroll([...wall.children]);
      sec.hidden = false;
    };
    draw([]);                                  // owned-only, instant
    Promise.all([getCollectionMore(keyspec), wishlist]).then(([res, w]) => {
      wished = w;
      if (sec.isConnected) draw(res.more || []);
    }).catch(() => {});
  }

  async function addToWishlist(m, el) {
    const btn = el.querySelector(".sw-wish");
    btn.classList.add("on");
    btn.innerHTML = icon("check", { size: 13 });
    try {
      await addWishlistItem({ title: m.name, url: m.store_url,
                              cover_url: m.cover_url, igdb_id: m.igdb_id });
      // a later redraw of the wall must keep the ✓
      wished.add(String(m.name || "").toLowerCase());
    } catch (err) {
      btn.classList.remove("on");
      btn.innerHTML = icon("plus", { size: 13 });
      appAlert(err.message);
    }
  }
}
