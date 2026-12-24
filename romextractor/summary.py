"""The plain-English log saved in the output folder after each scan.

What was scanned, what was saved, and everything a reader should know about
it: what was changed, which originals were kept, what isn't verified, what went
wrong. The technical log (app.ScanLog) and extraction-report.json have the rest.
"""
from __future__ import annotations

from .checklist import assessment

import os
import re
import time
from typing import List

LATEST = "RomExtract Log.txt"
FOLDER = "Logs"
EXTRA = ("Converted:", "Rebuilt:", "Derived")       # extra files: nothing was changed in the ROM itself
OPTIONS = (
    ("unverified", "ROMs that don't match a known dump were not saved"),
    ("save_bios", "BIOS files and boot ROMs were not saved"),
    ("keep_as_found", "Original copies of changed ROMs were not kept"),
    ("fix_headers", "NES headers were not corrected"),
    ("fix_padding", "Trimmed ROMs were not padded back to full size"),
    ("fix_sound", "SNES sound was not put back"),
    ("fix_order", "ROMs stored in another byte order were not reordered"),
    ("fix_edits", "Known collection edits were not undone"),
    ("fix_bios", "BIOS files edited by a collection were not restored"),
    ("reconstruct", "Lock-on combinations and converted copies were not made"),
)


def hide_home(text: str) -> str:
    """The home folder as ~, so a shared log doesn't give away the user name."""
    home = os.path.expanduser("~")
    return re.sub(re.escape(home) + r"(?=/|$|[^\w.-])", "~", text) if len(home) > 1 else text


def _count(n: int, one: str, many: str = "") -> str:
    return "%s %s" % (format(n, ","), one if n == 1 else many or one + "s")


def _took(s: float) -> str:
    s = int(round(s))
    h, m, s = s // 3600, s // 60 % 60, s % 60
    return " ".join(p for p in (h and "%d h" % h, m and "%d min" % m, (s or not (h or m)) and "%d s" % s) if p)


def _games(sources: List[str]) -> str:
    """The files these came from, without the path inside each one."""
    return ", ".join(dict.fromkeys(s.split(" › ")[0] for s in sources))


def text(report: dict, settings: dict, version: str, when: float) -> str:
    out, rows, counts = report["output"], report["results"], report["counts"]
    saved = [r for r in rows if r.get("path")]
    lines: List[str] = []
    add = lines.append
    rel = lambda p: os.path.relpath(p, out)

    def section(title):
        lines.extend(["", "", title, "-" * len(title)])

    t = time.localtime(when)
    add("RomExtract log")
    add("%d %s, %s" % (t.tm_mday, time.strftime("%B %Y", t), time.strftime("%H:%M:%S", t)))
    add("")
    if report.get("error"):
        add("Stopped because of a problem: %s" % report["error"])
    elif report.get("cancelled"):
        add("Stopped early: %d of %s finished." % (report["inputs_done"], _count(report["inputs_total"], "game")))
    else:
        add("Finished in %s." % _took(report.get("elapsed", 0)))
    add("")
    add("%s found:" % _count(len(rows), "file"))
    from .checklist import totals
    verification = totals(rows)
    add("  %s with known differences" % verification["differences"])
    add("  %s verified (an exact match with a known dump)" % format(verification["verified"], ","))
    add("  %s BIOS or boot ROM" % format(counts["bios"], ","))
    add("  %s not verified" % format(verification["unverified"], ","))
    add("%s in the output folder: %s" % (format(len(saved), ","), out))

    section("What was scanned")
    for p in settings.get("inputs", []):
        add("  %s" % p)
    for g in report.get("library") or []:
        add("    %s: %s" % (g["game"], _count(g["roms"], "file") if g["roms"] else "nothing found"))
    for d in report.get("discs") or []:
        add("  Disc check, %s: %s" % (d["input"], "exact match in Redump (%s)" % d["name"] if d["name"] else
                                      "no exact match in Redump, so it may be modified, trimmed or undocumented"))

    for name in (report.get("parents") or {}).values():
        add("  %s is a ROM itself. It wasn't copied; only what's inside it is saved." % name)

    media = (report.get("media") or {}).values()
    if media:
        add("  %d video and music files inside games weren't searched (a deep scan searches them too)."
            % sum(n for n, _ in media))

    section("What was saved")
    folder = None
    for r in sorted(saved, key=lambda r: rel(r["path"]).lower()):
        d, name = os.path.split(rel(r["path"]))
        if d != folder:
            if folder is not None:
                add("")
            add("  %s" % d)
            folder = d
        add("    %s" % name)
        state = assessment(r)
        add("      %s%s" % (state["label"], " — " + state["reference"] if state["reference"] else ""))
        for limitation in state["limitations"]:
            add("      " + limitation)
        add("      from %s" % _games(r["sources"]))
    if not saved:
        add("  Nothing.")

    def changed(title, source, changes, original, lost):
        add("  %s" % title)
        if source:
            add("    from %s" % source)
        for c in changes:
            add("    - %s" % c)
        if original:
            add("    Original kept: %s" % rel(original))
        elif lost:
            add("    The original was not kept (as-found copies are off).")

    section("What was changed")
    n = len(lines)
    for r in saved:
        kept = [a for a in [r.get("as_found")] + (r.get("also_as_found") or []) if a]
        for a in kept:
            changed(r["name"], _games(a["sources"]), a["changes"], a["path"], False)
        own = [c for c in r["changes"] if not c.startswith("Kept as found")]
        if own and not kept:
            changed(r["name"], "", own, None, any(not c.startswith(EXTRA) for c in own))
    if len(lines) == n:
        add("  Nothing. Every file is exactly as it was found.")

    loose = [r for r in saved if r["status"] == "unverified"]
    if loose:
        section("Not verified")
        add("  These don't exactly match a known dump. They may be hacks, prototypes,")
        add("  versions edited for the collection, or not documented yet.")
        for r in loose:
            add("  %s" % rel(r["path"]))
            for c in r["changes"]:
                if c.startswith("Kept as found"):
                    add("    - %s" % c)

    problems = list(report.get("problems") or []) + list(report.get("warnings") or [])
    missed = [r["name"] for r in rows if not r.get("path")]
    if problems or missed:
        section("Problems and things to know")
        for p in problems:
            add("  - %s" % p)
        for m in missed:
            add("  - Found but not saved: %s" % m)

    off = [what for k, what in OPTIONS if not settings.get(k, k != "fix_bios")]
    if off:
        section("Switched off for this scan")
        for what in off:
            add("  - %s" % what)

    lines.extend(["", "", "Made by RomExtract %s. extraction-report.json has the checksums and full details." % version])
    return hide_home("\n".join(lines)) + "\n"


def save(report: dict, settings: dict, version: str, write) -> str:
    """The latest log in the output folder, and a dated copy in Logs. Returns
    the path of the latest one."""
    out, now = report["output"], time.time()
    data = text(report, settings, version, now).encode("utf-8", "replace")
    base = os.path.join(out, FOLDER, time.strftime("RomExtract Log %Y-%m-%d %H.%M.%S", time.localtime(now)))
    path, n = base + ".txt", 2
    while os.path.exists(path):
        path, n = "%s (%d).txt" % (base, n), n + 1
    write(path, data)
    latest = os.path.join(out, LATEST)
    write(latest, data)
    return latest
