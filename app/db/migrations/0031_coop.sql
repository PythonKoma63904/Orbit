-- 0031: games.coop — does IGDB say this game is played WITH someone?
--
-- 1 = a Co-operative / Split screen game mode, or a multiplayer mode flagging
-- LAN, online, couch or campaign co-op. 0 = IGDB says no (or says nothing).
-- NULL = never asked: the metadata worker's light "coop" job fills it for every
-- matched game. `multiplayer` cannot answer this — its 'online' is ANY
-- multiplayer, so the Backlog's Co-op mood picked Skyward Arena and Iron Vanguard 2.
ALTER TABLE games ADD COLUMN coop INTEGER;
