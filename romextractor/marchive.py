"""M2 "MArchive" packages (alldata.psb.m + alldata.bin).

Used by M2's PC collections: Castlevania Anniversary / Advance Collection,
Contra Anniversary Collection, Namco Museum Archives, Metal Gear Solid Master
Collection and others. Written from the format as documented by the
RED-Project wiki and the MArchiveBatchTool project; this is an independent
implementation.

  * A packed file ("*.m") starts with b"mdf\\0", the unpacked length (u32 LE),
    then zlib data XORed from byte 8 on with a repeating key. The key is the
    first `key_len` bytes of a Mersenne Twister (MT19937, init_by_array)
    stream seeded with the MD5 of (collection seed + lower-case file name).
  * alldata.psb.m unpacks to a PSB document whose root is
    {"id": "archive", "file_info": {path: [offset, length]}}; each path is a
    slice of alldata.bin, itself usually another packed "*.m" file.
"""
from __future__ import annotations

import hashlib
import struct
import zlib
from typing import Dict, List, Optional, Tuple

MDF = b"mdf\0"

# (seed, key length) used by the known collections, tried in turn; the right
# one is recognised because the zlib stream then unpacks to the stated size.
SEEDS: List[Tuple[str, int]] = [
    ("25G/xpvTbsb+6", 64),   # Konami (Castlevania, Contra), Metal Gear Solid Master Collection
    ("+6ZU4rBUftNHH", 64),   # Namco Museum Archives
]


# ------------------------------------------------------------ MT19937 ---
class _MT:
    def __init__(self, key: List[int]):
        mt = [0] * 624
        mt[0] = 19650218
        for i in range(1, 624):
            mt[i] = (1812433253 * (mt[i - 1] ^ (mt[i - 1] >> 30)) + i) & 0xFFFFFFFF
        i, j = 1, 0
        for _ in range(max(624, len(key))):
            mt[i] = ((mt[i] ^ ((mt[i - 1] ^ (mt[i - 1] >> 30)) * 1664525)) + key[j] + j) & 0xFFFFFFFF
            i += 1
            j += 1
            if i >= 624:
                mt[0] = mt[623]
                i = 1
            if j >= len(key):
                j = 0
        for _ in range(623):
            mt[i] = ((mt[i] ^ ((mt[i - 1] ^ (mt[i - 1] >> 30)) * 1566083941)) - i) & 0xFFFFFFFF
            i += 1
            if i >= 624:
                mt[0] = mt[623]
                i = 1
        mt[0] = 0x80000000
        self.mt, self.i = mt, 624

    def next(self) -> int:
        mt = self.mt
        if self.i >= 624:
            for k in range(624):
                y = (mt[k] & 0x80000000) | (mt[(k + 1) % 624] & 0x7FFFFFFF)
                mt[k] = mt[(k + 397) % 624] ^ (y >> 1) ^ (0x9908B0DF if y & 1 else 0)
            self.i = 0
        y = mt[self.i]
        self.i += 1
        y ^= y >> 11
        y ^= (y << 7) & 0x9D2C5680
        y ^= (y << 15) & 0xEFC60000
        return y ^ (y >> 18)


def _key(seed: str, file_name: str, key_len: int) -> bytes:
    h = hashlib.md5((seed + file_name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1].lower()).encode("utf-8")).digest()
    mt = _MT(list(struct.unpack("<4I", h)))
    out = bytearray()
    while len(out) < key_len:
        out += struct.pack("<I", mt.next())
    return bytes(out[:key_len])


def is_packed(data: bytes) -> bool:
    return data[:4] == MDF and len(data) > 10


def unpack(data: bytes, file_name: str, seeds=None) -> Optional[bytes]:
    """The contents of a packed "*.m" file, or None if no known key fits."""
    if not is_packed(data):
        return None
    size = struct.unpack("<I", data[4:8])[0]
    body = data[8:]
    for seed, key_len in (seeds or SEEDS):
        key = _key(seed, file_name, key_len)
        # check the zlib header first: cheap, and rules out wrong keys
        if (body[0] ^ key[0]) & 0x0F != 8 or (((body[0] ^ key[0]) << 8) | (body[1] ^ key[1])) % 31:
            continue
        reps = len(body) // key_len + 1
        plain = bytes(a ^ b for a, b in zip(body, (key * reps)[:len(body)]))
        try:
            out = zlib.decompress(plain)
        except zlib.error:
            continue
        if len(out) == size:
            return out
    return None


# ------------------------------------------------------------- PSB ------
class _Psb:
    """Just enough of the PSB format to read an archive index."""

    def __init__(self, d: bytes):
        if d[:4] != b"PSB\0":
            raise ValueError("not a PSB")
        self.d = d
        self.version = struct.unpack("<H", d[4:6])[0]
        (self.keys_off, self.keys_blob, self.str_offs_off, self.str_blob,
         _so, _ss, _sb, self.root_off) = struct.unpack("<8I", d[8:40])
        if self.version == 1:
            raise ValueError("PSB v1 is not supported")
        p = self.keys_blob
        self.k_vals, p = self._uints(p)
        self.k_tree, p = self._uints(p)
        self.k_tails, p = self._uints(p)
        self.str_offs, _ = self._uints(self.str_offs_off)
        self._names: Dict[int, str] = {}

    def _uint(self, typ: int, p: int) -> Tuple[int, int]:
        n = typ - 12                      # 13..16 -> 1..4 bytes
        return int.from_bytes(self.d[p:p + n], "little"), p + n

    def _uints(self, p: int) -> Tuple[List[int], int]:
        count, p = self._uint(self.d[p], p + 1)
        typ = self.d[p]
        p += 1
        n = typ - 12
        vals = [int.from_bytes(self.d[p + i * n:p + i * n + n], "little") for i in range(count)]
        return vals, p + count * n

    def _name(self, idx: int) -> str:
        if idx not in self._names:
            out = bytearray()
            cur = self.k_tree[self.k_tails[idx]]
            while cur:
                parent = self.k_tree[cur]
                out.append((cur - self.k_vals[parent]) & 0xFF)
                cur = parent
            self._names[idx] = bytes(reversed(out)).decode("utf-8", "replace")
        return self._names[idx]

    def _cstr(self, p: int) -> str:
        e = self.d.index(b"\0", p)
        return self.d[p:e].decode("utf-8", "replace")

    def value(self, p: int):
        t = self.d[p]
        p += 1
        if t == 1:
            return None
        if t in (2, 3):
            return t == 2
        if t == 4:
            return 0
        if 5 <= t <= 12:                  # int / long: 1..8 bytes, signed
            n = t - 4
            return int.from_bytes(self.d[p:p + n], "little", signed=True)
        if 21 <= t <= 24:
            i, _ = self._uint(t - 8, p)
            return self._cstr(self.str_blob + self.str_offs[i])
        if t == 29:
            return 0.0
        if t == 30:
            return struct.unpack("<f", self.d[p:p + 4])[0]
        if t == 31:
            return struct.unpack("<d", self.d[p:p + 8])[0]
        if t == 32:
            offs, base = self._uints(p)
            return [self.value(base + o) for o in offs]
        if t == 33:
            keys, p = self._uints(p)
            offs, base = self._uints(p)
            return {self._name(k): self.value(base + o) for k, o in zip(keys, offs)}
        return None                       # streams and others: not needed here

    def root(self):
        return self.value(self.root_off)


def archive_index(psb_data: bytes) -> Dict[str, Tuple[int, int]]:
    """{path: (offset, length)} from an unpacked alldata.psb."""
    root = _Psb(psb_data).root()
    if not isinstance(root, dict) or root.get("id") != "archive":
        return {}
    out = {}
    for path, v in (root.get("file_info") or {}).items():
        if isinstance(v, list) and len(v) >= 2:
            out[path] = (int(v[0]), int(v[1]))
    return out
