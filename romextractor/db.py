"""Hash databases: RetroArch .rdb (No-Intro based), Logiqx XML and
clrmamepro DATs, plus known-hash tables shipped with collection modules.

Lookups are by CRC32 + size (confirmed by SHA-1/MD5 when present) or by MD5.
"""
from __future__ import annotations

import glob
import hashlib
import os
import pickle
import re
import struct
import xml.etree.ElementTree as ET
import zlib
from collections import defaultdict
from typing import Dict, List, Optional

from .systems import EXT_TO_SYSTEM, system_from_dbname

CACHE_VERSION = 4


class Entry:
    __slots__ = ("crc", "size", "md5", "sha1", "name", "rom_name", "system", "bios", "source", "header")

    def __init__(self, crc, size, md5, sha1, name, rom_name, system, bios=False, source=""):
        self.crc, self.size, self.md5, self.sha1 = crc, size, md5, sha1
        self.name, self.rom_name, self.system = name, rom_name, system
        self.bios, self.source = bios, source
        self.header = None          # the 16-byte NES header No-Intro lists, if any

    def __getstate__(self):
        return tuple(getattr(self, k) for k in self.__slots__)

    def __setstate__(self, st):
        for k, v in zip(self.__slots__, st):
            setattr(self, k, v)

    def filename(self, default_ext="bin"):
        if self.rom_name:
            fn = os.path.basename(self.rom_name.replace("\\", "/"))
            if fn.lower().endswith(".unh"):        # No-Intro's headerless NES naming
                fn = fn[:-4] + ".nes"
            return fn
        return "%s.%s" % (self.name, default_ext)

    def to_dict(self):
        return {"name": self.name, "file": self.rom_name, "system": self.system,
                "size": self.size, "crc": "%08x" % self.crc if self.crc is not None else None,
                "bios": self.bios, "source": self.source}


_TOSEC_DATE = re.compile(r"\((19|20)[0-9x]{2}(-[0-9]{2}){0,2}\)")


DIRECT = ("no-intro: ", "redump: ")     # straight from the daily DATs


def is_reference(e: "Entry") -> bool:
    """A preservation-database dump (No-Intro / Redump, directly or through
    RetroArch), as opposed to a collection's own names (RED-Project DATs,
    module tables) or TOSEC/GoodTools entries."""
    src = (e.source or "").lower()
    if src.startswith(DIRECT):
        return True
    if not (src.startswith("retroarch") or "no-intro" in src or "redump" in src or "nointro" in src):
        return False
    return not not_no_intro(e)


def not_no_intro(e: "Entry") -> bool:
    """TOSEC/GoodTools-style entries (dates, [h] flags) that RetroArch mixes in."""
    if (e.source or "").lower().startswith(DIRECT):
        return False            # "[BIOS]" and dated betas are No-Intro's own style
    rn = e.rom_name or e.name or ""
    return bool(_TOSEC_DATE.search(rn) or "[" in rn)


# ------------------------------------------------------ minimal msgpack ---
def _mp_read(buf, p):
    b = buf[p]
    p += 1
    if b <= 0x7F:
        return b, p
    if 0x80 <= b <= 0x8F:
        return _mp_map(buf, p, b & 0x0F)
    if 0x90 <= b <= 0x9F:
        return _mp_arr(buf, p, b & 0x0F)
    if 0xA0 <= b <= 0xBF:
        n = b & 0x1F
        return buf[p:p + n].decode("utf-8", "replace"), p + n
    if b >= 0xE0:
        return b - 256, p
    if b == 0xC0:
        return None, p
    if b == 0xC2:
        return False, p
    if b == 0xC3:
        return True, p
    if b in (0xC4, 0xC5, 0xC6):
        w = {0xC4: 1, 0xC5: 2, 0xC6: 4}[b]
        n = int.from_bytes(buf[p:p + w], "big")
        p += w
        return bytes(buf[p:p + n]), p + n
    if b in (0xD9, 0xDA, 0xDB):
        w = {0xD9: 1, 0xDA: 2, 0xDB: 4}[b]
        n = int.from_bytes(buf[p:p + w], "big")
        p += w
        return buf[p:p + n].decode("utf-8", "replace"), p + n
    if b in (0xCC, 0xCD, 0xCE, 0xCF):
        w = {0xCC: 1, 0xCD: 2, 0xCE: 4, 0xCF: 8}[b]
        return int.from_bytes(buf[p:p + w], "big"), p + w
    if b in (0xD0, 0xD1, 0xD2, 0xD3):
        w = {0xD0: 1, 0xD1: 2, 0xD2: 4, 0xD3: 8}[b]
        return int.from_bytes(buf[p:p + w], "big", signed=True), p + w
    if b == 0xDE:
        return _mp_map(buf, p + 2, int.from_bytes(buf[p:p + 2], "big"))
    if b == 0xDF:
        return _mp_map(buf, p + 4, int.from_bytes(buf[p:p + 4], "big"))
    if b == 0xDC:
        return _mp_arr(buf, p + 2, int.from_bytes(buf[p:p + 2], "big"))
    if b == 0xDD:
        return _mp_arr(buf, p + 4, int.from_bytes(buf[p:p + 4], "big"))
    if b == 0xCA:
        return struct.unpack(">f", buf[p:p + 4])[0], p + 4
    if b == 0xCB:
        return struct.unpack(">d", buf[p:p + 8])[0], p + 8
    raise ValueError("unsupported msgpack byte %02x" % b)


def _mp_map(buf, p, n):
    d = {}
    for _ in range(n):
        k, p = _mp_read(buf, p)
        v, p = _mp_read(buf, p)
        d[k] = v
    return d, p


def _mp_arr(buf, p, n):
    a = []
    for _ in range(n):
        v, p = _mp_read(buf, p)
        a.append(v)
    return a, p


def _hexb(v):
    if v is None:
        return None
    if isinstance(v, (bytes, bytearray)):
        return bytes(v)
    try:
        return bytes.fromhex(str(v).strip())
    except ValueError:
        return None


def _crcint(v):
    if v is None:
        return None
    if isinstance(v, (bytes, bytearray)):
        return int.from_bytes(v, "big")
    try:
        return int(str(v).strip(), 16)
    except ValueError:
        return None


def load_rdb(path: str) -> List[Entry]:
    sysname = os.path.splitext(os.path.basename(path))[0]
    sid = system_from_dbname(sysname)
    with open(path, "rb") as f:
        buf = f.read()
    if buf[:7] != b"RARCHDB":
        return []
    out, p, n = [], 16, len(buf)
    while p < n:
        try:
            rec, p = _mp_read(buf, p)
        except (IndexError, ValueError):
            break
        if not isinstance(rec, dict):
            break
        size = rec.get("size")
        crc = _crcint(rec.get("crc"))
        if size is None or (crc is None and rec.get("md5") is None):
            continue
        out.append(Entry(crc, size, _hexb(rec.get("md5")), _hexb(rec.get("sha1")),
                         rec.get("name") or rec.get("rom_name") or "?", rec.get("rom_name"),
                         sid, False, "RetroArch: " + sysname))
    return out


def _sys_for_rom(dat_sid, rom_name):
    if dat_sid:
        return dat_sid
    ext = rom_name.rsplit(".", 1)[-1].lower() if "." in rom_name else ""
    return EXT_TO_SYSTEM.get(ext)


def load_dat(path: str) -> List[Entry]:
    with open(path, "rb") as f:
        head = f.read(4096)
    label = os.path.basename(path)
    if b"<?xml" in head[:200] or b"<datafile" in head:
        return _load_logiqx(path, label)
    return _load_clrmamepro(path, label)


def _load_logiqx(path, label):
    out, dat_sid, header_name = [], None, label
    for _ev, el in ET.iterparse(path, events=("end",)):
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "header":
            header_name = (el.findtext("name") or label).strip()
            dat_sid = system_from_dbname(header_name)
        elif tag in ("game", "machine"):
            bios = el.get("isbios") == "yes"
            desc = (el.findtext("description") or el.get("name") or "").strip()
            for r in el.iter():
                if r.tag.rsplit("}", 1)[-1] != "rom":
                    continue
                rn = r.get("name") or desc
                try:
                    size = int(r.get("size") or 0)
                except ValueError:
                    continue
                sid = _sys_for_rom(dat_sid, rn)
                nm = os.path.splitext(os.path.basename(rn.replace("\\", "/")))[0]
                out.append(Entry(_crcint(r.get("crc")), size, _hexb(r.get("md5")),
                                 _hexb(r.get("sha1")), nm if bios or not desc else nm,
                                 rn, "bios" if bios else sid, bios,
                                 "DAT: " + header_name))
            el.clear()
    return out


_CMP_GAME = re.compile(rb"\b(game|machine|resource)\s*\(", re.I)
_CMP_ROM = re.compile(rb"\brom\s*\(\s*(.*?)\)\s*(?=\)|rom|$)", re.S | re.I)
_CMP_FIELD = re.compile(rb'(\w+)\s+("([^"]*)"|(\S+))')


def _load_clrmamepro(path, label):
    with open(path, "rb") as f:
        text = f.read()
    hdr = re.search(rb'clrmamepro\s*\((.*?)\n\)', text, re.S)
    dat_sid, header_name = None, label
    if hdr:
        m = re.search(rb'name\s+"([^"]+)"', hdr.group(1))
        if m:
            header_name = m.group(1).decode("utf-8", "replace")
            dat_sid = system_from_dbname(header_name)
    out = []
    for gm in _CMP_GAME.finditer(text):
        kind = gm.group(1).lower()
        end = text.find(b"\n)", gm.end())
        block = text[gm.end(): end if end > 0 else len(text)]
        bios = kind == b"resource"
        for rm in re.finditer(rb"rom\s*\(\s*(.*?)\s\)", block, re.S):
            fields = {}
            for fm in _CMP_FIELD.finditer(rm.group(1)):
                fields[fm.group(1).decode().lower()] = (fm.group(3) if fm.group(3) is not None
                                                        else fm.group(4)).decode("utf-8", "replace")
            if "size" not in fields:
                continue
            rn = fields.get("name", "")
            try:
                size = int(fields["size"])
            except ValueError:
                continue
            sid = _sys_for_rom(dat_sid, rn)
            nm = os.path.splitext(os.path.basename(rn.replace("\\", "/")))[0]
            out.append(Entry(_crcint(fields.get("crc")), size, _hexb(fields.get("md5")),
                             _hexb(fields.get("sha1")), nm, rn, "bios" if bios else sid,
                             bios, "DAT: " + header_name))
    return out


class HashDB:
    def __init__(self):
        self.by_crc: Dict[int, List[Entry]] = defaultdict(list)
        self.by_md5: Dict[bytes, Entry] = {}
        self.sizes: Dict[str, set] = defaultdict(set)
        self.disc_sizes = set()         # sizes of Redump's disc images
        self.sources: List[str] = []
        self.count = 0

    def add(self, entries: List[Entry], label: str = ""):
        for e in entries:
            if e.crc is not None:
                self.by_crc[e.crc].append(e)
            if e.md5:
                self.by_md5.setdefault(e.md5, e)
            if e.system and e.size:
                self.sizes[e.system].add(e.size)
            self.count += 1
            if (e.source or "").startswith("Redump: "):
                self.disc_sizes.add(e.size)
        self._names = None
        if label:
            self.sources.append("%s (%d)" % (label, len(entries)))

    # -- lookup ---------------------------------------------------------
    def lookup(self, data: bytes, crc: Optional[int] = None, systems=None) -> Optional[Entry]:
        size = len(data)
        if crc is None:
            crc = zlib.crc32(data) & 0xFFFFFFFF
        cands = [e for e in self.by_crc.get(crc, ()) if e.size == size]
        if len(cands) > 1:
            # Same dump listed by several databases: No-Intro-style names first.
            # Module tables only fill gaps: a database entry for the same dump wins.
            cands.sort(key=lambda e: (not is_reference(e), not_no_intro(e), e.source.startswith("Module:")))
        if cands:
            sha = md5 = None
            best = None
            for e in cands:
                if e.sha1:
                    sha = sha or hashlib.sha1(data).digest()
                    if e.sha1 != sha:
                        continue
                elif e.md5:
                    md5 = md5 or hashlib.md5(data).digest()
                    if e.md5 != md5:
                        continue
                if systems and e.system not in systems and e.system not in (None, "bios"):
                    best = best or e
                    continue
                return e
            if best:
                return best
        if self.by_md5:
            e = self.by_md5.get(hashlib.md5(data).digest())
            if e and (e.size in (0, None) or e.size == size):
                return e
        return None

    def other_names(self, e: Entry, data: bytes) -> List[str]:
        """What other databases call this dump (a checklist may use an older name)."""
        crc = zlib.crc32(data) & 0xFFFFFFFF
        out = []
        for x in self.by_crc.get(crc, ()):
            if x.size == len(data) and x.name != e.name and x.name not in out and \
                    not (x.sha1 and e.sha1 and x.sha1 != e.sha1):
                out.append(x.name)
        return out

    def by_name(self, name: str) -> List[Entry]:
        """Entries with this game name (built on first use)."""
        idx = getattr(self, "_names", None)
        if idx is None:
            idx = defaultdict(list)
            for es in self.by_crc.values():
                for e in es:
                    idx[e.name].append(e)
            self._names = idx
        return idx.get(name, [])

    def sizes_for(self, systems) -> List[int]:
        s = set()
        for sid in systems:
            s |= self.sizes.get(sid, set())
        return sorted(s)


# ------------------------------------------------------------- loading ---
def default_rdb_dirs() -> List[str]:
    home = os.path.expanduser("~")
    cands = [
        os.path.join(home, "Library/Application Support/RetroArch/database/rdb"),
        os.path.join(home, ".config/retroarch/database/rdb"),
        os.path.join(home, ".var/app/org.libretro.RetroArch/config/retroarch/database/rdb"),
        os.path.join(home, "AppData/Roaming/RetroArch/database/rdb"),
        "/usr/share/libretro/database/rdb",
    ]
    return [d for d in cands if os.path.isdir(d)]


# RetroArch databases worth loading (the rest are computers/CD systems).
RDB_WANTED = [
    "Nintendo - Nintendo Entertainment System", "Nintendo - Family Computer Disk System",
    "Nintendo - Super Nintendo Entertainment System", "Nintendo - Nintendo 64",
    "Nintendo - Game Boy", "Nintendo - Game Boy Color", "Nintendo - Game Boy Advance",
    "Nintendo - Pokemon Mini", "Nintendo - Virtual Boy", "Sega - Mega Drive - Genesis",
    "Sega - 32X", "Sega - Master System - Mark III", "Sega - Game Gear", "Sega - SG-1000",
    "SNK - Neo Geo Pocket", "SNK - Neo Geo Pocket Color", "Coleco - ColecoVision",
    "Mattel - Intellivision", "Atari - 2600", "Atari - 5200", "Atari - 7800", "Atari - Lynx",
    "NEC - PC Engine - TurboGrafx 16", "Magnavox - Odyssey2",
]


def _cache_dir():
    d = os.environ.get("ROMEXTRACTOR_CACHE") or os.path.join(
        os.path.expanduser("~"), "Library/Caches/RomExtract"
        if os.path.isdir(os.path.expanduser("~/Library")) else ".cache/romextract")
    os.makedirs(d, exist_ok=True)
    return d


def _cached(path, loader):
    st = os.stat(path)
    key = hashlib.sha1(("%d|%s|%d|%d" % (CACHE_VERSION, path, st.st_mtime_ns, st.st_size)).encode()).hexdigest()
    cp = os.path.join(_cache_dir(), key + ".pkl")
    if os.path.exists(cp):
        try:
            with open(cp, "rb") as f:
                return pickle.load(f)
        except Exception:
            pass
    entries = loader(path)
    try:
        with open(cp, "wb") as f:
            pickle.dump(entries, f, protocol=4)
    except OSError:
        pass
    return entries


def build_db(rdb_dirs=None, dat_paths=None, known_tables=None, log=print, daily=None) -> HashDB:
    db = HashDB()
    for label, ents in daily or []:         # first: the newest names win
        db.add(ents, label)
    for d in (rdb_dirs if rdb_dirs is not None else default_rdb_dirs()):
        for name in RDB_WANTED:
            p = os.path.join(d, name + ".rdb")
            if os.path.exists(p):
                db.add(_cached(p, load_rdb), "RetroArch " + name)
    for root in dat_paths or []:
        files = [root] if os.path.isfile(root) else sorted(
            glob.glob(os.path.join(root, "**", "*.dat"), recursive=True)
            + glob.glob(os.path.join(root, "**", "*.xml"), recursive=True))
        for p in files:
            try:
                db.add(_cached(p, load_dat), os.path.basename(p))
            except Exception as e:  # malformed DATs shouldn't stop a scan
                log("Skipped DAT %s: %s" % (p, e))
    for label, rows in (known_tables or {}).items():
        ents = []
        for r in rows:
            ents.append(Entry(_crcint(r.get("crc")), int(r.get("size") or 0), _hexb(r.get("md5")),
                              _hexb(r.get("sha1")), os.path.splitext(r["name"])[0], r["name"],
                              r.get("system"), bool(r.get("bios")), "Module: " + label))
        db.add(ents, "module " + label)
    return db
