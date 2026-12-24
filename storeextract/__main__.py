"""Command line:

  python3 -m storeextract                           # open the window
  python3 -m storeextract list                      # installed store games that hold ROMs
  python3 -m storeextract list --all                # every installed game found
  python3 -m storeextract extract [-o OUT]          # extract from every matched game
  python3 -m storeextract extract --game cowabunga  # only games whose title contains this
  python3 -m storeextract ports list                # WAD/GRP/PAK data that source ports can use
  python3 -m storeextract ports extract -o OUT      # copy it out, ready for GZDoom, EDuke32...
"""
from __future__ import annotations

import argparse
import os
import sys

from . import VERSION_LABEL
from .matching import match_games
from .stores import STORES, installed_games

DEFAULT_OUT = os.path.join(os.path.expanduser("~"), "StoreExtract Output")


def _add_scope(p):
    p.add_argument("--store", action="append", choices=STORES[:3],
                   help="limit to one store (repeatable). Default: Steam, Epic and GOG")
    p.add_argument("--library", action="append", default=[], metavar="DIR",
                   help="extra folder whose sub-folders are games (repeatable)")
    p.add_argument("--game", action="append", default=[], metavar="TEXT",
                   help="only games whose title contains TEXT (repeatable)")


def _select(a):
    stores = list(a.store or STORES[:3]) + (["folder"] if a.library else [])
    games = installed_games(stores, a.library)
    if a.game:
        games = [g for g in games if any(t.lower() in g.name.lower() for t in a.game)]
    return games


def cmd_list(a) -> int:
    games = _select(a)
    if not games:
        print("No installed games found. Add a folder with --library DIR.")
        return 0
    matches = match_games(games)
    by_path = {}
    for m in matches:
        by_path.setdefault(m.game.path, []).append(m)
    shown = 0
    for g in games:
        ms = by_path.get(g.path)
        if not ms and not a.all:
            continue
        shown += 1
        if ms:
            note = " / ".join("%s [%s]" % (m.collection.title, m.collection.status) for m in ms)
        else:
            note = "-"
        print("%-6s %-48s %s" % (g.store, g.name[:48], note))
        if a.paths:
            print("       " + g.path)
    print("\n%d of %d installed games hold ROMs RomExtract knows about." % (len(by_path), len(games)))
    return 0


def cmd_extract(a) -> int:
    from romextractor import app as _app
    from romextractor.app import load_settings
    run_scan = _app.run_scan
    games = _select(a)
    matches = match_games(games)
    todo, skipped = [], []
    for m in matches:
        (todo if m.extractable else skipped).append(m)
    for m in skipped:
        print("Skipping %s: %s" % (m.game.name, m.collection.how or "no ROM inside"))
    paths = list(dict.fromkeys(m.game.path for m in todo))
    if a.unmatched:
        known = {m.game.path for m in matches}
        paths += [g.path for g in games if g.path not in known]
    if not paths:
        print("Nothing to extract: no installed game matched a known ROM collection. See `list --all`.")
        return 0
    s = load_settings()
    s["inputs"] = paths
    s["store_expand"] = not a.unmatched
    s["output"] = a.output or DEFAULT_OUT
    s["dry_run"] = a.dry_run
    s["deep"] = a.deep
    s["unverified"] = not a.no_unverified
    s["library_games"] = "all"          # every folder given here was chosen on purpose
    s["dat_paths"] = list(s.get("dat_paths", [])) + a.dat
    s["key_files"] = list(s.get("key_files", [])) + a.keys
    print("Scanning %d game folder(s) → %s" % (len(paths), s["output"]))
    rep = run_scan(s, log=(lambda m: None) if a.quiet else print)
    for r in rep["results"]:
        print("%-10s %-38s %s" % (("Extracted" if r["extraction"] == "saved" else "Found") + " · " + r["label"],
                                  r["system_name"][:38], r["file"]))
    for c in rep["coverage"]:
        if c["active"] and c["total"]:
            print("Collection %s: %d/%d expected titles found" % (c["id"], c["found"], c["total"]))
    return 1 if rep.get("error") else 0


def _port_folders(a):
    folders = [g.path for g in _select(a)]
    folders += [os.path.abspath(os.path.expanduser(f)) for f in a.folder]
    return list(dict.fromkeys(folders))


def cmd_ports(a) -> int:
    from . import dosgames, ports
    folders = _port_folders(a)
    if not folders:
        print("No installed games found. Add a game folder with --folder DIR.")
        return 0
    found = dosgames.scan_all(folders, log=(lambda m: None) if a.quiet else print)
    if not found:
        print("No source-port game data found in %d folder(s)." % len(folders))
        return 0
    for f in sorted(found, key=lambda f: (f.release.family if f.release else "~", f.release.title if f.release else f.unverified_name)):
        d = f.to_dict()
        print("%-30s %-44s %-12s %s" % (d["family"][:30], d["title"][:44], d["found"], ", ".join(d["ports"][:4])))
        if a.paths:
            for p in d["files"]:
                print("    " + p)
    if a.cmd_ports == "extract":
        out = a.output or DEFAULT_OUT
        print("\nCopying to %s" % os.path.join(out, ports.OUTPUT_FOLDER))
        rep = ports.extract(found, out, dry_run=a.dry_run, log=(lambda m: None) if a.quiet else print)
        bad = [x for x in rep["files"] if x["state"].startswith("failed")]
        return 1 if bad else 0
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="storeextract", description=(
        "Find the games you've installed from Steam, Epic Games and GOG, and extract the retro ROMs "
        "that compilations such as Castlevania Anniversary Collection ship inside them. "
        "Read-only: it only reads your install folders and writes to the output folder."))
    ap.add_argument("--version", action="version", version="StoreExtract " + VERSION_LABEL)
    sub = ap.add_subparsers(dest="cmd")

    ls = sub.add_parser("list", help="show installed store games and which hold ROMs")
    _add_scope(ls)
    ls.add_argument("--all", action="store_true", help="also show games with no known ROMs")
    ls.add_argument("--paths", action="store_true", help="show install folders")
    ls.set_defaults(fn=cmd_list)

    ex = sub.add_parser("extract", help="scan the matched games and extract their ROMs")
    _add_scope(ex)
    ex.add_argument("-o", "--output", help="output folder (default: ~/StoreExtract Output)")
    ex.add_argument("--dry-run", action="store_true", help="identify only, write nothing")
    ex.add_argument("--deep", action="store_true", help="slower: hash-search headerless ROMs everywhere")
    ex.add_argument("--no-unverified", action="store_true", help="only save hash-verified ROMs")
    ex.add_argument("--unmatched", action="store_true",
                    help="also scan installed games no collection matches (slow; finds ROMs by header)")
    ex.add_argument("--dat", action="append", default=[], help="extra DAT file or folder")
    ex.add_argument("--keys", action="append", default=[], help="key file, where a collection needs one")
    ex.add_argument("-q", "--quiet", action="store_true")
    ex.set_defaults(fn=cmd_extract)

    pt = sub.add_parser("ports", help="find and copy game data for source ports (WAD, GRP, PAK...)")
    pts = pt.add_subparsers(dest="cmd_ports", required=True)
    for name, hlp in (("list", "show the port game data found in your installs"),
                      ("extract", "copy it to the output folder, ready for GZDoom, EDuke32, QuakeSpasm...")):
        q = pts.add_parser(name, help=hlp)
        _add_scope(q)
        q.add_argument("--folder", action="append", default=[], metavar="DIR", help="also search this folder (repeatable)")
        q.add_argument("--paths", action="store_true", help="show where each file is")
        q.add_argument("-q", "--quiet", action="store_true")
        if name == "extract":
            q.add_argument("-o", "--output", help="output folder (default: ~/StoreExtract Output)")
            q.add_argument("--dry-run", action="store_true", help="show what would be copied, write nothing")
        q.set_defaults(fn=cmd_ports)

    ui = sub.add_parser("ui", help="open the window (default)")
    ui.add_argument("--port", type=int, default=0)
    ui.add_argument("--no-browser", action="store_true")

    a = ap.parse_args(argv)
    from .config import configure
    configure()
    if a.cmd in (None, "ui"):
        from .ui import serve
        return serve(port=getattr(a, "port", 0), open_browser=not getattr(a, "no_browser", False))
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
