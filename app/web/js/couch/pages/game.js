// The game page IN couch (kind "detail" — no jump to the desktop): the hero
// with Play, then the sections. Rail and Bands draw them as tabs (Overview ·
// Your time · Achievements · Extras · Manage, LB/RB or the header); Guide draws
// them as one scroll. Every action the desktop game page has is on the MORE
// sheet (game-actions-derive.js is the list, in the desktop's own words): a
// press runs it here, a choice opens a sub-list in the same sheet, a text
// answer goes through dialogs.js (the couch host answers it), and an action
// that needs a Windows window says "Finish this on the desktop" and lands on
// the desktop's `#/game/<id>`.
import { launchGame, openExternal, getStoreExtras, getHltb, getAchievements, getDlc,
         getGameSaves, getGame, patchGame, installGame, uninstallGame, deleteGame,
         endNowPlaying, metadataRefresh, metadataSearch, matchGame, resetInfo, artOptions,
         applyArt, getUserCollections, updateUserCollectionGames, getTags, getGameTags,
         setGameTags, createShortcut, getSaveBackup, runSaveBackup, removeSaveBackup,
         restoreSaveBackup, setSaveBackup, getSaveCandidates, addJournalEntry, getJournal,
         getNowPlaying, getWallpaperScreens, setWallpaper, openGameFolder } from "../../api.js";
import { moveShelfFocus } from "../../fs-input.js";
import { icon } from "../../icons.js";
import { mediaUrl, WIDTHS } from "../../game-art.js";
import { esc, cssUrl, formatPlaytime, formatDate } from "../../text.js";
import { saveCaption, savePictureUrl } from "../../saves-derive.js";
import { appPrompt, appConfirm, appAlert } from "../../dialogs.js";
import { askForKey } from "../../key-redeem.js";
import { canRepair, repairFiles } from "../../repair.js";
import { refundWindow, refundPage } from "../../refund-derive.js";
import { similarShelf } from "../../similar.js";
import { hoursSourceLabel } from "../../labels.js";
import { wallSpec } from "../../couch-library-derive.js";
import { effectiveSecs, TYPED_HOURS_FIELD } from "../../game-signals.js";
import { gameActions, moreSheet, GROUPS, HANDOFF, COMPLETION_LABELS } from "../../game-actions-derive.js";
import { showToast } from "../../toast.js";
import { jsonList, year, ratingLabel, playtimeLabel, STATUS_LABEL, isMultiplayer, artOf, bgPos,
         couchError, favChipHTML, ctrlPillHTML, paintUpdatePill, scrollMode, blip } from "../parts.js";

// Rail and Bands draw tabs; Guide keeps one scroll (plan §1, §14.4).
const tabMode = (c) => c.shell?.id !== "guide";
// The actions the hero row carries (the approved mock-up: Play, the heart,
// the status, the rating and More). They are not repeated as rows below it.
const PRIMARY = new Set(["play", "install", "end"]);
const HERO = new Set([...PRIMARY, "favorite", "status", "rating"]);
// Where a row's external link goes (the desktop's own URLs, views/game.js).
const LINK = {
  pcgw: (g) => `https://www.pcgamingwiki.com/w/index.php?search=${encodeURIComponent(g.title)}`,
  nexus: (g) => `https://www.nexusmods.com/search?keyword=${encodeURIComponent(g.title)}`,
  store_page: (g) => g.store_url,
  refund: (g) => refundPage(g.provider_game_id),
};
const HOURS_NONE = "All added up";

export function install(c) {
  const { stage, root } = c;
  let detailPos = { row: 0, col: 0 };
  let ctx = {};                    // what gameActions reads (saves, nowPlaying, …)
  let lastIds = [];                // the action ids the page last built (the test door)
  let extras = null;               // async data for the sections; null while loading
  let extrasId = null;
  let ctxId = null;

  function playActions(g) { try { return JSON.parse(g.play_actions || "[]"); } catch { return []; } }
  const entry = () => c.stack.screen("detail");
  // The derive's context from what is known without a request; loadCtx adds the rest.
  const syncCtx = (g) => ({ canRepair: canRepair(g), refund: refundWindow(g),
    storePage: g.store_url || null, saves: {}, nowPlaying: false });
  const actionsFor = (g) => gameActions(g, ctx);

  function openCouchDetail(g) {
    c.leaveZone();
    if (!g) return;
    // The game page COVERS the browse view, so everything that was stacked on
    // it — an overlay, a game's achievement list, a sub-wall, search — is gone
    // with the stage it was painted on. B lands on the browse screen underneath.
    c.openScreen({ kind: "detail", game: g, tab: "overview" });
    c.forgetAchList();
    detailPos = { row: 0, col: 0 };
    paintDetail(g);
  }

  // ---------- the page ----------------------------------------------------
  function paintDetail(g) {
    // The derive context and the extras belong to ONE game: a new game (or a
    // repaint after a write, which keeps the same id) decides what reloads.
    if (ctxId !== g.id) { ctx = syncCtx(g); ctxId = g.id; loadCtx(g); }
    if (extrasId !== g.id) { extras = null; extrasId = g.id; loadExtras(g); }
    const art = artOf(g);
    const facts = [year(g), g.developer, g.publisher !== g.developer ? g.publisher : null,
      jsonList(g.genres).slice(0, 4).join(", "), ratingLabel(g), playtimeLabel(g),
      isMultiplayer(g) ? "Multiplayer" : null,
      STATUS_LABEL[g.completion_status]].filter(Boolean);
    stage.className = "fs-stage fs-detailview";
    stage.innerHTML = `
      <div class="fs-dp" id="fs-dp">
        <div class="fs-dp-hero">
          <div class="fs-dp-art" id="fs-dp-art"${art ? ` style="background-image:url('${cssUrl(art)}');${bgPos(g)}"` : ""}></div>
          <div class="fs-dp-shade"></div>
          <div class="fs-dp-head">
            ${g.logo_path ? `<img class="fs-dp-logo" src="${mediaUrl(g.logo_path, WIDTHS.logo)}" alt="">`
                          : `<h1 class="fs-dp-title">${esc(g.title)}</h1>`}
            ${ctrlPillHTML(g, 17)}
            ${g.favorite ? favChipHTML() : ""}
            <p class="fs-dp-facts" id="fs-dp-facts">${facts.map(esc).join("&nbsp;·&nbsp;")}</p>
            <div class="fs-dp-actions" id="fs-dp-actions"></div>
          </div>
        </div>
        <div class="fs-dp-body" id="fs-dp-body"></div>
      </div>`;
    paintActions(g);
    paintBody(g);
    c.washBg(g, true);          // initial render — paint the backdrop immediately
    c.mountTrailer(stage.querySelector(".fs-dp-hero"), g, stage.querySelector(".fs-dp-shade"), true);
    paintUpdatePill(stage.querySelector(".fs-dp-head"), g, () => c.detailGame()?.id === g.id);
    c.renderActbar();
    root.focus();
  }

  // The hero's buttons: the primary action (Play · Install · End session) and
  // one chip per launch option the game lists in its own data.
  function paintActions(g) {
    const box = stage.querySelector("#fs-dp-actions");
    if (!box) return;
    const acts = actionsFor(g);
    lastIds = acts.map((a) => a.id);
    const by = (id) => acts.find((a) => a.id === id);
    const primary = acts.find((a) => PRIMARY.has(a.id) && a.group === "overview");
    const chips = acts.filter((a) => a.feature === "gp-launch" && a.fromData);
    // the chips show what the game IS now (the user's status, the user's stars), not the verb
    const statusLabel = COMPLETION_LABELS[g.completion_status || "unset"];
    const rating = g.user_rating ? "★".repeat(g.user_rating) : "Rate it";
    const fav = by("favorite");
    const hero = [
      primary && `<button class="fs-dp-btn fs-dp-play" data-id="${esc(primary.id)}"${primary.enabled ? "" : " disabled"}>${
        icon(primary.icon, { fill: primary.id === "play" })} ${esc(primary.id === "play" && !g.installed && !g.owned ? "Not installed" : primary.label)}</button>`,
      fav && `<button class="fs-dp-btn fs-dp-fav" data-id="favorite" aria-label="${esc(fav.label)}">${icon("heart", { fill: !!g.favorite })}</button>`,
      by("status") && `<button class="fs-dp-btn" data-id="status">${icon("check")} ${esc(statusLabel)}</button>`,
      by("rating") && `<button class="fs-dp-btn" data-id="rating">${icon("star")} ${esc(rating)}</button>`,
      `<button class="fs-dp-btn fs-dp-more" data-more>More</button>`,
    ].filter(Boolean);
    box.innerHTML = hero.join("") + chips.map((a) => `<button class="fs-dp-btn" data-id="${esc(a.id)}"${a.enabled ? "" : " disabled"}>${
      icon(a.icon)} ${esc(a.label)}</button>`).join("");
    for (const b of box.querySelectorAll(".fs-dp-btn")) {
      b.addEventListener("click", () => {
        if (b.dataset.more !== undefined) { openGameMore(); return; }
        const a = acts.find((x) => x.id === b.dataset.id);
        if (a) runAction(a);
      });
    }
  }

  // ---------- the sections ------------------------------------------------
  const SECTION = { overview: "Overview", time: "Your time", achievements: "Achievements",
    extras: "Extras", manage: "Manage" };

  // Tab mode paints the active tab only; Guide paints every section in one scroll.
  function paintBody(g) {
    const body = stage.querySelector("#fs-dp-body");
    if (!body) return;
    const cur = entry()?.tab || "overview";
    const ids = tabMode(c) ? [cur] : GROUPS.map((grp) => grp.id);
    body.innerHTML = ids.map((id) => `<section class="fs-dp-sec-block" id="fs-dp-sec-${id}">${
      tabMode(c) ? "" : `<h3 class="fs-dp-sech">${esc(SECTION[id])}</h3>`}
      ${sectionHTML(id, g)}</section>`).join("");
    bindRows(g);
    paintDetailFocus();
  }

  function sectionHTML(id, g) {
    if (id === "overview") return overviewHTML(g);
    if (id === "time") return timeHTML(g);
    if (id === "achievements") return achievementsHTML(g);
    if (id === "extras") return extrasHTML(g);
    return rowsHTML(g, "manage");
  }

  function rowsHTML(g, group) {
    return tabRows(g, group).map(rowHTML).join("");
  }
  const tabRows = (g, group) => actionsFor(g).filter((a) => a.group === group && !HERO.has(a.id));
  function rowHTML(a) {
    const label = a.enabled ? a.label : `${a.label} — ${a.why}`;
      return `<button class="fs-dp-btn fs-dp-row${a.enabled ? "" : " blocked"}" data-id="${esc(a.id)}"${
      a.enabled ? "" : ' aria-disabled="true"'}>${icon(a.icon)} ${esc(label)}</button>`;
  }

  function overviewHTML(g) {
    const summary = g.summary ? `<p class="fs-dp-summary">${esc(g.summary)}</p>` : "";
    const chips = extrasChips(g);
    const similar = (() => {
      try { return similarShelf(g, c.allGames(), 10); } catch { return []; }
    })();
    const sim = similar.length
      ? `<div class="fs-dp-sec"><h3>More like this — from your shelf</h3>
           <div class="fs-dp-shots">${similar.map((s) => `<img class="fs-dp-shot-sim" loading="lazy"
             src="${esc(mediaUrl(s.cover_path || s.background_path, WIDTHS.home) || "")}"
             data-open="${s.id}" alt="${esc(s.title)}">`).join("")}</div></div>` : "";
    return `${summary}${chips}${rowsHTML(g, "overview")}${sim}`;
  }

  function timeHTML(g) {
    const pick = g.playtime_pick || "";
    const who = pick ? hoursSourceLabel(pick, g.provider) : HOURS_NONE;
    const hltb = extras?.hltb?.main_secs
      ? `<p class="fs-dp-chips"><span>~${Math.round(extras.hltb.main_secs / 3600)} h to beat</span></p>` : "";
    const sessions = (g.sessions || []).slice(0, 8).map((s) =>
      `<li>Played for <b>${esc(formatPlaytime(s.duration_secs))}</b> · ${esc(formatDate(s.ended_at))}</li>`).join("");
    const notes = (extras?.journal || []).slice(0, 3).map((e) =>
      `<li>${esc(formatDate(e.created_at || e.at || ""))} — ${esc(e.body || "")}</li>`).join("");
    return `<p class="fs-dp-hours"><b>${esc(formatPlaytime(effectiveSecs(g)))}</b>
        <span>Counts everywhere: ${esc(who)}</span></p>${hltb}
      ${rowsHTML(g, "time")}
      <div class="fs-dp-sec"><h3>Your story</h3>
        <ul class="fs-dp-story">${sessions || `<li>No sessions yet.</li>`}</ul></div>
      ${notes ? `<div class="fs-dp-sec"><h3>Notes</h3><ul class="fs-dp-story">${notes}</ul></div>` : ""}`;
  }

  function achievementsHTML(g) {
    const ach = extras?.ach;
    const bar = ach && ach.total
      ? `<h3>Achievements — ${ach.unlocked}/${ach.total}</h3>
         <div class="fs-dp-achbar"><span style="width:${Math.round((ach.unlocked / ach.total) * 100)}%"></span></div>`
      : `<p class="fs-dp-summary">${extras ? "No achievement list for this game." : "Loading…"}</p>`;
    return `<div class="fs-dp-sec">${bar}</div>${rowsHTML(g, "achievements")}`;
  }

  function extrasChips(g) {
    const chips = [];
    const ex = extras?.store || {};
    if (ex.players != null) chips.push(`${ex.players.toLocaleString()} playing now`);
    if (ex.review) chips.push(`${ex.review.percent}% ${ex.review.desc || ""}`.trim());
    if (ex.metacritic) chips.push(`Metacritic ${ex.metacritic}`);
    return chips.length ? `<div class="fs-dp-chips">${chips.map((ch) => `<span>${esc(ch)}</span>`).join("")}</div>` : "";
  }

  function extrasHTML(g) {
    const shots = (extras?.store?.screenshots || []).slice(0, 12);
    const saves = (extras?.saves || []).slice(0, 12);
    const dlc = (extras?.dlc || []).slice(0, 12);
    const shotRow = shots.length ? `<div class="fs-dp-sec"><h3>Screenshots</h3>
      <div class="fs-dp-shots">${shots.map((s) =>
        `<img class="fs-dp-shot" loading="lazy" src="${esc(s)}" data-shot="${esc(s)}" alt="">`).join("")}</div></div>` : "";
    const saveRow = saves.length ? `<div class="fs-dp-sec"><h3>Your saves</h3>
      <div class="fs-dp-shots">${saves.map((s) =>
        `<img class="fs-dp-save" loading="lazy" src="${esc(savePictureUrl(g.id, s.name, WIDTHS.home))}"
           data-shot="${esc(savePictureUrl(g.id, s.name, WIDTHS.hero))}" alt="${esc(saveCaption(s).title)}">`).join("")}</div></div>` : "";
    const dlcRow = dlc.length ? `<div class="fs-dp-sec"><h3>DLC &amp; Expansions</h3>
      <div class="fs-dp-shots">${dlc.map((d) => {
        const url = d.url || g.store_url || "";
        return d.cover
          ? `<img class="fs-dp-dlc" loading="lazy" src="${esc(d.cover)}" data-url="${esc(url)}" alt="${esc(d.name || "")}">`
          : `<div class="fs-dp-dlc fs-dp-dlc-text" data-url="${esc(url)}" data-tip="${esc(d.name || "")}"><span>${esc(d.name || "DLC")}</span></div>`;
      }).join("")}</div></div>` : "";
    const loading = extras ? "" : `<p class="fs-dp-summary">Loading…</p>`;
    return `${loading}${extrasChips(g)}${shotRow}${saveRow}${dlcRow}${rowsHTML(g, "extras")}`;
  }

  // Rows and screenshots are focusable: one row per `.fs-dp-row`, one per shelf.
  function bindRows(g) {
    for (const b of stage.querySelectorAll("#fs-dp-body .fs-dp-row")) {
      b.addEventListener("click", () => {
        const a = actionsFor(g).find((x) => x.id === b.dataset.id);
        if (a) runAction(a);
      });
    }
    for (const im of stage.querySelectorAll("#fs-dp-body .fs-dp-shot, #fs-dp-body .fs-dp-save"))
      im.addEventListener("click", () => c.openShot(im.dataset.shot));
    for (const im of stage.querySelectorAll("#fs-dp-body .fs-dp-dlc"))
      im.addEventListener("click", () => im.dataset.url && openExternal(im.dataset.url).catch(() => {}));
    for (const im of stage.querySelectorAll("#fs-dp-body .fs-dp-shot-sim"))
      im.addEventListener("click", () => {
        const next = c.allGames().find((x) => String(x.id) === im.dataset.open);
        if (next) openCouchDetail(next);
      });
  }

  // Focusable rows: the hero's buttons, then the picture shelves (screenshots,
  // saves, DLC — the rows the approved Guide page has under its hero, so Down
  // reaches them first), then the action rows.
  function detailRows() {
    const rows = [];
    const hero = [...stage.querySelectorAll("#fs-dp-actions .fs-dp-btn")];
    if (hero.length) rows.push(hero);
    for (const el of stage.querySelectorAll("#fs-dp-body .fs-dp-shots")) {
      const items = [...el.children];
      if (items.length) rows.push(items);
    }
    for (const el of stage.querySelectorAll("#fs-dp-body .fs-dp-row")) rows.push([el]);
    return rows;
  }
  function paintDetailFocus() {
    const rows = detailRows();
    if (!rows.length) return;
    if (detailPos.row >= rows.length) detailPos.row = rows.length - 1;
    if (detailPos.col >= rows[detailPos.row].length) detailPos.col = rows[detailPos.row].length - 1;
    stage.querySelectorAll(".fs-dp-foc").forEach((e) => e.classList.remove("fs-dp-foc"));
    const el = rows[detailPos.row][detailPos.col];
    if (!el) return;
    el.classList.add("fs-dp-foc");
    // scroll the focused thumb's OWN strip horizontally (never the page)
    const strip = el.closest(".fs-dp-shots");
    if (strip) strip.scrollTo({ left: Math.max(0, el.offsetLeft - (strip.clientWidth - el.clientWidth) / 2), behavior: scrollMode() });
    el.scrollIntoView({ block: "nearest", behavior: scrollMode() });   // vertical only
  }
  function activateDetail() {
    const rows = detailRows();
    const el = rows[detailPos.row]?.[detailPos.col];
    if (!el) return;
    if (el.dataset.shot) c.openShot(el.dataset.shot);
    else if (el.dataset.url) openExternal(el.dataset.url).catch(() => {});
    else el.click();   // a button, a row
  }

  // ---------- the data behind the sections ---------------------------------
  // Derive context: the save backup and what is running. Failures are not
  // remembered as an answer — the page just keeps what it had.
  async function loadCtx(g) {
    const [saves, np] = await Promise.all([
      getSaveBackup(g.id).catch(() => null),
      getNowPlaying().catch(() => null)]);
    const scr = entry();
    if (!scr || scr.game?.id !== g.id || !stage.isConnected) return;
    if (saves) ctx = { ...ctx, saves };
    ctx = { ...ctx, nowPlaying: np?.game?.id === g.id };
    paintActions(scr.game);
    if (!stage.querySelector("#fs-dp-body")) return;
    paintBody(scr.game);
  }

  // Async extras (screenshots, achievements, HLTB, DLC, saves, journal), the same
  // endpoints the desktop game page uses; the sections repaint when they land.
  async function loadExtras(g) {
    const [store, ach, hltb, dlc, saves, journal] = await Promise.all([
      getStoreExtras(g.id).catch(() => ({})),
      getAchievements(g.id).catch(() => ({})),
      getHltb(g.id).catch(() => ({})),
      getDlc(g.id).catch(() => []),
      getGameSaves(g.id).catch(() => null),
      getJournal(g.id).catch(() => []),
    ]);
    const scr = entry();
    if (!scr || scr.game?.id !== g.id || !stage.isConnected) return;
    extrasId = g.id;
    extras = {
      store, ach, hltb, dlc: Array.isArray(dlc) ? dlc : [],
      saves: saves?.saves ?? [],
      journal: Array.isArray(journal) ? journal : (journal?.entries || []),
    };
    paintBody(scr.game);
  }

  // ---------- the More sheet and running an action -----------------------
  // Re-read the game and paint it again, keeping the tab the pad is on.
  async function refresh() {
    const scr = entry();
    if (!scr) return;
    const fresh = await getGame(scr.game.id).catch(() => null);
    if (!fresh || entry() !== scr) return;
    scr.game = fresh;
    paintDetail(fresh);
  }

  function closeAll() { while (c.stack.screen("list")) c.closeList(); }

  // A sheet of lines. Inside an open sheet the lines are re-filled in place (one
  // list, as in the ☰ menu); B on a sub-list goes back to `back`.
  function openSheet({ heading, items, back = null }) {
    if (c.stack.screen("list")) {
      c.sheet.heading = heading; c.sheet.items = items; c.sheet.focus = 0;
      c.renderList();
    } else c.openList({ heading, items });
    c.sheet.cancel = back;
  }

  function lineFor(a, g) {
    const label = a.kind === "handoff" ? `${a.label} — ${HANDOFF}`
      : a.enabled ? a.label : `${a.label} — ${a.why}`;
    return { id: a.id, label, blocked: !a.enabled, do: () => runAction(a) };
  }

  async function openGameMore() {
    const g = c.detailGame();
    if (!g) return;
    // The save backup and what is running are read first, so the lines are
    // the ones this game has (a failed read keeps the page as it was).
    await loadCtx(g);
    if (!c.detailGame() || c.detailGame().id !== g.id) return;
    lastIds = actionsFor(g).map((a) => a.id);
    const items = moreSheet(g, ctx).flatMap((grp) => grp.actions.map((a) => lineFor(a, g)));
    // nav-studio: the developer's other games in the library, a sub-wall over
    // this page (couch-library-derive `studio:<developer>`). Couch-only: the
    // desktop's own list is the studio link, so it stays out of gameActions.
    if (g.developer) items.push({ label: `More by ${g.developer}`,
      do: () => studioWall(g) });
    openSheet({ heading: "More", items });
  }

  // The studio's games, as a sub-wall: B returns to this game page.
  function studioWall(g) {
    closeAll();
    const spec = wallSpec(`studio:${g.developer}`);
    c.openShelfAll((c.allGames || []).filter(spec.filter), g.developer);
  }

  async function runAction(a) {
    const g = c.detailGame();
    if (!g || !a.enabled) return;
    try {
      if (a.kind === "handoff") { location.hash = `#/game/${g.id}`; return; }
      if (a.kind === "page") return await pageAction(a, g);
      if (a.kind === "choice") return await chooseAction(a, g);
      if (a.kind === "prompt") return await promptAction(a, g);
      await doAction(a, g);
    } catch (err) {
      couchError(`Couldn't ${a.label.toLowerCase()}`, err);
    }
  }

  // kind "do": one press does it.
  async function doAction(a, g) {
    const id = g.id;
    if (LINK[a.id]) { await openExternal(LINK[a.id](g)); return; }
    switch (a.api) {
      case "endNowPlaying": await endNowPlaying(); break;
      case "launchGame": await launchGame(id, a.index ?? null, { via: "couch" }); break;
      case "installGame": await installGame(id); break;
      case "patchGame": await patchGame(id, { [a.field]: a.value }); break;
      case "uninstallGame":
        if (!(await appConfirm(`Uninstall ${g.title}?`, { title: "Uninstall" }))) return;
        await uninstallGame(id); break;
      case "deleteGame":
        if (!(await appConfirm(`Delete ${g.title} from your library?`, { title: "Delete game" }))) return;
        await deleteGame(id); closeAll(); c.popStage(); c.renderActbar(); return;
      case "metadataRefresh": await metadataRefresh({ game_id: id }); break;
      case "repairFiles": await repairFiles(g); break;
      case "runSaveBackup": await runSaveBackup(id); break;
      case "removeSaveBackup":
        if (!(await appConfirm("Stop backing up this game's saves?", { title: "Stop backing up" }))) return;
        await removeSaveBackup(id); break;
      case "openGameFolder": await openGameFolder(id); return;
      default: return;
    }
    closeAll();
    await refresh();
  }

  // kind "choice": a sub-list of the options; the pick writes the field.
  async function chooseAction(a, g) {
    const back = () => openGameMore();
    const pick = async (value) => {
      closeAll();
      if (a.api === "patchGame") await patchGame(g.id, { [a.field]: value });
      else if (a.api === "restoreSaveBackup") {
        if (!(await appConfirm(`Restore the save snapshot "${value}"? Your current saves are kept as a snapshot first.`,
          { title: "Restore saves" }))) return;
        await restoreSaveBackup(g.id, value);
      } else if (a.api === "updateUserCollectionGames") await updateUserCollectionGames(value, [g.id], "add");
      else if (a.api === "setGameTags") {
        const now = (await getGameTags(g.id)).map((t) => t.id ?? t);
        const next = now.includes(value) ? now.filter((x) => x !== value) : [...now, value];
        await setGameTags(g.id, next);
      } else if (a.api === "setSaveBackup") {
        if (value === "__browse") { location.hash = `#/game/${g.id}`; return; }
        await setSaveBackup(g.id, value);
      } else if (a.api === "createShortcut") await createShortcut(g.id, value);
      await refresh();
    };
    let options = a.options || [];
    if (a.id === "collections") {
      const cols = await getUserCollections().catch(() => []);
      options = cols.map((col) => ({ value: col.id, label: col.name }));
    } else if (a.id === "tags") {
      const tags = await getTags().catch(() => []);
      options = tags.map((t) => ({ value: t.id, label: t.name }));
    } else if (a.id === "hours") {
      options = options.map((o) => ({ value: o.value, label: o.value === "" ? HOURS_NONE
        : hoursSourceLabel(o.value, g.provider) }));
    } else if (a.id === "setup_backup") {
      const found = (await getSaveCandidates(g.id).catch(() => ({}))).candidates || [];
      options = [...found.map((p) => ({ value: p, label: p })),
        { value: "__browse", label: `Browse myself — ${HANDOFF}` }];
    }
    if (!options.length) { openSheet({ heading: a.label, items: [{ label: "Nothing to choose from yet.", blocked: true, do: () => {} }], back }); return; }
    openSheet({ heading: a.label, back,
      items: options.map((o) => ({ label: o.label, do: () => pick(o.value) })) });
  }

  // kind "prompt": a line of text or a number, through dialogs.js (the couch host).
  async function promptAction(a, g) {
    if (a.id === "key") { closeAll(); await askForKey(); return; }
    if (a.id === "players") {
      const raw = await appPrompt({ title: "How many can play?", label: `The most players who can play ${g.title} together.`,
        value: g.players_typed ?? "", placeholder: "e.g. 4", hint: "Leave it empty to go back to IGDB's number." });
      if (raw == null) return;
      const text = String(raw).trim();
      const n = text === "" ? null : Number(text);
      if (n !== null && !(Number.isInteger(n) && n >= 1 && n <= 1000)) { appAlert("Enter a whole number of players, like 4."); return; }
      closeAll(); await patchGame(g.id, { players_typed: n }); await refresh(); return;
    }
    if (a.id === "add_hours") {
      const current = g.manual_playtime_secs ? (g.manual_playtime_secs / 3600).toFixed(1) : "";
      const raw = await appPrompt({ title: "Add hours", label: `Hours to record for "${g.title}" (played offline / before orbit).`,
        value: current, placeholder: "12.5", hint: "Replaces the previous hand-added value; empty clears it." });
      if (raw == null) return;
      const hours = String(raw).trim() === "" ? null : Number(String(raw).replace(",", "."));
      if (hours !== null && (!Number.isFinite(hours) || hours < 0)) { appAlert("Enter hours like 12.5 (or leave empty to clear)."); return; }
      closeAll();
      await patchGame(g.id, { [TYPED_HOURS_FIELD]: hours === null ? null : Math.round(hours * 3600) });
      await refresh(); return;
    }
    const text = await appPrompt({ title: a.id === "notes" ? "Add an entry" : "Notes",
      label: a.id === "notes" ? "What do you want to remember about this game?" : "Your own notes on this game.",
      value: a.id === "my_notes" ? (g.notes || "") : "", placeholder: "" });
    if (text == null) return;
    const body = String(text).trim();
    if (!body && a.id === "notes") return;
    closeAll();
    if (a.id === "notes") await addJournalEntry(g.id, { kind: "left_off", body });
    else await patchGame(g.id, { notes: body });
    await refresh();
  }

  // kind "page": a place in this page, or a couch screen of its own.
  async function pageAction(a, g) {
    const tabs = { media: "overview", similar: "overview", story: "time", hltb: "time",
      dlc: "extras" };
    if (a.id === "achievements") { closeAll(); c.openAchGame?.({ game: g }); return; }
    if (a.id === "edit_info") return editInfo(g);
    if (a.id === "fix_match") return fixMatch(g);
    if (a.id === "cover" || a.id === "background") return artPicker(g, a.id);
    if (a.id === "wallpaper") return wallpaperPick(g);

    setTab(tabs[a.id] || "overview");
  }

  function setTab(id) {
    closeAll();
    const scr = entry();
    if (!scr) return;
    if (tabMode(c)) { scr.tab = id; detailPos = { row: 0, col: 0 }; c.renderActbar(); paintBody(scr.game); return; }
    stage.querySelector(`#fs-dp-sec-${id}`)?.scrollIntoView({ block: "start", behavior: scrollMode() });
    c.renderActbar();
  }

  function editInfo(g) {
    const back = () => openGameMore();
    openSheet({ heading: "Edit info", back, items: [
      { label: `Title: ${g.title}`, do: async () => {
        const raw = await appPrompt({ title: "Title", label: "The name orbit shows for this game.", value: g.title });
        if (raw == null || !String(raw).trim()) return;
        closeAll(); await patchGame(g.id, { title: String(raw).trim() }); await refresh();
      } },
      { label: "Put back the store's info", do: async () => {
        if (!(await appConfirm("Put back the store's title, summary and art? Your own changes to them go.", { title: "Reset info" }))) return;
        closeAll(); await resetInfo(g.id); await refresh();
      } },
      { label: "Change cover…", do: () => artPicker(g, "cover") },
      { label: "Change background…", do: () => artPicker(g, "background") },
    ] });
  }

  async function fixMatch(g) {
    const q = await appPrompt({ title: "Fix match", label: "The game's name, to search for the right one.", value: g.title });
    if (q == null || !String(q).trim()) return;
    const results = await metadataSearch(String(q).trim()).catch((err) => { couchError("Search failed", err); return null; });
    if (!results) return;
    const back = () => openGameMore();
    openSheet({ heading: "Pick the right game", back, items: results.length
      ? results.map((r) => ({ label: `${r.name}${r.year ? ` (${new Date(r.year * 1000).getFullYear()})` : ""}`,
          do: async () => { closeAll(); await matchGame(g.id, r.igdb_id); await refresh(); } }))
      : [{ label: "Nothing found — try another name.", blocked: true, do: () => {} }] });
  }

  async function artPicker(g, kind) {
    const options = await artOptions(g.id, kind).catch((err) => { couchError("Couldn't load pictures", err); return null; });
    if (!options) return;
    const back = () => openGameMore();
    openSheet({ heading: kind === "cover" ? "Choose a cover" : "Choose a background", back,
      items: options.length ? options.map((opt, i) => ({ label: opt.label || `Picture ${i + 1}`,
        do: async () => { closeAll(); await applyArt(g.id, kind, opt.url); await refresh(); } }))
        : [{ label: "No pictures found for this game.", blocked: true, do: () => {} }] });
  }

  async function wallpaperPick(g) {
    const data = await getWallpaperScreens(g.id).catch((err) => { couchError("Couldn't read the screens", err); return null; });
    if (!data) return;
    if (!data.art) { appAlert(data.art_error || "This game has no picture on this PC yet."); return; }
    const back = () => openGameMore();
    const set = async (target) => {
      closeAll();
      const res = await setWallpaper(g.id, target);
      showToast({ title: "Wallpaper set", body: res?.title ? `${res.title}` : "" });
    };
    openSheet({ heading: "Set as wallpaper", back, items: [
      { label: "Across every screen", do: () => set("span") },
      ...(data.screens || []).map((s) => ({ label: `${s.name}${s.primary ? " · main" : ""}`,
        do: () => set(s.id) })),
    ] });
  }

  // ---------- the pad, the keys and the hints -----------------------------
  Object.assign(c, { openCouchDetail, openGameMore, gameActionIds: () => lastIds.slice() });

  return [{
    kind: "detail",
    features: ["gp-play", "gp-hours", "gp-status", "gp-rating", "gp-fav", "gp-collections",
      "gp-tags", "gp-notes", "gp-story", "gp-achievements", "gp-hltb", "gp-dlc", "gp-extras",
      "gp-saves", "gp-launch", "gp-edit", "gp-repair", "gp-refund", "gp-key", "gp-players",
      "gp-media", "gp-similar", "gp-shortcut", "gp-wallpaper", "gp-folder", "gp-hide"],
    // A tab switch (or a layer closing over the page) repaints the body only:
    // a full repaint would restart the trailer.
    render: (_c, scr) => (stage.querySelector("#fs-dp") && ctxId === scr.game.id
      ? paintBody(scr.game) : paintDetail(scr.game)),
    stageGame: () => c.detailGame(),
    tabs: () => (tabMode(c) ? GROUPS.map((grp) => ({ id: grp.id, label: grp.label })) : []),
    onDir(_c, dir) {
      const rows = detailRows();
      const next = rows.length ? moveShelfFocus(detailPos, dir, rows.map((r) => r.length)) : detailPos;
      // Up from the top of a tab page is the shell's: Bands takes its page row
      if (tabMode(c) && dir === "up" && next.row === detailPos.row && next.col === detailPos.col
        && !(stage.querySelector("#fs-dp")?.scrollTop > 0)) return "edge";
      if (next.row === detailPos.row && next.col === detailPos.col && (dir === "up" || dir === "down")) {
        stage.querySelector("#fs-dp")?.scrollBy({ top: dir === "up" ? -280 : 280, behavior: scrollMode() });
      } else { detailPos = next; paintDetailFocus(); }
      return true;
    },
    onSelect: activateDetail,
    onBack() { c.stopTrailer(); c.popStage(); c.renderActbar(); root.focus(); return true; },
    // X: the More sheet (Rail, Guide). Bands sends X to its Manage tab first.
    onAux: (_c, which) => { if (which === "x") openGameMore(); else if (which === "y") c.toggleTrailerMute(); },
    hints: (_c, _e, h, GLY) => h("select", GLY.select, "Select") + h(null, "↕↔", "Navigate")
      + h("y", GLY.y, c.trailerMuted ? "Unmute" : "Mute") + h("fav", GLY.fav, c.favLabel())
      + h("more", GLY.x, "More") + (tabMode(c) ? h("tabs", GLY.tabs, "Tabs") : "")
      + h("back", GLY.back, "Back") + h("menu", "☰", "Menu"),
  }];
}
