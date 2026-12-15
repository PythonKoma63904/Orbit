// A stub style for the engine's DOM tests: the frozen interface, no art.
// Its covers are plain boxes, so the test measures the engine, not a look.
export const stubStyle = {
  id: "stub",
  label: "Stub",
  blurb: "a test style",
  dims(B) {
    return { w: B.w, h: B.h, cw: 100, ch: 150, couch: !!B.couch, cx: B.w / 2, eyeY: B.h / 2, P: 1000 };
  },
  // Absolute tx/ty, like every real style: the focused cover is centred on cx.
  layout(off, D) {
    const a = Math.abs(off);
    return {
      tx: D.cx + off * 120 - D.cw / 2, ty: (D.h - D.ch) / 2, z: -a * 10,
      ry: off > 0 ? -30 : off < 0 ? 30 : 0,
      o: off === 0 ? 1 : Math.max(0.2, 1 - 0.1 * a),
      zi: 100 - a,
      shade: Math.min(0.8, a * 0.1),
      lit: off === 0 ? 1 : 0,   // a number, like Glide's `1 - t` (the engine paints it as an opacity)
    };
  },
  visible() { return 4; },
  build(game) {
    window.__builds = (window.__builds || 0) + 1;
    const face = document.createElement("div");
    face.className = "shelf-face";
    const title = document.createElement("span");
    title.textContent = game.title;
    const shade = document.createElement("div");
    shade.className = "shelf-shade";
    const lit = document.createElement("div");
    lit.className = "shelf-lit";
    face.append(title, shade, lit);     // the look children the engine binds and paints
    return face;
  },
  decor() {},
  info(game) { return "<b>" + game.title + "</b>"; },
  placeInfo() { return { left: 20, top: 20, width: 300 }; },
};
