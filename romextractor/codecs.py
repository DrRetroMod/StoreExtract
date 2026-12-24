"""Decompressors, ciphers and ROM-format conversions.

All implemented from format descriptions (amnoid's Yaz0 notes, Sonic Retro's
PRS page, GBATEK LZ10/LZ11, PscdPack's documented pack layout, the Cowabunga
assets.pie keystream description, and the nesdev FDS/QD notes).
"""
from __future__ import annotations

import struct


class CodecError(Exception):
    pass


def _copy(out: bytearray, dist: int, n: int):
    """LZ back-reference copy that handles overlapping runs."""
    start = len(out) - dist
    if start < 0:
        raise CodecError("back-reference before start")
    if dist >= n:
        out += out[start:start + n]
    else:
        while n > 0:
            take = min(n, dist)
            out += out[start:start + take]
            n -= take


# ---------------------------------------------------------------- Yaz0 ---
def yay0_decompress(data: bytes, limit: int = 64 << 20) -> bytes:
    """Nintendo Yay0 (N64): separate mask, link and literal streams."""
    if data[:4] != b"Yay0":
        raise CodecError("not Yay0")
    size, link, chunk = struct.unpack(">III", data[4:16])
    if size > limit or link > len(data) or chunk > len(data):
        raise CodecError("bad Yay0 header")
    out = bytearray()
    mp, bits, mask = 16, 0, 0
    while len(out) < size:
        if bits == 0:
            mask = struct.unpack(">I", data[mp:mp + 4])[0]
            mp += 4
            bits = 32
        if mask & 0x80000000:
            out.append(data[chunk])
            chunk += 1
        else:
            v = (data[link] << 8) | data[link + 1]
            link += 2
            n = v >> 12
            if n == 0:
                n = data[chunk] + 18
                chunk += 1
            else:
                n += 2
            src = len(out) - (v & 0xFFF) - 1
            if src < 0:
                raise CodecError("bad Yay0 back-reference")
            for i in range(n):
                out.append(out[src + i])
        mask = (mask << 1) & 0xFFFFFFFF
        bits -= 1
    return bytes(out[:size])


def yaz0_decompress(data: bytes, limit: int = 256 << 20) -> bytes:
    if data[:4] != b"Yaz0":
        raise CodecError("not Yaz0")
    size = struct.unpack(">I", data[4:8])[0]
    if size == 0 or size > limit:
        raise CodecError("implausible Yaz0 size")
    out = bytearray()
    src, n = 16, len(data)
    while len(out) < size and src < n:
        code = data[src]
        src += 1
        for _ in range(8):
            if len(out) >= size or src >= n:
                break
            if code & 0x80:
                out.append(data[src])
                src += 1
            else:
                if src + 1 >= n:
                    raise CodecError("truncated")
                b1, b2 = data[src], data[src + 1]
                src += 2
                dist = ((b1 & 0x0F) << 8 | b2) + 1
                cnt = b1 >> 4
                if cnt == 0:
                    if src >= n:
                        raise CodecError("truncated")
                    cnt = data[src] + 0x12
                    src += 1
                else:
                    cnt += 2
                _copy(out, dist, cnt)
            code <<= 1
    if len(out) < size:
        raise CodecError("Yaz0 stream ended early")
    return bytes(out[:size])


# ----------------------------------------------------------------- PRS ---
def prs_decompress(data: bytes, limit: int = 64 << 20) -> bytes:
    """SEGA PRS (Sonic Adventure, Phantasy Star Online, ...)."""
    out = bytearray()
    pos, n = 0, len(data)
    bits, cmd = 0, 0

    def bit():
        nonlocal bits, cmd, pos
        if bits == 0:
            if pos >= n:
                raise CodecError("truncated")
            cmd = data[pos]
            pos += 1
            bits = 8
        b = cmd & 1
        cmd >>= 1
        bits -= 1
        return b

    while pos < n:
        if bit():
            out.append(data[pos])
            pos += 1
            continue
        if bit():
            if pos + 1 >= n:
                break
            a, b = data[pos], data[pos + 1]
            pos += 2
            word = (b << 8) | a
            if word == 0:
                break  # end marker
            off = (word >> 3) - 0x2000
            amount = a & 7
            if amount == 0:
                if pos >= n:
                    break
                amount = data[pos] + 1
                pos += 1
            else:
                amount += 2
        else:
            amount = (bit() << 1 | bit()) + 2
            if pos >= n:
                break
            off = data[pos] - 0x100
            pos += 1
        start = len(out) + off
        if start < 0:
            out += bytes(min(amount, -start))
            amount -= min(amount, -start)
            start = 0
        if amount:
            _copy(out, len(out) - start, amount)
        if len(out) > limit:
            raise CodecError("PRS output too large")
    return bytes(out)


# ------------------------------------------------- Nintendo LZ10 / LZ11 ---
def nlz_decompress(data: bytes, limit: int = 128 << 20) -> bytes:
    """GBA/DS/Wii LZ77 types 0x10 and 0x11 (optionally behind 'LZ77')."""
    if data[:4] == b"LZ77":
        data = data[4:]
    kind = data[0]
    size = data[1] | data[2] << 8 | data[3] << 16
    pos = 4
    if size == 0:
        size = struct.unpack("<I", data[4:8])[0]
        pos = 8
    if kind not in (0x10, 0x11) or not 0 < size <= limit:
        raise CodecError("not Nintendo LZ")
    out = bytearray()
    n = len(data)
    while len(out) < size:
        if pos >= n:
            raise CodecError("truncated")
        flags = data[pos]
        pos += 1
        for _ in range(8):
            if len(out) >= size:
                break
            if flags & 0x80:
                if kind == 0x10:
                    b1, b2 = data[pos], data[pos + 1]
                    pos += 2
                    cnt = (b1 >> 4) + 3
                    dist = ((b1 & 0xF) << 8 | b2) + 1
                else:
                    b1 = data[pos]
                    ind = b1 >> 4
                    if ind == 0:
                        b2, b3 = data[pos + 1], data[pos + 2]
                        cnt = ((b1 & 0xF) << 4 | b2 >> 4) + 0x11
                        dist = ((b2 & 0xF) << 8 | b3) + 1
                        pos += 3
                    elif ind == 1:
                        b2, b3, b4 = data[pos + 1], data[pos + 2], data[pos + 3]
                        cnt = ((b1 & 0xF) << 12 | b2 << 4 | b3 >> 4) + 0x111
                        dist = ((b3 & 0xF) << 8 | b4) + 1
                        pos += 4
                    else:
                        b2 = data[pos + 1]
                        cnt = ind + 1
                        dist = ((b1 & 0xF) << 8 | b2) + 1
                        pos += 2
                _copy(out, dist, cnt)
            else:
                out.append(data[pos])
                pos += 1
            flags <<= 1
    return bytes(out[:size])


# ------------------------------------------- Sonic Mega Collection .dat ---
def smc_dat_decompress(data: bytes) -> bytes:
    """Sonic Mega Collection (GameCube) ROM container: byte shuffle, XOR 0x54,
    LZSS with a 4 KiB window, then a per-157-byte-block shuffle."""
    buf = bytearray(data)
    fs = len(buf)
    if fs < 8:
        raise CodecError("too small")
    swapend = 0x702 if fs > 0x702 else fs - 1
    i = 0
    while 3 * i < swapend:
        buf[i], buf[swapend - i] = buf[swapend - i], buf[i]
        i += 1
    datasize = buf[0] | buf[1] << 8 | buf[2] << 16 | buf[3] << 24
    if not 8 <= datasize <= fs:
        raise CodecError("bad SMC size field")
    for j in range(datasize):
        buf[j] ^= 0x54
    out = bytearray()
    ci = 4
    while ci < datasize:
        code = buf[ci]
        ci += 1
        for _ in range(8):
            if ci >= datasize:
                break
            if code & 1:
                out.append(buf[ci])
                ci += 1
            else:
                if ci + 1 >= datasize:
                    ci = datasize
                    break
                d, c = buf[ci], buf[ci + 1]
                ci += 2
                d |= (c << 4) & 0xF00
                cnt = (c & 0xF) + 3
                cur = len(out)
                d |= cur & ~0xFFF
                d += 0x12
                if d >= cur:
                    d -= 0x1000
                for _k in range(cnt):
                    out.append(out[d] if d >= 0 else 0)
                    d += 1
            code >>= 1
    size = len(out)
    se = 156
    k = 0
    while k < size:
        if k + se >= size:
            se = size - k - 1
        j = 0
        while j * 3 < se:
            out[k + j], out[k + se - j] = out[k + se - j], out[k + j]
            j += 1
        k += 157
    return bytes(out)


# ---------------------------------------------- Sega Classics PSCD .pak ---
PSCD_KEYS = {
    "steam": bytes([0x6B, 0xC3, 0xC7, 0x6B, 0x83, 0xBB, 0x83, 0xC7, 0xC5, 0xBB, 0xD1, 0xAB, 0x2B]),
    "gold": bytes([0x6B, 0x83, 0xBB, 0x95, 0xAB, 0xAF, 0xAB, 0x81, 0xAB, 0x6B, 0xC3, 0xC7, 0x2B]),
}
_PSCD_KCF = 0x75A3BD72


def _pscd_crypt(data: bytes, key_num: int, key_bytes: bytes) -> bytes:
    out = bytearray(data)
    k, kp, kl = key_num & 0xFFFFFFFF, 0, len(key_bytes)
    for i in range(len(out)):
        k = ((k << 3) | (k >> 29)) & 0xFFFFFFFF
        kb = ((key_bytes[kp] + 0x17) >> 1) & 0xFF
        kn1 = k & 7
        kn2 = k & 1
        a = (kn1 + kb) & 0xFF
        x = ((a ^ ((kn2 - kb) & 0xFF)) & 0x0F) ^ a
        out[i] ^= x
        kp = (kp + 3) % kl
    return bytes(out)


def _pscd_checksum(data: bytes, flip: bool = False) -> int:
    s, p = 0x72345617, 0
    n = len(data)
    f = 1 if flip else 0
    i = 0
    while True:
        j = i ^ f
        if j >= n:
            break
        b = data[j]
        b = b - 256 if b >= 128 else b
        b &= 0xFFFFFFFF
        # C# masks uint shift counts to 5 bits.
        s = (((b << (p & 31)) & 0xFFFFFFFF) ^ (b + s)) & 0xFFFFFFFF
        p += 1
        i += 1
    return s


def _pscd_lzss(src: bytes, out_size: int) -> bytes:
    N, F = 4096, 18
    dic = bytearray(N + F - 1)
    for i in range(N - F):
        dic[i] = 0x20
    out = bytearray()
    ip, dp, flags, n = 0, N - F, 0, len(src)
    while len(out) < out_size:
        flags >>= 1
        if not flags & 0x100:
            if ip >= n:
                break
            flags = src[ip] | 0xFF00
            ip += 1
        if flags & 1:
            if ip >= n:
                break
            c = src[ip]
            ip += 1
            out.append(c)
            dic[dp] = c
            dp = (dp + 1) % N
        else:
            if ip + 1 >= n:
                break
            p = src[ip] | (src[ip + 1] & 0xF0) << 4
            c = (src[ip + 1] & 0x0F) + 2
            ip += 2
            for j in range(c + 1):
                b = dic[(p + j) % N]
                out.append(b)
                dic[dp] = b
                dp = (dp + 1) % N
    return bytes(out[:out_size])


def pscd_unpack(data: bytes):
    """Returns (rom_bytes, name) for a Sega Mega Drive & Genesis Classics .pak."""
    if data[:4] != b"PSCD" or struct.unpack("<I", data[4:8])[0] != 0x12538971:
        raise CodecError("not PSCD")
    img_size, comp_size, img_sum, thumb = struct.unpack("<IIII", data[8:24])
    flipped = data[24] != 0
    last_err = None
    for key in PSCD_KEYS.values():
        kn = img_sum ^ _PSCD_KCF
        blob = _pscd_crypt(data[0x2C:0x5C], kn, key)
        name = blob.split(b"\0", 1)[0]
        hdr_sum = struct.unpack("<I", data[0x5C:0x60])[0]
        if _pscd_checksum(data[:0x2C] + blob) != hdr_sum:
            last_err = "header checksum"
            continue
        rom = _pscd_lzss(_pscd_crypt(data[0x60:0x60 + comp_size], kn, key), img_size)
        if _pscd_checksum(rom, True) != img_sum:
            last_err = "image checksum"
            continue
        if flipped:
            rom = byteswap16(rom)
        return rom, name.decode("latin-1", "replace")
    raise CodecError("PSCD key/checksum mismatch (%s)" % last_err)


# ------------------------------------------ Digital Eclipse assets.pie ---
PIE_KEYS = {
    "cowabunga": 0x3F04B286, "atari": 0x2EEA4C8B, "atari-dlc1": 0x07853295,
    "atari-dlc2": 0x3AA19D18, "atari-dlc3": 0xD22D66C5, "making-karateka": 0x920DEA25,
    "garbage-pail-kids": 0xAA31713C, "jeff-minter": 0x34A4C18E,
    "blizzard-arcade": 0x93C8C18A, "mighty-morphin": 0xFA5E893B, "yu-gi-oh": 0x55D7F83B,
    "mortal-kombat-lc": 0x41D3AAA6, "golden-tee": 0x2E8D9A77, "rayman30th": 0x64DA7B23,
    "toy-story": 0x8675309A,
}
M32 = 0xFFFFFFFF


def _rol(v, r):
    return ((v << r) | (v >> (32 - r))) & M32


def _pie_word_key(word_offset_bytes: int, game_key: int) -> int:
    s = (word_offset_bytes * 0xCC9E2D51) & M32
    t1 = (_rol(s, 15) * 0x1B873593 & M32) ^ game_key
    t2 = (_rol(t1, 13) * 5 - 0x19AB949C) & M32
    t3 = (t2 ^ 0x40000) >> 16
    t4 = ((t2 ^ t3) * 0x85EBCA6B) & M32
    t5 = ((t4 ^ (t4 >> 13)) * 0xC2B2AE35) & M32
    return t5 ^ (t5 >> 16)


def pie_keystream(first_word_offset: int, nwords: int, game_key: int) -> bytes:
    """The keystream for ``nwords`` 4-byte words starting at byte offset ``first_word_offset``
    (a multiple of 4). Same function as _pie_word_key, with the arithmetic inlined."""
    out = []
    add = out.append
    for w in range(first_word_offset, first_word_offset + nwords * 4, 4):
        s = (w * 0xCC9E2D51) & M32
        t1 = ((((s << 15) | (s >> 17)) & M32) * 0x1B873593 & M32) ^ game_key
        t2 = (((((t1 << 13) | (t1 >> 19)) & M32) * 5) - 0x19AB949C) & M32
        t4 = ((t2 ^ ((t2 ^ 0x40000) >> 16)) * 0x85EBCA6B) & M32
        t5 = ((t4 ^ (t4 >> 13)) * 0xC2B2AE35) & M32
        add(t5 ^ (t5 >> 16))
    return struct.pack("<%dI" % nwords, *out)


def pie_decrypt_range(cipher: bytes, file_offset: int, game_key: int) -> bytes:
    """Decrypt bytes that start at ``file_offset`` in an assets.pie file."""
    n = len(cipher)
    if not n:
        return b""
    base = file_offset & ~3
    pre = file_offset - base
    nwords = (pre + n + 3) // 4
    ks = pie_keystream(base, nwords, game_key)[pre:pre + n]
    return (int.from_bytes(cipher, "little") ^ int.from_bytes(ks, "little")).to_bytes(n, "little")


def pie_find_key(head: bytes, keys=None) -> int:
    """Pick the key that turns the first bytes into a ZIP local header."""
    for k in (keys or PIE_KEYS.values()):
        if pie_decrypt_range(head[:4], 0, k) == b"PK\x03\x04":
            return k
    raise CodecError("no known assets.pie key matches")


# ------------------------------------------------------- conversions ---
def byteswap16(data: bytes) -> bytes:
    data = data[:len(data) & ~1]          # a trailing odd byte has no partner
    b = bytearray(data)
    b[0::2], b[1::2] = data[1::2], data[0::2]
    return bytes(b)


def wordswap32(data: bytes) -> bytes:
    """n64 little-endian -> big-endian."""
    b = bytearray(len(data))
    b[0::4], b[1::4], b[2::4], b[3::4] = data[3::4], data[2::4], data[1::4], data[0::4]
    return bytes(b)


def smd_deinterleave(data: bytes) -> bytes:
    """Super Magic Drive .smd -> raw .bin/.md."""
    body = data[512:]
    out = bytearray(len(body))
    for blk in range(0, len(body), 16384):
        chunk = body[blk:blk + 16384]
        half = len(chunk) // 2
        out[blk + 1:blk + len(chunk):2] = chunk[:half]
        out[blk:blk + len(chunk):2] = chunk[half:half * 2]
    return bytes(out)


def qd_to_fds(qd: bytes) -> bytes:
    """Famicom Disk System QuickDisk image (with block CRCs, 0x10000/side) to
    headerless .fds (65500 bytes/side). Block CRCs are dropped."""
    out = bytearray()
    for side_start in range(0, len(qd), 0x10000):
        side = qd[side_start:side_start + 0x10000]
        if not side or side[0] != 1:
            break
        res = bytearray(side[:0x38])        # block 1 (drop its CRC)
        p = 0x3A
        res += side[p:p + 2]                # block 2 (file count)
        p += 4
        while p + 0x10 <= len(side) and side[p] == 3:
            res += side[p:p + 0x10]          # block 3 header
            fsize = side[p + 0xD] | side[p + 0xE] << 8
            p += 0x12
            if p >= len(side) or side[p] != 4:
                break
            res += side[p:p + 1 + fsize]     # block 4 data
            p += 1 + fsize + 2
        res = res[:65500].ljust(65500, b"\0")
        out += res
    return bytes(out)


def fwnes_header(sides: int) -> bytes:
    return b"FDS\x1a" + bytes([sides]) + bytes(11)


# ---------------------------------------------------------------- zstd ---
# Python only gained zstd in 3.14. Otherwise use the system libzstd through
# ctypes (Homebrew, MacPorts or Linux), and as a last resort the zstd tool.
_zstd_impl = None


def _load_zstd():
    global _zstd_impl
    if _zstd_impl is not None:
        return _zstd_impl
    try:
        from compression import zstd as _z  # Python 3.14+

        _zstd_impl = ("py", _z)
        return _zstd_impl
    except ImportError:
        pass
    import ctypes
    import ctypes.util
    names = [ctypes.util.find_library("zstd"), "/opt/homebrew/lib/libzstd.1.dylib",
             "/usr/local/lib/libzstd.1.dylib", "/opt/local/lib/libzstd.1.dylib",
             "libzstd.so.1", "libzstd.dll"]
    for name in names:
        if not name:
            continue
        try:
            lib = ctypes.CDLL(name)
            lib.ZSTD_decompress.restype = ctypes.c_size_t
            lib.ZSTD_decompress.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t]
            lib.ZSTD_isError.restype = ctypes.c_uint
            lib.ZSTD_isError.argtypes = [ctypes.c_size_t]
            _zstd_impl = ("lib", lib)
            return _zstd_impl
        except OSError:
            continue
    from .tools import which
    tool = which("zstd")
    _zstd_impl = ("cli", tool) if tool else ("none", None)
    return _zstd_impl


def zstd_available() -> bool:
    return _load_zstd()[0] != "none"


def zstd_decompress(data: bytes, out_size: int) -> bytes:
    kind, impl = _load_zstd()
    if kind == "py":
        return impl.decompress(data)
    if kind == "lib":
        import ctypes
        out = ctypes.create_string_buffer(out_size)
        src = ctypes.create_string_buffer(bytes(data), len(data))
        n = impl.ZSTD_decompress(out, out_size, src, len(data))
        if impl.ZSTD_isError(n):
            raise CodecError("zstd: corrupt data")
        return out.raw[:n]
    if kind == "cli":
        import subprocess
        r = subprocess.run([impl, "-d", "-c", "-q"], input=data, capture_output=True)
        if r.returncode:
            raise CodecError("zstd: " + r.stderr.decode(errors="replace").strip())
        return r.stdout
    raise CodecError("zstd is needed for this file: install it with 'brew install zstd'")


def sadx_decompress(data: bytes, limit: int = 64 << 20) -> bytes:
    """"compress v1.0" files in Sonic Adventure DX (PC): LZSS with a 4 KB
    window, every byte XORed with the one at offset 15."""
    if data[:13] != b"compress v1.0" or len(data) < 20:
        raise CodecError("not compress v1.0")
    size = struct.unpack("<I", data[16:20])[0]
    if size > limit:
        raise CodecError("too big")
    src = data[20:].translate(bytes(i ^ data[15] for i in range(256)))
    win, r, p, out = bytearray(4096), 0xFEE, 0, bytearray()
    try:
        while len(out) < size:
            flags = src[p]
            p += 1
            for bit in range(8):
                if len(out) >= size:
                    break
                if flags >> bit & 1:
                    c = src[p]
                    p += 1
                    out.append(c)
                    win[r] = c
                    r = (r + 1) & 0xFFF
                else:
                    a, b = src[p], src[p + 1]
                    p += 2
                    pos = a | (b & 0xF0) << 4
                    for i in range((b & 0x0F) + 3):
                        c = win[(pos + i) & 0xFFF]
                        out.append(c)
                        win[r] = c
                        r = (r + 1) & 0xFFF
    except IndexError:
        raise CodecError("truncated")
    return bytes(out[:size])


def lz4_block_decompress(src: bytes, size: int) -> bytes:
    """Decode one raw LZ4 block (no frame header) to `size` bytes."""
    out = bytearray()
    p, n = 0, len(src)
    while p < n:
        token = src[p]
        p += 1
        lit = token >> 4
        if lit == 15:
            while True:
                b = src[p]
                p += 1
                lit += b
                if b != 255:
                    break
        out += src[p:p + lit]
        p += lit
        if p >= n or len(out) >= size:
            break
        off = src[p] | src[p + 1] << 8
        p += 2
        if off == 0 or off > len(out):
            raise ValueError("bad LZ4 offset")
        ml = token & 15
        if ml == 15:
            while True:
                b = src[p]
                p += 1
                ml += b
                if b != 255:
                    break
        ml += 4
        start = len(out) - off
        if ml <= off:
            out += out[start:start + ml]
        else:
            for i in range(ml):
                out.append(out[start + i])
    if len(out) != size:
        raise ValueError("LZ4 size mismatch")
    return bytes(out)


# ------------------------------------------------- Nintendo LZH8 (Wii) ---
def _lh_tree(tree: bytes, vals: list, offset_bits: int, quick: int = 10):
    """Turn a stored Huffman tree into {code: (symbol, length)} lookups."""
    mask, short, codes = (1 << offset_bits) - 1, [None] * (1 << quick), {}
    todo = [(1, 0, 0)]
    while todo:
        i, code, n = todo.pop()
        if i >= len(vals) or n > 32:
            raise ValueError("bad LZH8 tree")
        v = vals[i]
        for bit in (0, 1):
            child = (i & ~1) + (((v & mask) + 1) << 1) + bit
            c, ln = code << 1 | bit, n + 1
            if v & (2 << offset_bits >> bit):
                if child >= len(vals):
                    raise ValueError("bad LZH8 tree")
                if ln <= quick:
                    for k in range(c << (quick - ln), (c + 1) << (quick - ln)):
                        short[k] = (vals[child], ln)
                else:
                    codes[ln, c] = vals[child]
            else:
                todo.append((child, c, ln))
    return short, codes


def _lh_values(data: bytes, pos: int, width: int):
    """A tree: its size, then width-bit values. Returns (values, end)."""
    if width > 8:
        size = (int.from_bytes(data[pos:pos + 2], "little") + 1) * 4
        start = pos + 2
    else:
        size = (data[pos] + 1) * 4
        start = pos + 1
    end = pos + size
    if end > len(data):
        raise ValueError("truncated LZH8 tree")
    bits = int.from_bytes(data[start:end], "big")
    total = (end - start) * 8
    n = total // width
    return [0] + [bits >> (total - (i + 1) * width) & ((1 << width) - 1) for i in range(n)], end


def lzh8_decompress(data: bytes, limit: int = 64 << 20) -> bytes:
    """Nintendo's LZ77 + Huffman format (type 0x40), used for Virtual Console
    ROMs on Wii (files named LZH8…)."""
    if data[:1] != b"\x40":
        raise ValueError("not LZH8")
    size, pos = int.from_bytes(data[1:4], "little"), 4
    if size == 0:
        size, pos = int.from_bytes(data[4:8], "little"), 8
    if not 0 < size <= limit:
        raise ValueError("bad LZH8 size")
    v9, pos = _lh_values(data, pos, 9)
    v5, pos = _lh_values(data, pos, 5)
    s9, l9 = _lh_tree(data, v9, 7)
    s5, l5 = _lh_tree(data, v5, 3)
    out = bytearray()
    acc = have = 0
    end = len(data)
    while len(out) < size:
        while have < 80:
            if pos >= end + 16:
                raise ValueError("truncated LZH8 data")
            acc = (acc & ((1 << have) - 1)) << 64 | int.from_bytes(data[pos:pos + 8].ljust(8, b"\0"), "big")
            pos += 8
            have += 64
        hit = s9[acc >> (have - 10) & 1023]
        if hit is None:
            hit = _lh_long(l9, acc, have)
        sym, n = hit
        have -= n
        if sym < 256:
            out.append(sym)
            continue
        length = (sym & 255) + 3
        hit = s5[acc >> (have - 10) & 1023]
        if hit is None:
            hit = _lh_long(l5, acc, have)
        n5, n = hit
        have -= n
        dist = 1
        if n5:
            have -= n5 - 1
            dist = (1 << (n5 - 1) | acc >> have & ((1 << (n5 - 1)) - 1)) + 1
        if dist > len(out):
            raise ValueError("bad LZH8 reference")
        _copy(out, dist, length)
    return bytes(out[:size])


def _lh_long(codes, acc, have):
    for n in range(11, 33):
        c = acc >> (have - n) & ((1 << n) - 1)
        if (n, c) in codes:
            return codes[n, c], n
    raise ValueError("bad LZH8 code")
