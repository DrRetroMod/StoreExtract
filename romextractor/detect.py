"""ROM fingerprinting: finds ROM images anywhere inside a blob by their
header signatures or structure, without knowing the container.

Each detector yields Candidates. The scanner then confirms candidates by
hash against the databases (trying the header-declared size and every size
the database knows for that system), so a weak signature never turns into a
false positive unless the system has a strong, self-checking header.
"""
from __future__ import annotations

import re
import zlib
import struct
from typing import Callable, Iterator, List, Optional

from .blob import Blob
from . import codecs


class Candidate:
    __slots__ = ("systems", "base", "size_hint", "exact", "transform", "title",
                 "strong", "note", "convert", "min_size")

    def __init__(self, systems, base, size_hint=None, exact=False, transform=None,
                 title="", strong=True, note="", convert=None, min_size=0):
        self.systems = systems if isinstance(systems, (list, tuple)) else [systems]
        self.base = base
        self.size_hint = size_hint
        self.exact = exact
        self.transform = transform      # bytes -> bytes, prefix-preserving
        self.title = title
        self.strong = strong            # may be emitted unverified
        self.note = note
        self.convert = convert          # (bytes) -> list[(suffix_note, bytes, ext)] extras
        self.min_size = min_size        # where its header ends: a shorter known dump is only a part


def _ascii(b: bytes) -> str:
    s = b.split(b"\0", 1)[0].decode("latin-1", "replace")
    return " ".join("".join(c if 32 <= ord(c) < 127 else " " for c in s).split())


def reorders(data: bytes):
    """Yield (data in normal order, what was done) for a ROM file stored in
    another order: by its header, then simply with its bytes swapped."""
    for magic, tf, note in _N64_MAGICS:
        if tf and data[:4] == magic:
            yield tf(data), order_note(note)
            return
    if len(data) > 512 and (len(data) - 512) % 16384 == 0 and data[8:10] == b"\xAA\xBB":
        yield codecs.smd_deinterleave(data), order_note("SMD interleaved")
        return
    if len(data) % 2 == 0:
        yield codecs.byteswap16(data), order_note("word-swapped")


def order_note(note: str) -> str:
    return "Put in normal byte order (it was stored %s)" % (note or "word-swapped")


# ------------------------------------------------------------------ NES ---
def detect_nes(blob: Blob, limit: int) -> Iterator[Candidate]:
    for pos in blob.iter_find(b"NES\x1a", limit=limit):
        h = blob.read(pos, 16)
        if len(h) < 16:
            continue
        prg, chr_ = h[4], h[5]
        if (h[7] & 0x0C) == 0x08:  # NES 2.0
            if (h[9] & 0x0F) != 0x0F:
                prg |= (h[9] & 0x0F) << 8
            if (h[9] >> 4) != 0x0F:
                chr_ |= (h[9] >> 4) << 8
        if prg == 0:
            continue
        nes2 = (h[7] & 0x0C) == 0x08
        # A plain iNES header has zeros in bytes 11-15 (old dumpers wrote text
        # in 7-15, e.g. "DiskDude!"). Random data that happens to contain
        # "NES\x1a" has neither, and usually absurd sizes.
        if not nes2 and any(h[11:16]) and not h[7:16].replace(b"\0", b"").isalpha():
            continue
        if not nes2 and prg > 64:
            continue
        size = 16 + (512 if h[6] & 4 else 0) + prg * 16384 + chr_ * 8192
        if pos + size > blob.size:
            continue
        yield Candidate("nes", pos, size, exact=True, title="")


# ------------------------------------------------------------------ FDS ---
def detect_fds(blob: Blob, limit: int) -> Iterator[Candidate]:
    seen = set()
    for pos in blob.iter_find(b"*NINTENDO-HVC*", limit=limit):
        base = pos - 1
        if base < 0 or base in seen or blob.u8(base) != 1:
            continue
        head = blob.read(base, 0x40)
        if len(head) < 0x3C:
            continue
        qd = head[0x3A] == 0x02 and head[0x38] != 0x02
        side = 0x10000 if qd else 65500
        sides = 0
        while sides < 8:
            s = base + sides * side
            if blob.read(s, 15) != b"\x01*NINTENDO-HVC*":
                break
            seen.add(s)
            sides += 1
        if not sides:
            continue
        hdr = blob.read(base - 16, 4) == b"FDS\x1a" if base >= 16 else False
        start = base - 16 if hdr else base
        size = sides * side + (16 if hdr else 0)
        size = min(size, blob.size - start)
        title = _ascii(head[0x10:0x13])
        conv = None
        if qd:
            def conv(data, _sides=sides):
                fds = codecs.qd_to_fds(data)
                return [("converted from QD", fds, "fds"),
                        ("converted from QD, fwNES header", codecs.fwnes_header(_sides) + fds, "fds")]
        yield Candidate("fds", start, size, exact=True, title=title,
                        note="QuickDisk image" if qd else "", convert=conv)


# ----------------------------------------------------------------- SNES ---
# Header bytes after the title, then the title behind them. The few values the
# map mode can have make this several times quicker than starting at the title.
_SNES_RE = re.compile(
    rb"[\x20-\x23\x25\x30-\x32\x35\x3a]"  # map mode
    rb"[\x00-\xff]"                       # cart type
    rb"[\x07-\x0d]"                       # rom size
    rb"[\x00-\x08]"                       # sram size
    rb"[\x00-\x14]"                       # region
    rb"[\x00-\xff][\x00-\x0f]"            # dev id, version
    rb"(?<=[\x21-\x7e\xa0-\xdf][\x20-\x7e\x00\xa0-\xdf]{20}[\x00-\xff]{7})"     # 21-byte title
    rb"(?=[\x00-\xff]{4})", re.S)


_PIECE = 256 << 10


def _looks_random(piece: bytes) -> bool:
    """Compressed or encrypted data (video, audio, packed archives). ROM data
    always compresses at least a little, so such pieces can't hold a raw ROM."""
    return len(zlib.compress(piece, 1)) > len(piece) * 0.985


def detect_snes(blob: Blob, limit: int) -> Iterator[Candidate]:
    found = 0
    seen = set()
    for coff, chunk in blob.chunks(overlap=32):
        for m in _SNES_RE.finditer(chunk):
            p = m.start() - 21
            comp, chk = struct.unpack("<HH", chunk[p + 0x1C:p + 0x20])
            if comp ^ chk != 0xFFFF or comp in (0, 0xFFFF):
                continue
            # A chance match in compressed data isn't a ROM.
            if len(chunk) > _PIECE and p % _PIECE and _looks_random(chunk[p - p % _PIECE:][:_PIECE]):
                continue
            hpos = coff + p
            mode = chunk[p + 0x15]
            rom_size = 1024 << chunk[p + 0x17]
            title = _ascii(chunk[p:p + 21])
            offs = (0x7FC0,) if (mode & 0x0F) in (0, 2) else (0xFFC0, 0x40FFC0)
            for o in offs + (0x7FC0, 0xFFC0):
                base = hpos - o
                if base < 0 or base in seen:
                    continue
                seen.add(base)
                yield Candidate("snes", base, rom_size, title=title, strong=(o in offs))
                found += 1
            if found >= limit:
                return


# ------------------------------------------------------------ Mega Drive ---
def _md_candidate(h: bytes, base: int, blob_size: int, swapped=False) -> Optional[Candidate]:
    if len(h) < 0x200:
        return None
    if swapped:
        h = codecs.byteswap16(h)
    rs, re_ = struct.unpack(">II", h[0x1A0:0x1A8])
    if rs != 0 or not 0x200 < re_ < 0x1000000:
        return None
    console = h[0x100:0x110]
    sys_id = "32x" if b"32X" in console else "md"
    size = re_ + 1
    size += size & 1
    title = _ascii(h[0x150:0x180]) or _ascii(h[0x120:0x150])
    # "SEGA" is also in ordinary text (file names). Without a believable header
    # it has to match a known dump.
    start = struct.unpack(">I", h[4:8])[0]
    strong = all(32 <= ch < 127 for ch in console) and console[4:5] in b" _" and \
        0x100 <= start < 0x1000000 and not start & 1
    return Candidate(sys_id, base, min(size, blob_size - base), title=title, strong=strong,
                     transform=codecs.byteswap16 if swapped else None,
                     note="word-swapped" if swapped else "")


def detect_md(blob: Blob, limit: int) -> Iterator[Candidate]:
    seen = set()
    for magic, swapped in ((b"SEGA", False), (b"ESAG", True)):
        for pos in blob.iter_find(magic, limit=limit):
            for base in (pos - 0x100, pos - 0x101):
                if base < 0 or base in seen or base & 1:
                    continue
                c = _md_candidate(blob.read(base, 0x200), base, blob.size, swapped)
                if c:
                    seen.add(base)
                    yield c
    # Super Magic Drive interleaved dumps (whole file only).
    if blob.size > 512 and (blob.size - 512) % 16384 == 0:
        h = blob.read(0, 16)
        if h[8] == 0xAA and h[9] == 0xBB:
            data = codecs.smd_deinterleave(blob.read(0, min(blob.size, 16 << 20)))
            c = _md_candidate(data[:0x200], 0, len(data))
            if c:
                c.transform = None
                c.note = "SMD interleaved"
                c.base = -1          # marker: use c.convert data
                c.size_hint = len(data)
                c.convert = lambda _d, data=data: [("deinterleaved", data, "md")]
                yield c


# --------------------------------------------------------- SMS / Game Gear ---
_SMS_SIZES = {0xA: 8192, 0xB: 16384, 0xC: 32768, 0xD: 49152, 0xE: 65536, 0xF: 131072,
              0x0: 262144, 0x1: 524288, 0x2: 1048576}


def detect_sms(blob: Blob, limit: int) -> Iterator[Candidate]:
    seen = set()
    for pos in blob.iter_find(b"TMR SEGA", limit=limit):
        h = blob.read(pos, 16)
        if len(h) < 16:
            continue
        region = h[15] >> 4
        sids = ["gg", "sms"] if region in (5, 6, 7) else ["sms", "gg"]
        for o in (0x7FF0, 0x3FF0, 0x1FF0):
            base = pos - o
            if base < 0 or base in seen:
                continue
            seen.add(base)
            yield Candidate(sids, base, _SMS_SIZES.get(h[15] & 0xF), strong=(o == 0x7FF0))


# ------------------------------------------------------------ Game Boy ---
GB_LOGO = bytes.fromhex("CEED6666CC0D000B03730083000C000D0008111F8889000EDCCC6EE6DDDDD999BBBB67636E0EECCCDDDC999FBBB9333E")


def detect_gb(blob: Blob, limit: int) -> Iterator[Candidate]:
    for pos in blob.iter_find(GB_LOGO[:16], limit=limit):
        base = pos - 0x104
        if base < 0:
            continue
        h = blob.read(base, 0x150)
        if len(h) < 0x150 or h[0x104:0x134] != GB_LOGO:
            continue
        x = 0
        for b in h[0x134:0x14D]:
            x = (x - b - 1) & 0xFF
        if x != h[0x14D]:
            continue
        cgb = h[0x143] in (0x80, 0xC0)
        size = 32768 << h[0x148] if h[0x148] <= 8 else None
        title = _ascii(h[0x134:0x143 if cgb else 0x144])
        # Emulator stand-in headers (no cartridge inserted): blank title and an
        # entry point that loops on itself or jumps to 0. Not a game.
        if not title and (h[0x100:0x102] == b"\x18\xfe" or h[0x100:0x104] == b"\x00\xc3\x00\x00"):
            continue
        yield Candidate(["gbc", "gb"] if cgb else ["gb", "gbc"], base, size, title=title)


# ------------------------------------------------------- Game Boy Advance ---
GBA_LOGO_START = bytes.fromhex("24FFAE51699AA2213D84820A84E409AD")


def detect_gba(blob: Blob, limit: int) -> Iterator[Candidate]:
    for pos in blob.iter_find(GBA_LOGO_START, limit=limit):
        base = pos - 4
        if base < 0:
            continue
        h = blob.read(base, 0xC0)
        if len(h) < 0xC0 or h[0xB2] != 0x96:
            continue
        chk = (-(sum(h[0xA0:0xBD]) + 0x19)) & 0xFF
        if chk != h[0xBD]:
            continue
        title = _ascii(h[0xA0:0xAC])
        code = _ascii(h[0xAC:0xB0])
        systems = ["gba", "gbamb"]
        size = None
        if code == "AGBJ" or (base and not title):
            # The generic code used by multiboot/link programs: these load into
            # 256 KiB of RAM, so the image ends there or at the next header.
            systems = ["gbamb", "gba"]
            nxt = blob.find(GBA_LOGO_START, pos + 0xC0, base + 0x40000)
            end = min(base + 0x40000, blob.size, (nxt - 4) if nxt and nxt > 0 else blob.size)
            tail = blob.read(base, end - base).rstrip(b"\0").rstrip(b"\xff")
            size = max(0xC0, len(tail) + (-len(tail)) % 4)
        yield Candidate(systems, base, size, title=(title + " " + code).strip())


# ----------------------------------------------------------------- N64 ---
_N64_MAGICS = (
    (b"\x80\x37\x12\x40", None, ""),
    (b"\x37\x80\x40\x12", codecs.byteswap16, "byteswapped (.v64)"),
    (b"\x40\x12\x37\x80", codecs.wordswap32, "little-endian (.n64)"),
)


def detect_n64(blob: Blob, limit: int) -> Iterator[Candidate]:
    for magic, tf, note in _N64_MAGICS:
        for pos in blob.iter_find(magic, limit=limit):
            if pos & 3:
                continue
            h = blob.read(pos, 0x40)
            if tf:
                h = tf(h)
            title = _ascii(h[0x20:0x34])
            # Real headers have a printable title and a cart id.
            if len(title) < 2 or not (0x20 <= h[0x3B] < 0x7F):
                continue
            yield Candidate("n64", pos, None, transform=tf, title=title, note=note,
                            strong=(pos == 0))


# --------------------------------------------------------- Neo Geo Pocket ---
def detect_ngp(blob: Blob, limit: int) -> Iterator[Candidate]:
    for magic in (b"COPYRIGHT BY SNK CORPORATION", b" LICENSED BY SNK CORPORATION"):
        for pos in blob.iter_find(magic, limit=limit):
            h = blob.read(pos, 0x40)
            if len(h) < 0x40:
                continue
            color = h[0x23] == 0x10
            title = _ascii(h[0x24:0x30])
            yield Candidate(["ngpc", "ngp"] if color else ["ngp", "ngpc"], pos, None,
                            title=title, strong=(pos == 0))


# ------------------------------------------------------------ Pokemon mini ---
def detect_pokemini(blob: Blob, limit: int) -> Iterator[Candidate]:
    for pos in blob.iter_find(b"NINTENDO", limit=limit):
        base = pos - 0x21A4
        if base < 0:
            continue
        h = blob.read(base + 0x2100, 0xC0)
        if h[:2] != b"MN" or h[0xBC:0xBE] != b"2P":
            continue
        title = _ascii(h[0xB0:0xBC])
        yield Candidate("pokemini", base, None, title=title, min_size=0x21C0)


# --------------------------------------------------------------- 7800/Lynx ---
def detect_a7800(blob: Blob, limit: int) -> Iterator[Candidate]:
    for pos in blob.iter_find(b"ATARI7800", limit=limit):
        base = pos - 1
        if base < 0:
            continue
        h = blob.read(base, 128)
        size = 128 + struct.unpack(">I", h[49:53])[0]
        yield Candidate("a7800", base, size, exact=True, title=_ascii(h[17:49]))


def detect_lynx(blob: Blob, limit: int) -> Iterator[Candidate]:
    for pos in blob.iter_find(b"LYNX\x00", limit=limit):
        h = blob.read(pos, 64)
        yield Candidate("lynx", pos, None, title=_ascii(h[10:42]))


# ------------------------------------------------- headerless, hash-guided ---
def detect_coleco(blob: Blob, limit: int) -> Iterator[Candidate]:
    n = 0
    for magic in (b"\xAA\x55", b"\x55\xAA"):
        for pos in blob.iter_find(magic, limit=limit * 64):
            if pos & 0x1F:
                continue
            yield Candidate("coleco", pos, None, strong=False)
            n += 1
            if n >= limit:
                return


_INTV_BE = re.compile(rb"(?:[\x00-\x03][\x00-\xff]){1024,}", re.S)
_INTV_LE = re.compile(rb"(?:[\x00-\xff][\x00-\x03]){1024,}", re.S)


def detect_intv(blob: Blob, limit: int) -> Iterator[Candidate]:
    """Intellivision ROMs are 10-bit words: long runs where every other byte
    is 0..3. Big-endian (No-Intro .int) and little-endian runs are tried."""
    if blob.size > 256 << 20:
        return
    n = 0
    for coff, chunk in blob.chunks(overlap=0):
        for rx, tf in ((_INTV_BE, None), (_INTV_LE, codecs.byteswap16)):
            for m in rx.finditer(chunk):
                for start in (m.start(), m.start() + 1):
                    if start >= m.end():
                        continue
                    yield Candidate("intv", coff + start, None, transform=tf, strong=False,
                                    note="little-endian words" if tf else "")
                    n += 1
                    if n >= limit:
                        return


# ------------------------------------------------------ GB boot ROMs ---
_GB_BOOT = (
    (bytes.fromhex("31FEFFAF21FF9F32CB7C20FB"), 0x100),   # DMG / MGB
    (bytes.fromhex("31FEFF3E01E0FF"), 0x100),             # DMG0
    (bytes.fromhex("31FEFF3E02C37C00"), 0x900),           # CGB
    (bytes.fromhex("31FEFF3E80E0680E69AF0640"), 0x3F0),   # CGB, Pokemon Stadium 2's own
)


def detect_gb_boot(blob: Blob, limit: int) -> Iterator[Candidate]:
    """Game Boy boot ROMs, e.g. inside emulators (Pokemon Stadium's GB Tower)."""
    for sig, size in _GB_BOOT:
        for pos in blob.iter_find(sig, limit=limit):
            if pos + size <= blob.size:
                yield Candidate(["gb"] if size == 0x100 else ["gbc", "gb"], pos, size, exact=True, strong=False, title="GB boot ROM")


_SK2CHIP = bytes.fromhex("4ff8fe0031fc4ef9fff021fc00300106")


def detect_sk2chip(blob: Blob, limit: int) -> Iterator[Candidate]:
    """The 256 KB chip in Sonic & Knuckles that puts Knuckles into Sonic 2."""
    for pos in blob.iter_find(_SK2CHIP, limit=limit):
        if pos + 0x40000 <= blob.size:
            yield Candidate(["md"], pos, 0x40000, exact=True, strong=False)


DETECTORS: List[Callable[[Blob, int], Iterator[Candidate]]] = [
    detect_gb_boot, detect_sk2chip,
    detect_nes, detect_fds, detect_gb, detect_gba, detect_n64, detect_md, detect_sms,
    detect_snes, detect_ngp, detect_pokemini, detect_a7800, detect_lynx,
]
WEAK_DETECTORS = [detect_coleco, detect_intv]
