"""Rebuild the iNES / NES 2.0 header No-Intro uses for an NES ROM.

Collections often ship NES games with headers of their own (or none), so the
file doesn't match No-Intro's headered dump even when the ROM data is the
same. Given the data without a header, try the headers No-Intro would use and
keep the one whose CRC matches. Only the 16-byte header is ever changed.
"""
import itertools
import zlib
from typing import Iterable, List, Optional, Tuple

COMMON_MAPPERS = (0, 1, 2, 3, 4, 7, 9, 10, 11, 66, 5, 19, 24, 26, 69, 85, 87, 206)


def _splits(body_len: int, hint: Optional[bytes]) -> List[Tuple[int, int]]:
    out = []
    if hint and hint[:4] == b"NES\x1a":
        p, c = hint[4], hint[5]
        if p * 16384 + c * 8192 == body_len:
            out.append((p, c))
    pow2 = lambda n: n & (n - 1) == 0
    more = []
    for c in range(0, min(body_len // 8192, 255) + 1):
        rest = body_len - c * 8192
        if 0 < rest <= 255 * 16384 and rest % 16384 == 0 and (rest // 16384, c) not in out:
            more.append((rest // 16384, c))
    # Real carts have power-of-two PRG and CHR sizes; try those first.
    more.sort(key=lambda pc: (not (pow2(pc[0]) and pow2(pc[1])), -pc[1]))
    return (out + more)[:5]


def candidates(body_len: int, hint: Optional[bytes] = None) -> Iterable[bytes]:
    """Plausible headers, most likely first."""
    if hint and hint[:4] == b"NES\x1a":
        yield bytes(hint[:16])
    mappers = list(COMMON_MAPPERS)
    if hint and hint[:4] == b"NES\x1a":
        m = (hint[6] >> 4) | (hint[7] & 0xF0)
        if m in mappers:
            mappers.remove(m)
        mappers.insert(0, m)
    for (prg, chr_), mapper in itertools.product(_splits(body_len, hint), mappers):
        for f6 in (0, 1, 2, 3, 8, 9, 10, 11):
            b6 = ((mapper & 0x0F) << 4) | f6
            # iNES 1.0
            yield b"NES\x1a" + bytes([prg, chr_, b6, mapper & 0xF0]) + bytes(8)
            # NES 2.0
            for b10, b11, b12, b15 in itertools.product((0x00, 0x07, 0x70, 0x90, 0x09, 0x77),
                                                        (0x00, 0x07, 0x09), (0, 1, 2, 3), (0, 1)):
                if b11 and chr_:
                    continue
                if not b11 and not chr_:
                    continue
                yield (b"NES\x1a" + bytes([prg, chr_, b6, (mapper & 0xF0) | 0x08, mapper >> 8 & 0x0F, 0,
                                           b10, b11, b12, 0, 0, b15]))


def rebuild(body: bytes, targets, hint: Optional[bytes] = None) -> Optional[Tuple[object, bytes]]:
    """(entry, header+body) for the first target entry whose CRC a rebuilt header reaches."""
    want = {}
    for e in targets:
        if e.size == len(body) + 16 and e.crc is not None:
            want[e.crc] = e
    if not want:
        return None
    for e in want.values():             # No-Intro lists the exact header for most games
        h = getattr(e, "header", None)
        if h and zlib.crc32(body, zlib.crc32(h)) & 0xFFFFFFFF == e.crc:
            return e, h + body
    for h in candidates(len(body), hint):
        crc = zlib.crc32(body, zlib.crc32(h)) & 0xFFFFFFFF
        if crc in want:
            return want[crc], h + body
    return None
