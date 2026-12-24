"""MAME CHD (v5) disc images, read in place.

PS1/PS2/Dreamcast/Saturn games are often kept as .chd. This reads the
compressed hunk map and decodes only the hunks a scan touches, so a 5 GB disc
needs no temporary copy. CD images are presented as their 2048-byte data
sectors (an ISO), DVD and hard-disk images as-is.

Supported codecs: zlib, lzma, zstd and their CD variants (cdzl, cdlz, cdzs).
FLAC/Huffman-only hunks (audio) read as zeros; no ROM lives in CD audio.
"""
from __future__ import annotations

import lzma
import struct
import zlib
from typing import List, Optional

from .blob import Blob
from . import codecs

CHD_MAGIC = b"MComprHD"
CD_FRAME, CD_DATA, CD_SUB = 2448, 2352, 96


class ChdError(Exception):
    pass


# ------------------------------------------------------- bits & huffman ---
class _Bits:
    """MSB-first bit reader (MAME bitstream_in)."""

    def __init__(self, data: bytes):
        self.data, self.pos = data, 0          # pos in bits

    def read(self, n: int) -> int:
        if n == 0:
            return 0
        v = self.peek(n)
        self.pos += n
        return v

    def peek(self, n: int) -> int:
        byte, bit = divmod(self.pos, 8)
        chunk = self.data[byte:byte + (bit + n + 7) // 8]
        v = int.from_bytes(chunk.ljust((bit + n + 7) // 8, b"\0"), "big")
        total = len(chunk.ljust((bit + n + 7) // 8, b"\0")) * 8
        return (v >> (total - bit - n)) & ((1 << n) - 1)


class _Huffman:
    """MAME huffman_decoder with a tree stored as RLE code lengths."""

    def __init__(self, numcodes: int, maxbits: int):
        self.numcodes, self.maxbits = numcodes, maxbits

    def import_tree_rle(self, bits: _Bits):
        nb = 5 if self.maxbits >= 16 else 4 if self.maxbits >= 8 else 3
        lens: List[int] = []
        while len(lens) < self.numcodes:
            v = bits.read(nb)
            if v != 1:
                lens.append(v)
                continue
            v = bits.read(nb)
            if v == 1:
                lens.append(1)
            else:
                lens.extend([v] * (bits.read(nb) + 3))
        if len(lens) != self.numcodes:
            raise ChdError("bad huffman tree")
        # canonical codes
        histo = [0] * 33
        for l in lens:
            histo[l] += 1
        start = 0
        for length in range(32, 0, -1):
            nxt = (start + histo[length]) >> 1
            histo[length] = start
            start = nxt
        self.table = [(0, 0)] * (1 << self.maxbits)
        for sym, l in enumerate(lens):
            if l:
                code = histo[l]
                histo[l] += 1
                shift = self.maxbits - l
                for i in range(code << shift, (code + 1) << shift):
                    self.table[i] = (sym, l)

    def decode(self, bits: _Bits) -> int:
        sym, l = self.table[bits.peek(self.maxbits)]
        bits.pos += l
        return sym


# ------------------------------------------------------------- codecs ---
def _inflate(d: bytes, n: int) -> bytes:
    return zlib.decompressobj(-15).decompress(d, n)


def _unlzma(d: bytes, n: int) -> bytes:
    filt = {"id": lzma.FILTER_LZMA1, "dict_size": 1 << 24, "lc": 3, "lp": 0, "pb": 2}
    return lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[filt]).decompress(d, max_length=n)


_PLAIN = {b"zlib": _inflate, b"lzma": _unlzma, b"zstd": codecs.zstd_decompress}
_CD = {b"cdzl": (_inflate, _inflate), b"cdlz": (_unlzma, _inflate),
       b"cdzs": (codecs.zstd_decompress, codecs.zstd_decompress)}


def _cd_decode(src: bytes, hunkbytes: int, base_fn, sub_fn) -> bytes:
    frames = hunkbytes // CD_FRAME
    cl_bytes = 2 if hunkbytes < 65536 else 3
    ecc_bytes = (frames + 7) // 8
    hdr = ecc_bytes + cl_bytes
    clen = int.from_bytes(src[ecc_bytes:ecc_bytes + cl_bytes], "big")
    base = base_fn(src[hdr:hdr + clen], frames * CD_DATA).ljust(frames * CD_DATA, b"\0")
    try:
        sub = sub_fn(src[hdr + clen:], frames * CD_SUB).ljust(frames * CD_SUB, b"\0")
    except Exception:
        sub = bytes(frames * CD_SUB)
    out = bytearray()
    for f in range(frames):
        out += base[f * CD_DATA:(f + 1) * CD_DATA] + sub[f * CD_SUB:(f + 1) * CD_SUB]
    return bytes(out)


# --------------------------------------------------------------- image ---
class ChdBlob(Blob):
    """The raw logical bytes of a CHD (for CDs: 2448-byte frames)."""

    def __init__(self, parent: Blob, name: str):
        self.parent, self.name = parent, name
        h = parent.read(0, 124)
        if h[:8] != CHD_MAGIC:
            raise ChdError("not a CHD")
        version = struct.unpack(">I", h[12:16])[0]
        if version != 5:
            raise ChdError("CHD version %d isn't supported (convert with chdman copy)" % version)
        self.codecs = [h[16 + i * 4:20 + i * 4] for i in range(4)]
        self.size, mapoff, self.metaoff = struct.unpack(">QQQ", h[32:56])
        self.hunkbytes, self.unitbytes = struct.unpack(">II", h[56:64])
        if h[104:124] != bytes(20):
            raise ChdError("CHDs that depend on a parent CHD aren't supported")
        self.hunks = (self.size + self.hunkbytes - 1) // self.hunkbytes
        self.map = self._read_map(mapoff)
        self._cache, self._order = {}, []

    def _read_map(self, mapoff: int):
        if self.codecs[0] == bytes(4):           # uncompressed map: 4-byte hunk offsets
            raw = self.parent.read(mapoff, self.hunks * 4)
            return [(4, struct.unpack(">I", raw[i * 4:i * 4 + 4])[0] * self.hunkbytes, self.hunkbytes)
                    for i in range(self.hunks)]
        mh = self.parent.read(mapoff, 16)
        mapbytes = struct.unpack(">I", mh[:4])[0]
        cur = int.from_bytes(mh[4:10], "big")
        lenbits, selfbits, parentbits = mh[12], mh[13], mh[14]
        bits = _Bits(self.parent.read(mapoff + 16, mapbytes))
        huff = _Huffman(16, 8)
        huff.import_tree_rle(bits)
        kinds, last, rep = [], 0, 0
        for _ in range(self.hunks):
            if rep:
                kinds.append(last)
                rep -= 1
                continue
            v = huff.decode(bits)
            if v == 7:                                   # RLE small: this hunk + rep more
                rep = 2 + huff.decode(bits)
                kinds.append(last)
            elif v == 8:                                 # RLE large
                rep = 2 + 16 + (huff.decode(bits) << 4)
                rep += huff.decode(bits)
                kinds.append(last)
            else:
                kinds.append(v)
                last = v
        out, last_self, last_parent = [], 0, 0
        for hunk, k in enumerate(kinds):
            off, length = cur, 0
            if k <= 3:
                length = bits.read(lenbits)
                cur += length
                bits.read(16)
            elif k == 4:
                length = self.hunkbytes
                cur += length
                bits.read(16)
            elif k == 5:
                off = last_self = bits.read(selfbits)
            elif k == 6:
                off = last_parent = bits.read(parentbits)
            elif k in (9, 10):
                if k == 10:
                    last_self += 1
                k, off = 5, last_self
            elif k == 11:
                k, off = 6, hunk * self.hunkbytes // self.unitbytes
                last_parent = off
            elif k in (12, 13):
                if k == 13:
                    last_parent += self.hunkbytes // self.unitbytes
                k, off = 6, last_parent
            out.append((k, off, length))
        return out

    def hunk(self, i: int, depth: int = 0) -> bytes:
        d = self._cache.get(i)
        if d is not None:
            return d
        k, off, length = self.map[i]
        if k <= 3:
            fourcc = self.codecs[k]
            src = self.parent.read(off, length)
            try:
                if fourcc in _PLAIN:
                    d = _PLAIN[fourcc](src, self.hunkbytes)
                elif fourcc in _CD:
                    d = _cd_decode(src, self.hunkbytes, *_CD[fourcc])
                else:                                    # flac/huff/avhu: audio or video
                    d = bytes(self.hunkbytes)
            except (lzma.LZMAError, zlib.error, codecs.CodecError) as e:
                raise ChdError("hunk %d (%s): %s" % (i, fourcc.decode(errors="replace"), e))
        elif k == 4:
            d = self.parent.read(off, self.hunkbytes)
        elif k == 5 and depth < 8:
            d = self.hunk(off, depth + 1)
        else:
            d = bytes(self.hunkbytes)                    # parent CHD: not available
        d = d[:self.hunkbytes].ljust(self.hunkbytes, b"\0")
        self._cache[i] = d
        self._order.append(i)
        if len(self._order) > 32:
            self._cache.pop(self._order.pop(0), None)
        return d

    def read(self, off=0, n=None):
        if n is None:
            n = self.size - off
        n = max(0, min(n, self.size - off))
        out = bytearray()
        while n > 0:
            h, inner = divmod(off, self.hunkbytes)
            take = min(n, self.hunkbytes - inner)
            out += self.hunk(h)[inner:inner + take]
            off += take
            n -= take
        return bytes(out)

    def metadata(self) -> List[tuple]:
        out, off = [], self.metaoff
        while off and len(out) < 1000:
            h = self.parent.read(off, 16)
            tag, flen, nxt = h[:4], int.from_bytes(h[5:8], "big"), struct.unpack(">Q", h[8:16])[0]
            out.append((tag, self.parent.read(off + 16, flen)))
            off = nxt
        return out


class CdDataBlob(Blob):
    """The 2048-byte user data of a CD image's first data track."""

    def __init__(self, chd: ChdBlob, name: str, frames: int, cooked: bool):
        self.parent, self.name, self.chd, self.cooked = chd, name, chd, cooked
        self.size = frames * 2048

    def _sector(self, i: int) -> bytes:
        s = self.chd.read(i * CD_FRAME, 2352)
        if self.cooked:
            return s[:2048]
        return s[24:2072] if s[15] == 2 else s[16:2064]

    def read(self, off=0, n=None):
        if n is None:
            n = self.size - off
        n = max(0, min(n, self.size - off))
        out = bytearray()
        while n > 0:
            sec, inner = divmod(off, 2048)
            take = min(n, 2048 - inner)
            out += self._sector(sec)[inner:inner + take]
            off += take
            n -= take
        return bytes(out)


def chd_image(blob: Blob) -> Optional[Blob]:
    if blob.size < 124 or blob.read(0, 8) != CHD_MAGIC:
        return None
    stem = (blob.name or "disc").rsplit(".", 1)[0]
    chd = ChdBlob(blob, stem + " [chd raw]")
    meta = chd.metadata()
    tracks = [d.decode("latin-1", "replace") for t, d in meta if t in (b"CHT2", b"CHTR", b"CHCD")]
    if not tracks:
        return chd                                  # DVD or hard disk: already plain sectors
    first = tracks[0]
    frames = int(first.split("FRAMES:")[1].split()[0]) if "FRAMES:" in first else chd.size // CD_FRAME
    ttype = first.split("TYPE:")[1].split()[0] if "TYPE:" in first else "MODE1_RAW"
    if ttype == "AUDIO":
        return None
    return CdDataBlob(chd, stem + " [chd].iso", frames, cooked=not ttype.endswith("RAW"))
