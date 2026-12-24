"""Container unpackers. Each turns one Blob into child Blobs.

The registry is ordered; the first unpacker whose ``probe`` accepts a blob
and returns children wins. Collection modules can register more.
"""
from __future__ import annotations

import bz2
import gzip
import io
import lzma
import os
import re
import shutil
import struct
import subprocess
import tempfile
import zipfile
import zlib
from typing import Callable, List, Optional

from .blob import Blob, BytesBlob, FileBlob, TempFileBlob, TransformBlob
from . import codecs, crypto, discs, marchive, switch

MAX_STREAM = 1 << 30


class Unpacker:
    def __init__(self, name: str, probe: Callable[[Blob, "Context"], bool],
                 open_: Callable[[Blob, "Context"], List[Blob]], exclusive: bool = True,
                 description: str = ""):
        self.name, self.probe, self.open = name, probe, open_
        self.exclusive = exclusive
        self.description = description


class Context:
    """Scan-wide state the unpackers can use."""

    TEMP_PREFIX = ".romextract-temp-"

    def __init__(self, keyring: crypto.Keyring, temp_root: Optional[str] = None, log=print, options=None):
        self.keyring = keyring
        self.temp_root = temp_root      # where temporary files go if any are needed (the output folder)
        self._tmp = None
        self._made_root = False
        self.log = log
        self.options = options or {}
        self.hints = {}     # module hints, e.g. {"smc_dat": True}
        self.splices = []   # splice tables from collection modules
        self.warnings = []
        self.cancelled = lambda: False  # set by the scanner
        self.open_files = []  # extra files an unpacker opened (closed after each input)

    # Almost everything is read in place. Only archives that need 7-Zip are
    # unpacked to disk: in the output folder, removed after each input.
    def temp_dir(self) -> str:
        if self._tmp is None:
            if self.temp_root:
                self._made_root = not os.path.isdir(self.temp_root)
                os.makedirs(self.temp_root, exist_ok=True)
                self._tmp = tempfile.mkdtemp(prefix="%s%d-" % (self.TEMP_PREFIX, os.getpid()), dir=self.temp_root)
            else:
                self._tmp = tempfile.mkdtemp(prefix="romextractor_")
        return self._tmp

    def clear_temp(self):
        if self._tmp is None:
            return
        for _ in range(3):              # macOS's own ._ files can get in the way on exFAT drives
            shutil.rmtree(self._tmp, ignore_errors=True)
            if not os.path.exists(self._tmp):
                break
        else:
            self.log("  Couldn't remove the temporary folder %s; you can delete it" % self._tmp)
        self._tmp = None
        if self._made_root:             # a preview leaves nothing behind
            try:
                os.rmdir(self.temp_root)
            except OSError:
                pass
            self._made_root = False

    def clear_stale_temp(self):
        """Temporary folders left by a RomExtract that was quit or crashed mid-scan."""
        try:
            names = os.listdir(self.temp_root) if self.temp_root else []
        except OSError:
            return
        for n in names:
            m = re.match(re.escape(self.TEMP_PREFIX) + r"(\d+)-", n)
            p = os.path.join(self.temp_root, n)
            if not m or os.path.islink(p) or not os.path.isdir(p) or int(m.group(1)) == os.getpid():
                continue
            try:
                os.kill(int(m.group(1)), 0)     # still running: not ours to remove
            except ProcessLookupError:
                shutil.rmtree(p, ignore_errors=True)
            except (OSError, OverflowError):
                pass

    def warn(self, msg):
        if msg not in self.warnings:
            self.warnings.append(msg)
            self.log("⚠ " + msg)


REGISTRY: List[Unpacker] = []


def register(u: Unpacker, first=False):
    if first:
        REGISTRY.insert(0, u)
    else:
        REGISTRY.append(u)


def _mem(data: bytes, name: str, parent: Blob) -> Blob:
    return BytesBlob(data, name, parent)


def _head(b: Blob, n=16) -> bytes:
    return b.read(0, n)


# ------------------------------------------------------------- archives ---
def _zip_probe(b, ctx):
    return _head(b, 4) in (b"PK\x03\x04", b"PK\x05\x06")


# Files in a game's asset pack that are never a ROM: pictures, sound, video, fonts, text. A
# store game's pack can hold gigabytes of them, and each one skipped is a seek not made.
NOT_ROM_EXT = {"png", "jpg", "jpeg", "gif", "bmp", "tga", "dds", "ogg", "wav", "mp3", "mp4", "webm", "mpg",
               "bik", "usm", "avi", "mov", "ttf", "otf", "font", "txt", "xml", "json", "ini", "cfg", "html",
               "css", "js", "pdf", "shader", "strings", "waves", "sprite", "obj3d"}


def _zip_children(b: Blob, ctx, name_prefix="", skip_media=False):
    out = []
    try:
        zf = zipfile.ZipFile(b.open())
    except (zipfile.BadZipFile, OSError, ValueError, EOFError):
        return []
    for zi in zf.infolist():
        if zi.is_dir() or zi.file_size == 0 or zi.file_size > MAX_STREAM:
            continue
        if skip_media and zi.filename.rsplit(".", 1)[-1].lower() in NOT_ROM_EXT:
            continue
        if zi.compress_type == zipfile.ZIP_STORED and not zi.flag_bits & 1:
            # stored: slice directly, no copy
            try:
                lh = b.read(zi.header_offset, 30)
                nl, el = struct.unpack("<HH", lh[26:30])
                start = zi.header_offset + 30 + nl + el
                out.append(b.slice(start, zi.file_size, name_prefix + zi.filename))
                continue
            except Exception:
                pass
        try:
            out.append(_mem(zf.read(zi), name_prefix + zi.filename, b))
        except Exception as e:
            ctx.log("  zip member %s: %s" % (zi.filename, e))
    return out


register(Unpacker("zip", _zip_probe, _zip_children, description="ZIP / PCSX2 .p2s states"))


def _stream(name, magic, fn):
    def probe(b, ctx):
        return _head(b, len(magic)) == magic

    def open_(b, ctx):
        try:
            return [_mem(fn(b.read(0, min(b.size, MAX_STREAM))), b.basename + ".out", b)]
        except Exception:
            return []
    register(Unpacker(name, probe, open_))


_stream("gzip", b"\x1f\x8b", gzip.decompress)
_stream("xz", b"\xfd7zXZ\x00", lzma.decompress)
_stream("bzip2", b"BZh", bz2.decompress)


def _sevenz_tool():
    from .tools import which
    return which("7zz", "7z", "7za")


def _7z_probe(b, ctx):
    if _head(b, 6) == b"7z\xbc\xaf\x27\x1c":
        return True
    # self-extracting EXE: 7z or Nullsoft (NSIS) installer data inside the first 4 MiB
    return b.ext == "exe" and b.size < 1 << 32 and any(
        b.find(sig, 0, 4 << 20) > 0 for sig in (b"7z\xbc\xaf\x27\x1c", b"\xef\xbe\xad\xdeNullsoftInst"))


def _7z_unpacked_size(tool, path) -> int:
    """Bytes an archive unpacks to, or 0 if 7-Zip doesn't say."""
    r = subprocess.run([tool, "l", "-slt", "-p-", path], capture_output=True, stdin=subprocess.DEVNULL)
    body = r.stdout.split(b"----------", 1)
    return sum(int(x) for x in re.findall(rb"(?m)^Size = (\d+)", body[1])) if len(body) == 2 else 0


def _temp_space(b, ctx, need) -> bool:
    """Is there room for `need` bytes of temporary files (and some to spare)?"""
    free = shutil.disk_usage(ctx.temp_dir()).free
    if need + (256 << 20) <= free:
        return True
    ctx.warn("%s skipped: unpacking it needs %.1f GB of temporary space, and the output drive has %.1f GB free"
             % (b.basename, need / 1e9, free / 1e9))
    return False


def _7z_open(b, ctx):
    tool = _sevenz_tool()
    path = b.fs_path() if b.parent is None else None
    if not tool:
        ctx.warn("%s is a 7-Zip archive; install 7-Zip (brew install sevenzip) to unpack it"
                 % b.basename)
        return []
    try:
        if path is None:
            if not _temp_space(b, ctx, b.size):
                return []
            path = os.path.join(ctx.temp_dir(), "in_%d.7z" % id(b))
            with open(path, "wb") as f:
                pos = 0
                while pos < b.size:
                    f.write(b.read(pos, 16 << 20))
                    pos += 16 << 20
        need = _7z_unpacked_size(tool, path)
        if not _temp_space(b, ctx, need):
            return []
        dest = tempfile.mkdtemp(prefix="7z_", dir=ctx.temp_dir())
        ctx.log("  %s needs unpacking: %s of temporary files in %s (removed afterwards)"
                % (b.basename, "%.1f MB" % (need / 1e6) if need else "some", os.path.dirname(dest)))
        r = subprocess.run([tool, "x", "-y", "-p-", "-o" + dest, path], capture_output=True, stdin=subprocess.DEVNULL)
    except OSError as e:
        ctx.warn("Couldn't unpack %s: %s" % (b.basename, e))
        return []
    if r.returncode not in (0, 1):
        ctx.warn("7-Zip could not unpack %s" % b.basename)
        return []
    out = []
    for root, _d, files in os.walk(dest):
        for fn in files:
            p = os.path.join(root, fn)
            if os.path.islink(p) or not os.path.isfile(p):
                continue
            fb = TempFileBlob(p, os.path.relpath(p, dest))
            fb.parent = b
            out.append(fb)
    return out


register(Unpacker("7z", _7z_probe, _7z_open, description="7-Zip / SFX / NSIS installers (needs 7zz)"))


# ------------------------------------- Super Smash Bros. for Wii U packs ---
# content/ls indexes content/dt00 and dt01 (8 GB). Each entry is a pack of
# zlib streams at 128-byte boundaries. The Masterpiece games are in a few of
# them, one set per language, each game with a Virtual Console header in front.
_SMASH_ROM = (re.compile(rb"\0{4}.{4}\x30\0{3}.{20}F[A-Z0-9]{3}", re.S),          # NES, Disk System
              re.compile(rb"\0\x01\0\0.{4}\x30\0{3}.{24}J[A-Z0-9]{3}", re.S))   # SNES


def _smash_probe(b, ctx):
    if b.basename != "ls" or b.parent is not None or not b.fs_path():
        return False
    h = b.read(0, 8)
    return h[:4] == b"of\x02\0" and b.size == 8 + 16 * struct.unpack("<I", h[4:])[0] \
        and os.path.exists(os.path.join(os.path.dirname(b.fs_path()), "dt00"))


def _smash_is_rom(head: bytes) -> bool:
    return head[0x104:0x10C] == b"\xce\xed\x66\x66\xcc\x0d\x00\x0b" or any(r.match(head) for r in _SMASH_ROM)


def _smash_open(b, ctx):
    folder, packs = os.path.dirname(b.fs_path()), {}
    for n in range(2):
        p = os.path.join(folder, "dt%02d" % n)
        if os.path.exists(p):
            packs[n] = FileBlob(p, "dt%02d" % n)
            ctx.open_files.append(packs[n])
    ctx.log("  Looking for Masterpiece games in the game's data (%.1f GB, this takes a minute or so)…"
            % (sum(p.size for p in packs.values()) / 1e9))
    index, out, seen = b.read(8, b.size - 8), [], set()
    stream = re.compile(rb"\x78[\x01\x5e\x9c\xda]")
    for i in range(len(index) // 16):
        if ctx.cancelled():
            break
        _crc, off, size, pack, _ = struct.unpack_from("<IIIHH", index, 16 * i)
        if pack not in packs or size < 1024:
            continue
        data = packs[pack].read(off, size)
        for m in stream.finditer(data):
            if m.start() % 128:
                continue
            try:
                head = zlib.decompressobj().decompress(data[m.start():m.start() + 2048], 0x200)
                if not _smash_is_rom(head):
                    continue
                d = zlib.decompressobj().decompress(data[m.start():], 64 << 20)
            except zlib.error:
                continue
            key = zlib.crc32(d), len(d)
            if key not in seen:             # the same game again for another language
                seen.add(key)
                code = "gb-%08X" % key[0] if head[0x104:0x106] == b"\xce\xed" else \
                    head[0x24:0x28] if head[1] else head[0x20:0x24]
                code = re.sub(r"\W", "", code if isinstance(code, str) else code.decode("latin-1"))
                snes = _smash_snes(d, code, b)
                out += [snes] if snes else _smash_nes(d, code, b) or [_mem(d, "masterpiece/%s" % code, b)]
    return out


def _smash_snes(d: bytes, code: str, parent: Blob) -> Optional[Blob]:
    """A SNES Masterpiece: a table of offsets, the ROM, its sound samples
    (removed from the ROM) and their loop table."""
    if d[:4] != b"\0\1\0\0" or len(d) < 0x100:
        return None
    _, _, rom, pcm, loops, end = struct.unpack_from("<6I", d)
    if not 0x30 <= rom < pcm <= loops <= end <= len(d):
        return None
    c = _mem(d[rom:pcm], "masterpiece/%s.sfc" % code, parent)
    c.sound = (d[pcm:loops], d[loops:end])
    return c


def _smash_nes(d: bytes, code: str, parent: Blob) -> List[Blob]:
    """A NES Masterpiece: the ROM (with a slightly altered iNES header), then its
    settings. Disk games are left to the Famicom Disk System reader."""
    _, _, rom, end = struct.unpack_from("<4I", d)
    if d[:4] != bytes(4) or not 0x30 <= rom < end <= len(d) or d[rom:rom + 3] != b"NES":
        return []
    return [_mem(d[rom:end], "masterpiece/%s.nes" % code, parent)]


register(Unpacker("smash-wiiu", _smash_probe, _smash_open, description="Super Smash Bros. for Wii U data packs"))


# --------------------------------------------------- Apple binary plist ---
def bplist_files(b: Blob) -> List[Blob]:
    """Walk a bplist00 (Digital Eclipse .mbundle) and return every <data>
    object as a slice named by its dictionary key path. No copying."""
    if _head(b, 8) != b"bplist00" or b.size < 40:
        return []
    tr = b.read(b.size - 32, 32)
    osz, rsz = tr[6], tr[7]
    nobj, top, otab = struct.unpack(">QQQ", tr[8:32])
    if not (1 <= osz <= 8 and 1 <= rsz <= 8) or nobj > 50_000_000:
        return []
    offs_raw = b.read(otab, nobj * osz)

    def off(i):
        return int.from_bytes(offs_raw[i * osz:(i + 1) * osz], "big")

    def length(p, low):
        if low != 0xF:
            return low, p + 1
        m = b.read(p + 1, 1)[0]
        nb = 1 << (m & 0xF)
        return int.from_bytes(b.read(p + 2, nb), "big"), p + 2 + nb

    def string(i):
        p = off(i)
        m = b.read(p, 1)[0]
        t, low = m >> 4, m & 0xF
        n, p = length(p, low)
        if t == 0x5:
            return b.read(p, n).decode("latin-1")
        if t == 0x6:
            return b.read(p, n * 2).decode("utf-16-be", "replace")
        return None

    out: List[Blob] = []
    seen = set()

    def walk(i, path, depth):
        if depth > 32 or i in seen:
            return
        seen.add(i)
        p = off(i)
        m = b.read(p, 1)[0]
        t, low = m >> 4, m & 0xF
        if t == 0x4:  # data
            n, q = length(p, low)
            if n:
                out.append(b.slice(q, n, path or "data_%d" % i))
        elif t in (0xA, 0xD):
            n, q = length(p, low)
            refs = b.read(q, n * rsz * (2 if t == 0xD else 1))
            r = [int.from_bytes(refs[k * rsz:(k + 1) * rsz], "big") for k in range(len(refs) // rsz)]
            if t == 0xD:
                for k in range(n):
                    key = string(r[k]) or str(k)
                    walk(r[n + k], (path + "/" if path else "") + key, depth + 1)
            else:
                for k, ref in enumerate(r):
                    walk(ref, "%s[%d]" % (path, k), depth + 1)

    walk(top, "", 0)
    return out


register(Unpacker("bplist", lambda b, c: _head(b, 8) == b"bplist00",
                  lambda b, c: bplist_files(b), description="Apple bplist (.mbundle)"))


# -------------------------------------------------------- GameCube RARC ---
def rarc_files(b: Blob) -> List[Blob]:
    if _head(b, 4) != b"RARC":
        return []
    h = b.read(0, 0x40)
    data_off = struct.unpack(">I", h[0x0C:0x10])[0] + 0x20
    _nn, _no, nent, eoff, _ss, soff = struct.unpack(">IIIIII", h[0x20:0x38])
    eoff += 0x20
    soff += 0x20
    if nent > 1_000_000:
        return []
    ents = b.read(eoff, nent * 0x14)
    strs = b.read(soff, max(0, data_off - soff))
    out = []
    for i in range(nent):
        fid, _hash, typ, nofs, doff, dsize = struct.unpack(">HHHHII", ents[i * 20:i * 20 + 16])
        if fid == 0xFFFF or (typ >> 8) & 0x02:
            continue
        e = strs.find(b"\0", nofs)
        name = strs[nofs:e if e >= 0 else None].decode("shift_jis", "replace")
        if dsize and data_off + doff + dsize <= b.size:
            out.append(b.slice(data_off + doff, dsize, name))
    return out


register(Unpacker("rarc", lambda b, c: _head(b, 4) == b"RARC", lambda b, c: rarc_files(b),
                  description="GameCube RARC (.arc)"))


# ------------------------------------------- Sega "30GF" .fpg (X360/PS3) ---
def _rez_table(b):
    """Intellivision Lives (PS2/GameCube) .REZ: files packed one after another
    from offset 0, then a table of 108-byte entries: name (80 bytes, e.g.
    'NTV Games\\Arcade\\Bomb Squad.itv'), u32 size, file time, flags."""
    if b.size > 64 << 20:
        return None
    tail = b.read(0, b.size)
    pos = 0
    while True:
        pos = tail.find(b"NTV ", pos)
        if pos < 0 or pos + 216 > len(tail):
            return None
        if tail[pos + 108:pos + 112] == b"NTV ":
            break
        pos += 1
    out, off = [], 0
    while pos + 108 <= len(tail) and tail[pos:pos + 4] == b"NTV ":
        name = tail[pos:pos + 80].split(b"\0", 1)[0].decode("latin-1")
        size = struct.unpack_from("<I", tail, pos + 80)[0]
        if size == 0 or off + size > pos:
            return None
        out.append((name.replace("\\", "/"), off, size))
        off += size
        pos += 108
    return out if len(out) >= 2 else None


def _rez_open(b, ctx):
    return [b.slice(off, size, name) for name, off, size in _rez_table(b) or []]


register(Unpacker("ntv-rez", lambda b, c: b.basename.lower().endswith(".rez") and bool(_rez_table(b)),
                  _rez_open, description="Intellivision Lives .REZ archive"))


def _fpg_open(b, ctx):
    """Sega Mega Drive Ultimate Collection's flog_*.fpg: a table at 0x800 of
    (name CRC, offset, stored size, full size); zlib when the sizes differ."""
    n = struct.unpack("<I", b.read(4, 4))[0]
    if not 0 < n < 100000:
        return []
    tab = b.read(0x800, n * 16)
    out = []
    for i in range(n):
        crc, off, csize, usize = struct.unpack("<IIII", tab[i * 16:i * 16 + 16])
        if not csize or off + csize > b.size:
            continue
        name = "%08x" % crc
        if csize == usize:
            out.append(b.slice(off, csize, name))
            continue
        try:
            data = zlib.decompressobj().decompress(b.read(off, csize), usize)
        except zlib.error:
            continue
        out.append(_mem(data, name, b))
    return out


register(Unpacker("fpg", lambda b, c: _head(b, 4) == b"30GF", _fpg_open,
                  description="Sega 30GF .fpg archive (Mega Drive Ultimate Collection)"))


# ------------------------------------------------- Unity UnityFS ---
def _unityfs_open(b, ctx):
    """Files inside a Unity asset bundle (UnityFS), uncompressed."""
    head = b.read(0, 512)
    p = 8
    version = struct.unpack(">I", head[p:p + 4])[0]
    p += 4
    for _ in range(2):                     # player and engine version strings
        p = head.index(b"\0", p) + 1
    size, csize, usize, flags = struct.unpack(">qIII", head[p:p + 20])
    p += 20
    if version >= 7:
        p = (p + 15) & ~15
    if flags & 0x80:
        info_raw = b.read(b.size - csize, csize)
        data_start = p
    else:
        info_raw = b.read(p, csize)
        data_start = p + csize
    if flags & 0x200:
        data_start = (data_start + 15) & ~15

    def unpack(raw, comp, n):
        if comp == 0:
            return raw
        if comp == 1:
            return lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[
                lzma._decode_filter_properties(lzma.FILTER_LZMA1, raw[:5])]).decompress(raw[5:], n)
        if comp in (2, 3):
            return codecs.lz4_block_decompress(raw, n)
        raise ValueError("unsupported UnityFS compression %d" % comp)
    info = unpack(info_raw, flags & 0x3F, usize)
    q = 16
    nblocks = struct.unpack(">i", info[q:q + 4])[0]
    q += 4
    blocks = []
    for _ in range(nblocks):
        u, c, f = struct.unpack(">IIH", info[q:q + 10])
        q += 10
        blocks.append((u, c, f))
    if sum(u for u, _, _ in blocks) > MAX_STREAM:
        return []
    data = bytearray()
    pos = data_start
    for u, c, f in blocks:
        data += unpack(b.read(pos, c), f & 0x3F, u)
        pos += c
    nnodes = struct.unpack(">i", info[q:q + 4])[0]
    q += 4
    whole = _mem(bytes(data), b.basename + " [data]", b)
    out = []
    for _ in range(nnodes):
        off, n, _f = struct.unpack(">qqI", info[q:q + 20])
        q += 20
        e = info.index(b"\0", q)
        name = info[q:e].decode("utf-8", "replace")
        q = e + 1
        if off + n <= len(data):
            out.append(whole.slice(off, n, name))
    return out


register(Unpacker("unityfs", lambda b, c: _head(b, 8) == b"UnityFS\0", _unityfs_open,
                  description="Unity asset bundle (UnityFS, LZ4/LZMA)"))


# ------------------------------------------- Activision RPF (PS2) ---
def _rpf_probe(b, c):
    if b.size < 64 or b.ext != "rpf":
        return False
    size, count = struct.unpack("<II", b.read(0, 8))
    return size == b.size and 0 < count < 100000 and 64 + count * 84 <= b.size


def _rpf_open(b, ctx):
    count = b.u32le(4)
    table = b.read(64, count * 84)
    pos = 64 + count * 84
    out = []
    for i in range(count):
        ent = table[i * 84:(i + 1) * 84]
        size = struct.unpack("<I", ent[:4])[0]
        name = ent[0x14:0x54].split(b"\0", 1)[0].decode("latin-1")
        if pos + size > b.size:
            break
        out.append(b.slice(pos, size, name))
        pos += size
        # entries may be followed by 0xFD padding up to a 64-byte boundary
        if i < count - 1 and pos < b.size:
            nxt = b.read(pos, 4)
            if nxt == b"\xfd\xfd\xfd\xfd":
                pos = (pos + 4 + 63) // 64 * 64
            elif size % 64 and nxt[:1] == b"\xfd":
                pos = (pos + 63) // 64 * 64
    return out


register(Unpacker("rpf", _rpf_probe, _rpf_open, description="Activision RPF resource pack (Activision Anthology)"))


# ------------------------------- Super Bomberman Collection wrapper ---
def _named_blob_probe(b, c):
    """u32 name length, name (padded to 4), u32 data length, data to the end."""
    if b.size < 16 or b.size > 64 << 20:
        return False
    n = b.u32le(0)
    if not 1 <= n <= 200:
        return False
    pad = (n + 3) & ~3
    if 8 + pad > b.size:
        return False
    name = b.read(4, n)
    if not all(32 <= ch < 127 for ch in name.rstrip(b"\0")):
        return False
    return b.u32le(4 + pad) == b.size - (8 + pad)


def _named_blob_open(b, ctx):
    n = b.u32le(0)
    pad = (n + 3) & ~3
    name = b.read(4, n).rstrip(b"\0").decode("latin-1") or b.basename
    return [b.slice(8 + pad, b.size - (8 + pad), name)]


register(Unpacker("named-blob", _named_blob_probe, _named_blob_open,
                  description="Single named file wrapper (Super Bomberman Collection)"))


# ------------------------------------------------------ M2 MArchive ---
def _marchive_probe(b, c):
    return b.size < MAX_STREAM and _head(b, 4) == marchive.MDF


def _marchive_open(b, ctx):
    data = marchive.unpack(b.read(0, b.size), b.basename)
    if data is None:
        if b.basename.lower().endswith(".psb.m"):
            ctx.warn("%s: M2 archive with an unknown key" % b.basename)
        return []
    name = b.basename[:-2] if b.basename.lower().endswith(".m") else b.basename + ".out"
    if not name.lower().endswith(".psb") or data[:4] != b"PSB\0":
        return [_mem(data, name, b)]
    # alldata.psb: an index into the alldata.bin next to it
    try:
        index = marchive.archive_index(data)
    except (ValueError, IndexError, struct.error):
        return []
    fs = b.fs_path() if b.parent is None or isinstance(b, FileBlob) else None
    bin_path = os.path.join(os.path.dirname(fs), name[:-4] + ".bin") if fs else None
    if not index or not bin_path or not os.path.isfile(bin_path):
        if index:
            ctx.warn("%s needs %s next to it" % (b.basename, name[:-4] + ".bin"))
        return []
    packbin = FileBlob(bin_path, os.path.basename(bin_path))
    ctx.open_files.append(packbin)
    out = []
    for path, (off, length) in sorted(index.items(), key=lambda kv: kv[1][0]):
        if off + length <= packbin.size:
            out.append(packbin.slice(off, length, path))
    return out


register(Unpacker("marchive", _marchive_probe, _marchive_open,
                  description="M2 MArchive (alldata.psb.m + alldata.bin, *.m files)"))


# ------------------------------------------------------ Nintendo DS ---
def _crc16(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def _nds_probe(b, c):
    if b.size < 0x200:
        return False
    h = b.read(0, 0x160)
    fnt_off, fnt_size, fat_off, fat_size = struct.unpack("<IIII", h[0x40:0x50])
    if not (fnt_size and fat_size and fnt_off + fnt_size <= b.size and fat_off + fat_size <= b.size):
        return False
    return _crc16(h[:0x15E]) == struct.unpack("<H", h[0x15E:0x160])[0]


def nds_files(b: Blob) -> List[Blob]:
    """Files in a DS cartridge's NitroFS, with their folder paths."""
    h = b.read(0, 0x50)
    fnt_off, fnt_size, fat_off, fat_size = struct.unpack("<IIII", h[0x40:0x50])
    fnt = b.read(fnt_off, fnt_size)
    fat = b.read(fat_off, fat_size)
    nfiles = fat_size // 8
    ndirs = struct.unpack("<H", fnt[6:8])[0]
    if not 0 < ndirs <= 4096 or ndirs * 8 > len(fnt):
        return []
    out, seen = [], set()

    def walk(did, path, depth):
        if depth > 32:
            return
        sub, first = struct.unpack("<IH", fnt[(did & 0xFFF) * 8:(did & 0xFFF) * 8 + 6])
        p, fid = sub, first
        while p < len(fnt):
            ln = fnt[p]
            p += 1
            if ln == 0:
                break
            name = fnt[p:p + (ln & 0x7F)].decode("shift_jis", "replace")
            p += ln & 0x7F
            if ln & 0x80:
                child = struct.unpack("<H", fnt[p:p + 2])[0]
                p += 2
                walk(child, path + name + "/", depth + 1)
            else:
                if fid < nfiles and fid not in seen:
                    seen.add(fid)
                    start, end = struct.unpack("<II", fat[fid * 8:fid * 8 + 8])
                    if start < end <= b.size:
                        out.append(b.slice(start, end - start, path + name))
                fid += 1

    walk(0xF000, "", 0)
    return out


def _scc_games(b: Blob):
    """Sonic Classic Collection (DS) Game.pak: games cut into 64 KB blocks that
    can be shared, each LZ11-compressed or plain. Starts with the number of
    games and where their 72-byte records are, as memory addresses; blocks are
    given by their place in the cartridge. Returns [(title, [(offset, size)])]."""
    head = b.read(0, min(b.size, 0x8000))
    if len(head) < 0x100:
        return []
    n, recs = struct.unpack_from("<II", head)
    if not 0 < n <= 64:
        return []
    for at in range(8, len(head) - 72 * n + 1, 8):
        rec = [struct.unpack_from("<18I", head, at + 72 * i) for i in range(n)]
        base = recs - at            # the memory address of the file's start
        if min(r[17] for r in rec) - base != 8 or \
                not all(r[16] and r[16] * 0x10000 == r[3] and r[17] - base + 8 * r[16] <= len(head) for r in rec):
            continue
        games = []
        for r in rec:
            name = head[r[0] - base:][:64].split(b"\0")[0].decode("ascii", "replace") if r[0] >= base else ""
            games.append((name, [struct.unpack_from("<II", head, r[17] - base + 8 * i) for i in range(r[16])]))
        # The file ends with the last block, which gives its place in the cartridge.
        start = (max(o + s for _, t in games for o, s in t) + 15 & ~15) - b.size
        games = [(name, [(o - start, s) for o, s in t]) for name, t in games]
        if all(0 < s <= 0x10000 and 0 < o and o + s <= b.size
               and (s == 0x10000 or b.read(o, 4) == b"\x11\0\0\x01") for _, t in games for o, s in t):
            return games
    return []


_SWAPPED = "Put in normal byte order (the collection stores it word-swapped)"


def _scc_open(b, ctx):
    out, blocks = [], {}
    for i, (name, table) in enumerate(_scc_games(b)):
        for o, s in table:
            if (o, s) not in blocks:
                d = b.read(o, s)
                blocks[o, s] = d if s == 0x10000 else codecs.nlz_decompress(d, 0x10000)
        raw = b"".join(blocks[k] for k in table)
        ch = _mem(codecs.byteswap16(raw), "%d %s.bin" % (i + 1, name or "game"), b)
        ch.stored = (raw, _SWAPPED, None)
        out.append(ch)
    return out


register(Unpacker("sonic-classic-pak", lambda b, c: b.ext == "pak" and bool(_scc_games(b)), _scc_open,
                  description="Sonic Classic Collection (DS) Game.pak"))

register(Unpacker("nds", _nds_probe, lambda b, c: nds_files(b), exclusive=False,
                  description="Nintendo DS cartridge files (NitroFS)"))


# ------------------------------------------------------------- Wii U8 ---
def u8_files(b: Blob) -> List[Blob]:
    if _head(b, 4) != b"\x55\xAA\x38\x2D":
        return []
    root = b.u32be(4)
    first = b.read(root, 12)
    total = struct.unpack(">I", first[8:12])[0]
    if total > 1_000_000:
        return []
    nodes = b.read(root, total * 12)
    strtab = b.read(root + total * 12, 1 << 20)
    out, stack = [], [(total, "")]
    for i in range(1, total):
        while stack and i >= stack[-1][0]:
            stack.pop()
        word, off, size = struct.unpack(">III", nodes[i * 12:i * 12 + 12])
        e = strtab.find(b"\0", word & 0xFFFFFF)
        name = strtab[word & 0xFFFFFF:e].decode("latin-1", "replace")
        path = (stack[-1][1] if stack else "") + name
        if word >> 24:
            stack.append((size, path + "/"))
        elif size and off + size <= b.size:
            out.append(b.slice(off, size, path))
    return out


register(Unpacker("u8", lambda b, c: _head(b, 4) == b"\x55\xAA\x38\x2D",
                  lambda b, c: u8_files(b), description="Wii U8 archive"))


# ---------------------------------------------------------- compression ---
def _decomp(name, probe, fn, desc=""):
    def open_(b, ctx):
        try:
            return [_mem(fn(b.read(0, min(b.size, 256 << 20))), b.basename + " [%s]" % name, b)]
        except Exception as e:
            ctx.log("  %s: %s failed (%s)" % (b.basename, name, e))
            return []
    register(Unpacker(name, probe, open_, description=desc))


def _lzh8_probe(b, ctx):
    return b.basename.upper().startswith("LZH8") and _head(b, 1) == b"\x40" and 64 < b.size <= 64 << 20


def _lzh8_open(b, ctx):
    return [_mem(codecs.lzh8_decompress(b.data()), b.basename[4:], b)]


register(Unpacker("lzh8", _lzh8_probe, _lzh8_open, exclusive=True, description="Wii LZH8 (Virtual Console)"))


def pair_sound(children: List[Blob]):
    """Virtual Console SNES games come as NAME.rom, NAME.pcm (sound samples)
    and NAME.var (loop table), maybe with LZH8 in front. Tie them together."""
    by = {}
    for c in children:
        stem, ext = os.path.splitext(c.name.replace("\\", "/"))
        folder, base = os.path.split(stem)
        by[folder, (base[4:] if base.upper().startswith("LZH8") else base).lower(), ext.lower()] = c
    for (folder, base, ext), c in by.items():
        if ext in (".rom", ".sfc") and (folder, base, ".pcm") in by:
            c.sound = (by[folder, base, ".pcm"], by.get((folder, base, ".var")))


def sound_of(b: Blob):
    """(pcm, loop table) for a ROM whose sound is kept apart, or None."""
    for x in (b, b.parent):
        if x is None:
            continue
        if isinstance(x, FileBlob) and x.ext in ("rom", "sfc") and not getattr(x, "sound", None):
            folder = os.path.dirname(x.path)
            try:
                names = os.listdir(folder)
            except OSError:
                names = []
            near = [FileBlob(os.path.join(folder, n), n) for n in names
                    if n.lower().endswith((".pcm", ".var")) and os.path.getsize(os.path.join(folder, n))]
            try:
                me = BytesBlob(b"", x.basename)
                pair_sound(near + [me])
                if getattr(me, "sound", None):
                    x.sound = tuple(_sound_bytes(p) for p in me.sound)
            finally:
                for f in near:
                    f.close()
        s = getattr(x, "sound", None)
        if s:
            return tuple(_sound_bytes(p) for p in s)
    return None


def _sound_bytes(p) -> bytes:
    if p is None or isinstance(p, bytes):
        return p or b""
    d = p.read(0, min(p.size, 32 << 20))
    return codecs.lzh8_decompress(d) if p.basename.upper().startswith("LZH8") and d[:1] == b"\x40" else d


_decomp("yaz0", lambda b, c: _head(b, 4) == b"Yaz0", codecs.yaz0_decompress, "Nintendo Yaz0 (.szs)")


_decomp("yay0", lambda b, c: _head(b, 4) == b"Yay0", codecs.yay0_decompress, "Nintendo Yay0 (N64)")


def _n64_yay0_open(b, ctx):
    """Yay0 / PERS-SZP streams packed inside an N64 ROM image."""
    data = b.read(0, b.size)
    out, i, seen = [], data.find(b"Yay0"), set()
    while i >= 0:
        size = int.from_bytes(data[i + 4:i + 8], "big")
        if 64 <= size <= (16 << 20) and i not in seen:
            seen.add(i)
            try:
                out.append(_mem(codecs.yay0_decompress(data[i:]), "%s @%X [yay0]" % (b.basename, i), b))
            except Exception:
                pass
        i = data.find(b"Yay0", i + 4)
    return out


register(Unpacker("n64-yay0", lambda b, c: b.size <= (64 << 20) and _head(b, 4) == b"\x80\x37\x12\x40"
                  and b"Yay0" in b.read(0x1000, b.size - 0x1000),
                  _n64_yay0_open, exclusive=False, description="Yay0 streams inside N64 ROMs"))


def _splice_tables(b, c):
    name = b.basename.lower()
    return [sp for sp in getattr(c, "splices", [])
            if sp.get("file", "").lower() == name and (not sp.get("size") or sp["size"] == b.size)]


def _splice_open(b, c):
    out = []
    for sp in _splice_tables(b, c):
        for g in sp.get("games", []):
            data = bytearray(bytes.fromhex(g.get("header", "")))
            for start, length in g.get("sections", []):
                start, length = int(str(start), 16), int(str(length), 16)
                if start + length > b.size:
                    break
                data += b.read(start, length)
            else:
                raw = bytes(data)
                if g.get("swap16"):         # stored as byte-swapped 16-bit words
                    data[0::2], data[1::2] = data[1::2], data[0::2]
                ch = _mem(bytes(data), "%s [%s]" % (b.basename, g["name"]), b)
                ch.assumed_system = g.get("system")
                if g.get("swap16"):
                    ch.stored = (raw, _SWAPPED, None)
                out.append(ch)
    return out


register(Unpacker("splice", lambda b, c: bool(_splice_tables(b, c)), _splice_open, exclusive=False,
                  description="ROMs at known places inside a file (from collection modules)"))

_KVQ_KEYS = (b"Encoded for KGen Ultra / Sega Smash Pack / Snake KML 1999! ",
             b"Encoded for KGen Ultra / Sega Smash Pack II / Snake KML 1999! ")


def kvq_decode(data: bytes, key: bytes) -> bytes:
    """Sega Smash Pack (PC) .kvq: byte XOR with a key string plus a rising offset."""
    out = bytearray(len(data) - 8)
    k, n = key, len(key)
    for i in range(len(out)):
        out[i] = ((data[8 + i] ^ k[i % n] ^ 0x80) - (6 + 3 * i)) & 0xFF
    return bytes(out)


def _kvq_open(b, c):
    data = b.read(0, b.size)
    for key in _KVQ_KEYS:
        head = kvq_decode(data[:0x110], key)
        if head[0x100:0x104] == b"SEGA" or head[0x100:0x105] == b" SEGA":
            ch = _mem(kvq_decode(data, key), b.basename[:-4] + ".md", b)
            ch.assumed_system = "md"
            return [ch]
    return []


register(Unpacker("kvq", lambda b, c: b.ext == "kvq" and 0x200 < b.size <= (8 << 20), _kvq_open,
                  description="Sega Smash Pack (PC) .kvq"))


def _nlz_probe(b, c):
    h = _head(b, 8)
    if h[:4] == b"LZ77":
        return True
    return b.ext in ("lz", "lz77", "cmp", "lzs") and h[:1] in (b"\x10", b"\x11")


_decomp("lz77", _nlz_probe, codecs.nlz_decompress, "Nintendo LZ10/LZ11")
def _sadx_open(b, ctx):
    """Sonic Adventure DX (PC) SYSTEM.DAT: count, then (name offset, data
    offset, size). Only the .prs files hold games; the rest is the game's own."""
    n = struct.unpack("<I", b.read(16, 4))[0]
    table = b.read(20, n * 12) if n <= 1 << 16 else b""
    out = []
    for i in range(len(table) // 12):
        name, off, size = struct.unpack_from("<3I", table, i * 12)
        name = b.read(name, 256).split(b"\0")[0].decode("latin-1")
        if not name.lower().endswith(".prs") or off + size > b.size:
            continue
        c = b.slice(off, size, name)
        if size >= 20 and c.read(0, 13) == b"compress v1.0":
            try:
                c = _mem(codecs.sadx_decompress(c.data()), name, b)
            except codecs.CodecError:
                continue
        out.append(c)
    return out


register(Unpacker("sadx-archive", lambda b, c: _head(b, 13) == b"archive  V2.2", _sadx_open,
                  description="Sonic Adventure DX (PC) SYSTEM.DAT"))

_decomp("prs", lambda b, c: b.ext == "prs", codecs.prs_decompress, "SEGA PRS (.prs)")


def _cpt(data):
    from . import sega_cpt
    return sega_cpt.unpack(data)


def _namco_fc_probe(b, c):
    if b.ext != "rel" or b.size > (4 << 20):
        return False
    from . import namco_fc
    return namco_fc._SIG in b.read(0, b.size)


def _namco_fc_open(b, ctx):
    from . import namco_fc
    try:
        rom = namco_fc.unpack(b.read(0, b.size))
    except codecs.CodecError as e:
        ctx.log("  %s: namco-fc failed (%s)" % (b.basename, e))
        return []
    if not rom:
        return []
    child = _mem(rom, b.basename.rsplit(".", 1)[0] + " [namco-fc].nes", b)
    child.assumed_system = "nes"
    return [child]


register(Unpacker("namco-fc", _namco_fc_probe, _namco_fc_open, exclusive=False,
                  description="Famicom ROM in a Namco GameCube emulator module (Star Fox: Assault)"))


_decomp("cpt", lambda b, c: b.ext == "cpt" and b.size > 72, _cpt,
        "Sega encrypted ROM (.cpt: Sonic Mega Collection Plus, Sonic Gems)")


def _smc_probe(b, c):
    if b.ext != "dat" or not 16 <= b.size <= 8 << 20:
        return False
    # Only files directly inside a "roms" folder (sonic/data/roms/*.dat),
    # judged from the file's own parent, never from the user's folder names.
    parent = b.display_path().replace("\\", "/").lower().rsplit("/", 2)
    return bool(c.hints.get("smc_dat")) or (len(parent) == 3 and parent[1].strip() == "roms")


_decomp("smc-dat", _smc_probe, codecs.smc_dat_decompress, "Sonic Mega Collection ROM .dat")


def _pscd_open(b, ctx):
    try:
        rom, name = codecs.pscd_unpack(b.read(0, b.size))
    except codecs.CodecError as e:
        ctx.log("  %s: %s" % (b.basename, e))
        return []
    ch = _mem(rom, "%s [%s]" % (b.basename, name), b)
    if b.read(24, 1) != b"\0":
        ch.stored = (codecs.byteswap16(rom), _SWAPPED, None)
    return [ch]


register(Unpacker("pscd", lambda b, c: _head(b, 4) == b"PSCD", _pscd_open,
                  description="Sega Mega Drive & Genesis Classics .pak"))


# ------------------------------------------------- Digital Eclipse .pie ---
def _pie_probe(b, c):
    return b.ext == "pie" and b.size > 64


def _pie_open(b, ctx):
    keys = list(codecs.PIE_KEYS.values())
    custom = ctx.options.get("pie_key")
    if custom:
        keys.insert(0, int(str(custom), 16))
    try:
        key = codecs.pie_find_key(b.read(0, 4), keys)
    except codecs.CodecError:
        ctx.warn("%s: no known assets.pie key matched (set a custom key in Settings)" % b.basename)
        return []

    def block(i, bs=0x1000):
        return codecs.pie_decrypt_range(b.read(i * bs, bs), i * bs, key)

    dec = TransformBlob(b.size, 0x1000, block, name=b.basename + " [decrypted]", parent=b, cache=64)
    return _zip_children(dec, ctx, skip_media=True)


register(Unpacker("pie", _pie_probe, _pie_open, description="Digital Eclipse assets.pie"))


# ------------------------------------------- PS2 Sega Genesis Collection ---
def _sr_open(b, ctx):
    text = b.read(0, 1 << 16)
    lines = text.split(b"\n")
    try:
        hdr = lines[0].split()
        nfiles, start = int(hdr[-3]), int(hdr[-1])
    except (ValueError, IndexError):
        return []
    out = []
    for ln in lines[1:1 + nfiles]:
        parts = ln.split()
        if len(parts) < 6:
            continue
        try:
            off, size = int(parts[0]), int(parts[1])
        except ValueError:
            continue
        name = parts[-1].decode("latin-1")
        if not name.upper().endswith(".QZ"):
            continue
        o = off + start
        raw = b.read(o + 4, size - 4)
        try:
            out.append(_mem(zlib.decompress(raw), name[:-3], b))
        except zlib.error:
            pass
    return out


register(Unpacker("sega-sr", lambda b, c: b.ext == "sr", _sr_open,
                  description="Sega Genesis Collection (PS2/PSP) .SR"))


# --------------------------------------------------------- Wii U RPX ---
def rpx_sections(b: Blob) -> List[Blob]:
    h = b.read(0, 0x34)
    if h[:4] != b"\x7fELF" or h[4] != 1 or h[5] != 2:
        return []
    shoff = struct.unpack(">I", h[0x20:0x24])[0]
    shentsize, shnum = struct.unpack(">HH", h[0x2E:0x32])
    out = []
    for i in range(min(shnum, 512)):
        sh = b.read(shoff + i * shentsize, 40)
        if len(sh) < 40:
            break
        _n, typ, flags, _addr, off, size = struct.unpack(">IIIIII", sh[:24])
        if not size or off + size > b.size or typ == 8:
            continue
        if flags & 0x08000000:
            try:
                out.append(_mem(zlib.decompress(b.read(off + 4, size - 4)), "section %d" % i, b))
            except zlib.error:
                pass
        elif size > 0x1000:
            out.append(b.slice(off, size, "section %d" % i))
    return out


register(Unpacker("rpx", lambda b, c: _head(b, 4) == b"\x7fELF" and b.ext in ("rpx", "rpl"),
                  lambda b, c: rpx_sections(b), description="Wii U RPX/RPL"))


# ---------------------------------------------------------------- discs ---
register(Unpacker("gamecube-disc", lambda b, c: b.size > 0x440 and b.u32be(0x1C) == discs.GC_MAGIC,
                  lambda b, c: discs.gcm_files(b), description="GameCube disc (.iso/.gcm)"))
def _ciso_open(b, ctx):
    img = discs.ciso_image(b)
    return [img] if img is not None else []


def _rvz_open(b, ctx):
    try:
        img = discs.rvz_image(b)
    except (discs.RvzError, codecs.CodecError) as e:
        ctx.warn("%s: %s" % (b.basename, e))
        return []
    if img is not None and getattr(img, "wii", False):
        try:
            return discs.rvz_wii_partitions(img)
        except (discs.RvzError, codecs.CodecError, struct.error) as e:
            ctx.warn("%s: %s" % (b.basename, e))
            return []
    return [img] if img is not None else []


def _chd_open(b, ctx):
    from . import chd
    try:
        img = chd.chd_image(b)
    except (chd.ChdError, codecs.CodecError) as e:
        ctx.warn("%s: %s" % (b.basename, e))
        return []
    return [img] if img is not None else []


register(Unpacker("chd", lambda b, c: _head(b, 8) == b"MComprHD", _chd_open,
                  exclusive=True, description="MAME CHD disc image"))
register(Unpacker("rvz", lambda b, c: _head(b, 4) == discs.RVZ_MAGIC, _rvz_open,
                  exclusive=True, description="Dolphin RVZ disc image"))
register(Unpacker("ciso", lambda b, c: _head(b, 4) == b"CISO", _ciso_open,
                  exclusive=True, description="Compact ISO (.ciso)"))
register(Unpacker("tgc", lambda b, c: b.size > 0x40 and b.u32be(0) == discs.TGC_MAGIC,
                  lambda b, c: discs.tgc_files(b), description="Embedded GameCube image (.tgc)"))


def _wii_open(b, ctx):
    try:
        return discs.wii_partitions(b, ctx.keyring.wii_common)
    except (crypto.KeyMissing, crypto.CryptoMissing) as e:
        ctx.warn("%s: needs %s" % (b.basename, e))
        return []


register(Unpacker("wii-disc", lambda b, c: b.size > 0x50000 and b.u32be(0x18) == discs.WII_MAGIC,
                  _wii_open, description="Wii disc (decrypted on the fly)"))
# Raw CD images (.bin with 2352-byte sectors): read the 2048-byte user data.
register(Unpacker("raw-cd", lambda b, c: b.size >= 2352 * 32 and b.size % 2352 == 0
                  and b.read(0, 12) == discs.CD_SYNC,
                  lambda b, c: [discs.RawCdBlob(b)], description="Raw CD image (2352-byte sectors)"))
# Xbox 360 discs also carry a small ISO9660 video partition; the game is XDVDFS.
register(Unpacker("xdvdfs", lambda b, c: b.size > 0x10000 and any(
    b.read(o + 0x10000, 20) == discs.XDVD_MAGIC for o in discs.XDVD_OFFSETS if o + 0x10014 < b.size),
    lambda b, c: discs.xdvdfs_files(b), description="Xbox / Xbox 360 disc"))
register(Unpacker("iso9660", lambda b, c: b.read(0x8001, 5) == b"CD001",
                  lambda b, c: discs.iso9660_files(b), description="ISO9660 (PS2/PC discs)"))


# --------------------------------------------------------------- Switch ---
def _switch_guard(fn):
    def open_(b, ctx):
        try:
            return fn(b, ctx)
        except (crypto.KeyMissing, crypto.CryptoMissing) as e:
            ctx.warn("%s: needs %s" % (b.basename, e))
            return []
    return open_


def _nsp_open(b, ctx):
    files = switch.pfs0_files(b)
    out = []
    for f in files:
        if f.basename.lower().endswith((".nca", ".ncz")):
            if f.basename.lower().endswith(".ncz"):
                ctx.warn("%s: compressed NCZ is not supported; decompress to NSP first" % f.basename)
                continue
            try:
                out.extend(switch.nca_sections(f, ctx.keyring, files))
            except (crypto.KeyMissing, crypto.CryptoMissing) as e:
                ctx.warn("%s: needs %s" % (f.display_path(), e))
        elif not f.basename.lower().endswith((".tik", ".cert", ".xml", ".cnmt")):
            out.append(f)
    return out


register(Unpacker("nsp", lambda b, c: _head(b, 4) == b"PFS0", _switch_guard(_nsp_open),
                  description="Switch NSP / PFS0"))


def _xci_open(b, ctx):
    out = []
    files = switch.xci_files(b)
    for f in files:
        if f.basename.lower().endswith(".nca"):
            try:
                out.extend(switch.nca_sections(f, ctx.keyring, files))
            except (crypto.KeyMissing, crypto.CryptoMissing) as e:
                ctx.warn("%s: needs %s" % (f.display_path(), e))
    return out


register(Unpacker("xci", lambda b, c: b.read(0x100, 4) == b"HEAD", _switch_guard(_xci_open),
                  description="Switch XCI cartridge image"))
register(Unpacker("nca", lambda b, c: b.ext == "nca", _switch_guard(
    lambda b, c: switch.nca_sections(b, c.keyring)), description="Switch NCA"))
register(Unpacker("romfs", lambda b, c: _head(b, 8) == b"\x50\x00\x00\x00\x00\x00\x00\x00",
                  lambda b, c: switch.romfs_files(b), description="Switch RomFS"))


def find_embedded_yaz0(b: Blob, ctx, limit=4096) -> List[Blob]:
    """Yaz0 streams stored inside other data (e.g. inside .dol or .rel)."""
    out = []
    for pos in b.iter_find(b"Yaz0", 1, limit=limit):
        h = b.read(pos, 16)
        size = struct.unpack(">I", h[4:8])[0]
        if not 32 <= size <= 64 << 20 or h[8:16] != bytes(8):
            continue
        try:
            data = codecs.yaz0_decompress(b.read(pos, min(b.size - pos, size + size // 8 + 1024)))
        except codecs.CodecError:
            continue
        out.append(_mem(data, "Yaz0@0x%X" % pos, b))
    return out


def find_embedded_zlib(b: Blob, ctx, limit=2048) -> List[Blob]:
    out = []
    tried = 0
    for magic in (b"\x78\xda", b"\x78\x9c", b"\x78\x01", b"\x78\x5e"):
        for pos in b.iter_find(magic, 1, limit=limit):
            tried += 1
            if tried > limit:
                return out
            d = zlib.decompressobj()
            try:
                first = d.decompress(b.read(pos, 4096), 1 << 16)
            except zlib.error:
                continue
            if len(first) < 2048:
                continue
            try:
                d = zlib.decompressobj()
                data = d.decompress(b.read(pos, min(b.size - pos, 64 << 20)), 128 << 20)
            except zlib.error:
                continue
            if len(data) >= 4096:
                out.append(_mem(data, "zlib@0x%X" % pos, b))
    return out
