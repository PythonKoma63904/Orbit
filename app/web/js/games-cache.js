// Tiny de-dupe cache for getGames(). PURE (clock injectable) so it's unit-tested.
//
// Why: home/library/stats/discover/collection each call getGames() (often twice,
// + the hidden list) on every visit, and each /api/games is ~0.5 MB over a
// ~26 ms localhost round-trip. Browsing a few views re-fetched the same list
// many times. This caches the in-flight/just-resolved promise per `hidden` flag
// for a short TTL (below the 2 s poll, so a metadata-fetch refresh still gets
// fresh data each tick) and is BUST on any mutation, so user actions never see
// stale data. Concurrent callers share one request (the promise is cached
// immediately, before it resolves).
export function makeGamesCache({ ttl = 1500, now = () => Date.now() } = {}) {
  const entries = new Map();   // "v" | "h"  ->  { exp, promise }
  return {
    get(hidden, fetcher) {
      const key = hidden ? "h" : "v";
      const e = entries.get(key);
      if (e && now() < e.exp) return e.promise;
      const promise = Promise.resolve().then(fetcher);
      entries.set(key, { exp: now() + ttl, promise });
      // never cache a failure: drop it so the next call retries
      promise.catch(() => { if (entries.get(key)?.promise === promise) entries.delete(key); });
      return promise;
    },
    bust() { entries.clear(); },
  };
}
