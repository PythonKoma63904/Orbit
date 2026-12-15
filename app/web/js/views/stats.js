import { achievementsSummary, getStats, getGames, getSettings, makeYearImage,
         revealYearImage, YEAR_IMAGE_SRC } from "../api.js";
import { appAlert, appChoice } from "../dialogs.js";
import { achievementWall, wallTotals } from "../achievements-derive.js";
import { backlogPool } from "../backlog-derive.js";
import { lastPlayedMax } from "../game-signals.js";
import { renderSidebarNav } from "../nav.js";
import { onViewGone } from "../router.js";
import { icon } from "../icons.js";
import { esc, cssUrl, formatDate } from "../text.js";
import { mediaUrl, WIDTHS, focusOf } from "../game-art.js";
import { mostPlayed, genresByTime, acclaimed,
         signatureGenre, effSecs, score100, daysPlayed, genreList,
         playstyleAxes, gamingStyleVerdict, guiltyPleasure, rhythmBars,
         streakAnchor, yearGrid, sessionShape, yearStory, axisHit,
         spent, clockHM, relDays, storeCount } from "../stats-derive.js";

/* ──────────────────────────────────────────────────────────────────────────
   Stats — the all-time cinematic scrollytelling page.
   Ten full-viewport chapters carried by REAL cover/hero/logo art (user taste:
   art over charts — the charts are the hexagon playstyle radar in c4 and the
   year grid + session bands in c9, and each of those was reviewed card by card
   before it shipped). Everything is derived client-side from the
   already-loaded /api/games + /api/stats — compute_stats stays an aggregator
   (its one concession is `session_lengths`, raw). Thin libraries hide chapters
   gracefully: every chapter function returns "" rather than an empty shell.
   ────────────────────────────────────────────────────────────────────────── */

const num = (n) => Number(n || 0).toLocaleString();
const hrs = (secs) => Math.round((secs || 0) / 3600);
// The data attribute is the single source of truth — theme.js already
// folds the OS pref in when the user picks "Follow Windows setting".
const reduceMotion = () => document.documentElement.dataset.reduceMotion === "on";

const fmtDate = (iso) => formatDate(iso) ?? "—";
function yearOf(iso) { return iso ? String(new Date(iso).getFullYear()) : "—"; }
const lastPlayedOf = (g) => (g ? lastPlayedMax(g) : null);   // the one source

// "Role-playing (RPG)" → "RPG"; otherwise clamp long names so a band/axis fits.
function shortGenre(name) {
  const m = String(name).match(/\(([^)]+)\)/);
  if (m) return m[1];
  return name.length > 14 ? name.slice(0, 13) + "…" : name;
}

// ONE width per JOB, not one width for the page. These three paint at wildly
// different sizes and a single helper served all of them at `cover` (400px):
// the chapter backdrops are full-bleed — 1920px wide and then `scale(1.08)` on
// top — so on a 4K monitor the spotlight was a visibly soft, blocky
// upscale. Introduced by the v3.30.0 artwork pass;
// the resize itself was right, aiming every surface at a poster's width was not.
// This deck paints BIGGER than anywhere else in the app, so it names its own
// widths rather than borrowing a wall's. Measured at 1920 by
// tests/test_ui_image_resolution.py: the spotlight poster paints 510px (the
// library wall's is 180), its logo 636px, and the backdrop 1814px once the
// chapter's scale(1.08) is applied. Borrowing WIDTHS.cover for all three is
// what made the spotlight soft.
const STATS_W = { poster: 640, logo: 720, chip: 320 };
// the taste chapter's little cover chips paint at ~82px, so they take the
// small-card width rather than the spotlight poster's — a 640px source for
// an 82px chip is the exact waste the v3.30.0 pass existed to remove
const wideArt = (g) => mediaUrl(g && (g.background_path || g.cover_path),
                                WIDTHS.hero) || null;
const coverArt = (g) => mediaUrl(g && (g.cover_path || g.background_path),
                                 STATS_W.poster) || null;
const logoArt = (g) => mediaUrl(g && g.logo_path, STATS_W.logo) || null;
// the point the user chose on that same picture (game-art.js `focusOf`) —
// "" leaves each chapter's own `background-position` in charge
const widePos = (g) => (g ? focusOf(g, g.background_path || g.cover_path) : "");
const coverPos = (g) => (g ? focusOf(g, g.cover_path || g.background_path) : "");
const MEDIA = coverArt;   // legacy alias: the vault wall's small tiles

// A deterministic tinted gradient so an art-less tile still looks intentional.
function phStyle(seed) {
  const h = (String(seed).split("").reduce((a, c) => a + c.charCodeAt(0), 0) * 37) % 360;
  return `background:radial-gradient(120% 95% at 72% 8%, hsl(${h} 42% 32%), transparent 56%),`
    + `radial-gradient(130% 130% at 4% 104%, hsl(${(h + 40) % 360} 38% 22%), transparent 58%),`
    + `linear-gradient(155deg,#1c2029,#0c0e13 88%)`;
}
// Build a background-image declaration, stripping quotes/parens/backslashes so the
// url can never break out of the CSS string (defensive; today's paths are int-named).
const bgUrl = (url) => `background-image:url('${cssUrl(url)}')`;
function artLayer(url, seed, cls, pos = "") {
  return url
    ? `<div class="${cls}" style="${bgUrl(url)}${pos ? `;background-position:${pos}` : ""}"></div>`
    : `<div class="${cls} ph" style="${phStyle(seed)}"></div>`;
}
// Chapter backdrop: prefer a game that actually HAS landscape hero art (so the
// blurred .bg is rich, not a flat placeholder), falling back through the list.
function chapterBg(list, seed, cls = "bg") {
  const arr = (list || []).filter(Boolean);
  const hero = arr.find((g) => g.background_path) || arr.find((g) => g.cover_path) || arr[0];
  return artLayer(wideArt(hero), seed, cls, widePos(hero));
}
// Inline a count-up target on an element: data-count drives countUp() on reveal.
const count = (n) => `data-count="${Math.round(Number(n) || 0)}"`;

/* ── shared header / footer / chip fragments ─────────────────────────────── */
function chapterHead(eyebrowIcon, eyebrow, title, lead, headstat) {
  return `<header class="cw"><div class="head"><div>
      <div class="eyebrow rv d1">${eyebrowIcon ? icon(eyebrowIcon, { size: 15 }) : ""}${esc(eyebrow)}</div>
      <h2 class="h2 rv d1">${title}</h2>
      ${lead ? `<div class="leadsub rv d2">${esc(lead)}</div>` : ""}
    </div>${headstat || ""}</div></header>`;
}
const fstat = (val, label, cls = "") =>
  `<div class="fstat"><div><b class="${cls}">${val}</b><span>${esc(label)}</span></div></div>`;
// How long something lasted, in words: `spent` (and the tiles' `clockHM`) live
// in stats-derive.js, where they are tested — the copy that lived here split
// the hours off before rounding and printed "1 h 60 min".

/* ══ C0 — INTRO: drifting cover-wall behind the oversized title ═══════════ */
function introHTML(t, stores, wallGames) {
  const days = daysPlayed(t.playtime_secs);
  return `<section class="chapter c0" data-cap="Intro">
    <div class="vault" id="sx-vault" aria-hidden="true"></div>
    <div class="vwash"></div>
    <div class="iwrap">
      <div class="kicker rv d1"><span class="rule"></span>${icon("sparkles", { size: 16 })}An all&#8209;time record of everything you've played</div>
      <h1 class="big"><span class="lede rv d2">The shape of</span><span class="mark rv d3">your library</span></h1>
      <div class="sub rv d4">
        <span><b ${count(t.games)}>0</b> ${t.games === 1 ? "world" : "worlds"} collected</span>
        ${days >= 1 ? `<span class="dot"></span><span><b ${count(days)}>0</b> ${days === 1 ? "day" : "days"} lived in them</span>` : ""}
        ${stores ? `<span class="dot"></span><span>across <b>${num(stores)}</b> ${stores === 1 ? "store" : "stores"}</span>` : ""}
      </div>
      <div class="meta rv d5">
        <span class="pill">${icon("clock", { size: 16 })}<span ${count(hrs(t.playtime_secs))}>0</span> hours, all&#8209;time</span>
        <span>One library. Years of nights. Scroll to look back.</span>
      </div>
    </div>
    <div class="cue rv d6"><span>Begin</span><span class="chev">${icon("chevronDown", { size: 22 })}</span></div>
  </section>`;
}

/* ══ C1 — YOUR #1: full-bleed cinematic spotlight of the most-played game ══ */
function spotlightHTML(g, t) {
  if (!g) return "";
  const url = wideArt(g), logo = logoArt(g), cover = coverArt(g);
  const genres = genreList(g).slice(0, 2).map(shortGenre).join(" · ");
  const share = t.playtime_secs ? Math.round(effSecs(g) / t.playtime_secs * 100) : 0;
  // `added_at` is when orbit IMPORTED it (a whole library reads one year), so
  // the honest label is "in orbit since" — never "first added", which reads as
  // the day the user got the game (backlog-derive refuses this column as a sort key
  // for the same reason)
  const since = g.added_at ? yearOf(g.added_at) : null;
  const last = relDays(lastPlayedOf(g));
  return `<section class="chapter c1" data-cap="Your #1">
    ${artLayer(url, g.title, "bg", widePos(g))}
    <div class="heroscrim"></div>
    <div class="herostack">
      <a class="heroposter" href="#/game/${g.id}">${cover ? artLayer(cover, g.title, "hpa", coverPos(g)) : `<div class="hpa ph" style="${phStyle(g.title)}"></div>`}
        <span class="pbadge">${icon("trophy", { size: 12 })}Most played</span></a>
      <div class="hgstats">
        ${since ? `<div class="s"><b>${esc(since)}</b><span>in orbit since</span></div>` : ""}
        ${share ? `<div class="s"><b>${share}<small>%</small></b><span>of all playtime</span></div>` : ""}
        ${last ? `<div class="s"><b class="sm">${esc(last)}</b><span>last played</span></div>` : ""}
      </div>
    </div>
    <div class="hwrap">
      <span class="hmedal rv d1">${icon("trophy", { size: 15 })}Your #1 · most played of all time</span>
      ${logo ? `<img class="hlogo rv d2" src="${logo}" alt="${esc(g.title)}">` : `<div class="htitle rv d2">${esc(g.title)}</div>`}
      <div class="hstat rv d3">
        <span class="hnum" ${count(hrs(effSecs(g)))}>0</span>
        <span class="hunit"><b>hours</b><span>the world you keep coming back to</span></span>
      </div>
      <div class="hchips rv d4">
        ${genres ? `<span class="hchip">${icon("gamepad", { size: 15 })}${esc(genres)}</span>` : ""}
        ${share ? `<span class="hchip hshare">${icon("stats", { size: 15 })}≈${share}% of all your playtime</span>` : ""}
        ${score100(g) ? `<span class="hchip">${icon("star", { size: 15, fill: true })}rated ${Math.round(score100(g))}</span>` : ""}
      </div>
      <div class="hcap rv d5">Your true <b>home base</b> — more hours here than anywhere else in your library.</div>
    </div>
  </section>`;
}

/* ══ C2 — MOST PLAYED: the rest (ranks 2–N); #1 had its own spotlight ═════ */
function mostPlayedHTML(rest) {
  if (rest.length < 2) return "";        // need at least a #2 + one more
  const feat = rest[0], grid = rest.slice(1, 7);
  const genres = genreList(feat).slice(0, 2).map(shortGenre).join(" · ");
  const restSecs = rest.reduce((n, g) => n + effSecs(g), 0);
  const logo = logoArt(feat);
  return `<section class="chapter c2" data-cap="Most played">
    ${chapterBg([feat, ...grid], feat.title)}<div class="shade"></div>
    <header class="cw"><div class="eyebrow rv d1">${icon("trophy", { size: 15 })}Most played</div><h2 class="h2 rv d1">And the rest you <em>live in</em></h2></header>
    <div class="cw body">
      <div class="feature">
        <a class="fposter rv d2" href="#/game/${feat.id}">${artLayer(coverArt(feat), feat.title, "pa", coverPos(feat))}<span class="medal">${icon("trophy", { size: 13 })}#2</span></a>
        <div class="fmeta">
          ${logo ? `<img class="flogo rv d3" src="${logo}" alt="${esc(feat.title)}">` : `<div class="fname rv d3">${esc(feat.title)}</div>`}
          <div class="fhours rv d3"><b ${count(hrs(effSecs(feat)))}>0</b><span class="lab">hours played</span></div>
          ${genres ? `<div class="fchips rv d4"><span class="chip">${esc(genres)}</span></div>` : ""}
          <div class="fnote rv d4">Your most-played <b>after #1</b>, by every hour you've put in.</div>
        </div>
      </div>
      <div class="grid">${grid.map((g, i) =>
        `<a class="pcard rv d${3 + (i % 4)}" href="#/game/${g.id}">${artLayer(coverArt(g), g.title, "pa", coverPos(g))}<div class="pscrim"></div>
          <span class="pnum">${i + 3}</span>
          <div class="pinfo"><b>${esc(g.title)}</b><div class="h">${num(hrs(effSecs(g)))}<small> h</small></div></div></a>`).join("")}</div>
    </div>
    <footer class="cw foot rv d8">
      ${fstat(`${num(hrs(restSecs))} h`, `your #2–#${rest.length + 1} combined`, "ac")}
      ${fstat(num(rest.length), "more of your most-played")}
      <div class="fspacer"></div>
      <div class="fline">Past your #1, these are the worlds you've <b>spent the most time in</b>.</div>
    </footer>
  </section>`;
}

/* ══ C3 — WHERE YOUR HOURS WENT: genres ═══════════════════════════════════ */
function genresHTML(genres, genreCount) {
  if (genres.length < 2) return "";
  const lead = genres[0], rest = genres.slice(1, 6);
  return `<section class="chapter c3" data-cap="Where hours went">
    ${chapterBg(genres.map((g) => g.top), lead.name)}<div class="shade"></div>
    ${chapterHead("clock", "Where your hours went", `These genres <em>own your hours</em>`,
      "One took more of your life than the next — here's the split.",
      `<div class="headstat rv d2"><b ${count(genreCount || genres.length)}>0</b><span>GENRES IN YOUR LIBRARY</span></div>`)}
    <div class="cw body">
      <div class="feature">
        <a class="fposter rv d2" href="#/library" data-genre="${esc(lead.name)}">${artLayer(coverArt(lead.top), lead.name, "pa", coverPos(lead.top))}<span class="fmedal">${icon("trophy", { size: 13 })}YOUR #1 GENRE</span></a>
        <div class="fmeta">
          <div class="feyebrow rv d3">Where most of your hours went</div>
          <div class="fname rv d3">${esc(shortGenre(lead.name))}</div>
          <div class="fhours rv d3"><b ${count(hrs(lead.secs))}>0</b><span class="lab">hours</span></div>
          <div class="fchips rv d4"><span class="chip acc">${lead.pct}% of your time</span><span class="chip">${lead.games} ${lead.games === 1 ? "game" : "games"}</span></div>
          ${lead.top ? `<div class="fnote rv d4">Led by <b>${esc(lead.top.title)}</b> — your most-played ${esc(shortGenre(lead.name))}.</div>` : ""}
        </div>
      </div>
      <div class="others">${rest.map((g, i) => `
        <a class="gcard rv d${3 + (i % 3)}" href="#/library" data-genre="${esc(g.name)}">
          <div class="gcover">${artLayer(coverArt(g.top), g.name, "pa", coverPos(g.top))}</div>
          <div class="cap"><div class="captop"><span class="cgenre">${esc(shortGenre(g.name))}</span><span class="cpct">${g.pct}%</span></div>
            <div class="chrs"><b>${num(hrs(g.secs))} h</b> · ${g.games} ${g.games === 1 ? "game" : "games"}</div></div></a>`).join("")}</div>
    </div>
    <footer class="cw foot rv d6">
      ${fstat(esc(shortGenre(lead.name)), "your defining genre", "ac")}
      ${genres[1] ? fstat(esc(shortGenre(genres[1].name)), "runner-up by hours") : ""}
      <div class="fspacer"></div>
      <div class="fline">Click any card to open <b>every game in that genre</b>.</div>
    </footer>
  </section>`;
}

/* ══ C4 — YOUR TASTE, FINGERPRINTED: the hexagon playstyle radar ══════════ */
function radarSVG(axes) {
  const cx = 160, cy = 174, R = 120;
  const ang = (i) => (-90 + i * 60) * Math.PI / 180;
  const pt = (i, r) => [cx + Math.cos(ang(i)) * r, cy + Math.sin(ang(i)) * r];
  const poly = (f) => axes.map((_, i) => pt(i, R * f).map((n) => n.toFixed(1)).join(",")).join(" ");
  const rings = [1, 0.66, 0.33].map((f, k) =>
    `<polygon class="rring${k ? " in" : ""}" points="${poly(f)}"/>`).join("");
  const spokes = axes.map((_, i) => {
    const [x, y] = pt(i, R);
    return `<line class="rspoke" x1="${cx}" y1="${cy}" x2="${x.toFixed(1)}" y2="${y.toFixed(1)}"/>`;
  }).join("");
  const dataPts = axes.map((a, i) =>
    pt(i, R * Math.max(0.06, a.score / 100)).map((n) => n.toFixed(1)).join(",")).join(" ");
  const dots = axes.map((a, i) => {
    const [x, y] = pt(i, R * Math.max(0.06, a.score / 100));
    return `<circle class="rdot" cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="3.5"/>`;
  }).join("");
  const labels = axes.map((a, i) => {
    const [x, y] = pt(i, R + 22);
    const anchor = x < cx - 6 ? "end" : x > cx + 6 ? "start" : "middle";
    return `<text class="rlabel" x="${x.toFixed(1)}" y="${(y + 4).toFixed(1)}" text-anchor="${anchor}">${esc(a.axis)}</text>`
      + `<text class="rval" x="${x.toFixed(1)}" y="${(y - 12).toFixed(1)}" text-anchor="${anchor}">${a.score}</text>`;
  }).join("");
  return `<svg class="radar" viewBox="0 0 320 360">${rings}${spokes}
    <polygon class="rdata" points="${dataPts}"/>
    <polygon class="rdata2" points="${dataPts}"/>${dots}${labels}</svg>`;
}
function tasteHTML(axes, games) {
  const rated = games.filter((g) => genreList(g).length);
  if (rated.length < 6) return "";
  const verdict = gamingStyleVerdict(axes);
  const sorted = [...axes].sort((a, b) => b.score - a.score).slice(0, 3);
  // a DISTINCT most-played game whose genres/themes touch each top axis (a broadly
  // tagged favourite would otherwise be "the shaper" of every axis).
  const ranked = mostPlayed(games, 999);
  const usedShaped = new Set();
  const shaped = sorted.map((ax) => {
    const g = ranked.find((x) => axisHit(x, ax.axis) && !usedShaped.has(x.id));
    if (g) usedShaped.add(g.id);
    return { ax, g };
  }).filter((s) => s.g);
  return `<section class="chapter c4" data-cap="Playstyle">
    ${chapterBg(shaped.map((s) => s.g), "taste")}<div class="shade"></div>
    <header class="cw">
      <div class="eyebrow rv d1">${icon("sparkles", { size: 15 })}Your taste, fingerprinted</div>
      <div class="vlabel rv d1">Your gaming style</div>
      <div class="verdict rv d1">${esc(verdict)}</div>
      <div class="leadsub rv d2">Six ways to play, scored from your games' genres, themes and modes — weighted by the hours you actually spent.</div>
    </header>
    <div class="cw body">
      <div class="radarpanel rv d2">
        <div class="rptitle">Playstyle radar</div><div class="rpsub">higher = more of your hours lean that way</div>
        ${radarSVG(axes)}
      </div>
      <div class="shaped">
        ${shaped.length ? '<div class="shapedlab rv d3">The games that shaped it</div>' : ""}
        ${shaped.map((s, i) => `<a class="scard rv d${3 + i}" href="#/game/${s.g.id}">
          ${artLayer(mediaUrl(s.g && s.g.cover_path, STATS_W.chip) || null, s.g.title, "scover",
            s.g ? focusOf(s.g, s.g.cover_path) : "")}
          <div class="sinfo"><div class="sdim"><b>${esc(s.ax.axis)}</b><span class="v">${s.ax.score}</span></div>
            <div class="sgame">${esc(s.g.title)}</div></div></a>`).join("")}
      </div>
    </div>
    <footer class="cw foot rv d6">
      ${fstat(esc(sorted[0].axis), "your strongest axis", "ac")}
      ${fstat(`${esc(sorted[0].axis)} + ${esc(sorted[1].axis)}`, "your dominant pair")}
      <div class="fspacer"></div>
      <div class="fline">${esc(verdict)} — <b>that's your fingerprint</b>.</div>
    </footer>
  </section>`;
}
/* axisHit lives in stats-derive.js and is imported. This file used to keep a
   private copy that read genres+themes only — which is exactly why the Co-op
   and Competitive axes could never score: those are game MODES, and IGDB keeps
   modes out of both fields. Two copies of one predicate meant the repaired
   axes and the "games that shaped it" covers would have drifted apart. */

/* ══ C5 — THE GREATS YOU PLAYED ═══════════════════════════════════════════ */
function greatsHTML(games) {
  const played = games.filter((g) => effSecs(g) > 0 && score100(g) > 0);
  const list = acclaimed(played, 5);
  if (list.length < 3) return "";
  // over EVERYTHING played, not over the five shown — the label says
  // "avg score of what you played", and averaging the top five made it read
  // ~95 no matter what the rest of the library looked like
  const avg = Math.round(
    played.reduce((n, g) => n + score100(g), 0) / played.length);
  const rated90 = played.filter((g) => score100(g) >= 90).length;
  const guilty = guiltyPleasure(games);
  return `<section class="chapter c5" data-cap="The greats">
    ${chapterBg([...mostPlayed(games, 4), ...list], list[0].title)}<div class="shade"></div>
    ${chapterHead("trophy", "The greats you played", `You played <em>seriously good games</em>`,
      "Your highest-reviewed games — the ones you actually put hours into.",
      `<div class="headstat rv d2"><b ${count(avg)}>0</b><span>AVG SCORE OF WHAT YOU PLAYED</span></div>`)}
    <div class="cw body greatsbody">${list.map((g, i) =>
      `<a class="bigcard${i === 0 ? " best" : ""} rv d${2 + i}" href="#/game/${g.id}">${artLayer(coverArt(g), g.title, "pa", coverPos(g))}<div class="pscrim"></div>
        ${i === 0 ? `<span class="besttag">${icon("star", { size: 11, fill: true })}<i>BEST-RATED</i></span>` : ""}
        <span class="score">${icon("star", { size: 13, fill: true })}${Math.round(score100(g))}</span>
        <div class="bcap"><div class="t">${esc(g.title)}</div><div class="g">${esc(genreList(g).slice(0, 1).map(shortGenre).join("") || "—")}</div></div></a>`).join("")}</div>
    <footer class="cw foot rv d8">
      ${fstat(`${esc(list[0].title.length > 16 ? list[0].title.slice(0, 15) + "…" : list[0].title)} · ${Math.round(score100(list[0]))}`, "your highest-rated play", "gd")}
      ${fstat(num(rated90), "games rated 90+ you played", "ac")}
      ${guilty ? fstat(`${esc(guilty.title.length > 16 ? guilty.title.slice(0, 15) + "…" : guilty.title)} · ${Math.round(score100(guilty))}`, `your guilty pleasure · ${num(hrs(effSecs(guilty)))} h`) : ""}
      <div class="fspacer"></div>
      <div class="fline">Critic darlings or comfort picks — <b>you gave them real time.</b></div>
    </footer>
  </section>`;
}

// The one small chart in this chapter: the whole tracked history as bars,
// each one saying what it is on hover. CSS-only tooltip —
// no JS, so it can't leak a listener into the deck's teardown.
function rhythmStrip(daily) {
  const bars = rhythmBars(daily, { maxBars: 34 });
  if (bars.length < 3) return "";
  const peak = Math.max(...bars.map((b) => b.secs), 1);
  return `<div class="rstrip rv d3" role="img"
      aria-label="Your tracked play, day by day">
    ${bars.map((b) => `<i style="height:${
      Math.max(3, Math.round((b.secs / peak) * 100))}%"
      class="${b.secs ? "" : "empty"}"
      data-tip="${esc(`${b.label} · ${spent(b.secs)}`)}"
      data-tip-side="up"></i>`).join("")}
  </div>`;
}

/* ══ C6 — YOUR RHYTHM: all-time tracked activity (this PC) ═════════════════ */
function rhythmHTML(s, t, games) {
  const daily = s.daily || [];
  const tracked = daily.reduce((n, d) => n + d.secs, 0);
  const active = daily.filter((d) => d.secs > 0);
  if (active.length < 5 || !tracked) return "";        // too thin to be honest
  const busiest = t.busiest_day && t.busiest_day.secs ? t.busiest_day
    : active.reduce((a, d) => (d.secs > a.secs ? d : a), active[0]);
  const avg = tracked / (active.length || 1);
  // WITH the sessions: without them this returned the user's most-played game of all
  // time, so the medal read 'Anchored by Terraria' over an eight-day run
  // that contained four hours of HELLDIVERS 2 and not one second of
  // Terraria (audit, 2026-09-08).
  const anchor = streakAnchor(games, (s && s.session_lengths) || []);
  const fmtH = (secs) => {
    const { h, m } = clockHM(secs);
    return h ? `${h}<small>h</small>${m ? ` ${m}` : ""}` : `${m}<small>m</small>`;
  };
  return `<section class="chapter c6" data-cap="Your rhythm">
    ${chapterBg([anchor, ...mostPlayed(games, 4)], "rhythm")}<div class="shade"></div>
    ${chapterHead("clock", "Your rhythm", `You kept <em>showing up</em>`,
      "Everything orbit has clocked on this PC — your streaks, marathons and habit, all-time.",
      // every LAUNCH — some last zero seconds (a launcher hand-off),
      // which `is_play` says were not play, so not "play sessions";
      // the footer's words for this count are "sessions logged"
      `<div class="headstat rv d2"><b ${count(t.sessions)}>0</b><span>SESSIONS LOGGED · ALL-TIME</span></div>`)}
    <div class="cw body">
      <div class="feature">
        ${anchor ? `<a class="fposter rv d2" href="#/game/${anchor.id}">${artLayer(coverArt(anchor), anchor.title, "pa", coverPos(anchor))}<span class="fmedal">${icon("trophy", { size: 13 })}LONGEST STREAK</span></a>` : ""}
        <div class="fmeta">
          <div class="feyebrow rv d3">Days played in a row</div>
          <div class="fhours rv d3"><b ${count(t.longest_streak)}>0</b><span class="lab">${t.longest_streak === 1 ? "day" : "days"}</span></div>
          ${anchor ? `<div class="fname rv d3">Anchored by ${esc(anchor.title)}</div>` : ""}
          <div class="fnote rv d4">Your longest unbroken run — turning up day after day.</div>
        </div>
      </div>
      <div class="rcol">
      ${rhythmStrip(daily)}
      <div class="tiles">
        <div class="tile rv d3"><span class="ic">${icon("clock", { size: 20 })}</span><b>${fmtH(busiest.secs)}</b><span>Your record day</span><small class="sub">${esc(fmtDate(busiest.date))}</small></div>
        <div class="tile rv d4"><span class="ic">${icon("stats", { size: 20 })}</span><b>${fmtH(Math.round(avg))}</b><span>Daily average</span><small class="sub">on the days you played</small></div>
        <div class="tile rv d5"><span class="ic">${icon("play", { size: 20 })}</span><b ${count(hrs(tracked))}>0</b><span>Hours tracked</span><small class="sub">on this PC, all-time</small></div>
        <div class="tile rv d6"><span class="ic">${icon("gamepad", { size: 20 })}</span><b ${count(t.active_days)}>0</b><span>Days you've played on</span><small class="sub">since you installed orbit</small></div>
      </div>
      </div>
    </div>
    <footer class="cw foot rv d8">
      ${fstat(`${num(t.longest_streak)} ${t.longest_streak === 1 ? "day" : "days"}`, "your longest streak", "gr")}
      ${fstat(num(t.active_days), "days you showed up")}
      ${fstat(num(t.sessions), "sessions logged", "ac")}
      <div class="fspacer"></div>
      <div class="fline">You don't just collect games — <b>you live in them.</b></div>
    </footer>
  </section>`;
}

/* ══ C9 — A YEAR OF PLAYING: the day grid, and how long a sitting lasts ═══
   Two user-approved cards in ONE chapter (`w3-heatmap` and `w3-session-shape`,
   both `yes`, no notes). They answer the same question from two sides — the
   grid says WHICH days you played, the bands say how long you stay once you
   start — and the deck's standing rule is that charts lose to real art. So
   they share one slide, behind the same key art every other chapter uses,
   rather than taking two chart slides in a row.

   The grid is not a contribution graph. The user dropped the GitHub-style
   52-week heatmap from the old Stats page because it still looked like a
   GitHub account profile, and re-colouring it was not enough. The approved
   version is the least chart-like chart there is, a picture rather than a
   graph, so: the chapter's
   own accent instead of contribution green, no weekday gutter, no Less/More
   legend, and the left half of the slide is a real cover — the game of the user's
   longest single sitting, which is a fact only this data knows. */
function yearHTML(s, games, top) {
  const grid = yearGrid(s.daily || []);
  if (grid.activeDays < 5) return "";            // too thin to be a picture
  const shape = sessionShape(s.session_lengths || []);
  const pool = games.length ? games : top;
  // the cover is the longest sitting's game; if that game is gone, the chapter
  // simply centres its panels rather than fronting an unrelated poster
  const hero = shape ? pool.find((g) => g.id === shape.longest.gameId) : null;
  const peak = shape ? Math.max(...shape.bands.map((b) => b.count), 1) : 1;
  const days = grid.columns.flat();
  return `<section class="chapter c9" data-cap="A year of play">
    ${chapterBg(pool, "year")}<div class="shade"></div>
    ${chapterHead("calendar", "A year of playing", `Every day you <em>showed up</em>`,
      "One square for every day of the last year — the more you played, the brighter it burns.",
      `<div class="headstat rv d2"><b ${count(grid.activeDays)}>0</b><span>DAYS YOU PLAYED THIS YEAR</span></div>`)}
    <div class="cw body">
      ${hero ? `<div class="feature">
        <a class="fposter rv d2" href="#/game/${hero.id}">${artLayer(coverArt(hero), hero.title, "pa", coverPos(hero))}<span class="fmedal">${icon("clock", { size: 13 })}LONGEST SITTING</span></a>
        <div class="fmeta rv d3">
          <div class="fhours"><b>${esc(spent(shape.longest.secs))}</b></div>
          <div class="fname">${esc(hero.title)}</div>
          <div class="fnote">One session, start to finish — the longest orbit has ever timed.</div>
        </div>
      </div>` : ""}
      <div class="ycol">
        <div class="ypanel rv d2">
          <div class="rptitle">Your year, day by day</div>
          <div class="rpsub">brighter = more played that day${
            // The squares before orbit was installed are not days the user played
            // nothing, and the grid must not claim they are — they are drawn
            // as "nothing was watching" and the line says since when.
            days[0].before ? ` · counting since ${esc(fmtDate(grid.since))}` : ""}</div>
          <div class="ymonths" aria-hidden="true">${grid.columns.map((_, i) => {
            const m = grid.months.find((x) => x.col === i);
            return `<i>${m ? esc(m.label) : ""}</i>`;
          }).join("")}</div>
          <div class="ygrid" role="img" aria-label="${esc(
            `${grid.activeDays} days played in the last year`)}">${days.map((c) => {
            const off = c.future || c.before;      // nothing to say about these
            return `<i class="l${c.level}${off ? " off" : ""}"${off ? ""
              : ` data-tip="${esc(`${c.label} · ${spent(c.secs)}`)}"`}></i>`;
          }).join("")}</div>
        </div>
        ${shape ? `<div class="spanel rv d3">
          <div class="rptitle">How long you stay</div>
          <div class="rpsub">${num(shape.total)} ${shape.total === 1 ? "sitting" : "sittings"} timed · typically ${esc(spent(shape.median))} at a time</div>
          <div class="sbands">${shape.bands.map((b) => `
            <div class="sband${b === shape.typical ? " top" : ""}">
              <span class="sl">${esc(b.label)}</span>
              <span class="sbar"><i style="width:${Math.max(b.count ? 2 : 0, Math.round((b.count / peak) * 100))}%"></i></span>
              <span class="sn">${num(b.count)}</span>
            </div>`).join("")}</div>
        </div>` : ""}
      </div>
    </div>
    <footer class="cw foot rv d6">
      ${fstat(num(grid.activeDays), "days lit in the last year", "ac")}
      ${shape ? fstat(esc(spent(shape.median)), "your usual sitting") : ""}
      ${shape ? fstat(esc(spent(shape.longest.secs)), "your longest sitting", "gd") : ""}
      <div class="fspacer"></div>
      <div class="fline">${shape
        ? `You ${shape.majority ? "mostly" : "most often"} play in <b>${esc(shape.typical.label)}</b> stretches.`
        : "Every square is an evening you actually turned up."}</div>
    </footer>
  </section>`;
}

/* ══ C8 — CLOSEST TO FINISHED: achievements get their own chapter ═════════
   This is the ninth chapter of a deck
   that was locked at eight — the user was shown the additive alternative (one
   figure in c5's footer) and chose this instead, so that figure is gone rather
   than duplicated two chapters apart. It sits after "Your rhythm" and before
   the finale, which stays the last word.

   The ring says "84%" and not "84", because a bare number could be read as the
   amount of achievements itself. The library cover's chip is unaffected — it
   reads "12/40", which cannot be misread the same way.

   Cards reuse `.bigcard` from c5 rather than minting a sixth card family; five
   of them, because that is the number c5's width budget is proven to fit. */
function achievementsHTML(wall, ach) {
  if (!wall || wall.length < 3 || !ach || !ach.unlocked) return "";
  const top = wall.slice(0, 5);
  const pct = ach.total ? Math.round((ach.unlocked / ach.total) * 100) : 0;
  const closest = top[0];
  return `<section class="chapter c8" data-cap="Closest to done">
    ${chapterBg(top.map((w) => w.game), "achievements")}<div class="shade"></div>
    ${chapterHead("trophy", "Closest to finished",
      `You're <em>nearly done</em> with these`,
      `${ach.games} of your games have an achievement list — these are the ones you could actually finish.`,
      `<div class="headstat rv d2"><b ${count(pct)}>0</b><span>OF EVERY LIST YOU OWN</span></div>`)}
    <div class="cw body greatsbody">${top.map((w, i) =>
      `<a class="bigcard${w.done ? " best" : ""} rv d${2 + i}" href="#/game/${w.game.id}">${artLayer(coverArt(w.game), w.game.title, "pa", coverPos(w.game))}<div class="pscrim"></div>
        ${w.done ? `<span class="besttag">${icon("trophy", { size: 11 })}<i>FINISHED</i></span>` : ""}
        <span class="achring" role="img" aria-label="${w.pct} per cent unlocked">
          <svg viewBox="0 0 44 44" width="44" height="44" aria-hidden="true">
            <circle cx="22" cy="22" r="17" class="rtrack"/>
            <circle cx="22" cy="22" r="17" class="rfill"
              stroke-dasharray="${(w.pct / 100 * 106.8).toFixed(1)} 106.8"/>
          </svg><i>${w.pct}%</i></span>
        <span class="achbar"><i style="width:${w.pct}%"></i></span>
        <div class="bcap"><div class="t">${esc(w.game.title)}</div>
          <div class="g">${w.unlocked} of ${w.total} unlocked</div></div></a>`).join("")}</div>
    <footer class="cw foot rv d8">
      ${fstat(num(ach.unlocked), "achievements unlocked, all-time", "ac")}
      ${fstat(num(ach.games), "of your games have a list")}
      ${ach.done ? fstat(num(ach.done), "you finished completely", "gd") : ""}
      <div class="fspacer"></div>
      <div class="fline">${esc(closest.game.title)} is <b>${closest.total - closest.unlocked} away</b> from done.</div>
    </footer>
  </section>`;
}

/* ══ C7 — FINALE: the all-time identity card + ember particles ════════════ */
function finaleHTML(t, top, verdict, stores, sig, ach) {
  // Each height is capped by the fan's own width (`.fan` is a query container,
  // see stats.css): 45cqw for the outer pair, and the centre/inner caps keep
  // the approved 476 : 396 : 338 proportions, so the fan shrinks as one shape.
  const center = { r: "0deg", x: "0", y: "0", z: 5, h: "min(clamp(322px,44vh,476px),63.4cqw)", lead: true };
  const slots = [                                          // inner pair fills first → symmetric for 2–4 games
    { r: "-8deg", x: "-60%", y: "5%", z: 3, h: "min(clamp(270px,36vh,396px),52.7cqw)" },
    { r: "8deg", x: "60%", y: "5%", z: 3, h: "min(clamp(270px,36vh,396px),52.7cqw)" },
    { r: "-16deg", x: "-118%", y: "16%", z: 1, h: "min(clamp(232px,30vh,338px),45cqw)" },
    { r: "16deg", x: "118%", y: "16%", z: 1, h: "min(clamp(232px,30vh,338px),45cqw)" },
  ];
  // #1 is the centred lead (last in DOM → highest z); up-to-four others fan out around it.
  const cards = [...top.slice(1, 5).map((g, i) => ({ g, L: slots[i] })), { g: top[0], L: center }];
  return `<section class="chapter c7" data-cap="Finale">
    ${artLayer(wideArt(top[0]), "finale", "artbg", widePos(top[0]))}
    <div class="stagebg"></div><div class="vig"></div><canvas></canvas>
    <div class="grid7">
      <div class="left">
        <div class="eyb">Your library · all-time</div>
        <h1 class="kh"><span class="ln"><i>This is</i></span><span class="ln"><i>your library.</i></span></h1>
        <div class="num shine" ${count(hrs(t.playtime_secs))}>0</div>
        <div class="unit7">hours well played</div>
        <div class="identity">${num(t.games)} games${stores ? ` · ${stores} ${stores === 1 ? "store" : "stores"}` : ""}${ach && ach.unlocked ? ` · <b>${num(ach.unlocked)}</b> achievements` : ""}${verdict ? ` · a <b>${esc(verdict.replace(/^An?\s+/, ""))}</b>` : ""}${sig ? ` with an unmistakable <b>${esc(shortGenre(sig))}</b> soul` : ""}.</div>
        <div class="actions"><button class="btn replay7" type="button">${icon("refresh", { size: 17 })}Watch again</button><button class="btn save7" type="button">${icon("image", { size: 17 })}Save as image</button></div>
        <div class="signoff">Your library, always growing. — orbit</div>
      </div>
      <div class="fan">${cards.map(({ g, L }) => {
        const sub = L.lead ? "your most-played game" : `${num(hrs(effSecs(g)))} h`;
        return `<a class="fw" href="#/game/${g.id}" style="--r:${L.r};--x:${L.x};--y:${L.y};--z:${L.z}">
          <div class="fc${L.lead ? " lead" : ""}" style="--h:${L.h};${coverArt(g) ? bgUrl(coverArt(g)) + (coverPos(g) ? `;background-position:${coverPos(g)}` : "") : phStyle(g.title)}">
            ${L.lead ? `<span class="crown">${icon("trophy", { size: 12 })}#1 · ${num(hrs(effSecs(g)))} h</span>` : ""}
            <div class="cl"><div class="ct">${esc(g.title)}</div><div class="cm">${esc(sub)}</div></div></div></a>`;
      }).join("")}</div>
    </div>
  </section>`;
}

/* ── minimal fallback for a near-empty library ───────────────────────────── */
function minimalHTML(t) {
  return `<section class="chapter c0" data-cap="Stats">
    <div class="vwash"></div>
    <div class="iwrap"><div class="kicker">${icon("stats", { size: 16 })}Your library</div>
      <h1 class="big"><span class="lede">Your library</span><span class="mark">is just getting started</span></h1>
      <div class="sub"><span><b>${num(t.games)}</b> games so far</span></div>
      <div class="meta"><span>Add or sync a library and play a few games — your all-time story fills in here.</span></div>
    </div></section>`;
}

/* ── engine: reveal-on-enter, rail/progress, autoplay, count-ups, finale ─── */
function countUp(el) {
  const target = Number(el.dataset.count) || 0;
  if (reduceMotion() || target <= 0) { el.textContent = num(target); return; }
  const dur = 1500, t0 = performance.now();
  const step = (now) => {
    const p = Math.min(1, (now - t0) / dur);
    el.textContent = num(Math.round(target * (1 - Math.pow(1 - p, 3))));
    if (p < 1 && el.isConnected) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

function buildVault(host, games) {
  if (!host) return;
  let pool = games.map(coverArt).filter(Boolean);
  if (!pool.length) { host.style.display = "none"; return; }
  // The wall is an ambient drifting backdrop, so cap the DISTINCT covers decoded:
  // ~28 unique images (repeated to fill each column) look as dense as the whole
  // library but cut the showcase page's first-paint decode + DOM cost. Was the
  // full cover list tripled per column → ~700 eager <img> with up to 141 decodes.
  // The seamless vdrift loop needs each slice (of 3 identical copies) to over-fill
  // one column height, which PER=8 rows does at every viewport.
  const DISTINCT = 28, COLS = 7, PER = 8;
  if (pool.length > DISTINCT) pool = pool.slice(0, DISTINCT);
  for (let c = 0; c < COLS; c++) {
    const col = document.createElement("div"); col.className = "vcol";
    const slice = [];
    for (let k = 0; k < PER; k++) slice.push(pool[(c * PER + k) % pool.length]);
    slice.concat(slice, slice).forEach((url) => {
      const im = new Image(); im.src = url; im.alt = ""; im.decoding = "async"; im.loading = "eager";
      col.appendChild(im);
    });
    col.style.animationDuration = `${16 + (c % 4) * 4}s`;
    if (c % 2 === 1) col.style.animationDirection = "reverse";
    col.style.animationDelay = `${-(c * 2.3)}s`;
    col.style.setProperty("--vdelay", `${c * 110}ms`);   // staggered fade-in on intro
    host.appendChild(col);
  }
}

/* The finale's engine, as an ENTER / LEAVE pair (2026-10-29). It used to start
   once per render and never stop: the ember loop kept drawing 40 particles a
   frame on a canvas nobody could see for as long as the user stayed on any other
   slide, and coming back to the finale showed the hours already counted — the
   one slide `disarm()` could not re-arm, because its count and its embers are
   script, not CSS. Now goTo() enters it on arrival and leaves it on departure:
   the loop and its resize listener exist only while the finale is on screen,
   and every visit counts up from 0 again. */
function makeFinale(root) {
  const numEl = root.querySelector(".num");
  const cv = root.querySelector("canvas");
  if (!cv) return { enter() {}, leave() {} };
  const ctx = cv.getContext("2d"), DPR = Math.min(2, window.devicePixelRatio || 1);
  const resize = () => { cv.width = root.clientWidth * DPR; cv.height = root.clientHeight * DPR; ctx.setTransform(DPR, 0, 0, DPR, 0, 0); };
  const COLORS = ["157,127,240", "231,176,75", "255,255,255", "120,92,210"];
  let parts = []; let EMBERS = 40; let loopId = 0; let reduce = false;
  let timers = [];
  const later = (fn, ms) => timers.push(setTimeout(fn, ms));
  const rand = (a, b) => a + Math.random() * (b - a);
  const ember = (seed) => ({ k: "e", x: rand(0, cv.width / DPR), y: seed ? rand(0, cv.height / DPR) : cv.height / DPR + 8, vx: rand(-.14, .14), vy: rand(-.45, -1.2), s: rand(1, 2.7), a: 0, am: rand(.16, .44), life: rand(.0016, .004), c: COLORS[Math.random() < .62 ? 0 : 1], t: 0 });
  const burst = (cx, cy, n) => { for (let i = 0; i < n; i++) { const ang = rand(0, 6.283), sp = rand(1.4, 7.5); parts.push({ k: "b", x: cx, y: cy, vx: Math.cos(ang) * sp, vy: Math.sin(ang) * sp - rand(0, 2), s: rand(1.4, 3.4), a: 1, life: rand(.009, .02), c: COLORS[(Math.random() * COLORS.length) | 0], grav: rand(.05, .13), drag: .985 }); } };
  function frame(myId) {
    if (myId !== loopId) return;                          // left, or re-entered
    if (!cv.isConnected) { leave(); return; }             // the view is gone
    const w = cv.width / DPR, h = cv.height / DPR; ctx.clearRect(0, 0, w, h); ctx.globalCompositeOperation = "lighter";
    let ec = 0; for (let i = 0; i < parts.length; i++) if (parts[i].k === "e") ec++;
    while (ec < EMBERS) { parts.push(ember(false)); ec++; }
    for (let j = parts.length - 1; j >= 0; j--) {
      const p = parts[j];
      if (p.k === "e") { p.t += p.life; p.x += p.vx + Math.sin(p.t * 6) * .14; p.y += p.vy; p.a = p.t < .5 ? p.t * 2 * p.am : p.am * (1 - (p.t - .5) * 2); if (p.t >= 1 || p.y < -10) { parts.splice(j, 1); continue; } }
      else { p.vy += p.grav; p.vx *= p.drag; p.vy *= p.drag; p.x += p.vx; p.y += p.vy; p.a -= p.life; if (p.a <= 0) { parts.splice(j, 1); continue; } }
      ctx.beginPath(); ctx.fillStyle = `rgba(${p.c},${Math.max(0, p.a).toFixed(3)})`; ctx.arc(p.x, p.y, p.s, 0, 6.283); ctx.fill();
    }
    ctx.globalCompositeOperation = "source-over"; requestAnimationFrame(() => frame(myId));
  }
  function fireBurst() {
    if (reduce || !numEl) return;
    const r = numEl.getBoundingClientRect(), rr = root.getBoundingClientRect();
    const cx = r.left - rr.left + r.width / 2, cy = r.top - rr.top + r.height / 2;
    burst(cx, cy, 64); later(() => burst(cx - r.width * .2, cy + r.height * .2, 18), 120);
  }
  function countNum(myId) {
    if (!numEl) return;
    const target = Number(numEl.dataset.count) || 0;
    if (reduce) { numEl.textContent = num(target); fireBurst(); return; }
    const t0 = performance.now(), d = 2000;
    const step = (now) => {
      if (myId !== loopId) return;                        // left mid-count
      const p = Math.min(1, (now - t0) / d);
      numEl.textContent = num(Math.round(target * (1 - Math.pow(1 - p, 4))));
      if (p < 1) requestAnimationFrame(step); else { numEl.classList.add("pop"); fireBurst(); }
    };
    requestAnimationFrame(step);
  }
  function leave() {
    loopId++;                     // the running frame and count see a stale id and stop
    window.removeEventListener("resize", resize);
    timers.forEach(clearTimeout); timers = [];
    parts = [];
  }
  function enter() {
    leave();                      // never two loops, never two listeners
    reduce = reduceMotion();
    EMBERS = reduce ? 0 : 40;
    resize();
    if (numEl) { numEl.classList.remove("pop"); numEl.textContent = "0"; }
    const id = loopId;
    if (!reduce) {
      window.addEventListener("resize", resize);
      for (let k = 0; k < EMBERS; k++) parts.push(ember(true));
      requestAnimationFrame(() => frame(id));
    }
    later(() => countNum(id), reduce ? 0 : 1100);
  }
  return { enter, leave };
}

export async function renderStats(view) {
  const { loadingPane } = await import("../loading.js");
  view.innerHTML = loadingPane("Crunching your stats…");
  let s;
  try {
    s = await getStats();
  } catch (err) {
    // never leave the user staring at "Crunching your stats…" forever
    view.innerHTML = `<div class="home-empty">
      <h2>Couldn't work out your stats</h2>
      <p>${esc(err.message || "The stats service didn't answer.")}</p></div>`;
    return;
  }
  let games = [];
  try { games = await getGames(); } catch { /* offline — derive from compute_stats only */ }
  // Achievements in the deck. Local cache only, so it works offline; a
  // failure just leaves the figures out rather than blanking a chapter.
  let ach = null;
  let achWall = [];
  try {
    const summary = await achievementsSummary();
    achWall = achievementWall(games, summary.games || {});
    ach = wallTotals(achWall);
  } catch { /* no chapter — the rest of the deck reads fine without it */ }
  getGames(true).then((hidden) => {
    if (view.isConnected)           // user may have left while the hidden list loaded
      renderSidebarNav({ games, hiddenGames: hidden, active: { kind: "stats" } });
  }).catch(() => {});

  // "How many games do you have?" has one answer on one screen: the sidebar's,
  // which counts merged tiles — the same game on two stores is one game on the
  // wall (a real library has more rows than games). Only the COUNT reads the pool.
  // The rest of the deck stays on rows on purpose: sessions and achievements
  // name a game by ROW id, and a merged tile answers to only one of its rows.
  const display = await getSettings().then((st) => st.display || {}, () => ({}));
  const t = { ...s.totals,
              games: games.length ? backlogPool(games, display).length
                : (s.totals || {}).games };
  // Offline (no /api/games): compute_stats' top_games expose `playtime_secs`, but
  // effSecs() reads total/account — normalize so the spotlight/finale aren't all zeros.
  const top = games.length ? mostPlayed(games, 8)
    : (s.top_games || []).map((g) => ({ ...g, total_playtime_secs: g.playtime_secs }));
  // stores, not sources: a scanned folder and hand-added games are the user's own
  // (the sidebar's "My folders"), so "across N stores" must not count those as stores
  const stores = storeCount(games.length ? games : (s.by_provider || []));
  const genres = genresByTime(games, 6);
  const genreCount = new Set(games.flatMap(genreList)).size;
  const axes = playstyleAxes(games);
  const sig = signatureGenre(games);
  const top1 = top[0];

  // Assemble only the chapters that have enough real data to be honest. Guarded so
  // a single bad row can never blank the whole page — fall back to the minimal card.
  let body;
  try {
    const chapters = [
      introHTML(t, stores, games.length ? games : top),
      spotlightHTML(top1, t),
      mostPlayedHTML(top.slice(1)),
      genresHTML(genres, genreCount),
      tasteHTML(axes, games),
      greatsHTML(games),
      rhythmHTML(s, t, games),
      yearHTML(s, games, top),
      achievementsHTML(achWall, ach),
    ].filter(Boolean);
    const richEnough = chapters.length >= 4 && top.length >= 3;   // finale only with a story to recap
    if (richEnough) chapters.push(finaleHTML(t, top, gamingStyleVerdict(axes), stores, sig, ach));
    body = (richEnough || chapters.length >= 2) ? chapters.join("") : minimalHTML(t);
  } catch (err) {
    console.error("Stats render failed:", err);
    body = minimalHTML(t);
  }

  view.innerHTML = `
    <div class="stats-page sx2">
      <div class="sx2-progress" id="sx2-prog"></div>
      <button class="sx2-auto" id="sx2-auto" type="button"><span class="ic">${icon("play", { size: 13 })}</span><span id="sx2-autotxt">Auto-play</span></button>
      <div class="sx2-rail" id="sx2-rail"></div>
      <div class="sx2-hint" id="sx2-hint">Scroll, or press Auto-play</div>
      <div class="sx2-stage" id="sx2-stage">${body}</div>
    </div>`;

  const stage = view.querySelector("#sx2-stage");
  const chapterEls = [...stage.querySelectorAll(".chapter")];
  const reduce = reduceMotion();

  buildVault(view.querySelector("#sx-vault"), games.length ? games : top);

  // Logos are <img>; if logo_path is set but the file is missing/404, swap to a
  // display title so we never paint a broken-image glyph over the hero art.
  view.querySelectorAll(".hlogo, .flogo").forEach((img) => {
    const fail = () => {
      if (!img.isConnected) return;
      const t = document.createElement("div");
      t.className = img.classList.contains("hlogo") ? "htitle rv d2" : "fname rv d3";
      t.textContent = img.alt || "";
      img.replaceWith(t);
    };
    img.addEventListener("error", fail);
    if (img.complete && img.naturalWidth === 0) fail();
  });

  // chrome: rail dots + progress segments derive from the chapters in the DOM.
  const prog = view.querySelector("#sx2-prog"), rail = view.querySelector("#sx2-rail");
  chapterEls.forEach((ch, i) => {
    prog.appendChild(document.createElement("span"));
    const b = document.createElement("button");
    b.type = "button"; b.dataset.tip = ch.dataset.cap || "";
    // the hover label doubles as the keyboard hint, so it has to name the key
    // that actually works: the tenth slide is 0, the way a browser's tab bar
    // does it. Printing "10 ·" would be a label for a key nobody has.
    b.dataset.cap = `${(i + 1) % 10} · ${ch.dataset.cap || `Chapter ${i + 1}`}`;
    b.addEventListener("click", () => { setAuto(false); goTo(i); });
    rail.appendChild(b);
  });
  const segs = [...prog.children], dots = [...rail.children];

  // exact dash length so the radar outline traces cleanly on reveal
  const rd2 = view.querySelector(".c4 .rdata2");
  if (rd2 && rd2.getTotalLength) { const L = rd2.getTotalLength(); rd2.style.strokeDasharray = L; rd2.style.strokeDashoffset = L; }

  let current = -1, playing = false, timer = null;
  const finaleEl = stage.querySelector(".chapter.c7");
  const finale = finaleEl ? makeFinale(finaleEl) : null;
  const autoBtn = view.querySelector("#sx2-auto"), autoTxt = view.querySelector("#sx2-autotxt");
  const hint = view.querySelector("#sx2-hint");

  // A slide that has LEFT is re-armed, so coming back to it plays it again.
  //
  // Every reveal on this page hangs off `.show` on the chapter — the card
  // rise-ins (`.sx2 .show .rv`), the ken-burns backdrop, the radar trace, the
  // finale's fan. goTo() used to add `.show` and never take it off, which made
  // each slide a ONE-SHOT: scroll back to one you had already seen and every
  // reveal was sitting at its end state, nothing moved. And the deck plays
  // ITSELF — auto-play arms 4.2s after you land and advances every 6.5s — so
  // chapters 2 and 3 were routinely spent while the user was still reading the
  // intro ("Page 2: no animation. Page 3: no animation", 2026-09-08). Only a
  // fresh render put them back, which is why leaving the page and returning
  // "fixed" it: the class lives in the DOM, and the router builds a new one.
  //
  // Disarm AFTER the slide's own fade-out has finished (.68s in stats.css) —
  // any sooner and the outgoing slide blinks its content away mid-crossfade.
  // The timer needs no bookkeeping: it asks the DOM whether the chapter is on
  // screen right now, so a slide you bounced back to keeps what it has.
  function disarm(ch) {
    setTimeout(() => {
      if (ch.classList.contains("active")) return;      // came straight back
      ch.classList.remove("show");
      // the count-ups are reveals too — let them run from 0 again next time
      ch.querySelectorAll("[data-count]").forEach((el) => { delete el.dataset.done; });
    }, 700);
  }

  // Slide DECK (not a scroller). One chapter is .active (shown); the rest fade +
  // blur out. The transition between slides is a clean CSS crossfade/blur — it can
  // NEVER teleport — and each slide's reveals (count-ups, card rise-ins, the radar
  // trace) fire when it becomes active. Reduced motion makes the crossfade instant
  // via the global switch.
  function goTo(i) {
    i = Math.max(0, Math.min(chapterEls.length - 1, i));
    if (i === current) return;
    if (current >= 0) {
      chapterEls[current].classList.remove("active"); disarm(chapterEls[current]);
      if (chapterEls[current] === finaleEl) finale.leave();   // its embers stop here
    }
    current = i;
    const ch = chapterEls[i];
    ch.classList.add("active", "show");
    ch.querySelectorAll("[data-count]").forEach((el) => {
      if (!el.dataset.done && !el.closest(".c7")) { el.dataset.done = "1"; countUp(el); }
    });
    if (ch === finaleEl) finale.enter();                      // every visit, from 0
    dots.forEach((d, k) => d.classList.toggle("on", k === i));
    segs.forEach((sg, k) => sg.classList.toggle("done", k <= i));
    if (i > 0 && hint) hint.style.opacity = "0";
  }
  function tick() { if (current >= chapterEls.length - 1) { setAuto(false); return; } goTo(current + 1); }
  function setAuto(on) {
    playing = on; clearInterval(timer);
    autoBtn.querySelector(".ic").innerHTML = on ? icon("clock", { size: 13 }) : icon("play", { size: 13 });
    autoTxt.textContent = on ? "Pause" : "Auto-play";
    if (on) {
      if (hint) hint.style.opacity = "0";
      if (current >= chapterEls.length - 1) goTo(0);   // replay from the top
      timer = setInterval(tick, 6500);
    }
  }
  autoBtn.addEventListener("click", () => setAuto(!playing));
  // "Watch again" plays the WHOLE story again from the intro, the way Auto-play
  // does once it has reached the end. It used to re-run only the finale's own
  // reveal, which left the user on the last slide .
  finaleEl?.querySelector(".replay7")?.addEventListener("click", () => setAuto(true));

  // wheel / trackpad / keys → one slide per gesture (locked while the crossfade plays)
  let navLock = false;
  const stepBy = (dir) => {
    if (navLock) return;
    const next = current + dir;
    if (next < 0 || next >= chapterEls.length) return;
    navLock = true; goTo(next);
    setTimeout(() => { navLock = false; }, 620);
  };
  stage.addEventListener("wheel", (e) => {
    e.preventDefault();                       // the deck has no scroll of its own
    if (playing) setAuto(false);
    if (Math.abs(e.deltaY) >= 4) stepBy(e.deltaY > 0 ? 1 : -1);
  }, { passive: false });
  stage.addEventListener("touchstart", () => { if (playing) setAuto(false); }, { passive: true });
  const onKey = (e) => {
    if (location.hash.replace(/^#\/?/, "").split("/")[0] !== "stats") return;
    if (e.key === "ArrowDown" || e.key === " ") { e.preventDefault(); setAuto(false); stepBy(1); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setAuto(false); stepBy(-1); }
    else if (e.key === "Escape") { location.hash = "#/library"; }
    // 1–9 (and 0 for the tenth) jump straight to a chapter —
    // ten full-screen slides and the only way to the one you want was
    // scrolling past the rest. The deck grew past nine when the year chapter
    // landed, and a key range fixed at 1–9 silently stops covering the deck.
    else if (/^[0-9]$/.test(e.key) && !e.ctrlKey && !e.altKey && !e.metaKey) {
      const want = (Number(e.key) + 9) % 10;      // 1→0 … 9→8, 0→the tenth
      if (want < chapterEls.length) {
        e.preventDefault();
        setAuto(false);
        goTo(want);
      }
    }
  };
  document.addEventListener("keydown", onKey);
  // This used to watch `view` for childList changes and so never fired once —
  // the router REPLACES the node rather than emptying it, so the mutation
  // lands on the parent. Every visit left another keydown handler on
  // `document`, each pinning the detached deck (168 vault images) and the
  // 300-game array it closes over. onViewGone owns that detail now.
  onViewGone(view, () => {
    document.removeEventListener("keydown", onKey);
    if (finale) finale.leave();
    clearInterval(timer);
  });

  // "Save as image" (w3-year-image) — the finale's second button. It lives
  // here, not in makeFinale(), because the story needs `games` and `s`, and
  // because the finale is the moment the deck has finished telling it: the
  // same recap, as one file to post. The story is derived by the SAME
  // module the ten chapters are painted from; the server only lays it out.
  const saveBtn = view.querySelector(".save7");
  if (saveBtn) saveBtn.addEventListener("click", async () => {
    // the button is `<svg…>Save as image`, so its label is the trailing text
    // node — swapped in place so the icon survives the "Painting…" state
    const label = saveBtn.lastChild && saveBtn.lastChild.nodeType === 3
      ? saveBtn.lastChild : null;
    const story = yearStory(games.length ? games : top, { ...s, totals: t });
    if (!story) {
      appAlert("Play a few games first — there's no year to draw yet.");
      return;
    }
    saveBtn.disabled = true;
    if (label) label.textContent = "Painting…";
    try {
      const made = await makeYearImage(story);
      // cache-buster: same URL every year, and WebView2 would happily show
      // last week's picture for the rest of the session
      const pick = await appChoice({
        title: "Your year in games",
        message: `Saved as ${made.name} in your orbit exports folder — `
          + `${made.width} × ${made.height}.`,
        previewSrc: `${YEAR_IMAGE_SRC}?t=${Date.now()}`,
        previewTall: true,
        cancel: "Done",
        options: [{ label: "Show in folder", value: "folder", kind: "primary" }],
      });
      if (pick === "folder") await revealYearImage();
    } catch (err) {
      appAlert(err.message || "Couldn't paint the picture.");
    } finally {
      saveBtn.disabled = false;
      if (label) label.textContent = "Save as image";
    }
  });

  // click-through: genre/feature cards → library filtered to that genre.
  for (const el of view.querySelectorAll("[data-genre]")) {
    el.addEventListener("click", (e) => {
      e.preventDefault();
      const genre = el.dataset.genre;
      import("./library.js").then((m) => {
        if (m.presetFilterModel) m.presetFilterModel({ genres: [genre] });
        else if (m.presetFilter) m.presetFilter({ genres: [genre] });
        location.hash = "#/library";
      });
    });
  }

  // Remember the chapter you're on when you click into a game/genre, so coming back
  // (browser/controller "back") lands you on the same slide instead of the intro.
  stage.addEventListener("click", (e) => {
    if (e.target.closest('a[href^="#/game/"], a[data-genre]')) {
      // stamped: coming straight back should land on this slide, but opening
      // Stats fresh ten minutes later must start at the cinematic intro
      try {
        sessionStorage.setItem("sx2-return",
                               `${current}@${Date.now()}`);
      } catch { /* */ }
    }
  }, true);

  // First paint: restore the slide you came back to, else reveal the intro.
  requestAnimationFrame(() => {
    let restore = 0;
    try {
      const r = sessionStorage.getItem("sx2-return");
      if (r != null) {
        sessionStorage.removeItem("sx2-return");
        const [slide, at] = String(r).split("@");
        const fresh = at && (Date.now() - Number(at)) < 120000;   // 2 minutes
        if (fresh) {
          restore = Math.min(Math.max(0, +slide || 0), chapterEls.length - 1);
        }
      }
    } catch { /* */ }
    goTo(restore);                           // show the first / restored slide + its reveals
    // A fresh entry auto-plays the cinematic (the deck advances itself, crossfading
    // each slide) after a beat to let the intro land; any wheel/key/rail click cancels it.
    if (!reduce && restore === 0) setTimeout(() => {
      if (current === 0 && !playing && stage.isConnected) setAuto(true);
    }, 4200);
  });
}
