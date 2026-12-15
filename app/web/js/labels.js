// Pretty, human display names for provider ids (the raw id is the db key).
// Custom folder sources register their (editable) names at runtime.
const LABELS = {
  steam: "Steam", epic: "Epic Games", gog: "GOG",
  battlenet: "Battle.net", xbox: "Xbox", ubisoft: "Ubisoft Connect",
  manual: "Manual",
  // platforms only GOG Galaxy tells orbit about (app/galaxy_hours.py
  // PLATFORMS); `galaxy` is a game the user added to Galaxy by hand
  ea: "EA app", psn: "PlayStation", galaxy: "GOG Galaxy",
};

// Who REPORTED a number, for the `<via>:<platform>` playtime sources.
const VIA = { galaxy: "GOG Galaxy" };

const CUSTOM = {};   // { "folder-abc": "My Games" } — set from scan_roots

export function registerSources(map) {
  Object.assign(CUSTOM, map || {});
}

export function isCustomSource(id) {
  return id in CUSTOM || (typeof id === "string" && id.startsWith("folder-"));
}

export function providerLabel(id) {
  return LABELS[id] ?? CUSTOM[id]
    ?? (id ? id[0].toUpperCase() + id.slice(1) : id);
}

// Where one of a game's hours came from, in words: "orbit" is what orbit
// timed, "account" the store account the game row belongs to, and
// "galaxy:xbox" Xbox hours as GOG Galaxy reports them ("Xbox · GOG Galaxy").
export function hoursSourceLabel(source, provider) {
  if (source === "orbit") return "Timed by orbit";
  if (source === "manual") return "Added by you";
  if (source === "account") return `${providerLabel(provider)} account`;
  const [via, platform] = String(source).split(":");
  const who = hoursReporter(source);
  if (!platform || platform === via) return who;
  return `${providerLabel(platform)} · ${who}`;
}

// Who READ an imported number ("galaxy:xbox" -> "GOG Galaxy").
export function hoursReporter(source) {
  const via = String(source).split(":")[0];
  return VIA[via] ?? providerLabel(via);
}

// A row of the "hours by launcher" view (games_repo.hours_by_launcher):
// `orbit` is what orbit timed, `you` the hours the user typed, anything else the
// launcher the hours were recorded on.
export function launcherLabel(key) {
  if (key === "orbit") return "Timed by orbit";
  if (key === "you") return "Added by you";
  return providerLabel(key);
}
