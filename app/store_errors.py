"""One word for "orbit could not reach the store" (audit V2-10).

Every store endpoint is fail-soft: a dead network answers 200 with empty lists
so a page never breaks. That left the Store page unable to tell "nothing is on
sale right now" from "I could not ask" — it printed "No store sales right now"
and "Nothing free to claim right now" to a machine that was simply offline, a
sentence naming a cause nobody had checked.

A fetcher that could not reach its store AND has nothing older to show raises
`StoreUnreachable`; the route turns it into `{"unavailable": true}` beside the
(empty) lists, and the page words it neutrally. A fetcher that DID reach the
store and found nothing returns its empty list as before — that answer is true.
"""
from __future__ import annotations


class StoreUnreachable(Exception):
    """A store fetcher got no answer and has no older data to serve instead."""
