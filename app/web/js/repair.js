// "Repair files…" — Uninstall's twin. ONE implementation for the
// three places it is offered: the right-click menu, the game page's ⋯ menu and
// the "couldn't start" message (`launchFailed`, used wherever Play can fail).
//
// Steam takes the repair itself (`steam://validate/<appid>`, built by the
// server). GOG Galaxy can be opened on the game's page, where the button is.
// The other launchers document only a LAUNCH link — that would start the game
// the user is trying to repair — so orbit names their button instead.
import { appAlert, appChoice, appConfirm } from "./dialogs.js";
import { getLaunchOutcome, repairGame } from "./api.js";
import { isAsleep } from "./idle.js";

// The launchers the server opens a link for — held equal to routes.REPAIR_LINKS
// by test_repair_route.py.
const REPAIR_BY_LINK = new Set(["steam", "gog"]);

// Where each launcher keeps its own repair button (each launcher's help pages,
// Epic, Blizzard and the Xbox app name theirs exactly).
const STEPS = {
  steam: { name: "Steam" },
  gog: { name: "GOG Galaxy",
    where: "open the settings button beside Play → Manage installation → "
      + "Verify / Repair" },
  epic: { name: "the Epic Games Launcher",
    where: "Library → the three dots on the game → Manage → Verify" },
  ubisoft: { name: "Ubisoft Connect",
    where: "open the game → Properties → Verify files" },
  battlenet: { name: "the Battle.net app",
    where: "open the game → the gear beside Play → Scan and Repair" },
  xbox: { name: "the Xbox app",
    where: "My Library → the three dots on the game → Manage → Files → "
      + "Verify and repair" },
};

const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);

/** Whether "Repair files…" belongs on this game's menus. */
export const canRepair = (g) => !!(g && g.installed && STEPS[g.provider]);

export async function repairFiles(g) {
  const s = STEPS[g?.provider];
  if (!s) return;
  if (g.provider === "steam") {
    if (!await appConfirm(
      `Steam checks every file of "${g.title}" against its own copy and `
      + "downloads whatever is missing or damaged. A big game can take a few "
      + "minutes; Steam shows the progress.",
      { title: "Repair files", yes: "Repair in Steam" })) return;
    try { await repairGame(g.id); } catch (e) { appAlert(e.message); }
    return;
  }
  if (REPAIR_BY_LINK.has(g.provider)) {
    const pick = await appChoice({
      title: "Repair files",
      message: `${cap(s.name)} repairs a game itself. orbit can open it on `
        + `"${g.title}" — then ${s.where}.`,
      options: [{ label: `Open in ${s.name}`, value: "open", kind: "primary" }],
    });
    if (pick !== "open") return;
    try { await repairGame(g.id); } catch (e) { appAlert(e.message); }
    return;
  }
  appAlert(`${cap(s.name)} doesn't let other apps start a repair, so do it `
    + `there: ${s.where}.`, { title: `Repair ${g.title}` });
}

/**
 * The "couldn't start" message. The server sets `repair` on the error when a
 * launcher's game failed to start from its own files (a damaged install looks
 * exactly like that); otherwise it is the plain message it always was.
 */
export async function launchFailed(g, err) {
  if (err?.repair && canRepair(g)) {
    const pick = await appChoice({
      title: `Couldn't start ${g.title}`,
      message: `${err.message} If its files are damaged, a repair puts them back.`,
      options: [{ label: "Repair files…", value: "repair", kind: "primary" }],
      cancel: "Close",
    });
    if (pick === "repair") repairFiles(g);
    return;
  }
  appAlert(err?.message || String(err));
}

/**
 * After a desktop Play that the server accepted: what did it DO? The server's
 * launch-outcome detector (app/launch_outcome.py) answers started, or why not
 * — and when it didn't start, the same "Couldn't start" message above shows
 * its words (`message` + what to do `next`): ONE derivation, in Python, for
 * the desktop and couch. Asks only while somebody is looking (idle.js): the
 * window is usually in the tray while a game starts, so the answer waits for
 * the user there. Ends with the answer, or after half an hour.
 */
export function followLaunch(g, { every = 3000, limit = 30 * 60 * 1000 } = {}) {
  const until = Date.now() + limit;
  const step = async () => {
    if (Date.now() > until) return;
    if (!isAsleep()) {
      let o = null;
      try { o = await getLaunchOutcome(g.id); } catch { /* next time */ }
      if (o && o.state !== "watching") {
        if (o.failed) {
          launchFailed(g, { message: [o.message, o.next].filter(Boolean).join(" "),
                            repair: o.repair });
        }
        return;
      }
    }
    setTimeout(step, every);
  };
  setTimeout(step, every);
}
