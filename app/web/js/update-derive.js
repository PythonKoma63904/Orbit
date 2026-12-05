// What Settings → Automation → Updates says, and what its one button does,
// for an answer of GET /api/update (app/updater.py). Pure — no DOM, no
// imports — and Node-tested: tests/js/update-derive.test.mjs.
//
// button.action: "check" | "install" | "page" | null (nothing to press).
// `busy` = the state moves by itself, so the screen asks again shortly.

export const BUSY_STATES = ["checking", "downloading", "installing"];

export function updateView(s) {
  s = s || {};
  const have = s.current ? `orbit ${s.current}` : "orbit";
  const next = `orbit ${s.latest}`;
  const busy = BUSY_STATES.includes(s.state);
  const view = (text, label, action, tone) =>
    ({ text, button: { label, action }, busy, ...(tone ? { tone } : {}) });
  switch (s.state) {
    case "checking":
      return view("Looking on GitHub…", "Checking…", null);
    case "downloading":
      return view(`Downloading ${next}… ${Math.round((s.progress || 0) * 100)}%`,
        "Downloading…", null);
    case "installing":
      return view(`Installing ${next}. orbit closes and opens again by itself.`,
        "Installing…", null);
    case "ready":
      if (s.message) return view(s.message, "Restart and update", "install", "warn");
      return view(s.auto
        ? `${next} is downloaded. It installs when you close orbit.`
        : `${next} is downloaded and ready to install.`,
      "Restart and update", "install");
    case "available":
      if (!s.can_install) {
        return view(`${next} is out. This copy wasn't set up with orbit's `
          + "installer, so it can't update itself.", "Open the download page", "page");
      }
      if (s.message) return view(s.message, "Update now", "install", "warn");
      return view(`${next} is out. You have ${s.current}.`, "Update now", "install");
    case "current":
      return view(`You have the newest version, ${s.current}.`, "Check now", "check");
    case "error":
      return view(s.message || "The update check failed.", "Try again", "check", "warn");
    default:
      return view(`You have ${have}.`, "Check now", "check");
  }
}
