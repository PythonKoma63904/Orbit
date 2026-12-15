// The couch's chrome: what every screen shows whatever the shell — the clock,
// and beside it the chips: the PC's own battery, the running
// task (taskbar.onTasks) and the game now playing. A SHELL decides where the
// clock sits (it draws the element); this module keeps the clock current and
// inserts the chips right after it, so they move with it (Rail moves its foot
// as one block). stop() is the one thing teardown and a shell swap call.
// Moved verbatim out of views/fullscreen.js; the chips came later.

import { getBattery, getNowPlaying } from "../api.js";
import { batteryView } from "../battery-derive.js";
import { onNowPlaying, nowPlayingId, onTasks, taskSnapshot } from "../taskbar.js";
import { isAsleep } from "../idle.js";
import { esc } from "../text.js";

// What chrome draws itself, for the coverage net: the task line, the battery
// chip, and the toast host (engine-level, top right, over every shell).
export const chromeHomes = { features: ["sys-progress", "sys-battery", "sys-toasts"] };

// The one mounted chrome. The taskbar's subscribers are bound ONCE, here at
// module level (taskbar.js keeps them for the life of the page), and they
// paint whichever couch is mounted now — never one listener per visit.
let live = null;
onNowPlaying(() => live?.paintNow());
onTasks(() => live?.paintTasks());

export function startChrome({ clockEl, battEl, preview = false }) {
  // The clock: "couch mode shows the time, always" (w3-tv-clock).
  const tickClock = () => {
    if (clockEl) clockEl.textContent = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  };
  tickClock();
  const clockTimer = setInterval(tickClock, 15000);

  // Controller battery pill (XInput reports coarse steps: 0 empty …
  // 3 full). Wired pads hide it; ≤1 turns the fill red and pulses.
  // Read only while someone is looking (idle.js): the pill feeds the screen alone.
  const battTick = async () => {
    if (!battEl || isAsleep()) return;
    try {
      const r = await fetch("/api/controller/battery");
      const { battery } = await r.json();
      if (!battery || battery.wired) { battEl.hidden = true; return; }
      const pct = ["empty", "low", "medium", "full"][battery.level] || "";
      battEl.querySelector("#fs-batt-pct").textContent = pct;
      battEl.querySelector(".bi i").style.width =
        `${Math.max(8, (battery.level / 3) * 100)}%`;
      battEl.classList.toggle("low", battery.level <= 1);
      battEl.hidden = false;
    } catch { battEl.hidden = true; }
  };
  battTick();
  const battTimer = setInterval(battTick, 60000);

  // ---- the chips beside the clock (sys-progress, sys-now-playing)
  // Inert: they have no pad meaning and no hit area, so touch moves nothing.
  let chips = null;
  let pcBatt = null, tasksEl = null, nowEl = null, nowTitle = null;
  let pcTimer = 0;
  if (clockEl && !preview) {
    chips = document.createElement("span");
    chips.className = "fs-chrome-chips";
    chips.dataset.frame = "";
    chips.innerHTML = `<span class="fs-pcbatt" id="fs-pcbatt" hidden></span>
      <span class="fs-chip fs-chip-tasks" id="fs-chip-tasks" hidden></span>
      <span class="fs-chip fs-chip-now" id="fs-chip-now" hidden></span>`;
    clockEl.insertAdjacentElement("afterend", chips);
    pcBatt = chips.querySelector("#fs-pcbatt");
    tasksEl = chips.querySelector("#fs-chip-tasks");
    nowEl = chips.querySelector("#fs-chip-now");
  }

  // The PC's battery: only a PC that has one shows it (batteryView). Read once
  // a minute, and not while couch is asleep (idle.js), like the clock.
  const pcTick = async () => {
    if (!pcBatt || isAsleep()) return;
    try {
      const b = batteryView(await getBattery());
      pcBatt.hidden = !b.show;
      pcBatt.textContent = b.show ? `${b.text}${b.charging ? " · charging" : ""}` : "";
      pcBatt.classList.toggle("low", b.low);
    } catch { pcBatt.hidden = true; }
  };

  const api = {
    paintTasks() {
      if (!tasksEl) return;
      const t = taskSnapshot()[0];
      tasksEl.hidden = !t;
      if (!t) return;
      const count = t.total ? ` ${t.done ?? 0} of ${t.total}` : "";
      tasksEl.innerHTML = `${esc(t.label)}${count ? `<b>${esc(count)}</b>` : ""}`;
    },
    async paintNow() {
      if (!nowEl) return;
      if (nowPlayingId() == null) { nowTitle = null; nowEl.hidden = true; return; }
      try { nowTitle = (await getNowPlaying())?.game?.title || null; } catch { nowTitle = null; }
      nowEl.hidden = !nowTitle;
      nowEl.textContent = nowTitle ? `Playing ${nowTitle}` : "";
    },
  };
  if (chips) {
    live = api;
    pcTick();
    pcTimer = setInterval(pcTick, 60000);
    api.paintTasks();
    api.paintNow();
  }

  return {
    stop() {
      clearInterval(clockTimer);
      clearInterval(battTimer);
      clearInterval(pcTimer);
      if (live === api) live = null;
      chips?.remove();
    },
  };
}
