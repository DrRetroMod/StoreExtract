"""Command line:

  python3 -m romextractor                     # open the desktop UI
  python3 -m romextractor scan INPUT… -o OUT  # scan and extract
  python3 -m romextractor collections         # list collection modules
"""
from __future__ import annotations

import argparse
import sys

from . import VERSION_LABEL
from .app import load_settings, run_scan


def main(argv=None):
    ap = argparse.ArgumentParser(prog="romextractor", description="Find and extract ROMs from game collections, disc images, archives and save states.")
    ap.add_argument("--version", action="version", version="RomExtract " + VERSION_LABEL)
    sub = ap.add_subparsers(dest="cmd")

    sc = sub.add_parser("scan", help="scan files/folders and extract verified ROMs")
    sc.add_argument("inputs", nargs="+")
    sc.add_argument("-o", "--output", help="output folder (default: from settings)")
    sc.add_argument("--dry-run", action="store_true", help="identify only, write nothing")
    sc.add_argument("--deep", action="store_true", help="slower: hash-search headerless ROMs everywhere")
    sc.add_argument("--no-unverified", action="store_true", help="only save hash-verified ROMs")
    sc.add_argument("--all-games", action="store_true",
                    help="in an ES-DE / LaunchBox / 'Maker - System' library, scan every game on systems that "
                         "can hold collections, not only the ones whose name matches a collection")
    sc.add_argument("--as-found", action="store_true",
                    help="change nothing: no header fixes, padding, BIOS restores or reconstructions")
    sc.add_argument("--no-header-fix", action="store_true", help="keep NES headers as found")
    sc.add_argument("--no-padding", action="store_true", help="keep trimmed ROMs at their stored size")
    sc.add_argument("--no-sound-rebuild", action="store_true",
                    help="keep SNES Virtual Console games without their sound samples, as found")
    sc.add_argument("--no-bios", action="store_true", help="don't save BIOS files and boot ROMs")
    sc.add_argument("--restore-bios", action="store_true",
                    help="put back BIOS bytes a collection changed (off by default)")
    sc.add_argument("--derive-bios", action="store_true",
                    help="also make BIOS files derived by a known edit, e.g. DMG from Pocket (off by default)")
    sc.add_argument("--no-undo-edits", action="store_true",
                    help="keep game bytes a collection is known to have changed")
    sc.add_argument("--no-reorder", action="store_true",
                    help="keep byte-swapped and interleaved ROMs in the order they were found in")
    sc.add_argument("--no-reconstruct", action="store_true",
                    help="don't build extra files (lock-on combinations, disk conversions)")
    sc.add_argument("--no-as-found-copies", action="store_true",
                    help="don't also save the original bytes of changed ROMs (_As Found)")
    sc.add_argument("--dat", action="append", default=[], help="extra DAT file or folder (repeatable)")
    sc.add_argument("--keys", action="append", default=[], help="key file: prod.keys, title.keys, keys.txt, otp.bin")
    sc.add_argument("--bios-dir", action="append", default=[],
                    help="folder of BIOS files you own, to find embedded copies (repeatable)")
    sc.add_argument("--no-retroarch", action="store_true", help="don't use RetroArch's databases")
    sc.add_argument("--pie-key", help="custom assets.pie key, hex")
    sc.add_argument("-q", "--quiet", action="store_true")

    sub.add_parser("dats", help="download or update the daily No-Intro and Redump DATs")
    mt = sub.add_parser("match", help="make already saved ROMs match No-Intro/Redump, as extra files")
    mt.add_argument("output", nargs="?", help="output folder of an earlier scan (default: the one in settings)")
    mt.add_argument("--apply", action="store_true", help="save the matching versions (without it, only list them)")
    mt.add_argument("--bios", action="store_true", help="with --apply: BIOS restores too")
    sub.add_parser("collections", help="list collection modules")
    ui = sub.add_parser("ui", help="open the desktop UI (default)")
    ui.add_argument("--port", type=int, default=0)
    ui.add_argument("--no-browser", action="store_true")

    a = ap.parse_args(argv)
    if a.cmd == "dats":
        from .app import daily_dats
        from .dats import DatError
        try:
            changed = daily_dats().update(log=lambda m: print(m) if m else None)
        except DatError as e:
            print(e, file=sys.stderr)
            return 1
        print("Updated: " + ", ".join(changed) if changed else "Already up to date")
        return 0
    if a.cmd == "scan":
        s = load_settings()
        s["inputs"] = a.inputs
        if a.output:
            s["output"] = a.output
        s["dry_run"] = a.dry_run
        s["deep"] = a.deep
        s["unverified"] = not a.no_unverified
        s["library_games"] = "all" if a.all_games else "matched"
        for key, off in (("fix_headers", a.no_header_fix), ("fix_padding", a.no_padding),
                         ("fix_edits", a.no_undo_edits), ("reconstruct", a.no_reconstruct),
                         ("fix_sound", a.no_sound_rebuild), ("fix_order", a.no_reorder)):
            if off or a.as_found:
                s[key] = False
        s["fix_bios"] = bool(a.restore_bios and not a.as_found)
        s["save_bios"] = not a.no_bios
        s["derive_bios"] = bool(a.derive_bios and not a.as_found)
        if a.no_as_found_copies:
            s["keep_as_found"] = False
        s["dat_paths"] = list(s.get("dat_paths", [])) + a.dat
        s["key_files"] = list(s.get("key_files", [])) + a.keys
        s["bios_dirs"] = list(s.get("bios_dirs", [])) + a.bios_dir
        if a.no_retroarch:
            s["use_retroarch"] = False
        if a.pie_key:
            s["pie_key"] = a.pie_key
        log = (lambda m: None) if a.quiet else print
        rep = run_scan(s, log=log)
        for r in rep["results"]:
            print("%-10s %-38s %s" % (("Extracted" if r["extraction"] == "saved" else "Found") + " · " + r["label"], r["system_name"][:38], r["file"]))
        for g in rep.get("library", []):
            cs = "; ".join("%s %d/%d" % (c["title"], c["found"], c["total"]) for c in g["collections"]) or "no collection"
            print("Game %-60s %-12s %3d ROMs, %d BIOS · %s" % (g["game"][:60], g["system"], g["roms"], g["bios"], cs))
        for c in rep["coverage"]:
            if c["active"] and c["total"]:
                print("Collection %s%s: %d/%d expected titles found%s" % (
                    c["id"], (" [%s]" % c["release"]) if c.get("release") else "", c["found"], c["total"],
                    (" — " + c["note"]) if c.get("note") else ""))
        return 1 if rep.get("error") else 0
    if a.cmd == "match":
        from .app import rework_saved
        s = load_settings()
        s["output"] = a.output or s["output"]
        r = rework_saved(s)
        if a.apply:
            todo = [i["path"] for i in r["items"] if i["state"] == "fix" and (a.bios or i["kind"] != "bios")]
            r = rework_saved(s, todo, log=print)
        for i in r["items"]:
            print("%-5s %s%s" % ({"fix": "can", "done": "done", "none": "-"}[i["state"]], i["file"],
                                 " → " + i["name"] if i.get("name") else ""))
            for c in i.get("changes", []) if i["state"] == "fix" else []:
                print("        " + c)
        for e in r["errors"]:
            print(e, file=sys.stderr)
        return 1 if r["errors"] else 0
    if a.cmd == "collections":
        from .modules import load_collections
        for c in load_collections():
            print("%-32s %-12s %-46s %d titles" % (c.id, c.status, c.platform[:46], len(c.expected)))
        return 0
    from .ui.server import serve
    return serve(port=getattr(a, "port", 0), open_browser=not getattr(a, "no_browser", False))


if __name__ == "__main__":
    sys.exit(main())
