"""Find the games installed through PC game stores.

Read-only: this only looks at the launchers' own manifest files and at folders
you name. Nothing is logged in to, downloaded or modified.

Supported: Steam (all library folders), Epic Games Store, GOG (Galaxy and
offline installers' ``goggame-*.info`` files) and any folder you add yourself.
"""
from __future__ import annotations

import glob
import json
import os
import re
import sys
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional

STORES = ("steam", "epic", "gog", "folder")


@dataclass
class InstalledGame:
    store: str          # steam | epic | gog | folder
    name: str           # title as the store shows it
    path: str           # install folder
    store_id: str = ""  # Steam appid, Epic AppName, GOG gameId

    def to_dict(self):
        return {"store": self.store, "name": self.name, "path": self.path, "id": self.store_id}


# ----------------------------------------------------------------- VDF ---
_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|([{}])')


def parse_vdf(text: str) -> dict:
    """Valve's KeyValues text format (libraryfolders.vdf, appmanifest_*.acf)."""
    root: dict = {}
    stack = [root]
    key: Optional[str] = None
    for m in _TOKEN.finditer(text):
        s, brace = m.group(1), m.group(2)
        if brace == "{":
            child: dict = {}
            if key is not None:
                stack[-1][key] = child
            stack.append(child)
            key = None
        elif brace == "}":
            if len(stack) > 1:
                stack.pop()
            key = None
        elif key is None:
            key = s.replace("\\\\", "\\")
        else:
            stack[-1][key] = s.replace("\\\\", "\\")
            key = None
    return root


def _read(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def _ci_get(d: dict, key: str, default=None):
    for k, v in d.items():
        if k.lower() == key.lower():
            return v
    return default


# --------------------------------------------------------------- Steam ---
def steam_roots() -> List[str]:
    home = os.path.expanduser("~")
    c = [os.path.join(home, "Library/Application Support/Steam"),
         os.path.join(home, ".steam/steam"), os.path.join(home, ".steam/root"),
         os.path.join(home, ".local/share/Steam"),
         os.path.join(home, ".var/app/com.valvesoftware.Steam/.local/share/Steam")]
    for var in ("PROGRAMFILES(X86)", "PROGRAMFILES", "PROGRAMW6432"):
        if os.environ.get(var):
            c.append(os.path.join(os.environ[var], "Steam"))
    c += ["C:\\Program Files (x86)\\Steam", "C:\\Program Files\\Steam"]
    return [p for p in dict.fromkeys(c) if os.path.isdir(os.path.join(p, "steamapps"))]


def steam_libraries(roots: Optional[Iterable[str]] = None) -> List[str]:
    """Every folder that holds a ``steamapps`` directory, on any drive."""
    libs: List[str] = []
    for root in roots if roots is not None else steam_roots():
        libs.append(root)
        vdf = os.path.join(root, "steamapps", "libraryfolders.vdf")
        try:
            data = parse_vdf(_read(vdf))
        except OSError:
            continue
        folders = _ci_get(data, "libraryfolders", data)
        for k, v in folders.items():
            p = v.get("path") if isinstance(v, dict) else (v if k.isdigit() else None)
            if p:
                libs.append(p)
    return [p for p in dict.fromkeys(os.path.normpath(p) for p in libs)
            if os.path.isdir(os.path.join(p, "steamapps"))]


def steam_games(roots: Optional[Iterable[str]] = None) -> List[InstalledGame]:
    out: List[InstalledGame] = []
    for lib in steam_libraries(roots):
        apps = os.path.join(lib, "steamapps")
        for mf in sorted(glob.glob(os.path.join(apps, "appmanifest_*.acf"))):
            try:
                st = _ci_get(parse_vdf(_read(mf)), "AppState", {})
            except OSError:
                continue
            name, inst = st.get("name"), st.get("installdir")
            path = os.path.join(apps, "common", inst) if inst else ""
            if name and path and os.path.isdir(path):
                out.append(InstalledGame("steam", name, path, str(st.get("appid", ""))))
    return out


# ---------------------------------------------------------------- Epic ---
def epic_manifest_dirs() -> List[str]:
    home = os.path.expanduser("~")
    c = [os.path.join(home, "Library/Application Support/Epic/EpicGamesLauncher/Data/Manifests")]
    if os.environ.get("PROGRAMDATA"):
        c.append(os.path.join(os.environ["PROGRAMDATA"], "Epic/EpicGamesLauncher/Data/Manifests"))
    c.append("C:\\ProgramData\\Epic\\EpicGamesLauncher\\Data\\Manifests")
    return [p for p in dict.fromkeys(c) if os.path.isdir(p)]


def epic_games(manifest_dirs: Optional[Iterable[str]] = None) -> List[InstalledGame]:
    out: List[InstalledGame] = []
    for d in manifest_dirs if manifest_dirs is not None else epic_manifest_dirs():
        for item in sorted(glob.glob(os.path.join(d, "*.item"))):
            try:
                m = json.loads(_read(item))
            except (OSError, ValueError):
                continue
            name = m.get("DisplayName") or m.get("AppName")
            path = m.get("InstallLocation")
            if name and path and os.path.isdir(path):
                out.append(InstalledGame("epic", name, path, str(m.get("AppName", ""))))
    return out


# ----------------------------------------------------------------- GOG ---
def gog_dirs() -> List[str]:
    home = os.path.expanduser("~")
    c = [os.path.join(home, "GOG Games"), os.path.join(home, "Games/GOG"),
         "/Users/Shared/GOG.com/Galaxy/Applications", "/Applications",
         "C:\\GOG Games", "C:\\Program Files (x86)\\GOG Galaxy\\Games",
         "C:\\Program Files (x86)\\GOG.com"]
    return [p for p in dict.fromkeys(c) if os.path.isdir(p)]


def _gog_info(folder: str) -> Optional[InstalledGame]:
    for info in glob.glob(os.path.join(folder, "goggame-*.info")) + \
            glob.glob(os.path.join(folder, "Contents/Resources/game/goggame-*.info")):
        try:
            m = json.loads(_read(info))
        except (OSError, ValueError):
            continue
        if m.get("name") and (m.get("rootGameId") in (None, m.get("gameId"))):
            return InstalledGame("gog", m["name"], os.path.dirname(info) if "Resources" in info else folder,
                                 str(m.get("gameId", "")))
    return None


def gog_games(dirs: Optional[Iterable[str]] = None) -> List[InstalledGame]:
    out: List[InstalledGame] = []
    for d in dirs if dirs is not None else gog_dirs():
        try:
            kids = sorted(os.listdir(d))
        except OSError:
            continue
        for k in kids:
            p = os.path.join(d, k)
            if os.path.isdir(p):
                g = _gog_info(p)
                if g:
                    out.append(g)
    return out


# -------------------------------------------------------- user folders ---
def _subdirs(f: str) -> List[str]:
    try:
        return sorted(k for k in os.listdir(f) if os.path.isdir(os.path.join(f, k)) and not k.startswith("."))
    except OSError:
        return []


def folder_games(folders: Iterable[str], _depth: int = 0) -> List[InstalledGame]:
    """Games in folders you name. A Steam library (a folder with ``steamapps``) is read through its
    manifests; the parent of one (say ``PC Games`` holding ``Steam``, ``Epic Games`` and a GOG folder)
    is looked through one level down; any other folder's sub-folders are games. A game folder
    with a ``goggame-*.info`` is named by it."""
    out: List[InstalledGame] = []
    for f in folders:
        f = os.path.abspath(os.path.expanduser(f))
        if not os.path.isdir(f):
            continue
        if os.path.isdir(os.path.join(f, "steamapps")):
            out += steam_games([f])
            continue
        kids = _subdirs(f)
        # A parent of libraries: Steam / Epic Games / GOG ... on an external drive
        nested = [k for k in kids if os.path.isdir(os.path.join(f, k, "steamapps"))
                  or re.match(r"(?i)(epic|gog|amazon|steam)", k)]
        if _depth == 0 and nested and len(nested) >= len(kids) // 2:
            out += folder_games([os.path.join(f, k) for k in kids if k in nested] +
                                [os.path.join(f, k) for k in kids if k not in nested], 1)
            continue
        store = ("epic" if re.match(r"(?i)epic", os.path.basename(f)) else
                 "gog" if re.match(r"(?i)gog", os.path.basename(f)) else "folder")
        if os.path.basename(f).lower().startswith("amazon") and "Library" in kids:   # Amazon Games keeps installs in Library/
            out += folder_games([os.path.join(f, "Library")], 1)
            continue
        for k in kids:
            if k == "Library" and not [x for x in os.listdir(os.path.join(f, k)) if not x.startswith(".")]:
                continue
            out.append(_gog_info(os.path.join(f, k)) or InstalledGame(store, k, os.path.join(f, k)))
    return out


# --------------------------------------------------------------- all ---
def installed_games(stores: Optional[Iterable[str]] = None, extra_folders: Iterable[str] = ()) -> List[InstalledGame]:
    want = set(stores or STORES)
    games: List[InstalledGame] = []
    if "steam" in want:
        games += steam_games()
    if "epic" in want:
        games += epic_games()
    if "gog" in want:
        games += gog_games()
    if "folder" in want:
        games += folder_games(extra_folders)
    seen: Dict[str, InstalledGame] = {}
    for g in games:
        seen.setdefault(os.path.realpath(g.path), g)
    return sorted(seen.values(), key=lambda g: (g.store, g.name.lower()))


if __name__ == "__main__":      # python3 -m storeextract.stores
    for g in installed_games():
        print("%-6s %-50s %s" % (g.store, g.name[:50], g.path), file=sys.stdout)
