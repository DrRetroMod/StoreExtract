"""Game libraries laid out by ES-DE or LaunchBox.

ES-DE keeps one folder per system under ROMs/ (roms/gc, roms/switch, ...),
named with its short system names. LaunchBox keeps Games/<Platform name>/
(Games/Nintendo GameCube/...). Given the root of either, work out each folder's
system, keep the systems whose games can hold a collection (discs, digital
releases, a few cartridges such as Pokemon Stadium), and list the games in
them: each file or folder directly inside a system folder is one game.
"""
from __future__ import annotations

import os
import re
import unicodedata
from typing import Dict, List, Optional, Tuple

# system id -> (display name, can hold a collection, ES-DE names, LaunchBox names)
SYSTEMS: Dict[str, Tuple[str, bool, List[str], List[str]]] = {
    # Systems whose games can carry other games, BIOS files or boot ROMs.
    "gc": ("Nintendo GameCube", True, ["gc", "gamecube", "ngc"], ["Nintendo GameCube"]),
    "wii": ("Nintendo Wii", True, ["wii"], ["Nintendo Wii"]),
    "wiiu": ("Nintendo Wii U", True, ["wiiu"], ["Nintendo Wii U"]),
    "switch": ("Nintendo Switch", True, ["switch"], ["Nintendo Switch"]),
    "n64": ("Nintendo 64", True, ["n64"], ["Nintendo 64"]),
    "nds": ("Nintendo DS", True, ["nds"], ["Nintendo DS"]),
    "n3ds": ("Nintendo 3DS", True, ["n3ds", "3ds"], ["Nintendo 3DS"]),
    "gba": ("Game Boy Advance", True, ["gba"], ["Nintendo Game Boy Advance"]),
    "psx": ("PlayStation", True, ["psx", "ps1"], ["Sony Playstation"]),
    "ps2": ("PlayStation 2", True, ["ps2"], ["Sony Playstation 2"]),
    "ps3": ("PlayStation 3", True, ["ps3"], ["Sony Playstation 3"]),
    "ps4": ("PlayStation 4", True, ["ps4"], ["Sony Playstation 4"]),
    "psp": ("PlayStation Portable", True, ["psp"], ["Sony PSP", "Sony Playstation Portable"]),
    "psvita": ("PlayStation Vita", True, ["psvita", "vita"], ["Sony Playstation Vita"]),
    "xbox": ("Xbox", True, ["xbox"], ["Microsoft Xbox"]),
    "xbox360": ("Xbox 360", True, ["xbox360"], ["Microsoft Xbox 360"]),
    "xboxone": ("Xbox One", True, ["xboxone"], ["Microsoft Xbox One"]),
    "dreamcast": ("Dreamcast", True, ["dreamcast", "dc"], ["Sega Dreamcast"]),
    "saturn": ("Saturn", True, ["saturn"], ["Sega Saturn"]),
    "segacd": ("Mega-CD / Sega CD", True, ["segacd", "megacd"], ["Sega CD"]),
    "pc": ("PC", True, ["windows", "pc", "steam", "epic", "gog", "windows3x", "dos"],
           ["Windows", "MS-DOS", "Steam", "PC"]),
    # Cartridge systems: their games are the ROMs themselves.
    "nes": ("NES / Famicom", False, ["nes", "famicom", "fds"], ["Nintendo Entertainment System",
                                                                "Nintendo Famicom Disk System"]),
    "snes": ("SNES / Super Famicom", False, ["snes", "sfc", "snesna"], ["Super Nintendo Entertainment System"]),
    "gb": ("Game Boy", False, ["gb"], ["Nintendo Game Boy"]),
    "gbc": ("Game Boy Color", False, ["gbc"], ["Nintendo Game Boy Color"]),
    "md": ("Mega Drive / Genesis", False, ["genesis", "megadrive", "megadrivejp"], ["Sega Genesis", "Sega Mega Drive"]),
    "sms": ("Master System", False, ["mastersystem"], ["Sega Master System"]),
    "gg": ("Game Gear", False, ["gamegear"], ["Sega Game Gear"]),
    "32x": ("32X", False, ["sega32x"], ["Sega 32X"]),
    "pce": ("PC Engine", False, ["pcengine", "tg16"], ["NEC TurboGrafx-16", "NEC PC Engine"]),
    "ngp": ("Neo Geo Pocket", False, ["ngp", "ngpc"], ["SNK Neo Geo Pocket", "SNK Neo Geo Pocket Color"]),
    "a2600": ("Atari 2600", False, ["atari2600"], ["Atari 2600"]),
    "coleco": ("ColecoVision", False, ["colecovision"], ["ColecoVision", "Coleco ColecoVision"]),
    "intv": ("Intellivision", False, ["intellivision"], ["Mattel Intellivision"]),
    "a7800": ("Atari 7800", False, ["atari7800"], ["Atari 7800"]),
    "pokemini": ("Pokémon Mini", False, ["pokemini"], ["Nintendo Pokemon Mini"]),
    "vb": ("Virtual Boy", False, ["virtualboy"], ["Nintendo Virtual Boy"]),
    "supervision": ("Watara Supervision", False, ["supervision"], ["Watara Supervision"]),
    "arcade": ("Arcade", False, ["arcade", "mame", "fbneo", "neogeo"], ["Arcade", "SNK Neo Geo AES"]),
}


def _key(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).lower()
    return re.sub(r"[^a-z0-9]+", "", s)


_ESDE = {_key(n): sid for sid, v in SYSTEMS.items() for n in v[2]}
_LB = {_key(n): sid for sid, v in SYSTEMS.items() for n in v[3]}
# "Maker - System" folders, as No-Intro and Redump name their sets
# ("Nintendo - GameCube", "Sega - Mega Drive - Genesis") or with the maker
# repeated ("Nintendo - Nintendo GameCube", "Sony - Sony PlayStation 2").
_DAT = dict(_LB)
for _sid, _names in {
    "gc": ["GameCube"], "wiiu": ["Wii U"], "md": ["Mega Drive", "Genesis", "Mega Drive - Genesis"],
    "segacd": ["Mega-CD", "Mega CD", "Mega-CD - Sega CD"], "psx": ["PlayStation"], "ps2": ["PlayStation 2"],
    "ps3": ["PlayStation 3"], "ps4": ["PlayStation 4"], "psp": ["PlayStation Portable"],
    "psvita": ["PlayStation Vita"], "xbox": ["Xbox"], "xbox360": ["Xbox 360"], "xboxone": ["Xbox One"],
    "nes": ["Nintendo Entertainment System", "Famicom Disk System"], "snes": ["Super Nintendo Entertainment System"],
    "gb": ["Game Boy"], "gbc": ["Game Boy Color"], "gba": ["Game Boy Advance"], "n64": ["Nintendo 64"],
    "nds": ["Nintendo DS"], "n3ds": ["Nintendo 3DS"], "wii": ["Wii"], "switch": ["Switch"],
    "sms": ["Master System - Mark III", "Master System"], "gg": ["Game Gear"], "32x": ["32X"],
    "dreamcast": ["Dreamcast"], "saturn": ["Saturn"], "coleco": ["ColecoVision"], "intv": ["Intellivision"],
    "a2600": ["Atari 2600", "2600"], "a7800": ["Atari 7800", "7800"], "pokemini": ["Pokemon Mini"],
    "vb": ["Virtual Boy"], "supervision": ["Supervision"], "ngp": ["Neo Geo Pocket", "Neo Geo Pocket Color"],
    "pce": ["PC Engine - TurboGrafx-16", "PC Engine"], "pc": ["Windows", "IBM PC and Compatibles", "DOS"],
}.items():
    for _n in _names:
        _DAT[_key(_n)] = _sid


def _dat_system(folder: str) -> Optional[str]:
    """System of a 'Maker - System' folder name, or None."""
    parts = [p.strip() for p in folder.split(" - ")]
    maker = _key(parts[0]) if len(parts) > 1 else ""
    for i in range(len(parts)):
        rest = " - ".join(parts[i:])
        k = _key(rest)
        for cand in (k, k[len(maker):] if maker and k.startswith(maker) else None):
            if cand and cand in _DAT:
                return _DAT[cand]
    return None


def is_system(folder: str) -> bool:
    """Is this folder named after a system, rather than a game?"""
    k = _key(folder)
    return bool(_dat_system(folder)) or k in _LB or k in _ESDE


# Folders that hold metadata or media, not games.
_SKIP = {"media", "images", "videos", "manuals", "music", "downloaded_media", "gamelists", "themes",
         "bios", "system", "metadata", "data"}


def system_name(sid: str) -> str:
    return SYSTEMS.get(sid, (sid,))[0]


def detect(root: str) -> Optional[dict]:
    """{'kind': 'es-de'|'launchbox', 'root': games root, 'folders': [(path, folder name, system id)]}
    or None if root isn't an ES-DE or LaunchBox library."""
    root = os.path.expanduser(root)
    if not os.path.isdir(root):
        return None
    tries = [("launchbox", os.path.join(root, "Games"), _LB), ("es-de", os.path.join(root, "ROMs"), _ESDE),
             ("es-de", os.path.join(root, "roms"), _ESDE), ("no-intro", root, None),
             ("launchbox", root, _LB), ("es-de", root, _ESDE)]
    for kind, base, table in tries:
        if not os.path.isdir(base):
            continue
        try:
            names = sorted(n for n in os.listdir(base) if not n.startswith(".") and os.path.isdir(os.path.join(base, n)))
        except OSError:
            continue
        if table is None:
            # Maker - System names: need most folders in that style.
            if sum(1 for n in names if " - " in n) < 2:
                continue
            look = lambda n: _dat_system(n) or _LB.get(_key(n))
        else:
            look = lambda n, t=table: t.get(_key(n))
        folders = [(os.path.join(base, n), n, look(n)) for n in names if look(n)]
        # Two or more system folders make a library; a lone "gc" folder could be anything.
        if len(folders) >= 2 or (len(folders) == 1 and base != root):
            return {"kind": kind, "root": base, "folders": folders}
    return None


def games(folder: str) -> List[str]:
    """Each file or folder directly inside a system folder is one game.
    Media and metadata folders, and files such as gamelist.xml, are skipped.
    Cue/gdi/m3u sheets stand for their tracks, so the tracks aren't listed twice."""
    try:
        names = sorted(n for n in os.listdir(folder) if not n.startswith("."))
    except OSError:
        return []
    sheets = {os.path.splitext(n)[0].lower() for n in names if n.lower().endswith((".cue", ".gdi", ".m3u"))}
    out = []
    for n in names:
        p = os.path.join(folder, n)
        low = n.lower()
        if os.path.isdir(p):
            if low in _SKIP:
                continue
        elif low.endswith((".xml", ".txt", ".nfo", ".png", ".jpg", ".jpeg", ".mp4", ".pdf", ".db", ".ini",
                           ".cue", ".gdi", ".m3u", ".sav", ".srm", ".state")):
            continue
        elif low.endswith((".bin", ".img", ".raw")) and re.sub(r" \(track \d+\)$", "", os.path.splitext(low)[0]) in sheets \
                and not re.search(r"\(track \d+\)", low):
            pass                      # single-track bin: scan it (the sheet itself holds no data)
        out.append(p)
    return out


_PLATFORM_WORDS = [
    ("wii u", "wiiu"), ("wii", "wii"), ("gamecube", "gc"), ("switch", "switch"), ("nintendo 64", "n64"),
    ("3ds", "n3ds"), ("nintendo ds", "nds"), ("game boy advance", "gba"), ("gba", "gba"),
    ("ps2", "ps2"), ("playstation 2", "ps2"), ("ps3", "ps3"), ("ps4", "ps4"), ("psp", "psp"), ("vita", "psvita"),
    ("playstation", "psx"), ("ps1", "psx"), ("xbox 360", "xbox360"), ("xbox one", "xboxone"), ("xbox", "xbox"),
    ("dreamcast", "dreamcast"), ("saturn", "saturn"),
    ("pc", "pc"), ("steam", "pc"), ("gog", "pc"), ("epic", "pc"), ("battle.net", "pc"), ("web", "pc"),
    ("windows", "pc"), ("cd-rom", "pc"),
]


def platform_systems(platform: str) -> Optional[set]:
    """Systems a module's platform text covers; None means any ('Any', 'consoles')."""
    low = (platform or "").lower()
    if not low or "any" in low or "console" in low:
        return None
    out, rest = set(), low
    for word, sid in _PLATFORM_WORDS:
        if re.search(r"(^|[^a-z0-9])" + re.escape(word) + r"($|[^a-z0-9])", rest):
            out.add(sid)
            rest = rest.replace(word, " ")
    return out or None


def matches(name: str, colls, system: Optional[str] = None) -> List:
    """Collection modules a game's file name points to, on a system the module
    is released on: the module's own title, a keyword of two or more words
    ("dream collection"), or a disc ID ("gafe01") in the name."""
    nk = lambda t: _key(re.sub(r"\bthe\b", " ", t.lower()))      # "Legend of Zelda, The" = "The Legend of Zelda"
    k = nk(os.path.splitext(name)[0])
    hits = []
    for c in colls:
        if not getattr(c, "expected", None) and not getattr(c, "versions", None):
            continue                  # modules without a checklist (e.g. the BIOS list)
        allowed = platform_systems(getattr(c, "platform", ""))
        if system and allowed is not None and system not in allowed:
            continue
        title = re.split(r"\s[(:–—-]\s?|\s\(", c.title)[0]
        keys = [m for m in c.match if " " in m.strip() or re.fullmatch(r"[a-z0-9]{4}[a-z0-9]{2}", m) and
                re.search(r"\d", m)] + [title]
        if any(len(nk(m)) >= 6 and nk(m) in k for m in keys):
            hits.append(c)
    return hits


def plan(root: str, colls, every_game: bool = False, log=print) -> Optional[dict]:
    """What to scan in a library. Returns None if root isn't a library, else
    {'kind', 'root', 'inputs': [paths], 'games': [{path, system, collections}], 'skipped': [...]}."""
    lib = detect(root)
    if not lib:
        return None
    out = {"kind": lib["kind"], "root": lib["root"], "inputs": [], "games": [], "skipped": []}
    log("%s library: %s" % ({"launchbox": "LaunchBox", "es-de": "ES-DE", "no-intro": "Maker - System"}[lib["kind"]],
                             lib["root"]))
    for path, folder, sid in lib["folders"]:
        name, holds = SYSTEMS[sid][0], SYSTEMS[sid][1]
        found = games(path)
        if not holds:
            out["skipped"].append({"folder": folder, "system": sid, "games": len(found)})
            log("  %-28s %4d games · skipped (its games are ROMs themselves)" % (folder, len(found)))
            continue
        picked = 0
        for g in found:
            hit = matches(os.path.basename(g), colls, sid)
            if hit or every_game:
                out["inputs"].append(g)
                out["games"].append({"path": g, "name": os.path.basename(g), "system": sid,
                                     "system_name": name, "collections": [c.id for c in hit]})
                picked += 1
        log("  %-28s %4d games · %d to scan%s" % (folder, len(found), picked,
                                                     "" if every_game else " (matching a collection)"))
    return out
