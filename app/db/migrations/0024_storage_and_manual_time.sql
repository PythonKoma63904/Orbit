-- 0024 (wave 8): measured install sizes + hand-added playtime.
-- install_size_bytes: walked from install_dir on the scan cycle (NULL =
-- never measured); size_measured_at lets steady-state re-measures stay rare.
-- manual_playtime_secs: the user's own correction for folder games /
-- offline play — shown as "added by you", never mixed into tracked sessions.
ALTER TABLE games ADD COLUMN install_size_bytes INTEGER;
ALTER TABLE games ADD COLUMN size_measured_at TEXT;
ALTER TABLE games ADD COLUMN manual_playtime_secs INTEGER;
