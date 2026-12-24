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

PORTS_CARD = r"""
<div class="card" id="ports-card" style="margin-bottom:14px">
  <h2>Source port game data</h2>
  <p class="hint" style="margin-top:-4px">Finds the original game files that source ports need (Doom's IWADs, Duke Nukem 3D's GRP, Quake's PAKs, Wolfenstein 3D's data...) in your installed games, checks each against a table of official releases, and copies them into <code>Ports</code> in your output folder. It also finds ScummVM and DOSBox games, installed or still inside a GOG installer, and copies just the game (not the emulator) into <code>Ports/ScummVM</code> or <code>Ports/DOSBox</code>. Nothing in the install is changed.</p>
  <ul class="paths" id="ports-list"><li class="empty">Not searched yet</li></ul>
  <div class="row">
    <button class="btn" id="ports-find" onclick="portsFind()">Find game data</button>
    <button class="btn" id="ports-copy" onclick="portsCopy()" disabled>Copy to output folder</button>
    <button class="btn" id="ports-show" onclick="reveal(PORTS_OUT)" style="display:none">Show in Finder</button>
  </div>
  <p class="hint" id="ports-sum" style="margin-top:8px"></p>
</div>
"""

PORTS_SCRIPT = r"""
let PTAB=null,PTAB_BUSY=false;
async function loadPortsTable(){
  if(PTAB_BUSY)return;PTAB_BUSY=true;
  try{PTAB=await api("/api/ports/table");}catch(e){PTAB={families:[]};}
  PTAB_BUSY=false;renderNav();
}
const _renderNav=renderNav;
renderNav=function(){
  _renderNav();
  if(PTAB===null){loadPortsTable();return;}
  const q=$("q").value.toLowerCase();let h="";
  PTAB.families.forEach((f,i)=>{
    if(q&&!(f.name+" "+f.ports.join(" ")+" "+f.releases.map(r=>r.title).join(" ")).toLowerCase().includes(q))return;
    const got=f.releases.filter(r=>r.found).length;
    h+=`<button class="navbtn ${VIEW=="collection"&&CUR=="port:"+i?"active":""}" onclick="openPort(${i})" title="${esc(f.ports.join(", "))}">${got?`<span class="got" role="img" aria-label="Found">↓</span>`:`<span class="dot best-effort"></span>`}<span class="t">${esc(f.name)}</span><span class="n">${got}/${f.releases.length}</span></button>`;
  });
  if(h)$("nav").insertAdjacentHTML("beforeend",`<div class="group">Source ports</div>`+h);
};
const _show=show;
show=function(v){_show(v);if(v=="results")loadPortsTable();};
function openPort(i){
  const f=PTAB.families[i];CUR="port:"+i;
  const got=f.releases.filter(r=>r.found).length;
  $("v-collection").innerHTML=`
   <div class="card"><h2 style="font-size:18px;margin:0">${esc(f.name)}</h2>
    <p class="hint">${f.dynamic?`Games that ship with ${esc(f.name)} (or the files it needs), copied without the emulator so a standalone ${esc(f.ports[0])} can run them: ${esc(f.ports.join(", "))}. ${got} found, from installed games and GOG installers. They are recognised by their files, and checked by ScummVM itself when it is installed.`:`Game data for source ports: ${esc(f.ports.join(", "))}. ${got} of ${f.releases.length} known release${f.releases.length==1?"":"s"} found. Files are matched by hash against official releases and saved in the Ports folder of your output folder.`}</p>
    <div class="row"><button class="btn" onclick="portsRefind(${i})">Find game data</button></div></div>
   <div class="card"><h2>Releases</h2><ul class="paths">${f.releases.map(r=>`<li>${r.found?mark("y"):mark("n")}<div style="flex:1;direction:ltr;text-align:left">${esc(r.title)} <i style="font-style:normal;opacity:.6">${r.unhashed?"recognised by folder, not hash-checked":r.files+" file"+(r.files==1?"":"s")}</i></div></li>`).join("")}</ul></div>`;
  _show("collection");
}
async function portsRefind(i){await portsFind();await loadPortsTable();openPort(i);}
let PORTS=[],PORTS_OUT="";
async function portsFind(){
  $("ports-list").innerHTML='<li class="empty">Searching your installed games and the folders you added…</li>';$("ports-find").disabled=true;$("ports-sum").textContent="";
  try{const j=await api("/api/ports");PORTS=j.found||[];window.PORTS_NOTE=(j.notes||[]).join(" ");}catch(e){PORTS=[];window.PORTS_NOTE="";}
  $("ports-find").disabled=false;renderPorts();
}
function renderPorts(){
  const ul=$("ports-list");
  ul.innerHTML=PORTS.length?PORTS.map(g=>`<li><div style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(g.files.join("\n"))}"><b>${esc(g.title)}</b> <i style="font-style:normal;color:var(--muted)">· ${esc(g.family)}${g.ports.length?" · for "+esc(g.ports.slice(0,3).join(", ")):""}</i></div><i style="font-style:normal;color:var(--muted)">${g.id=="unverified"?"unverified":esc(g.found)+" verified"}</i></li>`).join(""):`<li class="empty">No source port game data found in your installed games.</li>`;
  $("ports-copy").disabled=!PORTS.length;
  $("ports-sum").textContent=PORTS.length?`${PORTS.length} release${PORTS.length==1?"":"s"} found. ${window.PORTS_NOTE||""}`:(window.PORTS_NOTE||"");
}
async function portsCopy(){
  $("ports-copy").disabled=true;$("ports-sum").textContent="Copying…";
  const r=await api("/api/ports/extract",{});
  $("ports-copy").disabled=false;
  if(r.error){$("ports-sum").textContent=r.error;return;}
  const n=(r.files||[]).filter(f=>f.state=="saved"||f.state=="linked").length,same=(r.files||[]).filter(f=>f.state=="already there").length,bad=(r.files||[]).filter(f=>f.state.startsWith("failed")).length;
  PORTS_OUT=r.output;$("ports-show").style.display="";
  $("ports-sum").textContent=`${n} file${n==1?"":"s"} copied${same?`, ${same} already there`:""}${bad?`, ${bad} failed`:""} → ${r.output}`;
}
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
    t = t.replace('<section id="v-extract">\n', '<section id="v-extract">\n' + CARD + PORTS_CARD, 1)
    t = t.replace("</body>", SCRIPT.replace("</script>", PORTS_SCRIPT + "</script>", 1) + "</body>", 1)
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


PORTS_STATE = {"found": []}


def ports_table() -> dict:
    """Every game family the table knows, with its releases and which of them were found (the latest
    search or scan, else what the last extraction saved), for the sidebar."""
    from . import ports
    from romextractor import app
    have = {f.release.title for f in ports.LAST_FOUND if f.release}
    dyn = {(f.release.family, f.release.title) for f in ports.LAST_FOUND if f.release and f.release.id.startswith("dos-")}
    if not have:
        try:
            out = os.path.abspath(os.path.expanduser(app.load_settings()["output"]))
            with open(os.path.join(out, ports.OUTPUT_FOLDER, "source-port-data.json"), encoding="utf-8") as fh:
                rows = [r for r in json.load(fh).get("files", []) if r.get("state") != "failed"]
            have = {r["release"] for r in rows}
            dyn = {(r["family"], r["release"]) for r in rows if r.get("family") in ("ScummVM", "DOSBox")}
        except (OSError, ValueError, KeyError):
            have = set()
    fams = {}
    for fam, title in sorted(dyn):          # ScummVM and DOSBox games are whatever the scan found
        f = fams.setdefault(fam, {"name": fam, "ports": ["ScummVM"] if fam == "ScummVM" else ["DOSBox", "DOSBox Staging", "DOSBox-X"],
                                  "releases": []})
        f["releases"].append({"title": title, "found": True, "files": 0, "unhashed": True})
    for f in fams.values():
        f["dynamic"] = True
    for r in ports.load_table():
        f = fams.setdefault(r.family, {"name": r.family, "ports": [], "releases": []})
        for p in r.ports:
            if p not in f["ports"]:
                f["ports"].append(p)
        f["releases"].append({"title": r.title, "found": r.title in have, "files": len(r.files),
                              "unhashed": bool(r.tree)})
    return {"families": sorted(fams.values(), key=lambda f: f["name"].lower())}


def ports_scan() -> dict:
    from . import ports
    folders = [g.path for g in installed_games(STORES[:3])]
    # games the user added by hand on the Extract page count too
    from romextractor import app
    folders += [p for p in app.load_settings().get("inputs", []) if os.path.isdir(p)]
    notes = []
    from . import dosgames
    PORTS_STATE["found"] = dosgames.scan_all(list(dict.fromkeys(folders)), log=notes.append)
    ports.LAST_FOUND[:] = PORTS_STATE["found"]
    return {"notes": [n for n in notes if "innoextract" in n], "found": [f.to_dict() for f in sorted(
        PORTS_STATE["found"], key=lambda f: (f.release.family if f.release else "~", f.release.title if f.release else f.unverified_name))]}


def ports_extract() -> dict:
    from romextractor import app
    from . import ports
    if not PORTS_STATE["found"]:
        return {"error": "Find game data first."}
    out = os.path.abspath(os.path.expanduser(app.load_settings()["output"]))
    try:
        return ports.extract(PORTS_STATE["found"], out, log=lambda m: None)
    except OSError as e:
        return {"error": "Can't save to %s: %s" % (out, e.strerror or e)}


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
            if path in ("/api/stores", "/api/ports", "/api/ports/table"):
                if not self._authed():
                    return self._send(403, {"error": "forbidden"})
                return self._send(200, store_state() if path == "/api/stores" else
                                  ports_scan() if path == "/api/ports" else ports_table())
            return super().do_GET()

        def do_POST(self):
            if self.path.split("?")[0] == "/api/ports/extract":
                if not self._authed():
                    return self._send(403, {"error": "forbidden"})
                n = int(self.headers.get("Content-Length", 0) or 0)
                self.rfile.read(n)
                return self._send(200, ports_extract())
            return super().do_POST()

    server.Handler = Handler
    server.__dict__["VERSION_LABEL"] = VERSION_LABEL
    return server.serve(port=port, open_browser=open_browser)
