import assert from "node:assert";
import { isRiotExe } from "../../app/web/js/riot-hint.js";

// recognises Riot game exes regardless of path/separator/case
assert.equal(isRiotExe("C:\\Riot Games\\League of Legends\\Game\\League of Legends.exe"), true);
assert.equal(isRiotExe("D:/games/VALORANT.exe"), true);
assert.equal(isRiotExe("LeagueClient.exe"), true);
assert.equal(isRiotExe("C:\\x\\RiotClientServices.exe"), true);

// non-Riot games are not flagged
assert.equal(isRiotExe("C:\\Games\\Hades\\Hades.exe"), false);
assert.equal(isRiotExe(""), false);
assert.equal(isRiotExe(null), false);

console.log("riot-hint.test.mjs OK");
