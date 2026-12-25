#!/usr/bin/env python3
"""Records table entries from GOG installers' own file lists (hashes included), for games no
public database lists: Tomb Raider I-III Remastered (OpenLara) and Undertale (data.win).

    innoextract -l --list-checksums --color=0 setup_x.exe > x.txt
    python3 tools/record_installers.py tr=x.txt ut=y.txt

Writes tools/recorded-releases.json, which make_ports.py merges. The entries say where they
were recorded from; they are not from a public database."""
import fnmatch
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ENTRY = re.compile(r'^\s*-\s+((?:"[^"]*"(?:\s*\[[^\]]*\])?(?:,\s*)?)+)\s*\(([^)]*)\)\s*(?:(MD5|SHA-1)\s+([0-9a-fA-F]+))?')

# (listing key, family, ports, game, release, [(glob, strip prefix, optional)])
SPECS = [
    ("tr", "Tomb Raider", ["OpenLara"], "Tomb Raider I", "Remastered (GOG 1.1.2a)",
     [("1/DATA/*.PHD", "1/", False), ("1/SFX/MAIN.SFX", "1/", False), ("1/TRACKS/*.OGG", "1/", True)]),
    ("tr", "Tomb Raider", ["OpenLara"], "Tomb Raider II", "Remastered (GOG 1.1.2a)",
     [("2/DATA/*.TR2", "2/", False), ("2/SFX/MAIN.SFX", "2/", False), ("2/TRACKS/*.OGG", "2/", True)]),
    ("tr", "Tomb Raider", ["OpenLara"], "Tomb Raider III", "Remastered (GOG 1.1.2a)",
     [("3/DATA/*.TR2", "3/", False), ("3/CUTS/*.TR2", "3/", False), ("3/SFX/MAIN.SFX", "3/", False),
      ("3/TRACKS/*.OGG", "3/", True)]),
    ("ut", "Undertale", ["Butterscotch", "UndertaleNDS"], "Undertale", "1.08 (GOG)",
     [("app/data.win", "app/", False)]),
    # (required globs first, then optional ones: a glob with no "/" matches only the installer's top folder)
    ("mw", "The Elder Scrolls", ["OpenMW"], "Morrowind", "GOTY (GOG)",
     [("Data Files/*.esm", "", False), ("Data Files/*.bsa", "", False), ("Data Files/Music/*", "", True),
      ("Data Files/Video/*", "", True), ("Data Files/Splash/*", "", True), ("Data Files/Fonts/*", "", True)]),
    ("arena", "The Elder Scrolls", ["OpenTESArena"], "The Elder Scrolls: Arena", "GOG 1.07",
     [("GLOBAL.BSA", "", False), ("*", "", True)]),
    ("dag", "The Elder Scrolls", ["Daggerfall Unity"], "The Elder Scrolls II: Daggerfall", "GOG 1.07",
     [("arena2/*.BSA", "", False), ("arena2/*", "", True)]),
    ("fo1", "Fallout", ["Fallout CE"], "Fallout", "GOG 1.2",
     [("MASTER.DAT", "", False), ("CRITTER.DAT", "", False), ("DATA/*", "", True)]),
    ("fo2", "Fallout", ["Fallout 2 CE"], "Fallout 2", "GOG 1.02",
     [("master.dat", "", False), ("critter.dat", "", False), ("patch000.dat", "", False),
      ("data/*", "", True)]),
    ("jk", "Jedi Knight", ["OpenJKDF2"], "Star Wars Jedi Knight: Dark Forces II", "GOG 1.01",
     [("app/Episode/JK1.GOB", "app/", False), ("app/Resource/Res1hi.gob", "app/", False),
      ("app/Resource/Res2.gob", "app/", False), ("app/Episode/*", "app/", True),
      ("app/Resource/*", "app/", True), ("app/MUSIC/*", "app/", True)]),
    ("mots", "Jedi Knight", ["OpenJKDF2"], "Star Wars Jedi Knight: Mysteries of the Sith", "GOG 1.0",
     [("app/Episode/JKM.GOO", "app/", False), ("app/Resource/JKMRES.GOO", "app/", False),
      ("app/Episode/*", "app/", True), ("app/Resource/*", "app/", True), ("app/MUSIC/*", "app/", True)]),
    ("d3", "Doom 3", ["dhewm3"], "Doom 3", "GOG 1.3.1",
     [("base/pak00*.pk4", "", False), ("base/*", "", True), ("d3xp/*", "", True)]),
    ("bfg", "Doom 3", ["RBDoom3BFG"], "Doom 3: BFG Edition", "GOG 1.14",
     [("base/_common.resources", "", False), ("base/_ordered.resources", "", False),
      ("base/_sound_pc.resources", "", False), ("base/*", "", True)]),
]
SKIP = (".pdf", ".exe", ".ico", ".dll", ".cmd", ".bat", ".conf", ".cnt", ".hlp")


def parse(path):
    out = []
    for line in open(path, encoding="utf-8", errors="replace"):
        m = ENTRY.match(line)
        if m and m.group(3):
            tags = re.findall(r'\[([^\]]*)\]', m.group(1))
            if any(t != "en-US" for t in tags):
                continue
            out.append((re.findall(r'"([^"]*)"', m.group(1)), {"MD5": "md5", "SHA-1": "sha1"}[m.group(3)],
                        m.group(4).lower()))
    return out


def glob_ok(glob, name):
    if "/" not in glob and "/" in name:
        return False
    return fnmatch.fnmatchcase(name.upper(), glob.upper())


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def main():
    listings = {a.split("=")[0]: parse(a.split("=", 1)[1]) for a in sys.argv[1:]}
    out_path = os.path.join(HERE, "recorded-releases.json")
    old = json.load(open(out_path, encoding="utf-8")) if os.path.exists(out_path) else []
    games = []
    for key, fam, ports, game, release, pats in SPECS:
        if key not in listings:
            continue
        files, seen = [], set()
        for glob, strip, optional in pats:
            for names, hk, h in listings.get(key, []):
                for n in names:
                    if glob_ok(glob, n) and not (optional and n.lower().endswith(SKIP)):
                        dest = n[len(strip):]
                        if (dest, h) in seen:
                            continue
                        seen.add((dest, h))
                        f = {"name": os.path.basename(n), "dest": dest, hk: h}
                        if optional:
                            f["optional"] = True
                        files.append(f)
        if not files:
            raise SystemExit("nothing matched for %s %s: is the listing right?" % (game, release))
        games.append({"id": slug(game + " " + release), "game": game, "release": release, "family": fam,
                      "ports": ports, "source": "recorded from the GOG installer's own file list; "
                      "not in a public database", "files": files})
        print(game, release, len(files), "files")
    new = {g["id"] for g in games}
    games = [g for g in old if g["id"] not in new] + games
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(games, f, indent=1)


if __name__ == "__main__":
    main()
