// Settings → Automation → "Your wallpaper" (r25-wp-rotation, r25-wp-nowplaying).
// The switches are `settings.wallpaper` (both OFF by default — the requirement
// for the second: "make it a toggle. that default is off."); the server's worker
// (app/wallpaper_auto.py) does the work and GET /api/wallpaper/auto says what
// it is doing. Additive: one section in the tab, nothing else on it moves.
import { getUserCollections, getWallpaperAuto, nextWallpaper,
         patchSettings } from "../api.js";
import { icon } from "../icons.js";
import { esc } from "../text.js";

const EVERY = [[10, "10 minutes"], [30, "30 minutes"], [60, "hour"],
  [1440, "day"]];

export function wallpaperSectionHTML(s) {
  const w = { rotate: false, every_mins: 30, source: "most_played",
              collection_id: 0, follow_play: false, ...(s.wallpaper ?? {}) };
  return `
    <section class="panel" id="wp-auto">
      <h2>Your wallpaper</h2>
      <p class="hint">Your game art on your Windows desktop, changing by
        itself. Only while orbit is running (it sits in the tray) — close
        orbit and the last pictures stay up. Turning both of these off puts
        back the wallpaper you had before.</p>
      <label class="check-row"><input type="checkbox" id="wp-rotate"
        ${w.rotate ? "checked" : ""}> Change my wallpaper by itself</label>
      <p class="hint" style="margin:-6px 0 0 24px">A different game on each
        screen. A picture that would look blurry on a screen is skipped
        there.</p>
      <label>Change every
        <select id="wp-every">
          ${EVERY.map(([v, label]) => `<option value="${v}"
            ${w.every_mins === v ? "selected" : ""}>${label}</option>`).join("")}
        </select></label>
      <label>Pick from
        <select id="wp-source">
          <option value="most_played" ${w.source === "most_played" ? "selected" : ""}>Your most played games</option>
          <option value="favorites" ${w.source === "favorites" ? "selected" : ""}>Your favorites</option>
        </select></label>
      <p class="hint" id="wp-status" aria-live="polite"></p>
      <div class="row" id="wp-now-row" ${w.rotate ? "" : "hidden"}>
        <button id="wp-now" class="ghost">${icon("refresh")} Next pictures now</button>
      </div>
      <label class="check-row"><input type="checkbox" id="wp-follow"
        ${w.follow_play ? "checked" : ""}> Show the game I'm playing across
        all my screens</label>
      <p class="hint" style="margin:-6px 0 0 24px">Once a game has been
        running for a minute, its banner goes over every screen as one
        picture, with its logo on the main one. It stays after you quit until
        you play something else. With the changing wallpaper on, it stays one
        more round, then the changing carries on.</p>
    </section>`;
}

function when(iso) {
  const mins = Math.round((new Date(iso) - Date.now()) / 60000);
  if (mins <= 0) return "any moment now";
  if (mins < 60) return `in ${mins} min`;
  if (mins < 1440) return `in ${Math.round(mins / 60)} h`;
  return "tomorrow";
}

export function wireWallpaper(panel, s) {
  const sec = panel.querySelector("#wp-auto");
  if (!sec) return;
  const $ = (q) => sec.querySelector(q);
  const status = $("#wp-status");
  const w = { source: "most_played", collection_id: 0, ...(s.wallpaper ?? {}) };

  const paint = async (said = "") => {
    let st;
    try { st = await getWallpaperAuto(); } catch { return; }
    if (!sec.isConnected) return;
    $("#wp-now-row").hidden = !st.rotate;
    const up = st.showing.filter((x) => x.title);
    const parts = [];
    if (said) parts.push(said);
    if (up.length) {
      parts.push(`On your desk: ${up.map((x) => `<b>${esc(x.title)}</b>`)
        .join(" and ")}`);
    }
    if (st.playing) parts.push("showing the game you're playing");
    else if (st.next_at) parts.push(`next change ${when(st.next_at)}`);
    if (st.note) parts.push(esc(st.note));
    status.innerHTML = parts.join(" · ");
  };

  const save = async (patch, said = "Saved ✓") => {
    try {
      await patchSettings({ wallpaper: patch });
      Object.assign(w, patch);
      // the worker looks every few seconds; read back once it has
      paint(said);
      setTimeout(() => { if (sec.isConnected) paint(); }, 12000);
    } catch (err) { status.textContent = err.message; }
  };

  $("#wp-rotate").addEventListener("change", async (ev) => {
    $("#wp-now-row").hidden = !ev.target.checked;
    await save({ rotate: ev.target.checked }, ev.target.checked
      ? "Saved ✓ — the first pictures go up in a few seconds"
      : (!$("#wp-follow").checked
        ? "Saved ✓ — your own wallpaper comes back in a few seconds"
        : "Saved ✓"));
  });
  $("#wp-follow").addEventListener("change", (ev) => save(
    { follow_play: ev.target.checked },
    !ev.target.checked && !$("#wp-rotate").checked
      ? "Saved ✓ — your own wallpaper comes back in a few seconds" : "Saved ✓"));
  $("#wp-every").addEventListener("change", (ev) =>
    save({ every_mins: parseInt(ev.target.value, 10) }));
  $("#wp-source").addEventListener("change", (ev) => {
    const v = ev.target.value;
    save(v.startsWith("c:")
      ? { source: "collection", collection_id: parseInt(v.slice(2), 10) }
      : { source: v });
  });
  $("#wp-now").addEventListener("click", async () => {
    const btn = $("#wp-now");
    btn.disabled = true;
    try {
      await nextWallpaper();
      await paint();
    } catch (err) { status.textContent = err.message; }
    btn.disabled = false;
  });

  // "a list you make" is one of the user's own collections — the list concept orbit
  // already has, not a second one
  getUserCollections().then((cols) => {
    if (!sec.isConnected) return;
    const sel = $("#wp-source");
    const list = cols || [];
    if (!list.length) {
      sel.insertAdjacentHTML("beforeend",
        '<option disabled>A collection of your own (make one in Collections first)</option>');
      return;
    }
    sel.insertAdjacentHTML("beforeend", `<optgroup label="One of your collections">
      ${list.map((c) => `<option value="c:${c.id}" ${w.source === "collection"
        && w.collection_id === c.id ? "selected" : ""}>${esc(c.name)}</option>`).join("")}
    </optgroup>`);
  }).catch(() => {});
  paint();
}
