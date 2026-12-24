"""Game data for source ports.

Source ports (GZDoom, Woof!, EDuke32, Raze, QuakeSpasm, ECWolf...) need the
original game's data files: an IWAD for Doom, a GRP for Duke Nukem 3D, a PAK
for Quake. The stores install them inside each game's folder, often next to
a launcher and several versions. This finds them by hash against a table of
official releases (``data/ports.json``, built by ``tools/make_ports.py``) and
copies them out, ready to point a port at.

Nothing is changed in the install folder. Files are matched by size and hash,
never by name alone, so a mod called DOOM2.WAD is not mistaken for the real one.
An IWAD, GRP or HOG no table entry knows (a newer re-release) is kept as unverified.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import zlib
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional, Tuple

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "ports.json")
OUTPUT_FOLDER = "Ports"
CHUNK = 4 << 20
LAST_FOUND: List["Found"] = []         # what the latest search or scan found, for the window's sidebar
SEP = "\x00"            # joins an installer's path and a file's name inside it: "setup.exe\x00doom.wad"
INNO_MARK = b"Inno Setup Setup Data"


def is_virtual(p: str) -> bool:
    return SEP in p


def show(p: str) -> str:
    """A path for people: ``setup.exe ▸ doom.wad`` for a file still inside an installer."""
    return p.replace(SEP, " \u25b8 ")


def _base(p: str) -> str:
    return os.path.basename(p.split(SEP)[-1].replace("\\", "/"))


# A Mac app starts with a bare PATH, without Homebrew's folders.
TOOL_DIRS = ("/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin", os.path.expanduser("~/.local/bin"))


def inno_tool() -> Optional[str]:
    found = shutil.which("innoextract")
    if found:
        return found
    for d in TOOL_DIRS:
        p = os.path.join(d, "innoextract")
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


def looks_like_inno(path: str, name: str, size: int) -> bool:
    """A GOG-style offline installer: ``setup*.exe`` with Inno Setup's loader inside."""
    if not name.lower().startswith("setup") or not name.lower().endswith(".exe") or size < 200_000:
        return False
    try:
        with open(path, "rb") as f:
            return INNO_MARK in f.read(1 << 20)
    except OSError:
        return False


_ENTRY = re.compile(r'^\s*-\s+((?:"[^"]*"(?:\s*\[[^\]]*\])?(?:,\s*)?)+)\s*\(([^)]*)\)\s*(?:(MD5|SHA-1|CRC32|Adler-32)\s+([0-9a-fA-F]+))?')
_HASHKEY = {"MD5": "md5", "SHA-1": "sha1", "CRC32": "crc"}


_LISTINGS: Dict[tuple, List[dict]] = {}


def inno_list(path: str, timeout: int = 300) -> List[dict]:
    """[{names, hashkey, hash}] for the files inside an Inno Setup installer, read from its
    header: nothing is unpacked. Empty if innoextract is missing or can't read it. hashkey and hash are
    None for an entry the installer carries no checksum for. Each installer is read once per run."""
    tool = inno_tool()
    if not tool:
        return []
    try:
        key = (os.path.realpath(path), os.path.getsize(path), int(os.path.getmtime(path)))
    except OSError:
        key = (path, 0, 0)
    if key not in _LISTINGS:
        _LISTINGS[key] = _inno_list(tool, path, timeout)
    return _LISTINGS[key]


def _inno_list(tool: str, path: str, timeout: int) -> List[dict]:
    try:
        r = subprocess.run([tool, "--list", "--list-checksums", "--list-sizes", "--color=0", path],
                           capture_output=True, text=True, errors="replace", timeout=timeout,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return []
    out = []
    for line in r.stdout.splitlines():
        m = _ENTRY.match(line)
        if not m:
            continue
        ok = m.group(3) in _HASHKEY
        out.append({"names": re.findall(r'"([^"]*)"', m.group(1)), "hashkey": _HASHKEY[m.group(3)] if ok else None,
                    "hash": m.group(4).lower() if ok else None})
    return out


@dataclass
class Release:
    id: str
    game: str
    release: str
    family: str
    ports: List[str]
    files: List[dict]
    match: str = "all"                  # "all": every file; "any": one of several known builds
    companions: List[str] = field(default_factory=list)
    siblings: List[str] = field(default_factory=list)
    # A game with no per-file hashes anywhere (Half-Life's Steam install is thousands of loose files):
    # recognised by its folder (dir, holding one of anchors and every file in confirm) and copied whole.
    tree: Optional[dict] = None         # {"dir", "anchors", "confirm", "exclude"}

    @property
    def title(self):
        return "%s (%s)" % (self.game, self.release) if self.release not in ("", "Original") else self.game


@dataclass
class Hit:
    path: str
    index: int                          # which of the release's files this is
    verified: bool = True


@dataclass
class Found:
    release: Optional[Release]          # None: an IWAD nobody has catalogued
    hits: List[Hit]
    extras: List[str] = field(default_factory=list)     # companion files, not hash-checked
    unverified_name: str = ""

    @property
    def complete(self) -> bool:
        r = self.release
        if r is None:
            return False
        if r.tree:
            return bool(self.hits)
        if r.match == "any":
            return bool(self.hits)
        return {i for i, f in enumerate(r.files) if not f.get("optional")} <= {h.index for h in self.hits}

    @property
    def count(self) -> str:
        r = self.release
        if r is None:
            return "1 unverified"
        if r.tree:
            return r.tree.get("note") or "folder, not hash-checked"
        if r.match == "any":
            return "1/1" if self.hits else "0/1"
        need = {i for i, f in enumerate(r.files) if not f.get("optional")}
        got = {h.index for h in self.hits}
        extra = len(got - need)
        return "%d/%d" % (len(got & need), len(need)) + ("+%d" % extra if extra else "")

    def to_dict(self):
        r = self.release
        return {"id": r.id if r else "unverified", "title": r.title if r else self.unverified_name,
                "family": r.family if r else "Unverified game data", "ports": r.ports if r else [],
                "found": self.count, "complete": self.complete,
                "files": ([show(h.path) for h in self.hits] if len(self.hits) <= 20 else
                          [show(h.path) for h in self.hits[:20]] + ["… and %d more files" % (len(self.hits) - 20)])
                + [show(e) for e in self.extras]}


def load_table(path: str = DATA) -> List[Release]:
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    return [Release(g["id"], g["game"], g["release"], g["family"], g.get("ports", []), g["files"],
                    g.get("match", "all"), g.get("companions", []), g.get("siblings", []), g.get("tree"))
            for g in d["games"]]


def hash_file(path: str, algos=("crc",)) -> Dict[str, str]:
    """{'crc': ..., 'sha1': ..., 'md5': ...} for the algorithms asked for, in one read."""
    crc = 0
    sha = hashlib.sha1() if "sha1" in algos else None
    md5 = hashlib.md5() if "md5" in algos else None
    with open(path, "rb") as f:
        while True:
            b = f.read(CHUNK)
            if not b:
                break
            crc = zlib.crc32(b, crc)
            if sha:
                sha.update(b)
            if md5:
                md5.update(b)
    out = {"crc": "%08x" % (crc & 0xFFFFFFFF)}
    if sha:
        out["sha1"] = sha.hexdigest()
    if md5:
        out["md5"] = md5.hexdigest()
    return out


def _agrees(entry: dict, h: Dict[str, str]) -> bool:
    """Every hash the table has for this file must match, and it must have at least one."""
    checked = [k for k in ("crc", "sha1", "md5") if entry.get(k) and k in h]
    return bool(checked) and all(entry[k] == h[k] for k in checked)


def _needs(entries) -> tuple:
    entries = list(entries)
    return tuple(k for k in ("sha1", "md5") if any(e.get(k) for e in entries))


# Files no table entry knows, kept anyway when they are plainly a port's game data.
MAGIC = {".wad": (b"IWAD",), ".grp": (b"KenSilverman",), ".hog": (b"DHF",)}


def _magic_ok(path: str, name: str) -> bool:
    ext = os.path.splitext(name.lower())[1]
    try:
        with open(path, "rb") as f:
            head = f.read(12)
    except OSError:
        return False
    return any(head.startswith(m) for m in MAGIC.get(ext, ()))


def _walk(folders: Iterable[str]):
    seen = set()
    for root in folders:
        for dirpath, dirs, names in os.walk(root, followlinks=False):
            real = os.path.realpath(dirpath)
            if real in seen:
                dirs[:] = []
                continue
            seen.add(real)
            for n in names:
                yield os.path.join(dirpath, n), n


def scan(folders: Iterable[str], table: Optional[List[Release]] = None,
         log: Callable[[str], None] = lambda m: None, stop=None) -> List[Found]:
    table = table if table is not None else load_table()
    by_size: Dict[int, List[Tuple[Release, int]]] = {}
    by_name: Dict[str, List[Tuple[Release, int]]] = {}
    for r in table:
        for i, f in enumerate(r.files):
            if f.get("size"):
                by_size.setdefault(f["size"], []).append((r, i))
            elif f.get("name"):
                by_name.setdefault(f["name"].lower(), []).append((r, i))
    by_hash: Dict[Tuple[str, str], List[Tuple[Release, int]]] = {}
    for r in table:
        for i, f in enumerate(r.files):
            for k in ("md5", "sha1", "crc"):
                if f.get(k):
                    by_hash.setdefault((k, f[k]), []).append((r, i))
    trees: Dict[str, List[Release]] = {}
    for r in table:
        for a in (r.tree or {}).get("anchors", []):
            trees.setdefault(a.lower(), []).append(r)
    hits: Dict[str, List[Hit]] = {}          # release id -> hits
    verified_paths = set()
    iwads = []
    missing_tool: List[str] = []
    inst_extras: Dict[str, set] = {}
    count = 0
    for path, name in _walk(folders):
        if stop is not None and stop.is_set():
            break
        try:
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            size = os.path.getsize(path)
        except OSError:
            continue
        count += 1
        for r in trees.get(name.lower(), ()):
            d = os.path.dirname(path)
            t = r.tree
            if os.path.basename(d).lower() == t["dir"].lower() and all(
                    os.path.exists(os.path.join(d, c)) for c in t.get("confirm", [])):
                if not any(h.path == d for h in hits.get(r.id, [])):
                    hits.setdefault(r.id, []).append(Hit(d, 0, False))
        cands = list(by_size.get(size, ())) + list(by_name.get(name.lower(), ()))
        if cands:
            try:
                h = hash_file(path, _needs(r.files[i] for r, i in cands))
            except OSError as e:
                log("Can't read %s: %s" % (path, e.strerror or e))
                continue
            for r, i in cands:
                if _agrees(r.files[i], h) and (not r.files[i].get("size") or r.files[i]["size"] == size):
                    hits.setdefault(r.id, []).append(Hit(path, i))
                    verified_paths.add(path)
        elif size > 100_000 and name.lower().endswith(tuple(MAGIC)) and _magic_ok(path, name):
            iwads.append((path, size))
        elif looks_like_inno(path, name, size) and not inno_tool():
            missing_tool.append(name)
        elif looks_like_inno(path, name, size):
            log("Looking inside installer %s" % name)
            listing = inno_list(path)
            for ent in listing:
                for r, i in by_hash.get((ent["hashkey"], ent["hash"]), ()):
                    inner = ent["names"][0]
                    hits.setdefault(r.id, []).append(Hit(path + SEP + inner, i))
                    verified_paths.add(path + SEP + inner)
                    if r.siblings or r.companions:
                        for extra in _installer_extras(r, inner, listing):
                            inst_extras.setdefault(r.id, set()).add(path + SEP + extra)
    log("Looked at %d files" % count)
    if missing_tool:
        log("%d installer(s) were not searched because innoextract isn't installed (brew install innoextract): %s%s"
            % (len(missing_tool), ", ".join(missing_tool[:3]), "..." if len(missing_tool) > 3 else ""))
    out: List[Found] = []
    for r in table:
        hs = hits.get(r.id)
        if not hs:
            continue
        # one hit per file index (the same file can be found in two installs)
        uniq, seen = [], set()
        for h in hs:
            if (h.index, h.path) not in seen:
                seen.add((h.index, h.path))
                uniq.append(h)
        extras = sorted(set(_companions(r, uniq)) | inst_extras.get(r.id, set()))
        out.append(Found(r, uniq, extras))
    out = _drop_covered(out)
    for path, size in iwads:
        if path not in verified_paths:
            out.append(Found(None, [Hit(path, 0, False)], unverified_name=os.path.basename(path)))
    return out


def _installer_extras(r: Release, inner: str, listing: List[dict]) -> List[str]:
    """Files in the same folder of the installer as a matched file that the release names as its
    companions or siblings (the rest of Wolfenstein 3D's *.WL6, Blood's loadgrp files)."""
    d = os.path.dirname(inner.replace("\\", "/"))
    out = []
    for ent in listing:
        for n in ent["names"]:
            n2 = n.replace("\\", "/")
            base = os.path.basename(n2)
            if os.path.dirname(n2) != d or n2 == inner:
                continue
            if any(base.lower() == c.lower() for c in r.companions) or \
                    any(fnmatch.fnmatch(base.lower(), pat.lower()) for pat in r.siblings):
                out.append(n)
    return out


def _companions(r: Release, hits: List[Hit]) -> List[str]:
    found: List[str] = []
    mains = {h.path for h in hits}
    for d in {os.path.dirname(p) for p in mains if not is_virtual(p)}:
        try:
            names = os.listdir(d)
        except OSError:
            continue
        lower = {n.lower(): n for n in names}
        for c in r.companions:
            n = lower.get(c.lower())
            if n and os.path.join(d, n) not in mains:
                found.append(os.path.join(d, n))
        for pat in r.siblings:
            for n in names:
                p = os.path.join(d, n)
                if fnmatch.fnmatch(n.lower(), pat.lower()) and p not in mains and os.path.isfile(p):
                    found.append(p)
    return sorted(set(found))


def _drop_covered(found: List[Found]) -> List[Found]:
    """A release whose files are all part of a bigger find is the same install seen twice
    (a bundle holds the files of the small release): keep the bigger one."""
    sets = [frozenset(h.path for h in f.hits) for f in found]
    keep = []
    for i, f in enumerate(found):
        if any(sets[i] < sets[j] for j in range(len(found)) if j != i):
            continue
        keep.append(f)
    return keep


# ---------------------------------------------------------------- extract ---
def _clean(s: str) -> str:
    return re.sub(r'[\\/:*?"<>|]+', "-", s).strip(" .") or "_"


def _family_by_name() -> Dict[str, str]:
    try:
        out: Dict[str, str] = {}
        for r in load_table():
            for f in r.files:
                if f.get("name"):
                    out.setdefault(f["name"].lower(), r.family)
        return out
    except (OSError, ValueError, KeyError):
        return {}


def _tree_rows(f: Found, root: str) -> List[dict]:
    """Every data file of a recognised game folder, keeping its layout under the game's own folder
    (Half-Life's valve/, gearbox/, bshift/ sit side by side, as Xash3D expects). Programs are left out.
    A hit inside an installer is one file already chosen when the installer was read."""
    t = f.release.tree
    base = os.path.join(root, _clean(f.release.family), _clean(t.get("folder") or os.path.basename(f.hits[0].path)))
    skip = [x.lower() for x in t.get("exclude", [])]
    strip = t.get("strip", "").lower()
    verified = bool(t.get("verified"))
    rows = []

    def row(src, rel):
        return {"source": src, "dest": os.path.join(base, *rel.split("/")), "release": f.release.title,
                "verified": verified, "companion": False, "family": f.release.family}

    for h in f.hits:
        if is_virtual(h.path):
            inner = h.path.split(SEP, 1)[1].replace("\\", "/")
            rows.append(row(h.path, inner[len(strip):] if strip and inner.lower().startswith(strip) else inner))
            continue
        for dp, dirs, names in os.walk(h.path, followlinks=False):
            dirs[:] = sorted(d for d in dirs if not os.path.islink(os.path.join(dp, d)))
            for n in sorted(names):
                p = os.path.join(dp, n)
                rel = os.path.relpath(p, h.path).replace(os.sep, "/")
                if os.path.islink(p) or any(fnmatch.fnmatch(rel.lower(), x) or fnmatch.fnmatch(n.lower(), x)
                                            for x in skip):
                    continue
                rows.append(row(p, rel))
    return rows


def plan(found: List[Found], out: str) -> List[dict]:
    """[{source, dest, release, verified}] for everything to copy."""
    rows, seen_src = [], {}
    root = os.path.join(out, OUTPUT_FOLDER)
    by_name = _family_by_name() if any(f.release is None for f in found) else {}
    for f in found:
        if f.release is not None and f.release.tree:
            rows += _tree_rows(f, root)
            continue
        if f.release is None:
            # an unknown build of a file the table knows by name goes with that game
            fam = by_name.get(f.unverified_name.lower())
            folder = os.path.join(root, _clean(fam), "_Unverified") if fam else os.path.join(root, "_Unverified")
        else:
            folder = os.path.join(root, _clean(f.release.family), _clean(f.release.title))
        for p, verified, idx in [(h.path, h.verified, h.index) for h in f.hits] + [(e, True, None) for e in f.extras]:
            rel = f.release.files[idx].get("dest") if (f.release and idx is not None) else None
            dest = os.path.join(folder, *rel.split("/")) if rel else os.path.join(folder, _base(p))
            if f.release is None:
                crc = hash_file(p)["crc"]
                stem, ext = os.path.splitext(os.path.basename(p))
                dest = os.path.join(folder, "%s (unverified %s)%s" % (stem, crc.upper(), ext))
            rows.append({"source": p, "dest": dest, "family": f.release.family if f.release else "",
                         "release": f.release.title if f.release else "Unverified game data",
                         "verified": verified and f.release is not None,
                         "companion": p in f.extras})
    return rows


def _unpack_from_installers(rows: List[dict], tmp: str, log, stop=None) -> Dict[str, str]:
    """Pull just the wanted files out of their installers into ``tmp``; {virtual path: file}.
    innoextract reads through the installer but writes only the files named."""
    groups: Dict[str, List[str]] = {}
    for r in rows:
        if is_virtual(r["source"]) and not os.path.exists(r["dest"]):
            exe, inner = r["source"].split(SEP, 1)
            groups.setdefault(exe, [])
            if inner not in groups[exe]:
                groups[exe].append(inner)
    got: Dict[str, str] = {}
    tool = inno_tool()
    for n, (exe, inners) in enumerate(sorted(groups.items())):
        if (stop is not None and stop.is_set()) or not tool:
            break
        d = os.path.join(tmp, "i%d" % n)
        os.makedirs(d, exist_ok=True)
        log("Reading %d file(s) out of %s" % (len(inners), os.path.basename(exe)))
        cmd = [tool, "--silent", "--color=0", "-d", d]
        for i in inners:
            cmd += ["-I", i]
        try:
            subprocess.run(cmd + [exe], stdin=subprocess.DEVNULL, capture_output=True, timeout=3 * 3600)
        except (OSError, subprocess.SubprocessError) as e:
            log("Can't unpack %s: %s" % (os.path.basename(exe), e))
            continue
        for i in inners:
            f = os.path.join(d, *i.replace("\\", "/").split("/"))
            if os.path.isfile(f):
                got[exe + SEP + i] = f
    return got


def extract(found: List[Found], out: str, dry_run: bool = False,
            log: Callable[[str], None] = print, stop=None) -> dict:
    rows = plan(found, out)
    root = os.path.join(out, OUTPUT_FOLDER)
    tmp = os.path.join(root, ".from-installers")
    staged = {} if dry_run else _unpack_from_installers(rows, tmp, log, stop)
    done, first = [], {}
    for r in rows:
        if stop is not None and stop.is_set():
            break
        src, dest = r["source"], r["dest"]
        virtual = is_virtual(src)
        state = "would copy" if dry_run else "saved"
        try:
            if virtual:
                real = staged.get(src)
                if os.path.exists(dest):
                    state = "already there"
                elif dry_run:
                    pass
                elif real is None:
                    state = "failed: not unpacked from the installer"
                else:
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    prev = first.get(src)
                    if prev and os.path.exists(prev):
                        try:
                            os.link(prev, dest)
                            state = "linked"
                        except OSError:
                            shutil.copyfile(prev, dest)
                    else:
                        shutil.move(real, dest)
                        first[src] = dest
            elif os.path.exists(dest) and os.path.getsize(dest) == os.path.getsize(src):
                state = "already there"
            elif not dry_run:
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                prev = first.get(src)
                if prev and os.path.exists(prev):          # shared by two releases: one copy on disk
                    try:
                        os.link(prev, dest)
                        state = "linked"
                    except OSError:
                        shutil.copyfile(src, dest)
                else:
                    shutil.copyfile(src, dest)
                    first[src] = dest
        except OSError as e:
            state = "failed: %s" % (e.strerror or e)
        log("%-13s %s" % (state, dest))
        done.append(dict(r, state=state, source=show(src)))
    shutil.rmtree(tmp, ignore_errors=True)
    report = {"output": root, "files": done}
    if not dry_run and done:
        os.makedirs(report["output"], exist_ok=True)
        with open(os.path.join(report["output"], "source-port-data.json"), "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, ensure_ascii=False)
    return report
