-- Wishlist price-drop alerts (additions round). The background checker
-- stores each item's ITAD match + the cheapest current offer (min across all
-- shops, Steam sales included — the "show the LOWER price" request), and
-- a drop is notified once per price level. alert_below_cents, when set, is the
-- AUTHORITY on when that row speaks (w3-target-price): it alerts at or under
-- that price whether or not it is a "sale", and the sale/tier heuristics stand
-- aside for it — it is not one more gate beside them (an early version of this
-- comment called it a gate, and the code briefly behaved like one).
-- drop_ack_cents remembers the last price the UI already toasted.
-- A row ITAD stops answering for has its last_price_* snapshot cleared (its
-- sale ended) and its notified_price_cents / drop_ack_cents latch re-armed.
ALTER TABLE wishlist ADD COLUMN itad_id TEXT;
ALTER TABLE wishlist ADD COLUMN alert_below_cents INTEGER;
ALTER TABLE wishlist ADD COLUMN last_price_cents INTEGER;
ALTER TABLE wishlist ADD COLUMN last_regular_cents INTEGER;
ALTER TABLE wishlist ADD COLUMN last_price_cut INTEGER;
ALTER TABLE wishlist ADD COLUMN last_price_shop TEXT;
ALTER TABLE wishlist ADD COLUMN last_price_url TEXT;
ALTER TABLE wishlist ADD COLUMN last_checked_at TEXT;
ALTER TABLE wishlist ADD COLUMN notified_price_cents INTEGER;
ALTER TABLE wishlist ADD COLUMN drop_ack_cents INTEGER;
