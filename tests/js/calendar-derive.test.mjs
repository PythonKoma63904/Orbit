// Calendar date math (wave 4).
import assert from "node:assert/strict";
import { monthCells, shiftMonth, monthLabel, bucketByDate, upcomingWindow,
         nextMonthWithEvents, monthName }
  from "../../app/web/js/calendar-derive.js";

// July 2026 starts on a Wednesday -> 2 leading nulls (Mon, Tue), 31 days
{
  const cells = monthCells("2026-07");
  assert.equal(cells.filter((c) => c === null).length, 2);
  assert.equal(cells.filter(Boolean).length, 31);
  assert.equal(cells[2].iso, "2026-07-01");
  assert.equal(cells.at(-1).iso, "2026-07-31");
}

assert.equal(shiftMonth("2026-07", 1), "2026-08");
assert.equal(shiftMonth("2026-01", -1), "2025-12");
assert.equal(shiftMonth("2026-12", 1), "2027-01");
assert.equal(monthLabel("2026-07"), "July 2026");
assert.equal(monthName("2026-10", "2026-12"), "October");
assert.equal(monthName("2026-12", "2027-01"), "December 2026");
assert.equal(monthName("2027-01", "2026-12"), "January 2027");

{
  const b = bucketByDate([{ date: "2026-07-16", t: "a" },
                          { date: "2026-07-16", t: "b" },
                          { date: null }]);
  assert.equal(b["2026-07-16"].length, 2);
}

{
  const ev = [{ date: "2026-07-10", t: "soon" }, { date: "2026-12-01", t: "far" },
              { date: "2026-07-01", t: "past" }];
  const w = upcomingWindow(ev, "2026-07-07", { days: 60, cap: 8 });
  assert.deepEqual(w.map((e) => e.t), ["soon"]);
}


// ---- r7-calendar-empty: skip past months that hold nothing ----------------
// August had one release on it and thirty empty boxes; a month with nothing at
// all was thirty-one empty boxes and a sentence apologising for them.
{
  const byDate = { "2026-11-14": [{ title: "Ironglass" }],
                   "2027-02-03": [{ title: "Later thing" }] };
  // from an empty month, look FORWARD to the next one that has something
  const hit = nextMonthWithEvents("2026-09", byDate, 1);
  assert.equal(hit.ym, "2026-11");
  assert.equal(hit.event.title, "Ironglass");
  assert.equal(hit.monthsAway, 2);
}
{
  // a month that DOES have something reports itself — the caller draws the grid
  const byDate = { "2026-09-20": [{ title: "Something" }] };
  assert.equal(nextMonthWithEvents("2026-09", byDate, 1), null);
}
{
  // nothing ahead at all within the search window -> null, and the caller
  // falls back to the plain empty grid rather than an empty promise
  assert.equal(nextMonthWithEvents("2026-09", {}, 1), null);
  assert.equal(nextMonthWithEvents("2026-09", { "2020-01-01": [{}] }, 1), null);
}
{
  // searching BACKWARD works the same way (the ← button on an empty month)
  const byDate = { "2026-06-02": [{ title: "Earlier" }] };
  const hit = nextMonthWithEvents("2026-09", byDate, -1);
  assert.equal(hit.ym, "2026-06");
  assert.equal(hit.monthsAway, 3);
}
{
  // the search is bounded — it must not walk to the end of time
  assert.equal(nextMonthWithEvents("2026-09", {}, 1, 24), null);
}

console.log("calendar-derive.test.mjs ok");
