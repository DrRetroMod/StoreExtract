"""The scan engine: recursively unpack inputs, fingerprint ROMs, confirm them
by hash, and write verified files (plus clearly-labelled unverified ones)."""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import sys
import threading
import time
import zlib
from typing import Callable, Dict, List, Optional

from . import bios as bios_mod
from . import releases
from . import containers, detect, nesheader, snesaudio
from .blob import Blob, BytesBlob, FileBlob, SliceBlob, TempFileBlob
from .crypto import Keyring
from .db import Entry, HashDB, is_reference, not_no_intro as _not_no_intro
from .systems import HEADERLESS, SYSTEMS, system_ext, system_name

WHOLE_LIMIT = 96 << 20        # whole-blob hash check up to this size
RAW_SCAN_LIMIT = 8 << 30      # signature scan blobs up to this size
WEAK_LIMIT = 64 << 20
FIX_OPTIONS = {
    "fix_headers": "header fixes",
    "fix_padding": "padding of trimmed ROMs",
    "fix_sound": "SNES sound rebuilds",
    "fix_bios": "BIOS restores",
    "fix_edits": "undoing known collection edits",
    "fix_order": "reordering",
    "derive_bios": "derived BIOS files",
    "reconstruct": "reconstructions",
    "keep_as_found": "as-found copies",
}
# Editing a BIOS is strictly opt-in: as found unless switched on.
# Smash Bros. for Wii U writes the header with a zero in place of the 1A.
NES_MAGIC = (b"NES\x1a", b"NES\0")
# The changes that can also be made later, to files already saved ("Make it match").
MATCH_FIXES = ("fix_headers", "fix_padding", "fix_bios", "fix_edits", "fix_sound", "fix_order")
FIX_DEFAULTS = {"fix_bios": False, "derive_bios": False}
BIG_UNPACKED = 64 << 20      # unpacked archives above this skip the raw byte search
LOAD_LIMIT = 256 << 20         # encrypted files up to this size are held in memory while searched
MAX_DEPTH = 14
SKIP_EXT = {"nus3bank", "brstm", "bcstm", "bfstm", "png", "jpg", "jpeg", "gif", "bmp", "tga", "dds", "ogg", "wav", "mp3", "mp4",
            "webm", "bik", "usm", "avi", "mov", "ttf", "otf", "txt", "xml", "json", "ini",
            "cfg", "html", "htm", "css", "js", "pdf", "dll", "pdb", "manifest", "plist",
            "icns", "ico", "lnk", "url", "md", "log", "csv", "sh", "bat", "py", "lua"}


BIOS_SEARCH_LIMIT = 64 << 20




class Found:
    def __init__(self, data: bytes, system: Optional[str], status: str, entry: Optional[Entry],
                 source: str, title: str = "", note: str = ""):
        self.data = data
        self.system = system
        self.status = status            # verified | unverified | bios
        self.entry = entry
        self.sources = [source]
        self.title = title
        self.notes = [note] if note else []
        self.limitations = []
        self.changes: List[str] = []    # what RomExtract changed, in plain words
        self.crc = zlib.crc32(data) & 0xFFFFFFFF
        self.sha1 = hashlib.sha1(data).hexdigest()
        self.md5 = hashlib.md5(data).hexdigest()
        self.size = len(data)
        self.path = None                # where it is (or, in a preview, would be) saved
        self.written = False            # saved to disk in this scan
        self.replaces = None            # an earlier, less certain copy this scan saved
        self.sound = None               # (pcm, loop table) of a SNES ROM whose sound is kept apart
        self.fixable = None             # what "Make it match" could turn this into
        # Every different copy that was changed into these bytes: size, hashes,
        # path, where it came from and what was changed.
        self.originals: List[dict] = []
        self.unsaved = []               # (its dict, bytes, sound) of originals not saved yet
        self.module = None
        self.ext = None                 # its own extension, for a ROM kept in another byte order
        self.bios = None                # a BIOS that matches nothing: the file name it would have had
        self.aka: List[str] = []        # other databases' names for the same bytes

    def keep_original(self, data: bytes, source: str, changes: List[str], sound=None, ext=None) -> bool:
        """Keep the bytes as found next to the changed ones. False when the same
        bytes are kept already (the source is added to them)."""
        sha1 = hashlib.sha1(data).hexdigest()
        for a in self.originals:
            if a["sha1"] == sha1:
                if source not in a["sources"]:
                    a["sources"].append(source)
                return False
        a = {"size": len(data), "crc32": "%08x" % (zlib.crc32(data) & 0xFFFFFFFF), "sha1": sha1,
             "path": None, "sources": [source], "changes": list(changes)}
        if ext:
            a["ext"] = ext
        self.originals.append(a)
        self.unsaved.append((a, bytes(data), sound))
        return True

    def free(self):
        """Forget the bytes once saved; everything the report needs stays."""
        self.data = None
        self.unsaved = []

    def filename(self) -> str:
        if self.entry is not None:
            fn = self.entry.filename(system_ext(self.system or ""))
            if not is_reference(self.entry) and self.status != "bios" and self.system:
                # A collection's DAT may use its own extension (.rom, .68K):
                # use the system's usual one.
                fn = os.path.splitext(fn)[0] + "." + system_ext(self.system)
        else:
            ext = (os.path.splitext(self.bios)[1][1:] or "bin") if self.bios is not None else system_ext(self.system or "bios")
            game, region = _parent_name(self.sources[0] if self.sources else "")
            if self.title:              # "Ice Climber (Super Smash Bros. Brawl, Europe)"
                t = _with_tag(self.title, ", ".join(x for x in (game, region) if x))
            else:
                where = self.source_label()
                t = "%s - Unidentified ROM" % (game + (" (%s)" % region if region else "")) if game else "Unidentified ROM"
                if where and where.lower() != game.lower():
                    t += " [%s]" % where
            fn = "%s (unverified %08X).%s" % (t, self.crc, self.ext or ext)
        return _safe(fn)

    def source_label(self) -> str:
        """Short 'where it came from' tag, e.g. 'en-pch-Rom2' for
        'disc.iso › en/pch/Rom2.bin'."""
        inner = self.sources[0].split(" › ")[-1] if self.sources else ""
        inner = re.sub(r"\s*\[[^\]]*\]$", "", inner)        # drop '[yaz0]' style suffixes
        inner = os.path.splitext(inner)[0].replace("\\", "/")
        parts = [p for p in inner.split("/") if p][-3:]
        return "-".join(parts)[:60]

    def folder(self) -> str:
        if self.status == "bios" or self.bios is not None:
            f = os.path.join("BIOS", _safe(system_name(self.system) if self.system and
                                           self.system != "bios" else "Other"))
            return f if self.status == "bios" else os.path.join("_Unverified", f)
        sysn = _safe(system_name(self.system or "unknown"))
        if self.status == "unverified":
            return os.path.join("_Unverified", sysn)
        return sysn

    def display_name(self):
        if self.entry is not None:
            return self.entry.name
        return self.title or "Unknown %s ROM" % system_name(self.system or "")

    def to_dict(self):
        row = {"name": self.display_name(), "file": self.filename(), "system": self.system,
                "system_name": system_name(self.system or "bios"), "status": self.status, "aka": self.aka,
                "kind": "bios" if self.status == "bios" or self.bios is not None else "rom",
                "matched": bios_mod.is_match({"status": self.status, "name": self.display_name()}),
                "extraction": "saved" if self.written else "found", "limitations": self.limitations,
                "size": self.size, "crc32": "%08x" % self.crc, "md5": self.md5, "sha1": self.sha1,
                "sources": self.sources, "notes": self.notes, "path": self.path,
                "db": self.entry.source if self.entry else None, "module": self.module,
                "changes": self.changes, "fixable": self.fixable,
                "as_found": self.originals[0] if self.originals else None,
                "also_as_found": self.originals[1:]}
        from .checklist import assessment
        row.update(assessment(row))
        return row


def _safe(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip().rstrip(".")
    return name[:200] or "unnamed"


class Scanner:
    def __init__(self, db: HashDB, keyring: Keyring, options: Optional[dict] = None,
                 log: Callable[[str], None] = print, progress: Callable[[dict], None] = None,
                 modules=None):
        self.db = db
        self.keyring = keyring
        self.options = dict(options or {})
        self.log = log
        self.progress = progress or (lambda d: None)
        self.found: Dict[str, Found] = {}
        self.cancelled = threading.Event()
        self.modules = modules or []
        # With an output folder given, results are saved after each input file and
        # their memory is freed. Without one they wait for write().
        out = self.options.get("out_dir")
        self.out_dir = os.path.abspath(os.path.expanduser(out)) if out else None
        self.dry_run = bool(self.options.get("dry_run"))
        self.pending: List[Found] = []  # found, not saved yet
        self.saved = 0                  # files saved or already there
        self.save_error = None
        self.problems: List[str] = []   # for the log in the output folder
        self._used: Dict[str, str] = {}
        self.inputs_done = self.inputs_total = 0
        self.ctx = containers.Context(keyring, self.out_dir, log, self.options)
        self.ctx.cancelled = self.cancelled.is_set
        self.ctx.splices = [sp for m in self.modules for sp in getattr(m, "splices", [])]
        self.stats = {"files": 0, "blobs": 0, "bytes": 0, "start": time.time()}
        self._current = ""
        self._direct = False            # the file itself was added, not a folder it is in
        self.parents = {}               # scanned files that are ROMs themselves: not copied
        self.media = {}                 # input -> [files, bytes] of video and music not searched
        self.discs = []                 # whole disc images compared with Redump
        self.releases = {}              # input path -> release info (ID, region, revision)
        self.deep = bool(self.options.get("deep"))
        self.bios_lib = self.options.get("bios_lib")
        self.include_unverified = self.options.get("unverified", True)
        # Preservation first: each change RomExtract can make is a switch, and
        # every change made is recorded on the result.
        self.fix = {k: bool(self.options.get(k, FIX_DEFAULTS.get(k, True))) for k in FIX_OPTIONS}
        self._bios_skipped = False
        self._originals = set()        # sha1 of as-found bytes that were fixed
        self.repairs = {}
        for m in self.modules:
            for r in getattr(m, "repairs", []):
                self.repairs[int(str(r["crc"]), 16)] = dict(r, module=m.title)

    # ---------------------------------------------------------- inputs ---
    def _is_output(self, path: str) -> bool:
        if not self.out_dir or os.path.basename(path).lower() != os.path.basename(self.out_dir).lower():
            return False
        try:
            return os.path.samefile(path, self.out_dir)
        except OSError:
            return False

    def scan_paths(self, paths: List[str]):
        self.inputs_total = len(paths)
        self.ctx.clear_stale_temp()
        try:
            for p in paths:
                if self.cancelled.is_set():
                    break
                self._scan_input(os.path.expanduser(p))
                if not self.cancelled.is_set():
                    self.inputs_done += 1
        finally:
            self.ctx.clear_temp()

    def _scan_input(self, p: str):
        if os.path.isdir(p):
            def unreadable(e):
                self.ctx.warn("Can't read %s: %s%s" % (e.filename or p, e.strerror or e, (
                    ". Allow access in System Settings → Privacy & Security → Files and Folders"
                    if sys.platform == "darwin" and isinstance(e, PermissionError) else "")))
            for root, dirs, files in os.walk(p, onerror=unreadable):
                dirs[:] = sorted(d for d in dirs if not d.startswith("."))
                for d in [d for d in dirs if self._is_output(os.path.join(root, d))]:
                    self.log("Skipping the output folder %s" % os.path.join(root, d))
                    dirs.remove(d)
                for fn in sorted(files):
                    if self.cancelled.is_set():
                        return
                    # M2 packages: alldata.bin is read through its alldata.psb.m index
                    if fn.lower().endswith(".bin") and (fn[:-4] + ".psb.m") in files:
                        continue
                    self._scan_file(os.path.join(root, fn), p)
        elif os.path.isfile(p):
            self._direct = True
            try:
                self._scan_file(p, os.path.dirname(p))
            finally:
                self._direct = False
        else:
            self.log("Not found: %s" % p)
            self.problems.append("Not found: %s" % p)

    def _scan_file(self, path: str, root: str):
        name = os.path.relpath(path, os.path.dirname(root.rstrip("/")) or "/")
        ext = path.rsplit(".", 1)[-1].lower() if "." in os.path.basename(path) else ""
        if ext in SKIP_EXT or os.path.basename(path).startswith("."):
            return
        try:
            if os.path.getsize(path) < 16:
                return
            fb = FileBlob(path, name)
        except OSError as e:
            self.log("Cannot read %s: %s" % (path, e))
            return
        self.stats["files"] += 1
        self._current = name
        self.progress({"file": name, "files": self.stats["files"], "found": len(self.found),
                       "input": self.inputs_done + 1, "inputs": self.inputs_total, "saved": self.saved})
        self.log("Scanning %s (%s)" % (name, _human(fb.size)))
        self.ctx.hints = self._hints_for(path)
        before = set(self.found)
        try:
            self.process(fb, 0)
            if name in self.media:
                self.log("  Not searched: %d video and music file(s), %s (a deep scan searches them too)"
                         % (self.media[name][0], _human(self.media[name][1])))
            self._lock_on(fb, [self.found[k] for k in self.found if k not in before])
        except Exception as e:  # keep going on corrupt input
            self.log("  error in %s: %s: %s" % (name, type(e).__name__, e))
            self.problems.append("%s couldn't be read completely, so something in it may have been missed" % name)
        finally:
            fb.close()
            for extra in self.ctx.open_files:
                extra.close()
            self.ctx.open_files = []
            self.ctx.clear_temp()
            if self.out_dir:
                self._save_pending()

    def _lock_on(self, blob: Blob, new: List[Found]):
        """Sonic & Knuckles lock-on: some collections store the joined games,
        others only the parts and join them as you play. A joined game on the
        disc is used as it is. For the rest, rebuild the combination (S&K + game
        [+ S&K's 256 KB Sonic 2 patch ROM]) and keep it when it matches a known dump."""
        if not self.fix["reconstruct"]:
            return
        md = [f for f in new if f.system == "md" or (f.data[0x100:0x104] == b"SEGA" and len(f.data) >= 0x40000)]
        sk = [f for f in md if b"SONIC & KNUCKLES" in f.data[0x120:0x1D0].upper() and len(f.data) >= 0x200000]
        if not sk:
            return
        patches = [f.data for f in md if len(f.data) == 0x40000] + \
            [k.data[0x200000:0x240000] for k in sk if len(k.data) == 0x240000]
        title = lambda d: b" ".join(d[0x150:0x180].split()).upper()     # the same for every region
        stored = {title(k.data[0x200000:]) for k in sk if len(k.data) >= 0x280000}
        sk.sort(key=lambda f: len(f.data))      # Sonic & Knuckles alone before a joined game that starts with it
        for k in sk:
            base = k.data[:0x200000]
            for g in md:
                if g is k or b"SONIC & KNUCKLES" in g.data[0x120:0x1D0].upper() or len(g.data) < 0x80000 \
                        or title(g.data) in stored:
                    continue
                for tail in [b""] + patches:
                    combo = base + g.data + tail
                    e = self.db.lookup(combo)
                    if e is not None:
                        self._emit(combo, e.system or "md", "verified", e, blob, note="lock-on combination rebuilt",
                                   changes=["Rebuilt: %s joined to %s the way the lock-on cartridge does "
                                            "(an extra file; the parts are saved too)" % (k.display_name(), g.display_name())])


    def _hints_for(self, path: str) -> dict:
        """Module hints apply only to inputs that module claims, judged by its
        keywords in the input's path (e.g. a disc's game ID 'g5se8p')."""
        low = path.lower()
        hints = {}
        for m in self.modules:
            if m.hints and any(k and k in low for k in m.match):
                hints.update(m.hints)
        return hints

    # ---------------------------------------------------------- engine ---
    def process(self, blob: Blob, depth: int):
        """Look for ROMs in blob. A piece of an encrypted disc is decrypted once,
        not again for every kind of ROM it's searched for."""
        if blob.parent is not None and not self.deep and _is_media(blob):
            n = self.media.setdefault(self._current, [0, 0])
            n[0] += 1
            n[1] += blob.size
            return
        unload = blob.load(LOAD_LIMIT) if isinstance(blob, SliceBlob) else None
        try:
            self._process(blob, depth)
        finally:
            if unload:
                unload()

    def _process(self, blob: Blob, depth: int):
        if self.cancelled.is_set() or depth > MAX_DEPTH or blob.size < 16:
            return
        self.stats["blobs"] += 1
        if depth and blob.ext in SKIP_EXT:
            return
        before = len(self.found)

        # 0. Note which release this input is (disc ID / cartridge ID / serial).
        if depth <= 2 and self._current not in self.releases:
            r = None
            if blob.basename.upper() == "SYSTEM.CNF" and blob.size < 4096:
                r = releases.from_system_cnf(blob.read(0, blob.size).decode("latin-1"))
            elif depth <= 1 or blob.ext in ("iso", "gcm", "z64", "n64", "v64"):
                r = releases.from_blob(blob)
            if r:
                r["input"] = self._current
                self.releases[self._current] = r
                self.log("  Release: %s %s" % (releases.label(r), ("· " + r["title"]) if r.get("title") else ""))
        # 1. The whole blob may already be a ROM / BIOS.
        if depth == 0:
            self._check_disc(blob)
        if 0x8000 <= blob.size <= 16 << 20 and (blob.ext in ("rom", "sfc") or getattr(blob, "sound", None)) \
                and self._split_sound(blob):
            return
        if blob.size <= WHOLE_LIMIT and self._identify_whole(blob):
            # Big cartridges can carry other ROMs (e.g. Pokemon Stadium holds
            # a Game Boy boot ROM for its emulator), so still look inside.
            if blob.size >= 1 << 20:
                self._fingerprint(blob)
                # Files inside a verified cartridge (N64 Yay0 streams, DS file system).
                for u in containers.REGISTRY:
                    if u.name in ("n64-yay0", "nds") and u.probe(blob, self.ctx):
                        for c in u.open(blob, self.ctx):
                            if self.cancelled.is_set():
                                return
                            self.process(c, depth + 1)
            return
        # A known emulator-patched BIOS at the start of the blob: restore it.
        if bios_mod.PATCHED and blob.size >= 256:
            got = bios_mod.unpatch_at_start(blob.read)
            if got and not self.fix["fix_bios"]:
                fixed, _ = got
                b = bios_mod.identify(fixed)
                as_found = blob.read(0, len(fixed))
                self._emit(as_found, b["system"], "bios",
                           Entry(None, len(as_found), None, None, b["name"] + bios_mod.EDITED,
                                 b["file"], b["system"], True, "built-in BIOS list"), blob,
                           changes=["Kept as found: %d byte(s) differ from the console's %s, changed by the "
                                    "collection (Restore patched BIOS files is off)" % (_diff_count(as_found, fixed), b["name"])])
                if blob.size == len(fixed):
                    return
                got = None
            if got:
                fixed, _ = got
                b = bios_mod.identify(fixed)
                e = self.db.lookup(fixed) or Entry(None, len(fixed), None, None, b["name"], b["file"],
                                                   b["system"], True, "built-in BIOS list")
                as_found = blob.read(0, len(fixed))
                self._emit(fixed, (b or {}).get("system") or e.system, "bios", e, blob,
                           note="emulator patches undone",
                           changes=["%d byte(s) the collection's emulator patched were put back to the "
                                    "original BIOS values" % _diff_count(as_found, fixed)],
                           original=as_found)
                if blob.size == len(fixed):
                    return          # the as-found bytes are kept with it (_As Found)
        # A module already knows what this piece is (e.g. a cut-out cartridge).
        assumed = getattr(blob, "assumed_system", None)
        if assumed:
            if self.include_unverified:
                self._emit(blob.data(), assumed, "unverified", None, blob,
                           getattr(blob, "assumed_name", "") or blob.basename,
                           "named by collection module (no hash match)")
            return

        # 2. Containers
        unpacked = False
        for u in containers.REGISTRY:
            try:
                if not u.probe(blob, self.ctx):
                    continue
                children = u.open(blob, self.ctx)
            except Exception as e:
                self.log("  %s: %s reader failed (%s)" % (blob.basename, u.name, e))
                continue
            if not children:
                continue
            unpacked = True
            if depth < 3:
                self.log("  %s → %s: %d item(s)" % (blob.basename or "(data)", u.name, len(children)))
            containers.pair_sound(children)
            for c in children:
                if self.cancelled.is_set():
                    return
                if c.parent is None:
                    c.parent = blob
                try:
                    self.process(c, depth + 1)
                except MemoryError:
                    raise
                except Exception as e:      # one bad piece doesn't cost the rest of the game
                    self.log("  error in %s: %s: %s" % (c.display_path(), type(e).__name__, e))
                    self.problems.append("%s couldn't be read, so something in it may have been missed" % c.display_path())
                if isinstance(c, TempFileBlob):
                    c.close()
            if u.exclusive:
                return

        # 3. Fingerprint ROMs inside the raw bytes. Multi-GB blobs that no
        #    reader understood (e.g. an encrypted disc without keys) are only
        #    scanned in deep mode.
        #    A big archive a reader already unpacked (a 500 MB .mbundle) isn't
        #    searched again byte by byte: that only repeats the work and holds
        #    the whole thing in memory.
        if unpacked and blob.size > BIG_UNPACKED and not self.deep:
            return
        if blob.size <= (RAW_SCAN_LIMIT if self.deep else 1 << 30):
            self._fingerprint(blob)

        # 4. Compressed streams hidden inside.
        if blob.size <= 256 << 20 and not blob.name.startswith(("Yaz0@", "zlib@")):
            for c in containers.find_embedded_yaz0(blob, self.ctx):
                self.process(c, depth + 1)
            if self.deep or blob.ext in ("dol", "rel", "elf", "bin", "dat", "rpx", "rpl", "exe"):
                if blob.size <= 64 << 20:
                    for c in containers.find_embedded_zlib(blob, self.ctx):
                        self.process(c, depth + 1)

        # 5. A file literally called *bios* that nothing else claimed.
        if len(self.found) == before and "bios" in blob.basename.lower() and blob.size <= 4 << 20:
            data = blob.data()
            self._emit(data, bios_mod.guess_system(blob.basename, data), "bios", None, blob,
                       title=os.path.splitext(blob.basename)[0], note="named BIOS (no hash match)")

    # ------------------------------------------------------ identification ---
    def rebuild_sound(self, data: bytes, sound, limitations=None):
        """(ROM with its samples put back, what was done)."""
        out, st = snesaudio.restore(data, sound[0], sound[1])
        what = "Sound put back: %s sample blocks rebuilt from the separate sound data" % format(st["blocks"], ",")
        if st["missing"] and limitations is not None:
            limitations.append("Sound restoration left %d sample blocks unresolved" % st["missing"])
        if st["missing"]:
            what += "; %s could not be%s" % (format(st["missing"], ","), "" if sound[1] else
                                             " (the loop table, a .var file, wasn't with the game)")
        return out, what

    def _split_sound(self, blob: Blob) -> bool:
        """SNES games from Nintendo's Virtual Console keep their sound samples in
        a separate file. Put them back where the switch allows it."""
        data = blob.data()
        if not snesaudio.is_stripped(data):
            return False
        name = os.path.splitext(blob.basename)[0]
        title = data[0x7FC0:0x7FD5] if data[0x7FDC] ^ data[0x7FDE] == 0xFF else data[0xFFC0:0xFFD5] \
            if len(data) > 0xFFDF else b""
        title = title.decode("ascii", "ignore").strip() if title.isascii() else ""
        title = title if len(title) > 2 and title.isprintable() else name
        sound = containers.sound_of(blob)
        if sound is None:
            if self.include_unverified:
                self._emit(data, "snes", "unverified", None, blob, title, limitations=["Separate sound data is missing"], changes=[
                    "Kept as found: its sound samples are stored apart by the Virtual Console, and that file "
                    "(.pcm) wasn't found next to it"])
            return True
        limitations = []
        rebuilt, what = self.rebuild_sound(data, sound, limitations)
        fixed, e, changes, _, t = self._normalise(rebuilt, self.db.lookup(rebuilt))
        if not self.fix["fix_sound"]:
            target = e.name if e else t
            if self.include_unverified:
                self._emit(data, "snes", "unverified", None, blob, target or title, sound=sound, limitations=["Sound restoration was disabled"], changes=[
                    "Kept as found: its sound samples are stored apart by the Virtual Console (SNES sound rebuilds are "
                    "off)" + ("; with them put back it matches %s" % target if target else "")])
            return True
        if e is None and not self.include_unverified:
            return True
        if e is None and not t:
            changes.append("No exact match: the collection's copy dropped detail from the quietest samples, "
                           "or was edited, so some bytes may differ from the cartridge")
        self._emit(fixed, "snes", "verified" if e else "unverified", e, blob, t or title,
                   changes=[what] + changes, original=data, sound=sound,
                   limitations=limitations)
        return True

    def _set_fixable(self, f: Found):
        """Note on a result what the switched-off changes would turn it into."""
        if all(self.fix[k] for k in MATCH_FIXES) or f.size > 64 << 20 or \
                f.status != "unverified":
            return
        keep, self.fix = self.fix, dict(self.fix, **{k: True for k in MATCH_FIXES})
        try:
            data, e, changes = self.match(f.data, f.sound)
        finally:
            self.fix = keep
        if e is not None and data != f.data:
            if not f.limitations:
                f.limitations = ["Restoration produces a verified match for " + e.name]
            f.fixable = {"name": e.name, "changes": changes}

    def match(self, data: bytes, sound=None):
        """Every change this scanner's switches allow, for one saved ROM.
        Returns (data, entry, changes), entry None when nothing matches."""
        done = []
        if sound and snesaudio.is_stripped(data):
            data, what = self.rebuild_sound(data, sound)
            done.append(what)
        got = bios_mod.unpatch_at_start(lambda o, n: data[o:o + n]) if bios_mod.PATCHED and len(data) >= 256 else None
        if got and self.fix["fix_bios"]:
            fixed = got[0]
            b = bios_mod.identify(fixed)
            return fixed, Entry(None, len(fixed), None, None, b["name"], b["file"], b["system"], True,
                                "built-in BIOS list"), [
                "Restored from the collection's edited BIOS: %d byte(s) put back to the original BIOS values"
                % _diff_count(data[:len(fixed)], fixed)]
        if self.fix["fix_order"] and self.db.lookup(data) is None:
            for d, what in detect.reorders(data):
                if self.db.lookup(d) is not None:
                    data = d
                    done.append(what)
                    break
        data, e, changes, _, _ = self._normalise(data, self.db.lookup(data))
        return data, (e if e is not None and (is_reference(e) or e.bios) else None), done + changes

    def _padded(self, data: bytes):
        """Collections often store cartridge ROMs with the unused end cut off
        (Shining Force in Mega Drive Ultimate Collection). Pad back to the
        next power of two with FF or 00 and look again."""
        n = len(data)
        if n < 0x1000 or n & (n - 1) == 0 or n > 16 << 20:
            return None
        target = 1 << n.bit_length()
        for fill in (b"\xff", b"\x00"):
            d = data + fill * (target - n)
            e = self.db.lookup(d)
            if e is not None:
                return e, d, "padded with %02X from %s to %s (stored trimmed; the cartridge dump is full size)" % (
                    fill[0], _human(n), _human(target))
        return None

    def _nes_canonical(self, data: bytes, e: Optional[Entry]):
        """Prefer No-Intro's headered NES dump: match the data without its header,
        then rebuild the header No-Intro uses. Only the 16-byte header changes."""
        hdr = data[:4] in NES_MAGIC
        body = data[16:] if hdr else data
        eb = self.db.lookup(body) if hdr else e
        if eb is None:
            return e, data, "", None
        r = nesheader.rebuild(body, self.db.by_name(eb.name), data[:16] if hdr else None)
        if r and r[1] != data:
            what = "replaced with" if hdr else "added:"
            return r[0], r[1], "NES header %s the one No-Intro uses (ROM data unchanged)" % what, eb
        if r:
            return r[0], r[1], "", eb
        if data[:4] == b"NES\0":
            return eb, b"NES\x1a" + data[4:], "NES header's marker byte put back (ROM data unchanged)", eb
        if e is None or not is_reference(e):
            return eb, data, "", eb
        return e, data, "", eb

    def _normalise(self, data: bytes, e: Optional[Entry]):
        """Bring a match to the No-Intro / Redump reference dump where the
        switches allow it. Returns (data, entry, changes, original, title):
        original is the as-found bytes when they were changed; with a switch
        off, entry may be None and title names what it would match."""
        orig, changes, title = data, [], ""
        rep = self.repairs.get(zlib.crc32(data) & 0xFFFFFFFF) if (e is None or not is_reference(e)) else None
        if rep:
            fixed = bytearray(data)
            for off, val in rep.get("patch", []):
                if off < len(fixed):
                    fixed[off] = val
            for start, end, val in rep.get("fill", []):     # inclusive byte ranges
                start, end, val = int(str(start), 0), int(str(end), 0), int(str(val), 0)
                if end < len(fixed):
                    fixed[start:end + 1] = bytes([val]) * (end - start + 1)
            fixed = bytes(fixed)
            er = self.db.lookup(fixed)
            if er is None and fixed[:4] in NES_MAGIC:
                er = self.db.lookup(fixed[16:])     # the header is the collection's own
            if er is not None and is_reference(er):
                n = _diff_count(data, fixed)
                why = rep.get("why") or "edited by the collection"
                if self.fix["fix_edits"]:
                    e, data = er, fixed
                    changes.append("%d byte(s) put back to the original cartridge's values (%s; from the %s module)"
                                   % (n, why, rep["module"]))
                else:
                    changes.append("Kept as found: %d byte(s) differ from %s (%s; undoing known edits is off)"
                                   % (n, er.name, why))
                    title = er.name
        if e is None or not is_reference(e):
            p = self._padded(data)
            if p and (e is None or is_reference(p[0])):
                if self.fix["fix_padding"]:
                    e, data = p[0], p[1]
                    changes.append(p[2][0].upper() + p[2][1:])
                else:
                    changes.append("Kept as found. Matches %s if %s; padding is off" % (p[0].name, p[2]))
                    title = title or p[0].name
        if data[:4] in NES_MAGIC or (e is not None and e.system == "nes"):
            e2, d2, what, eb = self._nes_canonical(data, e)
            if d2 != data:
                if self.fix["fix_headers"]:
                    e, data = e2, d2
                    changes.append(what)
                else:
                    changes.append("Kept as found. The ROM data matches %s; its header differs from "
                                   "No-Intro's (header fixes are off)" % eb.name)
                    e, title = None, eb.name
            else:
                e = e2
        return data, e, changes, (orig if data != orig else None), title

    def _check_disc(self, blob: Blob):
        """Compare a whole disc image with Redump. Only read in full when Redump
        has a disc of exactly this size."""
        if not self.options.get("check_discs") or blob.parent is not None or blob.size <= WHOLE_LIMIT \
                or blob.size not in self.db.disc_sizes:
            return
        self.log("  Comparing the whole disc with Redump (%s to read)…" % _human(blob.size))
        crc, sha, pos, step = 0, hashlib.sha1(), 0, 8 << 20
        while pos < blob.size:
            if self.cancelled.is_set():
                return
            buf = blob.read(pos, min(step, blob.size - pos))
            if not buf:
                return
            crc = zlib.crc32(buf, crc)
            sha.update(buf)
            pos += len(buf)
            self.progress({"file": "%s (checking the disc, %d%%)" % (self._current, 100 * pos // blob.size)})
        self.progress({"file": self._current})
        hit = next((e for e in self.db.by_crc.get(crc & 0xFFFFFFFF, ())
                    if e.size == blob.size and (e.source or "").startswith("Redump: ")
                    and (not e.sha1 or e.sha1 == sha.digest())), None)
        self._disc_result(blob, hit)

    def _disc_result(self, blob: Blob, e: Optional[Entry]):
        self.discs.append({"input": blob.name, "name": e.name if e else None, "system": e.system if e else None})
        self.log("  Disc: exact match in Redump · %s" % e.name if e else
                 "  Disc: no exact match in Redump (a modified, trimmed or undocumented copy). Scanning it anyway")

    def _identify_whole(self, blob: Blob) -> bool:
        data = blob.data()
        e = self.db.lookup(data)
        if e is not None and not data.strip(data[:1]):
            e = None                    # blank filler matches silent tracks and the like
        if e is not None and blob.parent is None and (e.source or "").startswith("Redump: "):
            self._disc_result(blob, e)  # the disc you gave it, not something found in it
            return False
        data, e, changes, original, title = self._normalise(data, e)
        if e is None and title:
            if self.include_unverified:
                system = next((x.system for x in self.db.by_name(title) or [] if x.system), None)
                self._emit(data, system, "unverified", None, blob, title, changes=changes)
            return True
        if e is None:
            b = bios_mod.identify(data)
            if b:
                self._emit(data, b["system"], "bios", Entry(None, len(data), None, None, b["name"],
                                                            b["file"], b["system"], True,
                                                            "built-in BIOS list"), blob)
                return True
            return False
        if not is_reference(e) and not e.bios:
            # Only a collection's own list knows it (e.g. "coleco"); the
            # built-in BIOS list gives the proper name.
            known = bios_mod.identify(data)
            if known:
                e = Entry(None, len(data), None, None, known["name"], known["file"], known["system"],
                          True, "built-in BIOS list")
            elif re.search(r"bios|boot ?rom", (e.rom_name or e.name).lower()):
                # A collection DAT that names its BIOS file (ngpcbios.rom) but doesn't flag it.
                e = Entry(e.crc, e.size, e.md5, e.sha1, e.name, e.rom_name,
                          e.system or getattr(blob, "assumed_system", None) or bios_mod.guess_system(e.rom_name or "", data),
                          True, e.source)
        status = "bios" if e.bios or e.system == "bios" or bios_mod.identify(data) else "verified"
        system = e.system if e.system and e.system != "bios" else (
            None if status == "bios" else getattr(blob, "assumed_system", None)) or bios_mod.guess_system(
            e.rom_name or "", data)
        self._emit(data, system, status, e, blob, changes=changes, original=original)
        return True

    def _bios_search(self, blob: Blob):
        """BIOS files embedded in this blob: ones RomExtract knows, and those
        in the BIOS folders."""
        hits = list(bios_mod.embedded(blob))
        if self.bios_lib and self.bios_lib.count and blob.size <= BIOS_SEARCH_LIMIT:
            have = {(base, ref["size"]) for base, ref in hits}
            hits += [h for h in self.bios_lib.search(blob.read(0, blob.size)) if (h[0], h[1]["size"]) not in have]
        for base, ref in hits:
            chunk = blob.read(base, ref["size"])
            as_found, changes = chunk, []
            fixed = bios_mod.restore_patched(chunk)            # emulator-patched copy
            if fixed:
                if self.fix["fix_bios"]:
                    chunk = fixed
                    changes = ["%d byte(s) the collection's emulator patched were put back to the "
                               "original BIOS values" % _diff_count(as_found, fixed)]
                else:
                    changes = ["Kept as found: %d byte(s) differ from the original BIOS, patched by the "
                               "collection's emulator (BIOS restores are off)" % _diff_count(as_found, fixed)]
            e = self.db.lookup(chunk)
            known = bios_mod.identify(chunk)
            if e is not None and not e.bios and e.system != "bios" and not known:
                # A game that sits in the BIOS folder (e.g. a lock-on combination): keep it as a game.
                self._emit(chunk, e.system, "verified", e, blob)
                continue
            if e is None:
                stem = ref.get("title") or ref["name"].rsplit(".", 1)[0]
                if fixed and chunk is as_found:
                    stem += bios_mod.EDITED
                e = Entry(None, len(chunk), None, None, known["name"] if known else stem,
                          known["file"] if known else ref["name"], known["system"] if known else ref["system"],
                          True, "built-in BIOS list" if ref.get("title") else "your BIOS folder")
            system = (known or {}).get("system") or (e.system if e.system and e.system != "bios" else ref["system"])
            self._emit(chunk, system, "bios", e, blob, changes=changes,
                       original=as_found if chunk is not as_found else None)

    def _fingerprint(self, blob: Blob):
        self._bios_search(blob)
        dets = list(detect.DETECTORS)
        # Headerless systems (Intellivision, ColecoVision) can only be found by
        # trial hashing, which is slow; run it in deep scan or when a collection
        # module for this input asks for it (hint "weak_scan").
        if self.deep or (self.ctx.hints.get("weak_scan") and blob.size <= WEAK_LIMIT):
            dets += detect.WEAK_DETECTORS
        for det in dets:
            if self.cancelled.is_set():
                return
            try:
                for cand in det(blob, 4096):
                    self._verify(blob, cand)
            except Exception as e:
                self.log("  detector %s failed on %s: %s" % (det.__name__, blob.basename, e))

    def _verify(self, blob: Blob, cand: detect.Candidate):
        systems = cand.systems
        if cand.base == -1 and cand.convert:
            stored = (blob.data(), detect.order_note(cand.note), "smd")
            for note, data, _ext in cand.convert(None):
                e = self.db.lookup(data)
                if e:
                    self._emit(data, e.system or systems[0], "verified", e, blob, note=note, stored=stored)
                elif cand.strong and self.include_unverified:
                    self._emit(data, systems[0], "unverified", None, blob, cand.title, note, stored=stored)
            return
        remaining = blob.size - cand.base
        if remaining <= 0:
            return
        if cand.exact and cand.size_hint:
            sizes = [cand.size_hint]
        else:
            sizes = set(s for s in self.db.sizes_for(systems) if s <= remaining)
            if cand.size_hint and cand.size_hint <= remaining:
                sizes.add(cand.size_hint)
            if cand.base == 0 and blob.size <= WHOLE_LIMIT:
                sizes.add(blob.size)
            sizes = sorted(sizes)
        if not sizes:
            return
        top = min(sizes[-1], 128 << 20)
        window = blob.read(cand.base, top)
        raw, stored = window, lambda n: None
        if cand.transform:
            window = cand.transform(window)
            ext = re.search(r"\.(\w+)", cand.note)
            stored = lambda n: (raw[:n + 3 & ~3], detect.order_note(cand.note), ext and ext.group(1))

        hit, inside = None, []
        crc, prev = 0, 0
        for s in sizes:
            if s > len(window):
                break
            crc = zlib.crc32(window[prev:s], crc)
            prev = s
            ents = self.db.by_crc.get(crc & 0xFFFFFFFF)
            e = None
            if ents and any(x.size == s for x in ents):
                e = self.db.lookup(window[:s], crc & 0xFFFFFFFF, systems)
                # The largest known dump is what this is: Sonic & Knuckles +
                # Sonic 2 starts with the whole of Sonic & Knuckles.
                if e and (hit is None or is_reference(e)):
                    if hit and hit[0] and is_reference(hit[0]):
                        inside.append(hit)
                    hit = (e, window[:s])
            if (e is None or not is_reference(e)) and crc & 0xFFFFFFFF in self.repairs:
                if hit and hit[0] and is_reference(hit[0]):
                    inside.append(hit)
                hit = (e, window[:s])       # a known edit, though nothing may list the edited copy
        if hit and len(hit[1]) < cand.min_size:
            # It ends before the header that gave this ROM away, so it's only a
            # part: Pokemon Channel's mini games start with a copy of the BIOS.
            inside.append(hit)
            hit = None
        for e, d in inside:             # a known dump too, so it's kept as well
            self._emit(d, e.system or systems[0], "bios" if e.bios else "verified", e, blob, note=cand.note,
                       stored=stored(len(d)))
        if hit is None and cand.size_hint and cand.size_hint <= len(window):
            d = window[:cand.size_hint]
            e = self.db.lookup(d)
            if e is None and "nes" in systems and d[:4] == b"NES\x1a":
                e = self.db.lookup(d[16:])
            if e is None and "fds" in systems and d[:4] == b"FDS\x1a":
                e = self.db.lookup(d[16:])
            if e:
                hit = (e, d)
        if hit is None and cand.exact and cand.size_hint and cand.size_hint <= len(window):
            b = bios_mod.identify(window[:cand.size_hint])
            if b:
                self._emit(window[:cand.size_hint], b["system"], "bios",
                           Entry(None, cand.size_hint, None, None, b["name"], b["file"],
                                 b["system"], True, "built-in BIOS list"), blob)
                return
        if hit is None and cand.size_hint and cand.size_hint <= len(window) and \
                zlib.crc32(window[:cand.size_hint]) & 0xFFFFFFFF in self.repairs:
            hit = (None, window[:cand.size_hint])       # a known edit, though nothing lists the edited copy
        if hit:
            data, e, changes, original, title = self._normalise(hit[1], hit[0])
            if e is None:
                if self.include_unverified:
                    self._emit(data, systems[0], "unverified", None, blob, title, cand.note, changes=changes,
                               stored=stored(len(hit[1])))
                return
            extra = blob.size - cand.base - len(hit[1])
            if cand.base == 0 and not cand.transform and 0 < extra <= len(hit[1]) and blob.size <= WHOLE_LIMIT:
                # The file is this ROM and a little more: keep it as it was, too.
                changes = ["%s after the end of the ROM left out" % _human(extra)] + list(changes or [])
                original = blob.data()
            sysid = e.system if e.system and e.system != "bios" else systems[0]
            is_bios = e.bios or (cand.exact and bios_mod.identify(data))
            self._emit(data, sysid, "bios" if is_bios else "verified", e, blob, note=cand.note,
                       changes=changes, original=original, stored=stored(len(hit[1])))
            self._converted(cand, data, blob)
            return
        if not cand.strong or not self.include_unverified or systems[0] in HEADERLESS:
            return
        size = cand.size_hint if cand.size_hint and cand.size_hint <= len(window) else \
            _fallback_size(window, cand.base == 0)
        data = window[:size]
        if len(data) < 1024:
            return
        self._emit(data, systems[0], "unverified", None, blob, cand.title, cand.note, stored=stored(size))
        self._converted(cand, data, blob)

    def _converted(self, cand, data, blob):
        if not cand.convert or not self.fix["reconstruct"]:
            return
        for note, cdata, _ext in cand.convert(data):
            e = self.db.lookup(cdata)
            what = ["Converted: %s (an extra file; the original is saved too)" % note]
            if e:
                self._emit(cdata, e.system or cand.systems[0], "verified", e, blob, note=note, changes=what)
            elif self.include_unverified:
                self._emit(cdata, cand.systems[0], "unverified", None, blob, cand.title, note, changes=what)

    # ------------------------------------------------------------ output ---
    def _emit(self, data: bytes, system, status, entry, blob: Blob, title="", note="",
              changes=None, original=None, sound=None, stored=None, limitations=None):
        """`stored` is (bytes, what was done, extension) for a ROM that was found
        in another byte order: those bytes are the ones "as found"."""
        if status == "bios" and not self.options.get("save_bios", True):
            if not self._bios_skipped:
                self.log("  BIOS files and boot ROMs are not being saved (the switch is off)")
                self._bios_skipped = True
            return
        if stored is None and len(data if original is None else original) == blob.size:
            stored = getattr(blob, "stored", None)      # a collection's own format
        ext = None
        if stored:
            raw, what, ext = stored
            if self.fix["fix_order"]:
                original, changes = raw, [what] + list(changes or [])
            else:
                if not self.include_unverified:
                    return
                target = entry.name if entry else ""
                data, original, title, entry = raw, None, target or title, None
                status = status if status == "bios" else "unverified"
                changes = ["Kept as found: it's stored in another byte order (reordering is off)" +
                           ("; in normal order it matches %s" % target if target else "")]
        if self._is_parent(data, blob, changes):
            name = entry.name if entry else blob.basename
            if self._current not in self.parents:
                self.parents[self._current] = name
                self.log("  %s is the game you scanned, so it isn't copied. Only what's inside it is saved" % name)
            return
        bios = None
        if entry and status == "bios" and bios_mod.EDITED in entry.name:
            limitations = ["The collection modified this BIOS"]
        if status == "bios" and (entry is None or bios_mod.EDITED in entry.name):
            # Like any ROM, a BIOS that matches nothing is unverified, so an
            # edited copy can't be taken for the console's own.
            if not self.include_unverified:
                return
            status, bios = "unverified", entry.rom_name if entry else blob.basename
            title, entry = entry.name.replace(bios_mod.EDITED, "") if entry else title, None
        f = Found(bytes(data), system, status, entry, blob.display_path(), title, note)
        f.bios, f.ext = bios, None if original is not None else ext
        f.sound = sound
        if status == "unverified":
            from .catalogue import LIMITATIONS, NAMES
            if not limitations and f.sha1 in LIMITATIONS:
                limitations = [LIMITATIONS[f.sha1]]
            if f.sha1 in NAMES and NAMES[f.sha1] != f.title:
                if f.title:
                    f.aka.append(f.title)
                f.title = NAMES[f.sha1]
        f.limitations = list(limitations or [])
        f.changes = [c for c in (changes or []) if c]
        if original is not None:
            self._originals.add(hashlib.sha1(original).hexdigest())
        elif status == "unverified" and f.sha1 in self._originals:
            return      # the as-found bytes of something already fixed: kept with it, not twice
        if original is not None and self.fix["keep_as_found"]:
            f.keep_original(original, blob.display_path(), f.changes, sound, ext)
            f.sound = None      # saved with the original
        if entry is not None:
            f.aka = self.db.other_names(entry, f.data)
            known = bios_mod.identify(f.data) if status == "bios" else None
            if known and is_reference(entry):
                # No-Intro's name, with the file name emulators look for.
                f.entry = Entry(entry.crc, entry.size, entry.md5, entry.sha1, entry.name, known["file"],
                                entry.system, True, entry.source)
                f.aka.append(known["name"])
            if status == "bios" and not known:
                # A collection's edited copy still counts as that BIOS on a checklist.
                whole = bios_mod.restore_patched(f.data)
                orig = bios_mod.identify(whole) if whole else None
                if orig:
                    f.aka.append(orig["name"])
        old = self.found.get(f.sha1)
        if old:
            src = blob.display_path()
            if src not in old.sources:
                old.sources.append(src)
            # Prefer a verified identity over an unverified one
            if (old.status == "unverified" and status != "unverified") or \
                    (old.status == "bios" and status == "verified" and entry is not None and not entry.bios):
                self.found[f.sha1] = f
                f.sources = old.sources
                if old.originals:
                    if not f.originals:
                        f.changes = old.changes
                    new, f.originals, f.unsaved = f.unsaved, old.originals, old.unsaved
                    for a, d, snd in new:
                        f.keep_original(d, a["sources"][0], a["changes"], snd, a.get("ext"))
                f.replaces = old.path if old.written else old.replaces
                self.pending = [x for x in self.pending if x is not old] + [f]
                return
            # The same ROM again, from a copy that was changed in another way:
            # its own original bytes are kept too.
            for a, d, snd in f.unsaved:
                if old.keep_original(d, src, a["changes"], snd, a.get("ext")):
                    if old not in self.pending:
                        self.pending.append(old)
                    self.log("  + %s: a different as-found copy, kept too" % old.display_name())
                    for c in a["changes"]:
                        self.log("      changed: %s" % c)
            return
        self._set_fixable(f)
        self.found[f.sha1] = f
        self.pending.append(f)
        self.log("  %s %s [%s] %s" % ("✓" if f.to_dict()["matched"] else "≈", f.display_name(), system_name(system or "bios"), status))
        for c in f.changes:
            self.log("      %s %s" % ("as found:" if c.startswith("Kept as found") else "changed:", c))
        if status == "bios" and self.fix["derive_bios"]:
            for d, how in bios_mod.derive(f.data):
                k = bios_mod.identify(d)
                self._emit(d, k["system"], "bios", Entry(None, len(d), None, None, k["name"], k["file"], k["system"],
                                                         True, "built-in BIOS list"), blob,
                           note="derived from %s" % f.display_name(),
                           changes=["Derived (an extra file; the BIOS as found is saved too): %s" % how])
        self.progress({"file": self._current, "files": self.stats["files"],
                       "found": len(self.found), "last": f.to_dict()})

    def _is_parent(self, data: bytes, blob: Blob, changes) -> bool:
        """Is this the scanned game itself, rather than something found in it?"""
        if self._direct and blob.parent is None and len(data) == blob.size and not changes:
            return True
        if len(data) < 0x1000:
            return False
        # A cartridge that is a collection (Pokemon Stadium, Sonic Classic
        # Collection), however it was given.
        r = releases.from_blob(BytesBlob(bytes(data[:0x1000]), "header"))
        return bool(r) and r["platform"] in ("n64", "nds") and any(not p.endswith("-*") and fnmatch.fnmatchcase(r["id"], p)
                               for m in self.modules for v in getattr(m, "versions", []) for p in v.get("ids", []))

    def results(self) -> List[Found]:
        order = {"verified": 0, "bios": 1, "unverified": 2}
        return sorted(self.found.values(), key=lambda f: (order.get(f.status, 9),
                                                          system_name(f.system or "zz"),
                                                          f.display_name().lower()))

    def _target(self, folder: str, name: str, crc: int, sha1: str, dry_run: bool) -> str:
        """A path for these bytes that never replaces a different file: one saved
        earlier in this scan, or one already in the output folder."""
        stem, ext = os.path.splitext(name)
        names = [name, "%s (%08X)%s" % (stem, crc, ext)]
        n = 2
        while True:
            if not names:
                names = ["%s (%08X) %d%s" % (stem, crc, n, ext)]
                n += 1
            t = os.path.join(folder, names.pop(0))
            if self._used.get(t.lower(), sha1) != sha1:
                continue
            if not dry_run and os.path.lexists(t) and not _same_file(t, sha1):
                self.log("  Kept the different file already at %s" % t)
                self.problems.append("A different file was already at %s. It was left alone, and the new one "
                                     "was saved under another name" % t)
                continue
            self._used[t.lower()] = sha1
            return t

    def _save(self, f: Found, out_dir: str, dry_run: bool):
        again = f.data is None          # the ROM is saved; only new originals are left
        target = f.path if again else \
            self._target(os.path.join(out_dir, f.folder()), f.filename(), f.crc, f.sha1, dry_run)
        if not again:
            f.path = None
        for a, data, sound in f.unsaved:
            # Named like the ROM, with the game this version of it came from.
            stem, ext = os.path.splitext(os.path.basename(target))
            name = _safe(_with_tag(stem, _parent_name(a["sources"][0])[0]) + ("." + a["ext"] if a.get("ext") else ext))
            orig = self._target(os.path.join(out_dir, "_As Found", f.folder()), name,
                                int(a["crc32"], 16), a["sha1"], dry_run)
            if not dry_run:
                _write_file(orig, data, a["sha1"])
                self._save_sound(sound, orig)
            a["path"] = orig
        if again:
            return
        if not dry_run:
            _write_file(target, f.data, f.sha1)
            self._save_sound(f.sound, target)
            f.written = True
            self.saved += 1
            if f.replaces and f.replaces != target and _same_file(f.replaces, f.sha1):
                os.remove(f.replaces)       # our own copy under its earlier, less certain name
        f.path = target

    def _save_sound(self, sound, rom_path: str):
        """The separate sound data belongs with the as-found ROM: without it the
        samples couldn't be put back later."""
        if sound:
            stem = os.path.splitext(rom_path)[0]
            for ext, d in zip((".pcm", ".var"), sound):
                if d:
                    _write_file(stem + ext, d, hashlib.sha1(d).hexdigest())

    def _save_pending(self, out_dir: Optional[str] = None, dry_run: Optional[bool] = None):
        out_dir = out_dir or self.out_dir
        dry_run = self.dry_run if dry_run is None else dry_run
        if self.save_error or not self.pending:
            return
        order = {id(f): i for i, f in enumerate(self.results())}
        todo = sorted(self.pending, key=lambda f: order[id(f)])
        n, before = 0, self.saved
        try:
            for f in todo:
                self._save(f, out_dir, dry_run)
                f.free()
                n += 1
        except OSError as e:
            self.save_error = "Couldn't save to %s: %s" % (out_dir, e.strerror or e)
            self.log("⚠ %s. Stopping; %d ROM(s) saved so far." % (self.save_error, self.saved))
            self.cancelled.set()
        self.pending = todo[n:]
        if self.saved > before:
            self.log("  Saved %d ROM(s) to %s" % (self.saved - before, out_dir))
            self.progress({"saved": self.saved})

    def write(self, out_dir: str, dry_run: bool = False) -> dict:
        """Save anything not saved yet, and the report."""
        out_dir = os.path.abspath(os.path.expanduser(out_dir))
        self._save_pending(out_dir, dry_run)
        rows = [f.to_dict() for f in self.results()]
        report = {"generated": time.strftime("%Y-%m-%d %H:%M:%S"),
                  "output": out_dir, "dry_run": dry_run, "saved": self.saved,
                  "complete": not self.cancelled.is_set(), "error": self.save_error,
                  "inputs_done": self.inputs_done, "inputs_total": self.inputs_total,
                  "problems": self.problems, "warnings": self.ctx.warnings, "results": rows,
                  "discs": self.discs, "parents": self.parents, "media": self.media,
                  "releases": list(self.releases.values()),
                  "databases": self.db.sources[:200]}
        from .checklist import output_counts, totals
        report["counts"] = output_counts(rows)
        report["verification_counts"] = totals(rows)
        on_disk = report
        if self.options.get("earlier"):     # what earlier scans saved here, for the checklists
            on_disk = dict(report, earlier=self.options["earlier"])
        if not dry_run:
            try:
                os.makedirs(out_dir, exist_ok=True)
                _write_file(os.path.join(out_dir, "extraction-report.json"),
                            json.dumps(on_disk, indent=2, ensure_ascii=False).encode("utf-8"))
            except OSError as e:
                report["error"] = report["error"] or "Couldn't save the report: %s" % (e.strerror or e)
                self.log("⚠ Couldn't save extraction-report.json: %s" % (e.strerror or e))
        return report


def _write_file(path: str, data: bytes, sha1: Optional[str] = None):
    """Write via a .part file, so a file under its final name is always whole.
    With sha1, a file that already holds these bytes is left alone."""
    if sha1 and os.path.exists(path) and _same_file(path, sha1):
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


_IMAGES = {"iso", "bin", "cue", "img", "chd", "gcm", "rvz", "wia", "wbfs", "ciso", "gdi", "nsp", "xci", "nsz", "xcz",
           "wua", "wux", "wud", "3ds", "cia", "cci", "nds", "z64", "n64", "v64", "pkg", "zip", "7z", "exe", "dmg", "apk"}


def _parent_name(source: str):
    """(name, region) of the game a source came out of:
    "Wii/Brawl (Europe) (Rev 1).iso › main.dol" is ("Brawl", "Europe")."""
    from . import library
    outer, _, inner = source.partition(" › ")
    parts = [p for p in outer.replace("\\", "/").split("/") if p]
    if not parts:
        return "", ""
    stem, ext = os.path.splitext(parts[-1])
    if not (inner and ext[1:].lower() in _IMAGES):
        # A loose file: the folder that was scanned is the game, unless it only names a system.
        dirs = [p for p in parts[:-1] if not library.is_system(p)]
        stem = dirs[0] if dirs else stem
    name = re.split(r" [(\[]", stem, maxsplit=1)[0].strip()
    region = re.search(r" \(([^()]*)\)", stem)
    return re.sub(r"[()\[\]]", "", name)[:80].strip(), region.group(1) if region else ""


def _with_tag(name: str, tag: str) -> str:
    """name plus " (tag)", unless it says so already."""
    plain = lambda s: re.sub(r"[^a-z0-9]+", "", s.lower())
    return name if not tag or plain(tag.split(", ")[0]) in plain(name) else "%s (%s)" % (name, tag)


def _is_media(blob: Blob) -> bool:
    """A Nintendo video (THP) or streamed music (BRSTM) file, by its whole
    header rather than its name. A disc can hold gigabytes of them."""
    if blob.size < 0x40:
        return False
    h = blob.read(0, 16)
    if h[:4] == b"THP\0":
        return h[4:8] in (b"\0\1\0\0", b"\0\1\x10\0")
    return h[:6] == b"RSTM\xfe\xff" and int.from_bytes(h[8:12], "big") == blob.size


def _diff_count(a: bytes, b: bytes) -> int:
    return sum(1 for x, y in zip(a, b) if x != y) + abs(len(a) - len(b))


def _same_file(path, sha1):
    try:
        h = hashlib.sha1()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest() == sha1
    except OSError:
        return False


def _fallback_size(window: bytes, whole: bool) -> int:
    if whole:
        return len(window)
    end = len(window)
    while end > 1024 and window[end - 1] in (0x00, 0xFF):
        end -= 1
    size = 1024
    while size < end:
        size <<= 1
    return min(size, len(window))


def _human(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return ("%.1f %s" % (n, u)) if u != "B" else "%d B" % n
        n /= 1024.0
