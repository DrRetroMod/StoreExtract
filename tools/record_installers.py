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
]


def parse(path):
    out = []
    for line in open(path, encoding="utf-8", errors="replace"):
        m = ENTRY.match(line)
        if m and m.group(3):
            out.append((re.findall(r'"([^"]*)"', m.group(1)), {"MD5": "md5", "SHA-1": "sha1"}[m.group(3)],
                        m.group(4).lower()))
    return out


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def main():
    listings = {a.split("=")[0]: parse(a.split("=", 1)[1]) for a in sys.argv[1:]}
    games = []
    for key, fam, ports, game, release, pats in SPECS:
        files, seen = [], set()
        for glob, strip, optional in pats:
            for names, hk, h in listings.get(key, []):
                for n in names:
                    if fnmatch.fnmatchcase(n.upper(), glob.upper()):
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
    with open(os.path.join(HERE, "recorded-releases.json"), "w", encoding="utf-8") as f:
        json.dump(games, f, indent=1)


if __name__ == "__main__":
    main()
