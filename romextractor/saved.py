"""What is in the output folder, over all scans, for the collection checklists.

Each scan's report replaces the one before, so it carries along what earlier
reports said about files that are still there ("earlier"). Files no report
knows are recognised by the names and folders RomExtract saves them under.
Nothing here writes to the output folder.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from typing import List, Optional

from . import bios as bios_mod, modules
from .scanner import _safe
from .summary import hide_home
from .systems import SYSTEMS, system_name

REPORT = "extraction-report.json"
KEEP = ("name", "aka", "status", "system", "kind", "size", "sha1", "sources", "matched", "db", "limitations", "changes", "as_found", "also_as_found")
NOT_ROMS = {"pcm", "var", "part", "txt", "json"}


def _report(out: str) -> dict:
    try:
        with open(os.path.join(out, REPORT), encoding="utf-8") as f:
            rep = json.load(f)
        return rep if isinstance(rep, dict) else {}
    except (OSError, ValueError):
        return {}


def _logged(out: str, logs: Optional[str]) -> dict:
    """{(system folder, name): [(scanned file, when that scan ended)]} from the
    technical logs of scans into this folder, for ROMs saved before reports
    were carried along."""
    found = {}
    try:
        names = sorted(f for f in os.listdir(logs or "") if f.startswith("scan-") and f.endswith(".log"))
    except OSError:
        return found
    for fn in names:
        src, ours = None, False
        try:
            ended = os.path.getmtime(os.path.join(logs, fn))
            with open(os.path.join(logs, fn), encoding="utf-8", errors="replace") as f:
                for line in f:
                    line = line.rstrip("\n")
                    if line.startswith("Output: "):
                        ours = line[8:] in (out, hide_home(out))        # not a preview
                    elif line.startswith("Scanning "):
                        src = re.sub(r" \([^()]*\)$", "", line[9:])
                    elif ours and src and line.startswith(("  ✓ ", "  ≈ ")):
                        m = re.match(r"  [✓≈] (.+) \[([^\]]+)\] (verified|bios|unverified)$", line)
                        if m:
                            found.setdefault((_safe(m.group(2)), _safe(m.group(1)).lower()), []).append((src, ended))
        except OSError:
            continue
    return found


def earlier(out: str, logs: Optional[str] = None) -> dict:
    """What the report in the folder, and the ones before it, know about files
    that are still where they were saved. Paths are relative to the folder, so
    it can be moved or renamed."""
    rep = _report(out)
    old = rep.get("earlier") or {}
    base, rows, rels = rep.get("output") or out, {}, []
    for r in list(rep.get("results") or []) + list(old.get("results") or []):
        p = r.get("path")
        if not p or not r.get("name"):
            continue
        p = os.path.normpath(os.path.relpath(p, base) if os.path.isabs(p) else p)
        if p.startswith(".."):
            continue
        if p in rows:                   # found again by a later scan: both games had it
            if r.get("sha1") and rows[p]["sha1"] == r["sha1"]:
                rows[p]["sources"] += [s for s in r.get("sources") or [] if s not in rows[p]["sources"]]
            continue
        try:
            if os.path.getsize(os.path.join(out, p)) != r.get("size"):
                continue                # something else is there now
        except OSError:
            continue
        if r.get("sha1"):
            digest = hashlib.sha1()
            try:
                with open(os.path.join(out, p), "rb") as stream:
                    for block in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(block)
            except OSError:
                continue
            if digest.hexdigest() != r["sha1"]:
                continue
        kept = []
        for original in [r.get("as_found")] + (r.get("also_as_found") or []):
            if not original or not original.get("path"):
                continue
            path = original["path"]
            relative = os.path.relpath(path, base) if os.path.isabs(path) else path
            local = os.path.join(out, os.path.normpath(relative))
            if os.path.commonpath([os.path.abspath(out), os.path.abspath(local)]) != os.path.abspath(out):
                continue
            if os.path.isfile(local) and os.path.getsize(local) == original.get("size"):
                kept.append(dict(original, path=relative))
        r = dict(r, as_found=next(iter(kept), None), also_as_found=kept[1:])
        if not r.get("sha1"):
            r["matched"] = False
        rows[p] = dict({k: r.get(k) for k in KEEP}, path=p, sources=list(r.get("sources") or []))
    for r in list(rep.get("releases") or []) + list(old.get("releases") or []):
        if r not in rels:
            rels.append(r)
    logged = _logged(out, logs)
    for r in list(rows.values()) + _by_name(out, set(rows)) if logged else []:
        try:
            st = os.stat(os.path.join(out, r["path"]))
        except OSError:
            continue                    # deleted just now
        system, name = os.path.basename(os.path.dirname(r["path"])), _safe(r["name"]).lower()
        have = {modules.outer(s) for s in r["sources"]}
        # Some databases have a longer file name than the name in the log.
        for src, ended in logged.get((system, name)) or logged.get((system, name.split(" (")[0])) or []:
            # A scan that ended before the file was saved put another copy
            # there, deleted since.
            if src not in have and ended + 2 >= st.st_mtime:
                have.add(src)
                r["sources"].append(src)
        if r["sources"]:
            rows.setdefault(r["path"], dict(r, size=st.st_size, sha1=None))
    # Retain identification and provenance for the catalogue after deletion.
    # Only live rows above can satisfy an extraction checklist.
    history = dict(old.get("catalogue_history") or {})
    for row in list(old.get("results") or []) + list(rep.get("results") or []):
        digest = row.get("sha1")
        if row.get("status") == "unverified" and digest and row.get("path"):
            previous = history.get(digest, {})
            sources = list(dict.fromkeys((previous.get("sources") or []) + (row.get("sources") or [])))
            history[digest] = dict(name=row["name"], sources=sources, system=row.get("system") or previous.get("system"))
    return {"results": list(rows.values()), "releases": rels, "catalogue_history": history}


def _by_name(out: str, known: set) -> List[dict]:
    """Rows for files in RomExtract's own folders that no report mentions."""
    systems = {_safe(system_name(s)): s for s in SYSTEMS}
    places = [(n, s, "verified") for n, s in systems.items()]
    places += [(os.path.join("_Unverified", n), s, "unverified") for n, s in systems.items()]
    places += [(os.path.join("BIOS", n), s, "bios") for n, s in list(systems.items()) + [("Other", None)]]
    places += [(os.path.join("_Unverified", f), s, "unverified") for f, s, k in places if k == "bios"]
    rows = []
    for folder, system, status in places:
        try:
            names = sorted(os.listdir(os.path.join(out, folder)))
        except OSError:
            continue
        for fn in names:
            p = os.path.join(folder, fn)
            full = os.path.join(out, p)
            name, ext = os.path.splitext(fn)
            if fn.startswith(".") or ext[1:].lower() in NOT_ROMS or p in known or not os.path.isfile(full):
                continue
            name, aka = re.sub(r" \([0-9A-F]{8}\)( \d+)?$", "", name), []
            if status == "unverified":
                # The game it came from, or (0.0.8 and earlier) where in it.
                name = re.sub(r"( \[[^\]]*\]| \([^()]*\))? \(unverified [0-9A-F]{8}\)$", "", name)
            elif status == "bios":
                try:                    # saved under the name emulators look for
                    if os.path.getsize(full) <= 1 << 20:
                        with open(full, "rb") as f:
                            data = f.read()
                        identity = bios_mod.identify(data)
                        orig = None if identity else bios_mod.identify(bios_mod.restore_patched(data) or b"")
                        if identity:
                            name = identity["name"]
                        elif orig:
                            aka = [orig["name"]]
                            if fn == orig["file"]:      # not a name from No-Intro: an edited copy
                                name = orig["name"] + bios_mod.EDITED
                except OSError:
                    pass
            rows.append({"name": name, "aka": aka, "status": status, "system": system, "path": p, "sources": [],
                         "matched": False, "extraction": "saved",
                         "kind": "bios" if "BIOS" in folder.split(os.sep)[:2] else "rom"})
    return rows


def checklists(out: str, colls, logs: Optional[str] = None) -> List[dict]:
    """Every collection's checklist, ticked for what it put in the output folder."""
    e = earlier(out, logs)
    rows = e["results"] + _by_name(out, {r["path"] for r in e["results"]})
    return modules.checklists(colls, rows, e["releases"], history=e["catalogue_history"])
