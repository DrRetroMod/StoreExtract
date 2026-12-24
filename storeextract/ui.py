"""StoreExtract's window: RomExtract's own UI (romextractor/ui) with one extra
card, "Installed store games", added to the Extract page. Everything else
(collections sidebar, results, Make it match, settings) is RomExtract's page."""
from __future__ import annotations

import json
import os

from . import VERSION_LABEL, __version__
from .config import configure
from .matching import match_games
from .stores import STORES, installed_games

CARD = r"""
<div class="card" id="store-card" style="margin-bottom:14px">
  <h2>Installed store games</h2>
  <p class="hint" style="margin-top:-4px">Games found in your Steam, Epic Games and GOG libraries. Games that hold ROMs RomExtract knows how to get are listed first; add them to the scan with one click.</p>
  <ul class="paths" id="store-list"><li class="empty">Looking…</li></ul>
  <div class="row">
    <button class="btn" onclick="storeAddAll()">Add all games with ROMs</button>
    <button class="btn" onclick="loadStores()">Refresh</button>
    <label class="opt" style="margin:0 0 0 auto"><input type="checkbox" id="store-all" onchange="renderStores()"><span>Show every installed game</span></label>
  </div>
  <p class="hint" id="store-sum" style="margin-top:8px"></p>
</div>
"""

SCRIPT = r"""
<script>
let STORE=[];
const STORE_NAMES={steam:"Steam",epic:"Epic",gog:"GOG",folder:"Folder"};
async function loadStores(){
  $("store-list").innerHTML='<li class="empty">Looking…</li>';
  try{STORE=(await api("/api/stores")).games||[];}catch(e){STORE=[];}
  renderStores();
}
function storeAdded(p){return (S.inputs||[]).includes(p);}
function renderStores(){
  const all=$("store-all").checked,ul=$("store-list");
  const rows=STORE.filter(g=>all||g.matches.length).sort((a,b)=>(b.matches.length>0)-(a.matches.length>0)||a.name.localeCompare(b.name));
  ul.innerHTML=rows.length?rows.map(g=>{
    const note=g.matches.length?g.matches.map(m=>esc(m.title)+(m.extractable?"":" (no ROM inside)")).join(" · "):"no known ROMs";
    const ok=g.matches.some(m=>m.extractable);
    return `<li><div style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(g.path)}"><b>${esc(g.name)}</b> <i style="font-style:normal;color:var(--muted)">· ${STORE_NAMES[g.store]||g.store} · ${note}</i></div>`+
      (ok||all?(storeAdded(g.path)?`<i style="font-style:normal;color:var(--muted)">added</i>`:`<button class="btn" onclick="storeAdd(${JSON.stringify(g.path).replace(/"/g,"&quot;")})">Add</button>`):"")+`</li>`;
  }).join(""):`<li class="empty">${STORE.length?"None of your installed games hold known ROMs.":"No Steam, Epic or GOG games found. Use Add folder… below for another location."}</li>`;
  const n=STORE.filter(g=>g.matches.some(m=>m.extractable)).length;
  $("store-sum").textContent=`${n} of ${STORE.length} installed games hold ROMs.`;
}
function storeAdd(p){if(!S.inputs.includes(p))S.inputs.push(p);renderPaths("inputs");saveSettings();renderStores();}
function storeAddAll(){STORE.filter(g=>g.matches.some(m=>m.extractable)).forEach(g=>{if(!S.inputs.includes(g.path))S.inputs.push(g.path)});renderPaths("inputs");saveSettings();renderStores();}
(function w(){if(typeof S!=="undefined"&&S&&S.inputs)loadStores();else setTimeout(w,150);})();
</script>
"""

ACCENT = "#3B82F6"


def page(html: bytes) -> bytes:
    t = html.decode("utf-8")
    t = t.replace('<section id="v-extract">\n', '<section id="v-extract">\n' + CARD, 1)
    t = t.replace("</body>", SCRIPT + "</body>", 1)
    t = t.replace("No-Intro and Redump", "Steam · Epic · GOG")
    t = t.replace("RomExtract", "StoreExtract").replace("StoreExtract __VERSION__", "StoreExtract __VERSION__")
    t = t.replace("#FF8A1F", ACCENT)
    return t.replace("__VERSION__", VERSION_LABEL).encode("utf-8") if "__VERSION__" in t else t.encode("utf-8")


def store_state() -> dict:
    games = installed_games(STORES[:3])
    by = {}
    for m in match_games(games):
        by.setdefault(m.game.path, []).append({"title": m.collection.title, "id": m.collection.id,
                                               "status": m.collection.status, "extractable": m.extractable})
    return {"games": [dict(g.to_dict(), matches=by.get(g.path, [])) for g in games]}


def serve(port=0, open_browser=True):
    configure()
    from romextractor.ui import server

    class Handler(server.Handler):
        server_version = "StoreExtract/" + __version__

        def _send(self, code, body, ctype="application/json"):
            if ctype.startswith("text/html") and isinstance(body, (bytes, bytearray)) and b"v-extract" in body:
                body = page(bytes(body))
            elif ctype == "image/svg+xml" and isinstance(body, (bytes, bytearray)):
                body = bytes(body).replace(b"#FF8A1F", ACCENT.encode()).replace(b"RomExtract", b"StoreExtract")
            super()._send(code, body, ctype)

        def do_GET(self):
            path = self.path.split("?")[0]
            if path in ("/api/stores", "/api/update/check"):
                if not self._authed():
                    return self._send(403, {"error": "forbidden"})
                if path == "/api/update/check":      # the engine's updater belongs to RomExtract
                    return self._send(200, {"skipped": True, "version": __version__})
                return self._send(200, store_state())
            return super().do_GET()

        def do_POST(self):
            if self.path.split("?")[0] == "/api/update/install":
                return self._send(403, {"error": "StoreExtract does not update itself yet."})
            return super().do_POST()

    server.Handler = Handler
    server.__dict__["VERSION_LABEL"] = VERSION_LABEL
    return server.serve(port=port, open_browser=open_browser)
