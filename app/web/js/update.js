// "Restart and update" — ONE implementation for the three places that offer
// it: Settings → Automation → Updates, the "orbit X is ready" toast, and the
// same notice in the bell. It asks first (orbit is about to close), then the
// installer takes over: it asks this orbit to quit, replaces the program and
// opens the new one (app/updater.py, packaging/orbit.iss `/relaunch=1`).
import { appAlert, appConfirm } from "./dialogs.js";
import { getUpdate, installUpdate } from "./api.js";

// Resolves to the new status once the installer has been started, or null
// when nothing was started (the user said not now, or orbit couldn't).
export async function restartToUpdate(status) {
  let s = status;
  try { s = s || await getUpdate(); } catch { return null; }
  if (!["ready", "available"].includes(s.state) || !s.can_install) {
    // already installing, already up to date, or a copy that can't update
    // itself: the Updates section says which, with the right button
    location.hash = "#/settings/automation";
    return null;
  }
  const ok = await appConfirm(
    (s.state === "ready"
      ? `orbit closes, installs version ${s.latest} and opens again by itself.`
      : `orbit downloads version ${s.latest}, then closes, installs it and `
        + "opens again by itself.")
    + " Your library and settings stay as they are.",
    { title: `Update to orbit ${s.latest}?`, yes: "Restart and update", no: "Not now" });
  if (!ok) return null;
  try {
    return await installUpdate();
  } catch (err) {
    appAlert(err.message, { title: "orbit can't update right now" });
    return null;
  }
}
