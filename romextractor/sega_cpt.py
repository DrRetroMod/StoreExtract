"""Sega `.CPT` ROMs (Sonic Mega Collection Plus, Sonic Gems Collection).

Layout: 16 bytes checksum, 16-byte Blowfish key, 32 bytes unused, then the
encrypted data. The key schedule is standard Blowfish; the data is decrypted
with only 4 rounds, as little-endian 32-bit words, in ECB mode. Any final
partial block is stored plain. The result is SEGA PRS-compressed.

The Blowfish tables are the standard ones (the hex digits of pi), computed
here rather than copied from anywhere.
"""
from __future__ import annotations

import struct
from functools import lru_cache
from typing import List, Tuple

from . import codecs

_M = 0xFFFFFFFF


@lru_cache(maxsize=1)
def _pi_tables() -> Tuple[Tuple[int, ...], Tuple[Tuple[int, ...], ...]]:
    """The 18 + 1024 Blowfish words: hex digits of pi after the point."""
    words = 18 + 1024
    bits = words * 32 + 64
    one = 1 << bits

    def arctan_inv(x: int) -> int:           # arctan(1/x) * one
        total = term = one // x
        x2, n, sign = x * x, 3, -1
        while term:
            term //= x2
            total += sign * (term // n)
            n += 2
            sign = -sign
        return total

    pi = 4 * (4 * arctan_inv(5) - arctan_inv(239))   # Machin
    frac = pi - 3 * one
    frac >>= 64                                       # drop guard bits
    digits = frac.to_bytes(words * 4, "big")
    w = struct.unpack(">%dI" % words, digits)
    return w[:18], tuple(w[18 + i * 256:18 + (i + 1) * 256] for i in range(4))


class _Blowfish:
    def __init__(self, key: bytes, rounds: int = 4):
        p0, s0 = _pi_tables()
        self.P: List[int] = list(p0)
        self.S: List[List[int]] = [list(b) for b in s0]
        j = 0
        for i in range(18):
            d = 0
            for _ in range(4):
                d = (d << 8) | key[j % len(key)]
                j += 1
            self.P[i] ^= d
        self.n = 16                              # standard key schedule
        l = r = 0
        for i in range(0, 18, 2):
            l, r = self._enc(l, r)
            self.P[i], self.P[i + 1] = l, r
        for box in self.S:
            for i in range(0, 256, 2):
                l, r = self._enc(l, r)
                box[i], box[i + 1] = l, r
        self.n = rounds

    def _f(self, x: int) -> int:
        s0, s1, s2, s3 = self.S
        return ((((s0[x >> 24] + s1[(x >> 16) & 255]) & _M) ^ s2[(x >> 8) & 255]) + s3[x & 255]) & _M

    def _enc(self, l: int, r: int):
        P, f = self.P, self._f
        for i in range(self.n):
            l ^= P[i]
            r ^= f(l)
            l, r = r, l
        l, r = r, l
        return l ^ P[self.n + 1], r ^ P[self.n]

    def decrypt_words(self, w) -> List[int]:
        P, f, n = self.P, self._f, self.n
        out = []
        for k in range(0, len(w), 2):
            l, r = w[k], w[k + 1]
            for i in range(n + 1, 1, -1):
                l ^= P[i]
                r ^= f(l)
                l, r = r, l
            out.append(r ^ P[0])               # undo the last swap
            out.append(l ^ P[1])
        return out


def decrypt(data: bytes) -> bytes:
    if len(data) < 72:
        raise codecs.CodecError("CPT: too small")
    bf = _Blowfish(bytes(data[16:32]))
    n = (len(data) - 64) & ~7
    w = struct.unpack("<%dI" % (n // 4), data[64:64 + n])
    plain = bf.decrypt_words(w)
    return struct.pack("<%dI" % len(plain), *plain) + bytes(data[64 + n:])


def unpack(data: bytes) -> bytes:
    """Decrypt and decompress a .CPT file into the ROM."""
    return codecs.prs_decompress(decrypt(data))
