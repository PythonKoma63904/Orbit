// Couch mode's route. THE couch is couch/engine.js — one engine, a shell per
// layout (couch/shells/), one module per screen (couch/pages/). The router passes a path remainder as
// its second argument, which is not couch's options, so it stops here.
import { renderCouch } from "../couch/engine.js";

export function renderFullscreen(view) { return renderCouch(view); }
