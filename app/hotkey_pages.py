"""The two global-hotkey popup pages (wave 6): a journal quick-note and the
"summon orbit" launcher. Served like the splash page — self-contained HTML,
frameless on-top pywebview windows, Esc closes via the js api.

The journal popup writes through the normal journal API; its Screenshot button asks
the server to grab the screen (WGC, HDR-correct) into the captures folder
with a title-prefixed name, so the shot AUTO-IMPORTS into the game's
captures gallery (a binding requirement). The popup hides itself during
the shot so it never appears in frame. Record clip starts/stops orbit's
own clip recorder — it works without Game Bar, and nothing here needs it.
"""
from __future__ import annotations

import html


def journal_html(game: dict | None) -> str:
    esc = html.escape
    if not game:
        return """<!doctype html><html><head><meta charset="utf-8"><style>
  body { margin:0; background:#101218; color:#9aa3b2; height:100vh;
    display:grid; place-items:center; font:15px Segoe UI, system-ui; }
</style></head><body><p>No game is running (and nothing played recently)
— open a game's page in orbit to add notes.<br>Esc closes.</p>
<script>addEventListener("keydown",(e)=>{if(e.key==="Escape"&&window.pywebview)
pywebview.api.close();});</script></body></html>"""
    name = esc(game.get("title") or "")
    gid = int(game["id"])
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>orbit — quick note</title><style>
  body {{ margin:0; background:#101218; color:#e5e7eb; height:100vh;
    box-sizing:border-box; padding:16px 18px; font:14px Segoe UI, system-ui;
    display:flex; flex-direction:column; gap:10px;
    border:1px solid #2a2d38; }}
  .h {{ font-size:11px; font-weight:700; letter-spacing:.08em;
    text-transform:uppercase; color:#a78bfa; }}
  .h span {{ color:#6b7280; text-transform:none; letter-spacing:0; }}
  textarea {{ flex:1; background:#1b1d28; color:#e5e7eb; resize:none;
    border:1px solid #343747; border-radius:9px; padding:10px 12px;
    font:14px Segoe UI; outline:none; }}
  .row {{ display:flex; gap:8px; align-items:center; }}
  button {{ border:0; border-radius:8px; padding:8px 14px; cursor:pointer;
    font:600 13px Segoe UI; background:#8b5cf6; color:#fff; }}
  button.ghost {{ background:#242734; color:#cdd2dc; }}
  .hint {{ font-size:11.5px; color:#6b7280; margin-left:auto; }}
  .ok {{ color:#43c478; font-weight:600; font-size:13px; }}
</style></head><body>
  <div class="h">orbit — quick note <span>→ {name}</span></div>
  <textarea id="t" autofocus
    placeholder="Note to your future self… Enter saves, Esc closes"></textarea>
  <div class="row">
    <button id="save">Save note</button>
    <button id="shot" class="ghost">Screenshot</button>
    <button id="rec" class="ghost">Record clip</button>
    <span id="st"></span>
    <span class="hint">shots &amp; clips land in this game's captures</span>
  </div>
<script>
  const st = document.getElementById("st");
  const rec = document.getElementById("rec");
  // the window takes OS focus (backend nudge), but WebView2 doesn't hand it
  // to the textarea by itself — insist a few times (typing needed a
  // click first even though Esc already worked)
  const t = document.getElementById("t");
  const refocus = () => t.focus();
  refocus(); setTimeout(refocus, 150); setTimeout(refocus, 450);
  addEventListener("focus", refocus);
  const bail = () => {{ if (window.pywebview) pywebview.api.close(); }};
  const post = (url, body) => fetch(url, {{ method: "POST",
    headers: {{ "Content-Type": "application/json" }},
    body: JSON.stringify(body) }});
  let saving = false;
  async function save() {{
    const body = document.getElementById("t").value.trim();
    if (!body) return bail();
    if (saving) return;              // a second Enter while the first is out
    saving = true;
    let r = null;
    try {{ r = await post("/api/games/{gid}/journal", {{ kind: "note", body }}); }}
    catch (e) {{ r = null; }}
    saving = false;
    // Only a save the server ACCEPTED may say so and close: it used to say
    // "saved ✓" and close on any answer, losing the note (audit RT-25).
    if (!r || !r.ok) {{
      st.textContent = "couldn't save — your note is still here"; st.className = "";
      return;
    }}
    st.textContent = "saved ✓"; st.className = "ok";
    setTimeout(bail, 450);
  }}
  document.getElementById("save").addEventListener("click", save);
  document.getElementById("shot").addEventListener("click", async () => {{
    st.textContent = "capturing…";
    // step out of the frame — the popup must not be in the shot (S15)
    try {{ if (window.pywebview) await pywebview.api.hide(); }} catch (e) {{}}
    await new Promise((r) => setTimeout(r, 150));
    let r;
    try {{ r = await post("/api/captures/screenshot", {{ game_id: {gid} }}); }}
    catch (e) {{ r = null; }}   // network hiccup — never leave "capturing…" stuck
    finally {{ try {{ if (window.pywebview) pywebview.api.show(); }} catch (e) {{}} }}
    st.textContent = r && r.ok ? "shot saved to captures ✓" : "capture failed";
    st.className = r && r.ok ? "ok" : "";
  }});
  let recording = false;
  fetch("/api/captures/record").then((r) => r.json()).then((s) => {{
    recording = !!s.recording;
    if (recording) rec.textContent = "Stop recording";
  }});
  rec.addEventListener("click", async () => {{
    if (!recording) {{
      const r = await post("/api/captures/record",
        {{ action: "start", game_id: {gid} }});
      if (!r.ok) {{ st.textContent = "recording failed"; return; }}
      recording = true;
      st.textContent = "recording… press the hotkey again to stop";
      st.className = "ok";
      setTimeout(bail, 900);      // the popup must not be in the clip
    }} else {{
      const r = await post("/api/captures/record", {{ action: "stop" }});
      const data = r.ok ? await r.json() : null;
      recording = false;
      rec.textContent = "Record clip";
      st.textContent = data && data.saved ? "clip saved to captures ✓"
        : r.status === 409 ? "nothing was recorded"
        : "recording failed — nothing was saved";
      st.className = data && data.saved ? "ok" : "";
    }}
  }});
  addEventListener("keydown", (e) => {{
    if (e.key === "Escape") bail();
    if (e.key === "Enter" && !e.shiftKey) {{ e.preventDefault(); save(); }}
  }});
</script></body></html>"""


def summon_html() -> str:
    return """<!doctype html>
<html><head><meta charset="utf-8"><title>orbit — launch</title><style>
  body { margin:0; background:#101218; color:#e5e7eb; height:100vh;
    box-sizing:border-box; padding:14px 16px; font:14px Segoe UI, system-ui;
    display:flex; flex-direction:column; gap:10px; border:1px solid #2a2d38; }
  input { background:#1b1d28; color:#e5e7eb; border:1px solid #343747;
    border-radius:9px; padding:10px 13px; font:15px Segoe UI; outline:none; }
  /* 8 rows have to FIT the list under the input in the 560x460 window (~378px):
     the rows were 54px + a 4px gap = 464px, so the last three were scrolled
     out of reach. 42px + 3px = 357px, which leaves room to spare. */
  #list { flex:1; overflow:auto; display:flex; flex-direction:column; gap:3px; }
  .row { display:flex; gap:10px; align-items:center; padding:3px 8px;
    border-radius:8px; cursor:pointer; flex:none; }
  .row.sel { background:rgba(139,92,246,.22); outline:1px solid #8b5cf6; }
  .row img { width:24px; height:36px; object-fit:cover; border-radius:5px; }
  .row div { line-height:1.2; }   /* `normal` made the text taller than the cover */
  .row b { font-size:13.5px; font-weight:600; }
  .row span { font-size:11.5px; color:#6b7280; }
  .k { margin-left:auto; font-size:11px; color:#a78bfa; font-weight:700; }
</style></head><body>
  <input id="q" autofocus placeholder="Type a game… Enter launches, Esc closes">
  <div id="list"></div>
<script>
  let games = [], hits = [], sel = 0;
  const list = document.getElementById("list");
  const q = document.getElementById("q");
  const refocus = () => q.focus();
  refocus(); setTimeout(refocus, 150); setTimeout(refocus, 450);
  addEventListener("focus", refocus);
  const bail = () => { if (window.pywebview) pywebview.api.close(); };
  fetch("/api/games").then((r) => r.json()).then((g) => { games = g; });
  // How many rows are DRAWN. The selection, the arrows and Enter all work on
  // this many and no more: the arrows used to walk the whole hit list, so a
  // few Downs later nothing was highlighted and Enter launched a game that was
  // not on screen.
  const ROWS = 8;
  // ESCAPES the five characters. It used to delete them, which kept the page
  // safe and made "Baldur's Gate 3" read "Baldurs Gate 3" (and every title like it).
  const ENT = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ENT[c]);
  function paint() {
    list.replaceChildren(...hits.slice(0, ROWS).map((g, i) => {
      const el = document.createElement("div");
      el.className = "row" + (i === sel ? " sel" : "");
      // esc() the path too, not just the title. The strip on the line below
      // shows the escaping was thought about; the src beside it was missed,
      // and an attribute built by innerHTML is the same class of hole.
      // /media/thumb/96/ because this is a 40px row: the SPA routes every
      // picture through mediaUrl() for that reason, and this page cannot
      // import it — it is standalone markup, which is also why the JS guard
      // that bans a hand-built /media URL never saw this line.
      el.innerHTML = (g.cover_path
          ? `<img src="/media/thumb/96/${esc(g.cover_path)}">` : "") +
        `<div><b>${esc(g.title)}</b><br>` +
        `<span>${g.installed ? "installed" : "not installed"}</span></div>` +
        (i === sel ? `<span class="k">Enter ↵</span>` : "");
      el.addEventListener("click", () => { sel = i; go(); });
      return el;
    }));
    const on = list.querySelector(".sel");
    if (on) on.scrollIntoView({ block: "nearest" });
  }
  function move(step) {
    const last = Math.min(hits.length, ROWS) - 1;
    sel = Math.max(0, Math.min(sel + step, last));
    paint();
  }
  function filter(q) {
    q = q.trim().toLowerCase();
    hits = !q ? [] : games
      .filter((g) => (g.title || "").toLowerCase().includes(q) && !g.hidden)
      .sort((a, b) => {
        const as = a.title.toLowerCase().startsWith(q) ? 0 : 1;
        const bs = b.title.toLowerCase().startsWith(q) ? 0 : 1;
        return as - bs || (b.installed || 0) - (a.installed || 0);
      });
    sel = 0; paint();
  }
  async function go() {
    const g = hits[sel];
    if (!g) return;
    await fetch(`/api/games/${g.id}/launch`, { method: "POST",
      headers: { "Content-Type": "application/json" }, body: "{}" });
    bail();
  }
  document.getElementById("q").addEventListener("input",
    (e) => filter(e.target.value));
  addEventListener("keydown", (e) => {
    if (e.key === "Escape") bail();
    else if (e.key === "Enter") go();
    else if (e.key === "ArrowDown") move(1);
    else if (e.key === "ArrowUp") move(-1);
  });
</script></body></html>"""
