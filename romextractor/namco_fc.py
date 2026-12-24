"""Famicom ROMs packed into Namco's GameCube emulator modules.

Star Fox: Assault keeps Xevious, Battle City and Star Luster in mbg0-2.rel.
Each REL holds one ROM, compressed with a small static prefix code. The
parameters (source offset, size, seed, checksum length and polynomial) are
the arguments of the module's own call to its decoder, read from its code.

Format (reverse-engineered from the module's PowerPC decoder):
- Undo a running byte sum over the first 256 source bytes (starting from
  `seed`), then reverse those 256 bytes.
- The first 329 source bytes are a symbol table; the bitstream (MSB first)
  starts at source + 256.
- Per output byte: 1+8 bits -> table[73+x]; 01+6 -> table[9+x];
  001+3 -> table[1+x]; 000 -> table[0].
- A CRC-16 (reflected, polynomial from the call) over the first `crc_len`
  bytes is then written over the two bytes just before `crc_len` (on these
  ROMs that is the NMI vector).
"""
from __future__ import annotations

import struct
from typing import Dict, Optional, Tuple

from . import codecs

_SIG = bytes.fromhex("898a00007ccc3214")      # the decoder's running-sum loop
_SYSTEM_FOR_SIZE = {0x6000: "nes", 0xA000: "nes", 0x8000: "nes", 0x4000: "nes", 0x2000: "nes"}


def _sx(v: int, bits: int = 16) -> int:
    return v - (1 << bits) if v & (1 << (bits - 1)) else v


def _text_relocs(rel: bytes, toff: int) -> Dict[int, int]:
    """R_PPC_ADDR16_LO relocations from the text section (1) into the data
    section (5) of this module: {offset in text: addend}."""
    out: Dict[int, int] = {}
    try:
        mid = struct.unpack(">I", rel[0:4])[0]
        impoff, impsize = struct.unpack(">II", rel[0x28:0x30])
        for k in range(min(impsize // 8, 64)):
            m, p = struct.unpack(">II", rel[impoff + 8 * k:impoff + 8 * k + 8])
            if m != mid:
                continue
            sec, pos = None, 0
            for _ in range(200000):
                d, t, s, a = struct.unpack(">HBBI", rel[p:p + 8])
                p += 8
                if t == 203:
                    break
                if t == 202:
                    sec, pos = s, 0
                    continue
                pos += d
                if t == 4 and sec == 1 and s == 5:
                    out[pos] = a
    except struct.error:
        pass
    return out


def find(rel: bytes) -> Optional[Tuple[bytes, Dict[str, int]]]:
    """Return (data section, decoder arguments) for a REL with the decoder."""
    if len(rel) < 0x40:
        return None
    nsec, so = struct.unpack(">II", rel[0xC:0x14])
    if not (6 <= nsec <= 32) or so + nsec * 8 > len(rel):
        return None
    secs = [struct.unpack(">II", rel[so + 8 * i:so + 8 * i + 8]) for i in range(nsec)]
    toff, tsize = secs[1][0] & ~1, secs[1][1]
    doff, dsize = secs[5][0] & ~1, secs[5][1]
    text = rel[toff:toff + tsize]
    f = text.find(_SIG)
    if f < 0 or not doff:
        return None

    def w(a):
        return struct.unpack(">I", text[a:a + 4])[0]

    lo = _text_relocs(rel, toff)    # text offset -> addend into the data section

    f &= ~3
    while f > 0 and w(f) >> 16 != 0x9421:          # stwu r1,-N(r1): function start
        f -= 4
    for a in range(0, len(text) - 3, 4):
        i = w(a)
        if i >> 26 != 18 or i & 3 != 1 or a + _sx(i & 0x3FFFFFC, 26) != f:
            continue
        regs: Dict[int, int] = {}
        for k in range(max(0, a - 48), a, 4):      # evaluate the argument set-up
            i = w(k)
            op, rd, ra, imm = i >> 26, (i >> 21) & 31, (i >> 16) & 31, i & 0xFFFF
            if op == 15:                             # lis (a relocated data address is 0)
                regs[rd] = (imm << 16) if ra == 0 else 0
            elif op == 14 and (k + 2) in lo:         # addi with a relocation: data section + addend
                regs[rd] = lo[k + 2]
            elif op == 14:                           # li / addi
                regs[rd] = ((0 if ra == 0 else regs.get(ra, 0)) + _sx(imm)) & 0xFFFFFFFF
            elif op == 31 and ((i >> 1) & 1023) == 444 and rd == (i >> 11) & 31:
                regs[ra] = regs.get(rd, 0)           # mr
        try:
            args = dict(off=regs[3], size=regs[5], seed=regs[6] & 255,
                        crc_len=regs[7], poly=regs[8])
        except KeyError:
            continue
        if 0 < args["size"] <= 0x80000 and args["off"] < dsize and args["crc_len"] <= args["size"]:
            return rel[doff:doff + dsize], args
    return None


def decode(sec: bytes, off: int, size: int, seed: int, crc_len: int, poly: int) -> bytes:
    src = bytearray(sec[off:])
    if len(src) < 330:
        raise codecs.CodecError("namco-fc: data too short")
    c = seed
    for i in range(256):
        c = (src[i] + c) & 255
        src[i] = c
    src[:256] = src[255::-1]
    table = bytes(src[:329])
    data = bytes(src)
    pos, bits, cur = 256, 0, 0
    out = bytearray()
    n = len(data)

    def bit():
        nonlocal pos, bits, cur
        if bits == 0:
            if pos >= n:
                raise codecs.CodecError("namco-fc: ran out of data")
            cur, pos, bits = data[pos], pos + 1, 8
        bits -= 1
        cur <<= 1
        return (cur >> 8) & 1

    def take(k):
        v = 0
        for _ in range(k):
            v = (v << 1) | bit()
        return v

    for _ in range(size):
        if bit():
            out.append(table[73 + take(8)])
        elif bit():
            out.append(table[9 + take(6)])
        elif bit():
            out.append(table[1 + take(3)])
        else:
            out.append(table[0])
        cur &= 0xFF
    if crc_len >= 2:
        r = 0
        for b in out[:crc_len]:
            r ^= b
            for _ in range(8):
                r = (r >> 1) ^ poly if r & 1 else r >> 1
        out[crc_len - 2] = r & 0xFF
        out[crc_len - 1] = (r >> 8) & 0xFF
    return bytes(out)


def unpack(rel: bytes) -> Optional[bytes]:
    hit = find(rel)
    if hit is None:
        return None
    return decode(hit[0], **hit[1])
