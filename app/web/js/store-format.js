// Pure formatting helpers for the store/deals surfaces. No DOM, no imports —
// so it's unit-testable straight off disk (data: URL), like home-order.js.

const MS_DAY = 86400000;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

// LOCAL calendar day, not UTC: the date printed and the days counted have to
// agree with each other and with the user's clock. (They didn't — at 22:00 on the
// 23rd an offer ending 15:00 on the 24th read "Ends 24 Jun · ends today",
// because the count was a rolling 24-hour window while the label was UTC.)
function dayMonth(v) {
  const d = new Date(typeof v === "number" ? v : Date.parse(v));
  return Number.isFinite(d.getTime())
    ? `${d.getDate()} ${MONTHS[d.getMonth()]}` : "";
}

function midnight(t) {
  const d = new Date(t);
  d.setHours(0, 0, 0, 0);
  return d.getTime();
}

const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

function clockTime(d) {
  return `${d.getHours()}:${String(d.getMinutes()).padStart(2, "0")}`;
}

// "Free until Thu 17:00" — the DEADLINE, in your own time, because that's the
// thing you actually need (round 6; "2 days left" was fuzzy, and the
// day count used to contradict the printed date all evening).
// "" when there's no end — or when the offer already ran out.
export function freeCountdown(end, now = Date.now()) {
  if (!end) return "";
  const e = typeof end === "number" ? end : Date.parse(end);
  if (!Number.isFinite(e)) return "";
  if (e <= now) return "";
  const d = new Date(e);
  const days = Math.round((midnight(e) - midnight(now)) / MS_DAY);
  if (days <= 0) return `Free until ${clockTime(d)} today`;
  if (days === 1) return `Free until ${clockTime(d)} tomorrow`;
  if (days < 7) return `Free until ${WEEKDAYS[d.getDay()]} ${clockTime(d)}`;
  return `Free until ${dayMonth(e)}, ${clockTime(d)}`;
}

// "Free 25 Jun → 2 Jul" for an upcoming offer window.
export function freeWindow(start, end) {
  const a = start ? dayMonth(start) : "";
  const b = end ? dayMonth(end) : "";
  if (a && b) return `Free ${a} → ${b}`;
  return b ? `Free until ${b}` : "Free soon";
}
