"""Application-owned inventory and checklist policy.

Collection modules describe expected contents. Extraction records supply facts.
Neither collection descriptions nor UI code determine verification.
"""
from fnmatch import fnmatchcase
import os
import re
from typing import List, Optional
from . import catalogue
from .bios import is_match
from .systems import SYSTEMS

SYSTEM_ORDER = {system: index for index, system in enumerate(SYSTEMS)}
from .modules import Collection, norm, _title, version_for, _versions, parents, outer, _scanned_game


def assessment(row):
    matched = row.get("matched")
    if matched is None:
        matched = is_match(row)
    limitations = row.get("limitations") or []
    verification = "verified" if matched else "differences" if limitations else "unverified"
    extraction = row.get("extraction") or ("saved" if row.get("path") else "found")
    return {"content_id": row.get("sha1"), "verification": verification, "matched": bool(matched), "extraction": extraction,
            "limitations": limitations,
            "label": {"verified": "Verified", "differences": "Known differences", "unverified": "Unverified"}[verification],
            "reference": row.get("db"),
            "copies": [a for a in [row.get("as_found")] + (row.get("also_as_found") or []) if a]}


def output_counts(rows):
    """Count each output once. BIOS is a file kind, independent of its verification."""
    result = dict(verified=0, bios=0, unverified=0)
    for row in rows:
        if row.get("kind") == "bios" or row.get("status") == "bios":
            result["bios"] += 1
        elif assessment(row)["matched"]:
            result["verified"] += 1
        else:
            result["unverified"] += 1
    return result


def totals(rows):
    return counts([assessment(row) for row in rows])


def counts(items):
    return {k: sum(i.get("found", True) and i.get("verification") == k for i in items)
            for k in ("verified", "differences", "unverified")}


def _contents(cv, catalogue_names, collection, history_systems=None):
    """One checklist, ordered by system and then title."""
    expected = cv["items"]
    additional = [dict(row, found=True, additional=True) for row in cv["extra"]]
    contents = expected + additional
    present = {row.get("content_id") for row in contents}
    for row in contents:
        present.update(copy.get("sha1") for copy in row.get("copies", []))
        present.update(variant.get("content_id") for variant in row.get("variants", []))
    expected_names = {norm(row["name"]) for row in expected}
    for digest, name in catalogue_names.items():
        if digest not in present and norm(name) not in expected_names:
            contents.append(dict(name=name, content_id=digest, found=False, additional=True))
    known = {norm(entry["name"]): entry["system"] for entry in collection.known
             if entry.get("name") and entry.get("system")}
    for row in contents:
        if row.get("system"):
            continue
        name = row["name"]
        system = (history_systems or {}).get(row.get("content_id")) or known.get(norm(name))
        # Release checklists may supply a system for titles still missing.
        for pattern, sid in collection.raw.get("checklist_systems", {}).items():
            if not system and (pattern != "*" or not row.get("additional")) and fnmatchcase(name, pattern):
                system = sid
                break
        row["system"] = system
    cv["contents"] = sorted(contents, key=lambda row: (
        SYSTEM_ORDER.get(row["system"], len(SYSTEM_ORDER)), row["system"] or "~",
        row["name"].casefold(), row.get("content_id") or ""))
    cv["additional_found"] = len(additional)
    cv["additional_total"] = len(contents) - len(expected)


def checklists(colls: List[Collection], rows: List[dict], rels: Optional[List[dict]] = None, history=None) -> List[dict]:
    """Every collection's checklist. Only ROMs that came out of the collection
    itself are ticked; the same game from another one is marked "elsewhere".
    "extra" is everything else that came out of it: ROMs the list doesn't name,
    such as builds No-Intro hasn't catalogued."""
    # Newly generated records explicitly distinguish found from saved.
    rows = [catalogue.named_row(r) for r in rows if r.get("extraction") != "found" or r.get("preview")]
    par, out = parents(colls, rows, rels), []
    previous = [catalogue.named_row(dict(info, sha1=digest, status="unverified"))
                for digest, info in (history or {}).items()]
    previous_parents = parents(colls, previous, rels) if previous else {}
    for c in colls:
        if c.id == "bios":
            inventory = [r for r in rows if r.get("kind") == "bios" or r["status"] == "bios"]
            cv = coverage(c, inventory)
            extra = [dict(r, **assessment(r)) for r in inventory]
            cv.update(active=bool(extra), scanned=[], extra=extra, additional_counts=counts(extra))
            _contents(cv, {}, c)
            out.append(cv)
            continue
        mine = par[c.id]
        own = [r for r in rows if any(outer(s) in mine for s in r.get("sources") or [])]
        history_systems = {}
        catalogue_names = dict(catalogue.COLLECTIONS.get(c.id, {}))
        for row in previous:
            if any(outer(s) in previous_parents[c.id] for s in row["sources"]):
                catalogue_names.setdefault(row["sha1"], row["name"])
                history_systems[row["sha1"]] = row.get("system")
        rel = [r for r in rels or [] if r.get("input") in mine]
        # A later restoration may have its own result row as well as a
        # link to the original. Group them only within this collection.
        attached = {copy["sha1"] for row in own for copy in assessment(row)["copies"] if copy.get("sha1")}
        own = [row for row in own if row.get("sha1") not in attached]
        used = set()
        cv = coverage(c, own, rel, used)
        cv.update(active=bool(mine), scanned=sorted(mine))
        cv["extra"] = sorted(({"name": r["name"], "status": r["status"], **assessment(r), "kind": r.get("kind", "rom"), "system": r.get("system"),
                               "file": os.path.basename(r.get("path") or r.get("file") or "")}
                              for r in own if id(r) not in used and not _scanned_game(r)),
                             key=lambda x: (not x["matched"], x["name"].lower(), x["file"]))
        rest = {i["name"]: i for i in coverage(c, [r for r in rows if not any(r is o for o in own)])["items"] if i["found"]}
        for i in cv["items"]:
            if not i["found"] and i["name"] in rest:
                i["elsewhere"] = rest[i["name"]]["from"]
        cv["verification_counts"] = counts(cv["items"])
        cv["additional_counts"] = counts(cv["extra"])
        _contents(cv, catalogue_names, c, history_systems)
        out.append(cv)
    return out


def coverage(coll: Collection, found_rows: List[dict], rels: Optional[List[dict]] = None,
             used: Optional[set] = None) -> dict:
    """`used` collects the id() of each row that ticked something."""
    version, rel = version_for(coll, rels)
    if version is not None and any(any(ch in p for ch in "*?[") for p in version.get("ids", [])):
        # A pattern such as SLES-* fits many discs: trust it only when the
        # input is this collection by name or by most of its titles.
        if not coverage(coll, found_rows, None).get("claim"):
            version, rel = None, None
    expected = version.get("expected", coll.expected) if version else coll.expected
    bios = version.get("bios", coll.bios) if version else coll.bios
    labels = []
    if version is not None and not any(ch in p for p in version.get("ids", []) for ch in "*?["):
        # Several releases scanned, such as Pokemon Stadium 1 and 2: the list covers them all.
        for v, r in _versions(coll, rels):
            if not any(ch in p for p in v.get("ids", []) for ch in "*?["):
                expected = expected + [n for n in v.get("expected", coll.expected) if n not in expected]
                bios = bios + [n for n in v.get("bios", coll.bios) if n not in bios]
                if v.get("label") not in labels:
                    labels.append(v.get("label"))
    found_rows = sorted(found_rows, key=lambda r: not assessment(r)["matched"])
    names = [(norm(r["name"]), r) for r in found_rows]
    names += [(norm(n), r) for r in found_rows for n in r.get("aka") or []]
    # "CV40-121514.exe [Ms. Space Fury]": a piece named by the module that cut it out
    names += [(norm(m.group(1)), r) for r in found_rows if r["status"] == "unverified"
              for m in [re.search(r" \[([^\[\]]+)\]$", r["name"])] if m]
    items = []
    for kind, lst in (("rom", expected), ("bios", bios)):
        for exp in lst:
            e = norm(exp)
            pool = [(n, r) for n, r in names if (r["status"] == "bios" or r.get("kind") == "bios") == (kind == "bios")]
            hit = next((r for n, r in pool if n == e), None)
            exact = hit is not None
            # A title without a version qualifier can describe any version.
            # Explicit regions and revisions require an exact name or alias.
            if hit is None and " (" not in exp:
                t = _title(exp)
                hit = next((r for n, r in pool if t and _title(n) == t), None)
            variants = []
            if hit is not None and used is not None:
                used.add(id(hit))
                if kind == "bios":
                    from .bios import EDITED
                    for row in found_rows:
                        if row is hit or id(row) in used:
                            continue
                        if row.get("kind") != "bios" and row.get("status") != "bios":
                            continue
                        aliases = [row["name"].replace(EDITED, "")] + (row.get("aka") or [])
                        if any(norm(alias) == e for alias in aliases):
                            used.add(id(row))
                            variants.append(dict(assessment(row), file=os.path.basename(row.get("path") or "")))
            items.append({"variants": variants, "name": exp, "kind": kind, "found": hit is not None, "exact": exact,
                          "match": hit["name"] if hit else None,
                          "system": hit.get("system") if hit else None,
                          "status": hit["status"] if hit else None,
                          **(assessment(hit) if hit else {"matched": False, "verification": None, "extraction": "missing", "limitations": [], "copies": []}),
                          "from": outer((hit.get("sources") or [""])[0]) if hit else None})
    sources = " ".join(" ".join(r.get("sources", [])) for r in found_rows).lower()
    # Listed only when this module is about the input: its name is in the path,
    # a release of it was detected, or most of its titles turned up. A few
    # shared titles (Space Fury is in two collections) aren't enough.
    got = sum(1 for i in items if i["found"])
    claim = "release" if version is not None else "name" if any(m in sources for m in coll.match) else \
        "titles" if (got >= 3 and got * 2 >= len(items)) else None
    touched = claim is not None
    if not rel and touched:          # a release of this collection we have no version entry for
        rel = next((r for r in rels or [] if any(m in (r.get("input") or "").lower() for m in coll.match)), None)
    out = {"id": coll.id, "items": items, "found": sum(1 for i in items if i["found"]),
           "total": len(items), "active": touched, "claim": claim, "verification_counts": counts(items)}
    if rel:
        from .releases import label
        out["release"] = label(rel)
        out["version"] = ", ".join(x for x in labels if x) or version.get("label") if version else None
        out["tested"] = bool(version and version.get("tested"))
        if coll.versions and not version:
            out["note"] = "This release (%s) isn't described in the collection yet; the list shown is the default." % label(rel)
        elif version and not version.get("tested"):
            out["note"] = "This version's list hasn't been checked against a real disc yet."
    return out
