// Pretty, human display names for provider ids (the raw id is the db key).
// Custom folder sources register their (editable) names at runtime.
const LABELS = {
  steam: "Steam", epic: "Epic Games", gog: "GOG",
  battlenet: "Battle.net", xbox: "Xbox", ubisoft: "Ubisoft Connect",
  manual: "Manual",
};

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
