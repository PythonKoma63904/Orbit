-- Per-game launch options + alternate "play actions" (Playnite-style), and the
-- cached how-long-to-beat columns (filled in batch 2c).
ALTER TABLE games ADD COLUMN launch_args TEXT;             -- appended to a direct-exe launch
ALTER TABLE games ADD COLUMN play_actions TEXT NOT NULL DEFAULT '[]';
-- play_actions: JSON [{name, target, args, is_uri}] — e.g. "Config", "Mod launcher"
ALTER TABLE games ADD COLUMN hltb_main_secs INTEGER;
ALTER TABLE games ADD COLUMN hltb_extra_secs INTEGER;
ALTER TABLE games ADD COLUMN hltb_full_secs INTEGER;
