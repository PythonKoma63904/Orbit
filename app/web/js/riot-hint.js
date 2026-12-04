// Pure: does this path look like a Riot game exe? The Add-game modal uses it to
// hint that orbit will launch the game through the Riot Client (League/VALORANT
// error if you run their game exe directly). The authoritative launch routing
// lives in app/riot.py — this is only a UI nudge, kept in sync by hand.
const RIOT_EXES = new Set([
  "league of legends.exe", "leagueclient.exe", "leagueclientux.exe",
  "valorant.exe", "valorant-win64-shipping.exe", "lor.exe",
  "riotclientservices.exe", "riotclientux.exe",
]);

export function isRiotExe(path) {
  const base = String(path || "").split(/[\\/]/).pop().toLowerCase().trim();
  return RIOT_EXES.has(base);
}
