"""Make it match: apply the changes that were switched off in a scan to ROMs
that are already saved.

Looks at the unverified ROMs and BIOS files in the output folder, works out
which would become an exact No-Intro / Redump (or known BIOS) dump, and saves
those as extra files. The files already there are never changed or removed.
"""
from __future__ import annotations

import json
import os
from typing import Callable, List, Optional

from . import modules
from .bios import identify
from .crypto import Keyring
from .db import is_reference
from .scanner import FIX_OPTIONS, Found, Scanner, _safe, _same_file, _write_file
from .systems import SYSTEMS, system_ext, system_name

LIMIT = 128 << 20
SIDE = (".pcm", ".var")


def matcher(db, colls, log=lambda m: None) -> Scanner:
    return Scanner(db, Keyring(), {k: True for k in FIX_OPTIONS}, log=log, modules=colls)


def _files(out: str) -> List[str]:
    found = []
    for top in ("_Unverified", "BIOS"):
        for root, dirs, files in os.walk(os.path.join(out, top)):
            dirs.sort()
            for fn in sorted(files):
                p = os.path.join(root, fn)
                if fn.startswith(".") or fn.endswith(".part") or os.path.islink(p) or \
                        os.path.splitext(fn)[1].lower() in SIDE:
                    continue
                if 256 <= os.path.getsize(p) <= LIMIT:
                    found.append(p)
    return found


def _read(p: str) -> bytes:
    with open(p, "rb") as f:
        return f.read()


def _sound(path: str):
    stem = os.path.splitext(path)[0]
    if not os.path.isfile(stem + ".pcm"):
        return None
    return _read(stem + ".pcm"), _read(stem + ".var") if os.path.isfile(stem + ".var") else b""


def _system(path: str, e) -> Optional[str]:
    if e.system and e.system != "bios":
        return e.system
    folder = os.path.basename(os.path.dirname(path))
    return next((s for s in SYSTEMS if _safe(system_name(s)) == folder), None)


def _work(sc: Scanner, path: str):
    """(Found for the matching version, changes, as-found bytes), Found None without one."""
    data = _read(path)
    fixed, e, changes = sc.match(data, _sound(path))
    if e is None or fixed == data:
        return None, changes, data
    f = Found(fixed, _system(path, e), "bios" if e.bios else "verified", e, path)
    f.changes = changes
    return f, changes, data


def _already(out: str, f: Found) -> Optional[str]:
    folder = os.path.join(out, f.folder())
    stem, ext = os.path.splitext(f.filename())
    for n in (f.filename(), "%s (%08X)%s" % (stem, f.crc, ext)):
        p = os.path.join(folder, n)
        if os.path.isfile(p) and _same_file(p, f.sha1):
            return p
    return None


def check(out: str, sc: Scanner) -> dict:
    """What could be done with each saved ROM that isn't an exact match."""
    items = []
    for p in _files(out):
        row = {"path": p, "file": os.path.relpath(p, out), "folder": os.path.basename(os.path.dirname(p))}
        try:
            f, changes, data = _work(sc, p)
        except (OSError, ValueError, IndexError) as e:
            items.append(dict(row, state="none", why="Couldn't be read: %s" % e))
            continue
        if f is None:
            e = sc.db.lookup(data)
            if identify(data) or (e is not None and (is_reference(e) or e.bios)):
                continue                # already exact
            items.append(dict(row, state="none", why="No known fix. It may be a hack, a version nobody has "
                              "documented yet, or a collection's own edit. It stays as it is."))
            continue
        done = _already(out, f)
        items.append(dict(row, state="done" if done else "fix", name=f.display_name(), changes=changes,
                          kind=f.status, system=system_name(f.system or "bios"), crc32="%08x" % f.crc,
                          target=done or os.path.join(out, f.folder(), f.filename())))
    items.sort(key=lambda i: ("fix", "done", "none").index(i["state"]))
    return {"output": out, "items": items, "exists": os.path.isdir(out)}


def apply(out: str, sc: Scanner, paths: List[str], log: Callable[[str], None] = lambda m: None) -> dict:
    """Save the matching version of each path as an extra file."""
    allowed, made, errors = set(_files(out)), [], []
    for p in paths:
        if p not in allowed:
            errors.append("%s isn't in the output folder any more" % os.path.basename(p))
            continue
        try:
            f, _, data = _work(sc, p)
            if f is None:
                errors.append("No known fix for %s" % os.path.basename(p))
                continue
            target = _already(out, f) or sc._target(os.path.join(out, f.folder()), f.filename(), f.crc, f.sha1, False)
            _write_file(target, f.data, f.sha1)
            if not _same_file(target, f.sha1):
                raise OSError("the saved file doesn't read back correctly")
        except OSError as e:
            errors.append("Couldn't save the match for %s: %s" % (os.path.basename(p), e.strerror or e))
            continue
        f.path = target
        f.written = True
        f.keep_original(data, p, f.changes)
        f.originals[0]["path"] = p      # it stays where it is
        f.notes = ["made to match after the scan"]
        row = f.to_dict()
        made.append(row)
        log("Made to match: %s → %s" % (os.path.relpath(p, out), os.path.relpath(target, out)))
        for c in f.changes:
            log("    changed: %s" % c)
    return {"made": made, "errors": errors}


def update_report(report: dict, made: List[dict], colls) -> dict:
    """Add the new files to a scan report, next to the rows they came from."""
    rows = report.setdefault("results", [])
    for m in made:
        src = next((r for r in rows if r.get("path") == m["as_found"]["path"]), None)
        if src is None:                 # saved by an earlier scan
            p = os.path.relpath(m["as_found"]["path"], report.get("output") or "/")
            old = next((r for r in (report.get("earlier") or {}).get("results") or [] if r["path"] == p), None)
            m["sources"] = list(old["sources"]) if old else m["sources"]
        if src:
            m["sources"], src["fixable"], src["matched_as"] = list(src["sources"]), None, m["name"]
        if not any(r["sha1"] == m["sha1"] for r in rows):
            rows.append(m)
    from .checklist import output_counts, totals
    report["counts"] = output_counts(rows)
    report["verification_counts"] = totals(rows)
    done = {m["as_found"]["path"] for m in made}
    for g in report.get("library") or []:
        g["fixable"] = [p for p in g.get("fixable") or [] if p not in done]
    if report.get("coverage"):
        report["coverage"] = modules.checklists(colls, rows, report.get("releases"))
    return report


def update_saved_report(out: str, made: List[dict], colls):
    p = os.path.join(out, "extraction-report.json")
    try:
        with open(p, encoding="utf-8") as f:
            rep = json.load(f)
        update_report(rep, [dict(m) for m in made], colls)
        _write_file(p, json.dumps(rep, indent=2, ensure_ascii=False).encode("utf-8"))
    except (OSError, ValueError, KeyError, TypeError):
        pass                            # an older or missing report: the files themselves are saved
