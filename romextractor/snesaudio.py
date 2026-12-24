"""Put the sound samples back into SNES ROMs from Nintendo's Virtual Console.

Nintendo's emulators play SNES samples from a separate, already decoded copy
(16-bit PCM). In the ROM each 9-byte BRR sample block is replaced by:

    "PCMF"  u24 position in the PCM (in samples)  u8 flags  u8 predictor

The low four flag bits are the block's original filter, loop and end bits. With
flag 0x10 the position is an index into a table of 6-byte loop entries instead.

Decoding BRR can be undone: for each block we look for the shift and the 16
4-bit values that decode to exactly the stored samples. Where several encodings
sound identical, the choice follows the original encoder, or a small table of
known blocks (data/snes-blocks.bin) holding only those that differ. The result is
only ever called verified when the whole ROM matches the database.
"""
from __future__ import annotations

import os
import re
import struct
import zlib

MARK = b"PCMF"
_TABLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "snes-blocks.bin")
_known = None

# shift -> {value added by a nibble: [nibbles that add it]}
_STEPS = []
for _sh in range(13):
    _d = {}
    for _n in range(-8, 8):
        _d.setdefault((_n << _sh) >> 1, []).append(_n & 15)
    _STEPS.append(_d)


def is_stripped(rom: bytes) -> bool:
    i = rom.find(MARK)
    return i >= 0 and rom.count(MARK) >= 8


def _wrap(s: int) -> int:
    s = (-32768 if s < -32768 else 32767 if s > 32767 else s) << 1 & 0xFFFF
    return s - 65536 if s > 32767 else s


def _bases(t, f, p1, p2):
    if f == 0:
        return [0] * 16
    out = []
    for v in t:
        if f == 1:
            out.append(p1 + ((-p1) >> 4))
        elif f == 2:
            out.append((p1 << 1) + ((-(p1 * 3)) >> 5) - p2 + (p2 >> 4))
        else:
            out.append((p1 << 1) + ((-(p1 * 13)) >> 6) - p2 + ((p2 * 3) >> 4))
        p2, p1 = p1, v >> 1
    return out


def solve(t, f, p1, p2):
    """Every (shift, nibble choices) that decodes to the 16 samples in t."""
    base = _bases(t, f, p1, p2)
    plain = all(-16384 < b < 16383 for b in base)      # no clamping possible, only wrapping
    out = []
    for sh in range(13):
        step, picks = _STEPS[sh], []
        for b, v in zip(base, t):
            if plain:
                x = step.get(((v >> 1) - b + 16384 & 32767) - 16384)
            else:
                x = [n for d, ns in step.items() if _wrap(b + d) == v for n in ns]
            if not x:
                break
            picks.append(x)
        else:
            out.append((sh, picks))
    return out


def _choose(t, options):
    sh, picks = options[0] if not any(t) else options[-1]
    n = [x[0] if len(x) == 1 or not x[0] & 1 else x[-1] for x in picks]
    return sh, n


def block_key(t, flags, p1, p2, crc=0) -> bytes:
    """Identifies a block by its sound and by everything before it in the same sample."""
    return struct.pack("<I", zlib.crc32(struct.pack("<16hBhh", *t, flags & 15, p1, p2), crc))


def _load():
    global _known
    if _known is None:
        _known = {}
        try:
            with open(_TABLE, "rb") as fh:
                raw = zlib.decompress(fh.read())
            _known = {raw[i:i + 4]: raw[i + 4:i + 13] for i in range(0, len(raw), 13)}
        except (OSError, zlib.error):
            pass
    return _known


def blocks(rom: bytes, pcm: bytes, loops: bytes, big: bool = True):
    """Yield (offset, flags, samples or None, p1, p2) for every removed block."""
    fmt = ">16h" if big else "<16h"
    p1 = p2 = 0
    prev = None
    at = rom.find(MARK)
    while at >= 0 and at + 9 <= len(rom):
        flags = rom[at + 7]
        pos = int.from_bytes(rom[at + 4:at + 7], "little")
        if flags & 16:
            i = (pos & 0xFFFF) * 6
            pos = int.from_bytes(loops[i + 3:i + 6], "little") if i + 6 <= len(loops) else 1 << 30
        if prev != at - 9:
            p1 = p2 = 0
        if pos * 2 + 32 > len(pcm):
            yield at, flags, None, 0, 0
            prev = None
        else:
            t = struct.unpack_from(fmt, pcm, pos * 2)
            yield at, flags, t, p1, p2
            p2, p1, prev = t[14] >> 1, t[15] >> 1, at
        at = rom.find(MARK, at + 9)


def restore(rom: bytes, pcm: bytes, loops: bytes = b"", big: bool = True, known=None):
    """Return (rebuilt ROM, {"blocks", "table", "missing"})."""
    known = _load() if known is None else known
    out = bytearray(rom)
    crc = 0
    stats = {"blocks": 0, "table": 0, "missing": 0}
    for at, flags, t, p1, p2 in blocks(rom, pcm, loops, big):
        if t is None:
            stats["missing"] += 1
            crc = 0
            continue
        key = block_key(t, flags, p1, p2, crc)
        crc = 0 if flags & 1 else struct.unpack("<I", key)[0]      # bit 0 ends a sample
        hit = known.get(key)
        if hit:
            out[at:at + 9] = hit
            stats["table"] += 1
        else:
            options = solve(t, flags >> 2 & 3, p1, p2)
            if not options:
                stats["missing"] += 1
                continue
            sh, n = _choose(t, options)
            out[at] = sh << 4 | flags & 15
            for i in range(8):
                out[at + 1 + i] = n[2 * i] << 4 | n[2 * i + 1]
        stats["blocks"] += 1
    return bytes(out), stats
