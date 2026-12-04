import { appAlert, appConfirm, appPrompt, appChoice } from "../dialogs.js";
import { getConnections, connectAccount, loginAccount, loginWindow,
         completeLogin, syncAccount, syncAllAccounts, disconnectAccount,
         openExternal } from "../api.js";
import { beginTask, endTask } from "../taskbar.js";
import { icon } from "../icons.js";
import { brandMark, BRAND_BG } from "../brands.js";
import { esc, formatDateTime } from "../text.js";

const STATUS_TEXT = { connected: "Connected",
                      disconnected: "Not connected",
                      needs_reconnect: "Needs reconnect" };

function badgeText(c) {
  if (c.auth_kind === "detect") {
    return c.detected ? `${c.detected} detected` : "Not installed";
  }
  return STATUS_TEXT[c.status] ?? c.status;
}

// Detection-only platforms (Ubisoft): no login — installed games are found on
// a normal launcher scan. The card just explains that and shows live status.
function detectBody(c) {
  const n = c.detected || 0;
  return `<p class="hint">Your installed ${esc(c.display_name)} games are added
    automatically when you scan your launchers — there's no sign-in to do.</p>
    <p class="hint">${n
      ? `${icon("check")} Detected — ${n} game${n === 1 ? "" : "s"} in your library.`
      : `Not found on this PC yet. Install ${esc(c.display_name)} and your games,
         then run a scan (Library → Scan) and they'll appear here.`}</p>`;
}

// Shown on a login card that ALSO detects installed games (Ubisoft Connect):
// signing in imports the whole owned library; a scan adds what's installed.
function installNote(c) {
  const n = c.detected || 0;
  return `<p class="hint conn-detect-note">${icon("check")} Installed
    ${esc(c.display_name)} games are also added automatically on a scan${
      n ? ` — ${n} found so far` : ""}.</p>`;
}

function mark(c) {
  const bg = BRAND_BG[c.id] ?? "#3a3f4b";
  const glyph = brandMark(c.id, { size: 18, color: "#fff" })
    ?? esc((c.display_name || "?")[0]);
  return `<span class="conn-mark" style="background:${bg}">${glyph}</span>`;
}

// A line in the connections bar that survives the card rerender — used to
// report the auto-sync outcome after a connect/login (count, or the real error).
function flash(msg, isError = false) {
  const el = document.getElementById("conn-flash");
  if (!el) return;
  el.textContent = msg || "";
  el.hidden = !msg;
  el.classList.toggle("warn", isError);
}

// connect/login routes now auto-sync and return {synced} or {sync_error}.
function flashConnectResult(c, r) {
  if (r && r.sync_error) {
    flash(`${c.display_name}: ${r.sync_error}`, true);
  } else if (r && r.synced) {
    const s = r.synced;
    flash(`${c.display_name} connected — imported ${s.added} new `
      + `game${s.added === 1 ? "" : "s"} (${s.owned} in your library).`);
  } else {
    flash(`${c.display_name} connected.`);
  }
}

// A card that needs reconnecting said "Needs reconnect" and nothing else: no
// reason, no last sync, no way to disconnect (S11). It keeps the sign-in form
// (that IS the way back) and gains all three.
function reconnectNote(c) {
  const synced = c.last_synced
    ? `Last synced ${formatDateTime(c.last_synced)}` : "Never synced";
  return `<p class="hint conn-reason">${c.reason
      ? esc(c.reason) : `${esc(c.display_name)} turned down orbit's last sync.`}
    Sign in again below to reconnect.</p>
    <p class="hint conn-synced">${synced}</p>`;
}

function syncRow(c) {
  // Battle.net only hands its library over inside the login window, so its
  // date is when the list was CAPTURED and never moves — saying "Last synced"
  // there described data that could be months old as fresh.
  const capture = c.syncs_live === false;
  const label = capture ? "Library captured" : "Last synced";
  const synced = c.last_synced
    ? `${label} ${formatDateTime(c.last_synced)}` : "Never synced";
  return `<p class="hint conn-synced">${synced}</p>
    ${capture ? `<p class="hint conn-capture-note">${esc(c.display_name)} only
      shares your list while you're signed in to it, so this is a snapshot —
      log in again to bring it up to date.</p>` : ""}
    <div class="row">
      <button class="conn-sync">${icon("refresh")} Sync now</button>
      <button class="conn-disconnect ghost">Disconnect</button>
    </div>`;
}

function oauthForm() {
  return `<p class="hint conn-login-hint">A secure login window opens in the
    app — sign in there (and accept any prompts) and it connects automatically.
    If it doesn't, copy the code or URL the page shows and paste it below.</p>
    <div class="row"><button class="conn-login">Log in…</button>
      <span class="conn-login-status hint"></span></div>
    <div class="conn-finish">
      <label>Or paste the code/URL the login page showed
        <input class="conn-redirect" placeholder="code  or  https://…?code=…"></label>
      <div class="row"><button class="conn-finish-btn">Finish connecting</button>
        <span class="conn-status hint"></span></div>
    </div>`;
}

function steamForm() {
  return `<p class="hint">Paste a free Steam Web API key from
    <b>steamcommunity.com/dev/apikey</b> (any domain works) and your profile —
    your custom URL name, profile link, or 17-digit SteamID.</p>
    <label>Steam Web API key <input class="conn-key" type="password"></label>
    <label>Your profile <input class="conn-profile"
      placeholder="gabelogannewell  or  https://steamcommunity.com/id/…"></label>
    <div class="row"><button class="conn-connect">Connect</button>
      <span class="conn-status hint"></span></div>`;
}

function card(c, rerender) {
  const el = document.createElement("section");
  el.className = "panel conn-card";
  const isDetect = c.auth_kind === "detect";
  const connected = c.status === "connected" && !isDetect;
  const stale = c.status === "needs_reconnect" && !isDetect;
  el.innerHTML = `
    <div class="conn-head">
      ${mark(c)}
      <h2>${esc(c.display_name)}</h2>
      <span class="conn-badge ${c.status}">${badgeText(c)}</span>
    </div>
    ${isDetect ? detectBody(c)
      : connected ? syncRow(c)
      : (stale ? reconnectNote(c) : "")
        + (c.auth_kind === "key" ? steamForm() : oauthForm())
        + (stale ? `<div class="row"><button class="conn-disconnect ghost">
            Disconnect</button></div>` : "")}
    ${c.detected != null ? installNote(c) : ""}`;

  if (!connected && c.auth_kind === "key") {
    el.querySelector(".conn-connect").addEventListener("click", async () => {
      const status = el.querySelector(".conn-status");
      status.textContent = "Connecting…";
      try {
        const r = await connectAccount(c.id, {
          api_key: el.querySelector(".conn-key").value.trim(),
          profile: el.querySelector(".conn-profile").value.trim() });
        flashConnectResult(c, r);
        await rerender();
      } catch (err) { status.textContent = err.message; }
    });
  }
  if (!connected && c.auth_kind === "oauth") {
    el.querySelector(".conn-login").addEventListener("click", async (ev) => {
      const status = el.querySelector(".conn-login-status");
      try {
        const { login_url, can_window } = await loginAccount(c.id);
        if (can_window) {
          status.textContent = "Finish signing in the window that opened…";
          ev.target.disabled = true;
          try {
            const r = await loginWindow(c.id);
            flashConnectResult(c, r);
            await rerender();
          } catch (err) {
            // the window couldn't auto-capture the redirect (e.g. Epic's
            // raw-JSON code page) — fall back to pasting it in by hand.
            status.textContent = "";
            el.querySelector(".conn-login-hint").textContent =
              "If the sign-in window didn't connect on its own, copy the code "
              + "or URL it showed and paste it below to finish.";
            el.querySelector(".conn-finish").hidden = false;
            el.querySelector(".conn-status").textContent = err.message;
          } finally { ev.target.disabled = false; }
        } else {
          await openExternal(login_url);          // browser mode: paste fallback
          el.querySelector(".conn-login-hint").textContent =
            "A login page opened in your browser. After signing in, copy the "
            + "address-bar URL and paste it below.";
          el.querySelector(".conn-finish").hidden = false;
        }
      } catch (err) { status.textContent = err.message; }
    });
    el.querySelector(".conn-finish-btn").addEventListener("click", async () => {
      const status = el.querySelector(".conn-status");
      status.textContent = "Finishing…";
      try {
        const r = await completeLogin(c.id, el.querySelector(".conn-redirect").value.trim());
        flashConnectResult(c, r);
        await rerender();
      } catch (err) { status.textContent = err.message; }
    });
  }
  if (connected) {
    el.querySelector(".conn-sync").addEventListener("click", async (ev) => {
      ev.target.disabled = true;
      const task = beginTask(`Syncing ${c.display_name}…`);
      // currentTarget, captured before the await — `ev.target` can be the
      // icon inside the button, and a failed sync used to put back a "⟳"
      // TEXT glyph where the icon markup had been (S11)
      const btn = ev.currentTarget;
      try {
        const r = await syncAccount(c.id);
        btn.textContent = `✓ ${r.owned} games (${r.added} new)`;
      } catch (err) {
        appAlert(err.message);
        btn.innerHTML = `${icon("refresh")} Sync now`;
        await rerender();             // the card may need reconnecting now
      } finally { endTask(task); btn.disabled = false; }
    });
  }
  // Disconnect deletes the saved sign-in — one click did it, with no
  // question and no answer if it failed (S11).
  el.querySelector(".conn-disconnect")?.addEventListener("click", async () => {
    if (!await appConfirm(`Disconnect ${c.display_name}?\n\norbit forgets this `
        + "sign-in. Your games and their playtime stay in your library; to "
        + "sync them again you sign in once more.",
        { yes: "Disconnect", danger: true })) return;
    try {
      await disconnectAccount(c.id);
      flash(`${c.display_name} disconnected.`);
    } catch (err) { flash(`${c.display_name}: ${err.message}`, true); }
    await rerender();
  });
  return el;
}

// Render the connections UI into a container (used by the Settings page).
/** "Sync all"'s answer, in words: new games counted from the accounts that
 *  synced, and one line per account that didn't. Pure. */
export function syncAllSummary(results, nameOf = (id) => id) {
  let added = 0;
  const failed = [];
  for (const [id, r] of Object.entries(results || {})) {
    if (r && r.error) failed.push(`${nameOf(id)}: ${r.error}`);
    else added += Number(r?.added) || 0;
  }
  return { added, failed };
}

export function mountConnections(container) {
  const names = {};
  const nameOf = (id) => names[id] || id;
  async function rerender() {
    let conns = [];
    try { conns = await getConnections(); } catch { /* offline */ }
    for (const c of conns) names[c.id] = c.display_name;
    container.querySelector("#sync-all").hidden =
      !conns.some((c) => c.status === "connected" && c.auth_kind !== "detect");
    container.querySelector("#conn-cards").replaceChildren(
      ...conns.map((c) => card(c, rerender)));
  }
  container.innerHTML = `
    <div class="conn-bar">
      <p class="hint">Connect your game accounts to import your whole owned
        library and lifetime hours. Each connection is independent — if one
        needs attention, the others keep working.</p>
      <button id="sync-all" hidden>${icon("refresh")} Sync all</button>
    </div>
    <p id="conn-flash" class="conn-flash" hidden></p>
    <div id="conn-cards"></div>`;
  container.querySelector("#sync-all").addEventListener("click", async (ev) => {
    ev.target.disabled = true;
    const task = beginTask("Syncing all accounts…");
    const btn = ev.currentTarget;
    try {
      const r = await syncAllAccounts();
      // S7: every per-account failure was dropped and the button said
      // "✓ N new" — counting only what synced, and saying what didn't.
      const { added, failed } = syncAllSummary(r, nameOf);
      btn.innerHTML = `${icon(failed.length ? "refresh" : "check")} ${added} new`;
      flash(failed.length ? failed.join("  ·  ") : "", failed.length > 0);
    } catch (err) {
      appAlert(err.message);
      btn.innerHTML = `${icon("refresh")} Sync all`;
    } finally { endTask(task); btn.disabled = false; await rerender(); }
  });
  rerender();
}
