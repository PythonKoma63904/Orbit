-- 0033: a wishlist row's money knows its currency (r27, "follow Windows").
--
-- Every price orbit stores for a wishlist row is a bare number of cents. While
-- the only country was Germany that was always euros; with a chosen country the
-- same 1000 is EUR 10, GBP 10 or JPY 10, and a switch must never read one as
-- the other.
--   price_currency  the currency of last_price_cents / last_regular_cents /
--                   notified_price_cents / drop_ack_cents and of the row's
--                   wishlist_price_history rows. NULL = EUR (every row that
--                   existed before this migration).
--   alert_currency  the currency the user typed alert_below_cents in. NULL =
--                   EUR. An alert only speaks while it is in the currency the
--                   prices are in (it comes back on switching back).
ALTER TABLE wishlist ADD COLUMN price_currency TEXT;
ALTER TABLE wishlist ADD COLUMN alert_currency TEXT;
