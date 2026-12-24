#!/usr/bin/env python3
"""Build storeextract/data/ports.json: the official game data that source ports use
(IWADs, GRPs, PAKs...), with the hashes that identify each release.

Hashes come from two public databases, nothing is invented here:
  * libretro-database DATs (DOOM, Quake, Quake II, Quake III, Wolfenstein 3D):
    size, CRC32, MD5 and SHA-1 per file.
  * Raze's grpinfo.txt (Duke Nukem 3D, Blood, Shadow Warrior, Redneck Rampage,
    NAM/WWII GI, Powerslave...): size and CRC32 of the main file, and its
    companion files.

    python3 tools/make_ports.py            # download and rewrite the JSON
"""
from __future__ import annotations

import datetime
import json
import os
import re
import urllib.parse
import urllib.request

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "storeextract", "data", "ports.json")
LIBRETRO = "https://raw.githubusercontent.com/libretro/libretro-database/master/dat/%s.dat"
RAZE = "https://raw.githubusercontent.com/ZDoom/Raze/master/wadsrc/static/engine/grpinfo.txt"

DOOM_PORTS = ["GZDoom", "UZDoom", "DSDA-Doom", "Woof!", "Crispy Doom", "Chocolate Doom", "Nugget Doom", "Eternity Engine"]
BUILD_PORTS = ["EDuke32", "Raze"]
FAMILY = {
    "doom": ("Doom", DOOM_PORTS), "heretic": ("Heretic / Hexen", DOOM_PORTS),
    "hexen": ("Heretic / Hexen", DOOM_PORTS), "strife": ("Strife", ["GZDoom", "UZDoom", "Chocolate Strife", "Rogue Engine"]),
    "doom64": ("Doom 64", ["Doom64EX+", "GZDoom"]),
    "quake": ("Quake", ["QuakeSpasm", "vkQuake", "Ironwail", "QuakeSpasm-Spiked"]),
    "quake2": ("Quake II", ["Yamagi Quake II", "Q2PRO", "Q2REPRO"]),
    "quake3": ("Quake III Arena", ["ioquake3"]),
    "wolf": ("Wolfenstein 3D / Spear of Destiny", ["ECWolf", "Wolf4SDL"]),
    "duke": ("Duke Nukem 3D", BUILD_PORTS), "blood": ("Blood", ["NBlood", "Raze", "EDuke32"]),
    "sw": ("Shadow Warrior", ["Raze", "VoidSW (EDuke32)"]), "rr": ("Redneck Rampage", ["Raze", "Rednukem"]),
    "nam": ("NAM / WWII GI", ["Raze", "EDuke32", "Rednukem"]), "exhumed": ("Powerslave / Exhumed", ["Raze", "PCExhumed"]),
}
SKIP = re.compile(r"demo|shareware|alpha|beta|pocketpc|tapwave|xbox|xbla|playstation|classic complete|mac edition|"
                  r"press-release|wide area|retail store|compatible|buckethead|thorr|doom 64 ex|\(v0\.|unknown|korean|"
                  r"penthouse|mac user|macuser|proasm|0\.99", re.I)


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "StoreExtract-tools"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", "replace")


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def split_name(name):
    """'Doom II (Unity) (Update - September 3)' -> ('Doom II', 'Unity (Update - September 3)')."""
    game = re.split(r"\s+\(", name, 1)[0].strip()
    parts = re.findall(r"\(([^()]*)\)", name)
    rel = parts[0] + (" (%s)" % ", ".join(parts[1:]) if len(parts) > 1 else "") if parts else ""
    return game, rel


ROM = re.compile(r'rom \( name (?:"([^"]+)"|(.+?)) (?:size (\d+) )?crc ([0-9A-Fa-f]+)(?: md5 ([0-9A-Fa-f]+))?(?: sha1 ([0-9A-Fa-f]+))? \)')


def parse_dat(text):
    games = []
    for blk in re.split(r"\ngame \(\n", text)[1:]:
        m = re.search(r'name "([^"]+)"', blk)
        files = []
        for r in ROM.finditer(blk):
            f = {"name": r.group(1) or r.group(2)}
            if r.group(3):
                f["size"] = int(r.group(3))
            f["crc"] = r.group(4).lower().rjust(8, "0")
            if r.group(5):
                f["md5"] = r.group(5).lower()
            if r.group(6):
                f["sha1"] = r.group(6).lower()
            files.append(f)
        if m and files:
            games.append((m.group(1), files))
    return games


def from_dats():
    out = []
    spec = {"DOOM": None, "Quake": "quake", "Quake II": "quake2", "Quake III": "quake3", "Wolfenstein 3D": "wolf"}
    for dat, fam in spec.items():
        for name, files in parse_dat(get(LIBRETRO % urllib.parse.quote(dat))):
            if SKIP.search(name) or "Noah" in name:
                continue
            if dat == "DOOM":
                if not re.match(r"^(Doom|Final Doom|Heretic|Hexen|Strife|Master Levels|SIGIL|Doom - Legacy)", name):
                    continue
                if name.startswith("SIGIL") and not re.search(r"KEX|Unity", name):
                    continue
                low = name.lower()
                f = ("doom64" if "doom 64" in low else "heretic" if low.startswith("heretic") else
                     "hexen" if low.startswith("hexen") else "strife" if low.startswith("strife") else "doom")
            else:
                f = fam
            game, release = split_name(name)
            m = re.match(r"^(Wolfenstein 3D) (v[\d.]+)$", game)
            if m:
                game, release = m.group(1), m.group(2)
            seen_f = set()
            files = [x for x in files if not ((x["name"], x["crc"]) in seen_f or seen_f.add((x["name"], x["crc"])))]
            e = {"id": slug(name), "game": game, "release": release or "Original",
                        "family": FAMILY[f][0], "ports": FAMILY[f][1], "source": "libretro-database/" + dat,
                        "files": files}
            if f == "wolf":      # the DAT lists one data file; the rest sit beside it with the same extension
                ext = os.path.splitext(files[0]["name"])[1]
                if ext:
                    e["siblings"] = ["*" + ext]
            out.append(e)
    return out


def parse_grpinfo(text):
    text = re.sub(r"//[^\n]*", "", text)
    crcs = {}
    m = re.search(r"CRC\s*\{(.*?)\}", text, re.S)
    for k, v in re.findall(r"(\w+)\s+(0x[0-9A-Fa-f]+)", m.group(1)):
        crcs[k] = int(v, 16)
    out = []
    for blk in re.findall(r"grpinfo\s*\{(.*?)\n\}", text, re.S):
        d = {}
        for line in blk.splitlines():
            line = line.strip()
            if not line:
                continue
            k, _, v = line.partition(" ")
            d[k.lower()] = v.strip()
        name = d.get("name", "").strip('"')
        crc = d.get("crc", "")
        crc = crcs.get(crc, None) if not crc.lower().startswith("0x") else int(crc, 16)
        if not name or crc is None or not d.get("size", "").isdigit():
            continue
        comp = [x.strip().strip('"') for x in d.get("loadgrp", "").split(",") if x.strip()]
        out.append((name, int(d["size"]), crc, d.get("flags", ""), comp))
    return out


def from_raze():
    out, seen = [], {}
    for name, size, crc, flags, comp in parse_grpinfo(get(RAZE)):
        if SKIP.search(name):
            continue
        fl = flags.upper()
        fam = ("blood" if "BLOOD" in fl else "sw" if "SW" in fl else "rr" if "REDNECK" in fl or "RR" in fl else
               "nam" if "NAM" in fl or "WW2GI" in fl or "NAPALM" in fl else
               "exhumed" if "EXHUMED" in fl or "POWERSLAVE" in fl else "duke")
        game, release = split_name(name)
        release = release or "Original"
        f = {"name": None, "size": size, "crc": "%08x" % crc}
        key = (game, release)
        if key in seen:                 # another known build of the same release
            if f not in seen[key]["files"]:
                seen[key]["files"].append(f)
                seen[key]["match"] = "any"
            continue
        e = {"id": slug("%s %s" % (game, release)), "game": game, "release": release,
             "family": FAMILY[fam][0], "ports": FAMILY[fam][1], "source": "ZDoom/Raze grpinfo.txt", "files": [f]}
        if comp:
            e["companions"] = comp
        seen[key] = e
        out.append(e)
    return out


def main():
    games, by = [], {}
    for g in from_dats() + from_raze():
        k = (g["game"], g["release"])
        if k in by and by[k]["source"] == g["source"] and len(by[k]["files"]) == 1 == len(g["files"]):
            by[k]["files"] += g["files"]          # two known builds of one release
            by[k]["match"] = "any"
        elif k in by:
            g["release"] += " (%s)" % g["files"][0]["name"] if g["files"][0].get("name") else " (2)"
            by[(g["game"], g["release"])] = g
            games.append(g)
        else:
            by[k] = g
            games.append(g)
    ids = {}
    for g in games:
        g["id"] = slug(g["game"] + " " + g["release"])
    for g in games:                      # ids must be unique
        n = ids.get(g["id"], 0)
        ids[g["id"]] = n + 1
        if n:
            g["id"] += "-%d" % (n + 1)
    data = {"generated": datetime.date.today().isoformat(),
            "sources": ["libretro-database (DOOM, Quake, Quake II, Quake III, Wolfenstein 3D)",
                        "ZDoom/Raze grpinfo.txt"],
            "games": games}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
        f.write("\n")
    fam = {}
    for g in games:
        fam[g["family"]] = fam.get(g["family"], 0) + 1
    print("%d releases:" % len(games), fam)


if __name__ == "__main__":
    main()
