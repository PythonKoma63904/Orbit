// Couch's Settings (every set-* section on the
// pad). The sections and their rows come from ONE model, js/settings-model.js;
// this page draws them and writes them the way the desktop does:
//   · a couch preference (display.couch.*) goes through couch-prefs setPref, so
//     the value couch reads moves with the write (and the same PATCH body goes out);
//   · everything else is one PATCH of that key alone (patchFor);
//   · a row whose value lives behind its own endpoint (client time, autostart)
//     calls that endpoint;
//   · a job that needs a Windows window or a browser (add a folder, sign in,
//     restore from a file, API keys, a hotkey without a keyboard) is a HANDOFF:
//     the row says "Finish this on the desktop" and its one button exits couch
//     to the desktop Settings tab the model names .
//
// Two panes, one stage: the section list on the left (Up/Down moves it, and the
// rows of the section under focus show at once), the rows on the right
// (Right or A moves in; Left or B moves out). Left from the section list is the
// page's left edge, so Rail's panel opens from it. The state rides on the stack
// entry (`sec`, `row`, `pane`), never on a flag beside the stack.
import { SECTIONS, HANDOFF, readPath, patchFor, nextOption, stepNumber } from "../../settings-model.js";
import { getSettings, patchSettings, getSettingsDefaults, getRegion, getCouchDevices,
         getClientTime, setClientTime, getAutostart, setAutostart, saveDisplay,
         scanFolders, syncAllAccounts, metadataRefresh, importGalaxyHours, exportBackup,
         checkUpdate, retryBenched } from "../../api.js";
import { appColor } from "../../dialogs.js";
import { LOOKS } from "../../looks.js";
import { deviceOptions } from "../../couch-devices-derive.js";
import { COUCH_DEFAULTS, setPref } from "../../couch-prefs.js";
import { showToast } from "../../toast.js";
import { esc } from "../../text.js";
import { couchError, blip } from "../parts.js";

const prefApi = { patchSettings };

// The jobs a row can run from the pad (its `api` names one of these).
const ACTIONS = {
  scanFolders: () => scanFolders(),
  syncAllAccounts: () => syncAllAccounts(),
  metadataRefresh: () => metadataRefresh({}),
  importGalaxyHours: () => importGalaxyHours(),
  retryBenched: () => retryBenched({}),
  checkUpdate: () => checkUpdate(),
  exportBackup: () => exportBackup({}),
};
// `saveDisplay` rows reset or clear one display key; the value is the model's.
const RESET = { home_order: (e) => e.defaults?.display?.home_order ?? [], home_excluded: () => [] };

const DONE = { scan_folders: "Scanning your game folders", sync_all: "Syncing your store accounts",
  fetch_missing: "Fetching missing game info", galaxy_hours: "Bringing in hours from GOG Galaxy",
  retry_benched: "Retrying the games that failed", check_update: "Checking for an update",
  export_backup: "Backup exported" };

const autoKey = (row) => row.id.replace("autostart.", "");
const couchKey = (path) => (String(path).startsWith("display.couch.") ? String(path).slice(14) : null);

// Put `value` at a dotted path of a plain object (the local copy after a write).
function setPath(obj, path, value) {
  const keys = String(path).split(".");
  let o = obj;
  keys.slice(0, -1).forEach((k) => { if (o[k] == null || typeof o[k] !== "object") o[k] = {}; o = o[k]; });
  o[keys[keys.length - 1]] = value;
}

export function install(c) {
  const { root } = c;

  // The one-time reads the rows need: the settings, the defaults, the lists
  // (regions, screens, speakers) and the two values that have their own endpoint.
  function loadAll(e) {
    if (e.loading) return;
    e.loading = true;
    Promise.all([
      getSettings(), getSettingsDefaults(), getRegion(), getCouchDevices(),
      getClientTime(), getAutostart(),
    ].map((p) => p.catch(() => null))).then(([settings, defaults, region, devices, ct, auto]) => {
      e.loading = false;
      if (!settings) { couchError("Couldn't read your settings", { message: "orbit didn't answer." }); }
      e.settings = settings || {};
      e.defaults = defaults || {};
      e.opts = { region: region?.choices || [], screens: devices?.screens || [], sounds: devices?.sounds || [] };
      e.api = { clientTime: ct ? !!ct.counts : false, autostart: auto || {} };
      e.ready = true;
      if (c.stack.top() === e) paint(e);
    });
  }

  // A row's choices: its own list, or one of the runtime lists read above.
  function optionsOf(e, row) {
    if (row.options) return row.options;
    if (row.optionsFrom === "looks")
      return [{ value: "", label: "The desktop's look" }, ...LOOKS.map((l) => ({ value: l.id, label: l.name }))];
    if (row.optionsFrom === "region")
      return (e.opts?.region || []).map((r) => ({ value: r.code, label: r.name }));
    if (row.optionsFrom === "screens" || row.optionsFrom === "speakers") {
      const list = row.optionsFrom === "screens" ? e.opts?.screens : e.opts?.sounds;
      const saved = readPath(e.settings, row.path) || "";
      const savedName = row.nameKey ? readPath(e.settings, row.nameKey) : "";
      return deviceOptions(list, saved, savedName, "Leave it where it is")
        .map((o) => ({ value: o.value, label: o.label }));
    }
    return [];
  }
  const current = (e, row) => {
    if (row.api === "setClientTime") return !!e.api?.clientTime;
    if (row.api === "setAutostart") return !!e.api?.autostart?.[autoKey(row)];
    return readPath(e.settings, row.path);
  };
  const valueText = (e, row) => {
    if (row.kind === "handoff") return "";
    if (!e.ready) return "…";
    if (row.kind === "toggle") return current(e, row) ? "On" : "Off";
    if (row.kind === "choice") {
      const v = current(e, row);
      const o = optionsOf(e, row).find((x) => x.value === v);
      return o ? o.label : (v == null || v === "" ? "—" : String(v));
    }
    if (row.kind === "number") return `${current(e, row) ?? "—"}${row.unit ? ` ${row.unit}` : ""}`;
    if (row.kind === "action") return "Run";
    return "";
  };

  // A write: the one way a row changes a setting (the desktop's own writes).
  async function write(e, row, value) {
    try {
      const path = row.path ?? row.writes;
      const name = couchKey(path);
      if (row.api === "setClientTime") {
        e.api.clientTime = !!(await setClientTime(value)).counts;
      } else if (row.api === "setAutostart") {
        const a = { enabled: !!e.api.autostart?.enabled, boot_to_couch: !!e.api.autostart?.boot_to_couch,
                    [autoKey(row)]: value };
        e.api.autostart = await setAutostart(a);
      } else if (name && Object.hasOwn(COUCH_DEFAULTS, name)) {
        await setPref(name, value, prefApi);
        setPath(e.settings, path, value);
      } else if (path) {
        await patchSettings(patchFor(path, value));
        setPath(e.settings, path, value);
      }
      // a choice that changes the couch right away
      if (path === "display.couch.layout") c.setShell(value);
      if (path === "display.couch.cardSize") c.applyCardSize?.();
      if (path === "display.couch.hideNoController") c.applyKbdFilter?.();
    } catch (err) {
      couchError(`Couldn't change ${row.label}`, err);
    }
    paint(e);
  }

  async function act(e, row) {
    if (row.kind === "toggle") return write(e, row, !current(e, row));
    if (row.kind === "choice") {
      const opts = optionsOf(e, row);
      if (!opts.length) return;
      return write(e, row, nextOption({ options: opts }, current(e, row)));
    }
    if (row.kind === "number") {
      const max = row.max ?? Infinity;
      const n = Number(current(e, row)) || 0;
      return write(e, row, n + 1 > max ? row.min ?? 0 : stepNumber(row, n, 1));
    }
    if (row.kind === "handoff") return c.exitTo(row.desktop);
    if (row.kind !== "action") return;
    if (row.id === "accent") {
      const v = await appColor({ title: "Couch accent colour", value: readPath(e.settings, "display.accent") || "#8c6bdf" });
      if (v) await write(e, row, v);
      return;
    }
    if (RESET[row.id]) {
      try {
        const key = row.writes.replace("display.", "");
        await saveDisplay({ [key]: RESET[row.id](e) });
        setPath(e.settings, row.writes, RESET[row.id](e));
        showToast({ title: row.id === "home_order" ? "Home is back in its standard order" : "Home shows them again" });
      } catch (err) { couchError(`Couldn't change ${row.label}`, err); }
      return paint(e);
    }
    const fn = ACTIONS[row.api];
    if (!fn) return;
    try {
      await fn();
      showToast({ title: DONE[row.id] || `${row.label}: done` });
    } catch (err) { couchError(`Couldn't ${row.label.toLowerCase()}`, err); }
  }

  // ---- paint -----------------------------------------------------------------
  function rowsOf(e) { return SECTIONS[e.sec]?.rows || []; }

  function paint(e) {
    if (c.stack.top() !== e) return;      // a stale answer for a screen that is gone
    if (e.sec == null) e.sec = 0;
    if (!e.pane) e.pane = "sections";
    const stage = c.stage;
    stage.className = "fs-stage fs-settings";
    const sec = SECTIONS[e.sec] || SECTIONS[0];
    const secsOn = e.pane !== "rows";
    const rows = rowsOf(e);
    stage.innerHTML = `<div class="fs-set" id="fs-set">
      <ul class="fs-set-secs" id="fs-set-secs" role="listbox" aria-label="Sections">${SECTIONS.map((s, i) =>
        `<li class="fs-set-sec${i === e.sec ? " on" : ""}${secsOn && i === e.sec ? " focus" : ""}" data-sec="${i}"
          data-section="${esc(s.id)}">${esc(s.label)}</li>`).join("")}</ul>
      <div class="fs-set-body" data-section="${esc(sec.id)}">
        <h2 class="fs-set-head">${esc(sec.label)}</h2>
        <ol class="fs-set-rows" id="fs-set-rows">${rows.map((r, i) => {
          const focus = !secsOn && i === (e.row || 0);
          const v = valueText(e, r);
          const body = r.kind === "handoff"
            ? `<span class="fs-set-hint">${esc(HANDOFF)}</span>
               <button type="button" class="fs-set-go" data-hand="${i}">Open on the desktop</button>`
            : `<span class="fs-set-val${r.kind === "toggle" && current(e, r) ? " yes" : ""}">${esc(v)}</span>`;
          return `<li class="fs-set-row${focus ? " focus" : ""}" data-row="${i}" data-kind="${esc(r.kind)}"
            data-path="${esc(r.path || r.id)}">
            <span class="fs-set-label">${esc(r.label)}</span>${body}</li>`;
        }).join("")}</ol>
      </div></div>`;
    bindTaps(e);
    stage.querySelector(".fs-set-sec.focus, .fs-set-row.focus")?.scrollIntoView({ block: "nearest" });
    c.renderActbar();
  }

  // Taps (touch and mouse): each element is bound on the element of this render,
  // not on the document (the page's listeners go with its DOM).
  function bindTaps(e) {
    const stage = c.stage;
    for (const li of stage.querySelectorAll(".fs-set-sec")) {
      li.addEventListener("click", () => { e.sec = Number(li.dataset.sec); e.pane = "sections"; e.row = 0; paint(e); });
    }
    for (const li of stage.querySelectorAll(".fs-set-row")) {
      li.addEventListener("click", (ev) => {
        if (ev.target.closest(".fs-set-go")) return;
        e.pane = "rows"; e.row = Number(li.dataset.row); blip("move");
        act(e, rowsOf(e)[e.row]);
      });
    }
    for (const b of stage.querySelectorAll(".fs-set-go")) {
      b.addEventListener("click", (ev) => {
        ev.stopPropagation();
        const row = rowsOf(e)[Number(b.dataset.hand)];
        if (row?.desktop) c.exitTo(row.desktop);
      });
    }
  }

  // ---- the pad -----------------------------------------------------------------
  const moveSec = (e, dir) => {
    e.sec = Math.min(SECTIONS.length - 1, Math.max(0, e.sec + (dir === "down" ? 1 : -1)));
    e.row = 0;
    paint(e);
  };
  const moveRow = (e, dir) => {
    const n = rowsOf(e).length;
    e.row = Math.min(n - 1, Math.max(0, (e.row || 0) + (dir === "down" ? 1 : -1)));
    paint(e);
  };

  function page() {
    return {
      kind: "settings",
      features: ["nav-settings", ...SECTIONS.map((s) => s.feature)],
      render(_c, entry) {
        if (!entry.ready && !entry.loading) loadAll(entry);
        paint(entry);
      },
      enter(_c, entry) {
        // a search hit opens the row it names (sec, row, pane); the ☰ opens the top
        Object.assign(entry, { sec: entry.sec ?? 0, row: entry.row ?? 0, pane: entry.pane ?? "sections" });
        if (!entry.ready && !entry.loading) loadAll(entry);
        paint(entry);
      },
      onDir(_c, dir) {
        const e = c.stack.top();
        if (e.pane === "rows") {
          const row = rowsOf(e)[e.row || 0];
          if (dir === "up" || dir === "down") moveRow(e, dir);
          else if (dir === "left") {
            if (row?.kind === "number") write(e, row, stepNumber(row, Number(current(e, row)) || 0, -1));
            else { e.pane = "sections"; paint(e); }
          } else if (dir === "right" && row?.kind === "number") write(e, row, stepNumber(row, Number(current(e, row)) || 0, 1));
          return true;
        }
        if (dir === "up" || dir === "down") { moveSec(e, dir); return true; }
        if (dir === "right") { e.pane = "rows"; e.row = 0; paint(e); return true; }
        return "edge";                    // Left at the section list's edge: Rail's panel
      },
      onSelect() {
        const e = c.stack.top();
        if (e.pane !== "rows") { e.pane = "rows"; e.row = 0; paint(e); return; }
        act(e, rowsOf(e)[e.row || 0]);
      },
      onBack() {
        const e = c.stack.top();
        if (e.pane === "rows") { e.pane = "sections"; paint(e); return true; }
        c.popStage(); c.renderActbar(); root.focus();
        return true;
      },
      hints: (_c, entry, h, GLY) => {
        const row = rowsOf(entry)[entry.row || 0];
        if (entry.pane !== "rows") return h(null, "↕", "Section") + h("select", GLY.select, "Open") + h("back", GLY.back, "Back");
        if (row?.kind === "handoff") return h("select", GLY.select, "Open on the desktop") + h("back", GLY.back, "Sections");
        if (row?.kind === "number") return h(null, "↔", "Change") + h("back", GLY.back, "Sections");
        return h("select", GLY.select, row?.kind === "action" ? "Run" : "Change") + h("back", GLY.back, "Sections");
      },
    };
  }

  c.openSettings = () => c.openPage({ kind: "settings", sec: 0, row: 0, pane: "sections" });
  return [page()];
}
