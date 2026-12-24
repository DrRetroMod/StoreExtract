"""Disc filesystems: GameCube (GCM/ISO and embedded TGC), Wii (encrypted
partitions, decrypted on the fly), ISO9660 (PS2/PC discs) and XDVDFS
(original Xbox / Xbox 360 game partitions)."""
from __future__ import annotations

import os
import struct
from typing import List, Optional

from .blob import Blob, TransformBlob
from . import crypto

GC_MAGIC = 0xC2339F3D
WII_MAGIC = 0x5D1C9EA3
TGC_MAGIC = 0xAE0F38A2


# ------------------------------------------------------- GameCube FST ---
def _fst_files(blob: Blob, fst_off: int, fst_size: int, shift: int = 0,
               file_base_adjust: int = 0, prefix: str = "") -> List[Blob]:
    if fst_off <= 0 or fst_size <= 12 or fst_off + fst_size > blob.size or fst_size > 64 << 20:
        return []
    fst = blob.read(fst_off, fst_size)
    total = struct.unpack(">I", fst[8:12])[0]
    if total == 0 or total * 12 > len(fst):
        return []
    strtab = fst[total * 12:]

    def name_at(o):
        e = strtab.find(b"\0", o)
        return strtab[o:e if e >= 0 else None].decode("shift_jis", "replace")

    out: List[Blob] = []
    dir_stack = [(total, "")]
    for i in range(1, total):
        while dir_stack and i >= dir_stack[-1][0]:
            dir_stack.pop()
        word, a, b = struct.unpack(">III", fst[i * 12:i * 12 + 12])
        is_dir = word >> 24
        name = name_at(word & 0xFFFFFF)
        path = (dir_stack[-1][1] if dir_stack else "") + name
        if is_dir:
            dir_stack.append((b, path + "/"))
            continue
        off = (a << shift) + file_base_adjust
        if b and 0 <= off and off + b <= blob.size:
            out.append(blob.slice(off, b, prefix + path))
    return out


def _gc_system_files(blob: Blob, prefix: str = "", shift: int = 0) -> List[Blob]:
    out = []
    dol = blob.u32be(0x420) << shift
    if 0 < dol < blob.size:
        # DOL size: max(section offset + size) over 18 sections
        h = blob.read(dol, 0x100)
        if len(h) == 0x100:
            offs = struct.unpack(">18I", h[:72])
            sizes = struct.unpack(">18I", h[0x90:0x90 + 72])
            end = max([o + s for o, s in zip(offs, sizes) if o] or [0x100])
            out.append(blob.slice(dol, end, prefix + "sys/main.dol"))
    return out


def gcm_files(blob: Blob) -> List[Blob]:
    if blob.size < 0x440 or blob.u32be(0x1C) != GC_MAGIC:
        return []
    files = _fst_files(blob, blob.u32be(0x424), blob.u32be(0x428))
    return _gc_system_files(blob) + files


def tgc_files(blob: Blob) -> List[Blob]:
    """TGC: a GameCube disc embedded in a file (used by the Zelda/OoT discs)."""
    if blob.size < 0x40 or blob.u32be(0) != TGC_MAGIC:
        return []
    h = struct.unpack(">14I", blob.read(0, 56))
    hdr_size, fst_real, fst_size = h[2], h[4], h[5]
    dol_real, dol_size = h[7], h[8]
    file_area_real, file_area_virtual = h[9], h[13]
    adjust = file_area_real - file_area_virtual
    out = []
    if 0 < dol_real < blob.size and dol_size:
        out.append(blob.slice(dol_real, dol_size, "sys/main.dol"))
    files = _fst_files(blob, fst_real, fst_size, 0, adjust)
    if not files:  # some TGCs store real offsets in the FST
        files = _fst_files(blob, fst_real, fst_size, 0, 0)
    return out + files


# ---------------------------------------------------------------- Wii ---
def wii_partitions(blob: Blob, common_keys: List[bytes]) -> List[Blob]:
    """Decrypt every partition of a Wii disc image (all four groups) and
    return each partition's files plus its main.dol."""
    if blob.size < 0x50000 or blob.u32be(0x18) != WII_MAGIC:
        return []
    if not crypto.available():
        raise crypto.CryptoMissing("Wii discs need the 'cryptography' module")
    if not common_keys:
        raise crypto.KeyMissing("Wii common key (add a keys file or Wii/Wii U otp.bin)")
    out: List[Blob] = []
    for g in range(4):
        count, table = struct.unpack(">II", blob.read(0x40000 + g * 8, 8))
        table <<= 2
        for i in range(min(count, 64)):
            poff, ptype = struct.unpack(">II", blob.read(table + i * 8, 8))
            poff <<= 2
            part = _wii_partition(blob, poff, common_keys, "partition %d.%d" % (g, i))
            if part is None:
                continue
            gid = part.read(0, 6).decode("ascii", "replace")
            label = {0: "DATA", 1: "UPDATE", 2: "CHANNEL"}.get(ptype, "P-" + gid[:4])
            prefix = label + "/"
            part.name = "%s (%s)" % (label, gid)
            files = _fst_files(part, part.u32be(0x424) << 2, part.u32be(0x428) << 2, shift=2)
            out.extend(_gc_system_files(part, "", shift=2))
            out.extend(files)
    return out


def _wii_partition(blob: Blob, poff: int, common_keys, name) -> Optional[Blob]:
    tik = blob.read(poff, 0x2C0)
    if len(tik) < 0x2C0:
        return None
    enc_key = tik[0x1BF:0x1CF]
    iv = tik[0x1DC:0x1E4] + bytes(8)
    key_index = tik[0x1F1]
    data_off = poff + (struct.unpack(">I", tik[0x2B8:0x2BC])[0] << 2)
    data_size = struct.unpack(">I", tik[0x2BC:0x2C0])[0] << 2
    keys = list(common_keys)
    if key_index < len(keys):
        keys.insert(0, keys.pop(key_index))
    for ck in keys:
        title_key = crypto.aes_cbc_decrypt(ck, iv, enc_key)
        first = blob.read(data_off, 0x8000)
        if len(first) < 0x8000:
            return None
        plain = crypto.aes_cbc_decrypt(title_key, first[0x3D0:0x3E0], first[0x400:])
        if struct.unpack(">I", plain[0x18:0x1C])[0] == WII_MAGIC:
            clusters = data_size // 0x8000

            def block(i, tk=title_key, base=data_off):
                c = blob.read(base + i * 0x8000, 0x8000)
                if len(c) < 0x8000:
                    return bytes(0x7C00)
                return crypto.aes_cbc_decrypt(tk, c[0x3D0:0x3E0], c[0x400:])

            return TransformBlob(clusters * 0x7C00, 0x7C00, block, name=name, parent=blob)
    return None


# ------------------------------------------------------------ ISO9660 ---
def iso9660_files(blob: Blob) -> List[Blob]:
    pvd = blob.read(0x8000, 0x800)
    if len(pvd) < 0x800 or pvd[1:6] != b"CD001":
        return []
    # Some images are raw 2352-byte sector dumps; only 2048-byte images here.
    root = pvd[156:156 + 34]
    out: List[Blob] = []
    seen = set()

    def walk(extent, size, path, depth):
        if depth > 16 or (extent, size) in seen:
            return
        seen.add((extent, size))
        data = blob.read(extent * 2048, min(size, 16 << 20))
        p = 0
        while p < len(data):
            ln = data[p]
            if ln == 0:
                p = (p // 2048 + 1) * 2048
                continue
            rec = data[p:p + ln]
            p += ln
            if len(rec) < 34:
                break
            ext = struct.unpack("<I", rec[2:6])[0]
            sz = struct.unpack("<I", rec[10:14])[0]
            flags = rec[25]
            nl = rec[32]
            name = rec[33:33 + nl]
            if name in (b"\0", b"\1"):
                continue
            nm = name.decode("latin-1", "replace").split(";")[0]
            if flags & 2:
                walk(ext, sz, path + nm + "/", depth + 1)
            elif sz and ext * 2048 + sz <= blob.size:
                out.append(blob.slice(ext * 2048, sz, path + nm))

    walk(struct.unpack("<I", root[2:6])[0], struct.unpack("<I", root[10:14])[0], "", 0)
    return out


# ------------------------------------------------------------ raw CD ---
CD_SYNC = b"\x00" + b"\xff" * 10 + b"\x00"


class RawCdBlob(Blob):
    """The 2048-byte user data of a raw (2352-byte sector) CD image."""

    def __init__(self, raw: Blob):
        self.parent, self.raw = raw, raw
        self.name = os.path.splitext(raw.basename)[0] + " [2048].iso"
        self.size = raw.size // 2352 * 2048

    def read(self, off=0, n=None):
        if n is None:
            n = self.size - off
        n = max(0, min(n, self.size - off))
        if n == 0:
            return b""
        first, last = off // 2048, (off + n - 1) // 2048
        raw = self.raw.read(first * 2352, (last - first + 1) * 2352)
        buf = bytearray()
        for i in range(0, len(raw), 2352):
            s = raw[i:i + 2352]
            buf += s[24:2072] if s[15] == 2 else s[16:2064]
        st = off - first * 2048
        return bytes(buf[st:st + n])


# ------------------------------------------------------------- XDVDFS ---
XDVD_MAGIC = b"MICROSOFT*XBOX*MEDIA"
XDVD_OFFSETS = (0, 0x18300000, 0xFD90000, 0x2080000)


def xdvdfs_files(blob: Blob) -> List[Blob]:
    base = None
    for o in XDVD_OFFSETS:
        if blob.read(o + 0x10000, 20) == XDVD_MAGIC:
            base = o
            break
    if base is None:
        return []
    hdr = blob.read(base + 0x10000, 0x20)
    root_sector, root_size = struct.unpack("<II", hdr[20:28])
    out: List[Blob] = []

    def walk(sector, size, path, depth):
        if depth > 32 or size == 0:
            return
        d = blob.read(base + sector * 2048, min(size, 8 << 20))
        stack = [0]
        visited = set()
        while stack:
            off = stack.pop()
            if off in visited or off + 14 > len(d):
                continue
            visited.add(off)
            left, right, start, fsize, attr, nl = struct.unpack("<HHIIBB", d[off:off + 14])
            if left == 0xFFFF:
                continue
            name = d[off + 14:off + 14 + nl].decode("latin-1", "replace")
            if left:
                stack.append(left * 4)
            if right:
                stack.append(right * 4)
            if attr & 0x10:
                walk(start, fsize, path + name + "/", depth + 1)
            elif fsize:
                o = base + start * 2048
                if o + fsize <= blob.size:
                    out.append(blob.slice(o, fsize, path + name))

    walk(root_sector, root_size, "", 0)
    return out


# ------------------------------------------------- CISO (Dolphin/USB Loader) ---
CISO_MAP = 0x8000 - 8


def ciso_image(blob: Blob) -> Optional[Blob]:
    """Compact ISO: 'CISO', u32 LE block size, then a one-byte-per-block map.
    Present blocks are stored in order from 0x8000; absent ones read as zeros."""
    if blob.size < 0x8000 or blob.read(0, 4) != b"CISO":
        return None
    bs = blob.u32le(4)
    if bs == 0 or bs & (bs - 1) or bs > 64 << 20:
        return None
    m = blob.read(8, CISO_MAP)
    where, stored = {}, 0
    last = -1
    for i, used in enumerate(m):
        if used:
            where[i] = 0x8000 + stored * bs
            stored += 1
            last = i
    if last < 0:
        return None

    name = (blob.name or "disc").rsplit(".", 1)[0] + " [ciso].iso"
    return CisoBlob(blob, bs, where, (last + 1) * bs, name)


class CisoBlob(Blob):
    """Direct offset mapping onto the .ciso file: reads copy only the bytes
    asked for (no whole-block decoding), so scattered small reads stay cheap."""

    def __init__(self, parent: Blob, bs: int, where: dict, size: int, name: str):
        self.parent, self.bs, self.where, self.size, self.name = parent, bs, where, size, name

    def read(self, off=0, n=None):
        if n is None:
            n = self.size - off
        n = max(0, min(n, self.size - off))
        parts = []
        while n > 0:
            blk, inner = divmod(off, self.bs)
            take = min(n, self.bs - inner)
            src = self.where.get(blk)
            if src is None:
                parts.append(bytes(take))
            else:
                d = self.parent.read(src + inner, take)
                parts.append(d + bytes(take - len(d)))
            off += take
            n -= take
        return parts[0] if len(parts) == 1 else b"".join(parts)



# ------------------------------------------------------- RVZ (Dolphin) ---
RVZ_MAGIC = b"RVZ\x01"


class RvzError(Exception):
    pass


def _rvz_decompressor(ctype: int, props: bytes):
    """Return fn(data, out_size) for one RVZ compression method."""
    import bz2
    import lzma
    from . import codecs
    if ctype == 0:
        return lambda d, n: d
    if ctype == 2:
        return lambda d, n: bz2.decompress(d)
    if ctype in (3, 4):
        fid = lzma.FILTER_LZMA1 if ctype == 3 else lzma.FILTER_LZMA2
        filt = lzma._decode_filter_properties(fid, props)

        def lz(d, n):
            return lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[filt]).decompress(d, max_length=n)
        return lz
    if ctype == 5:
        return codecs.zstd_decompress
    raise RvzError("RVZ compression type %d is not supported" % ctype)


class RvzBlob(Blob):
    """A GameCube disc stored as Dolphin RVZ, read without converting it.

    The disc is split into groups (usually 128 KiB), each stored raw,
    compressed, or "packed" (filler left out). Only the groups a read touches
    are decoded. Filler is returned as zeros: no game file lives there."""

    def __init__(self, parent: Blob, name: str):
        self.parent, self.name = parent, name
        h1 = parent.read(0, 0x48)
        if h1[:4] != RVZ_MAGIC:
            raise RvzError("not RVZ")
        h2_size = struct.unpack(">I", h1[12:16])[0]
        self.size = struct.unpack(">Q", h1[0x24:0x2C])[0]
        h2 = parent.read(0x48, h2_size)
        disc_type, ctype, _lvl, self.chunk = struct.unpack(">IIiI", h2[:16])
        self.disc_header = h2[16:0x90]
        n_parts = struct.unpack(">I", h2[0x90:0x94])[0]
        n_raw, raw_off, raw_size = struct.unpack(">IQI", h2[0xB4:0xC4])
        n_grp, grp_off, grp_size = struct.unpack(">IQI", h2[0xC4:0xD4])
        props = h2[0xD5:0xD5 + h2[0xD4]]
        if disc_type not in (1, 2):
            raise RvzError("unknown RVZ disc type %d" % disc_type)
        self.wii = disc_type == 2
        self.decomp = _rvz_decompressor(ctype, props)
        self.compressed_type = ctype
        n_parts, part_size, part_off = struct.unpack(">IIQ", h2[0x90:0xA0])
        pt = parent.read(part_off, n_parts * part_size)
        if ctype > 1 and n_parts:
            pt = self.decomp(pt, n_parts * part_size) if len(pt) != n_parts * part_size else pt
        # Wii partitions: [(first_sector, n_sectors, group_index, n_groups) x2]
        self.partitions = []
        for i in range(n_parts):
            e = pt[i * part_size:(i + 1) * part_size]
            self.partitions.append([struct.unpack(">IIII", e[16 + k * 16:32 + k * 16]) for k in range(2)])
        raw = self.decomp(parent.read(raw_off, raw_size), n_raw * 24)
        grp = self.decomp(parent.read(grp_off, grp_size), n_grp * 12)
        self.raw = []                      # (disc_start, disc_end, first_group)
        for i in range(n_raw):
            off, size, g0, _ng = struct.unpack(">QQII", raw[i * 24:i * 24 + 24])
            skipped = off % 0x8000
            self.raw.append((off - skipped, off + size, g0))
        self.groups = [struct.unpack(">III", grp[i * 12:i * 12 + 12]) for i in range(n_grp)]
        self._cache, self._order = {}, []

    def _group(self, gi: int, length: int, wii: bool = False) -> bytes:
        key = (gi, wii)
        g = self._cache.get(key)
        if g is not None:
            return g
        off4, size, packed = self.groups[gi]
        compressed, size = bool(size & 0x80000000), size & 0x7FFFFFFF
        if size == 0:
            g = bytes(length)
        else:
            d = self.parent.read(off4 << 2, size)
            if compressed:
                d = self.decomp(d, (packed or length) + 0x10000)
            if wii:
                # Partition groups start with hash exception lists, which we
                # don't need: the hashes aren't part of the files.
                p = 0
                for _ in range(max(1, self.chunk // 0x200000)):
                    p += 2 + 22 * struct.unpack(">H", d[p:p + 2])[0]
                if not compressed:
                    p += (-p) % 4
                d = d[p:]
            g = self._unpack(d, length) if packed else d
        g = g[:length].ljust(length, b"\0")
        self._cache[key] = g
        self._order.append(key)
        if len(self._order) > 16:
            self._cache.pop(self._order.pop(0), None)
        return g

    @staticmethod
    def _unpack(d: bytes, length: int) -> bytes:
        out, p = bytearray(), 0
        while p + 4 <= len(d) and len(out) < length:
            n = struct.unpack(">I", d[p:p + 4])[0]
            p += 4
            if n & 0x80000000:               # filler: skip the 68-byte seed
                out += bytes(n & 0x7FFFFFFF)
                p += 68
            else:
                out += d[p:p + n]
                p += n
        return bytes(out)

    def read(self, off=0, n=None):
        if n is None:
            n = self.size - off
        n = max(0, min(n, self.size - off))
        out = bytearray()
        start = off
        while n > 0:
            if off < 0x80:
                take = min(n, 0x80 - off)
                out += self.disc_header[off:off + take]
            else:
                ent = next((r for r in self.raw if r[0] <= off < r[1]), None)
                if ent is None:                      # not stored: zeros
                    nxt = min([r[0] for r in self.raw if r[0] > off] or [self.size])
                    take = min(n, nxt - off)
                    out += bytes(take)
                else:
                    base, end, g0 = ent
                    k, inner = divmod(off - base, self.chunk)
                    glen = min(self.chunk, end - (base + k * self.chunk))
                    take = min(n, glen - inner)
                    out += self._group(g0 + k, glen)[inner:inner + take]
            off += take
            n -= take
        return bytes(out)


class RvzWiiPartition(Blob):
    """A Wii partition's decrypted data (0x7C00 bytes per 0x8000 sector),
    straight from an RVZ: RVZ stores it decrypted with the hashes removed,
    so no keys are needed. Same layout as _wii_partition() gives."""

    def __init__(self, rvz: "RvzBlob", entries, name: str):
        self.parent, self.rvz, self.name = rvz, rvz, name
        self.spc = max(1, rvz.chunk // 0x8000)          # sectors per group
        base = entries[0][0]
        self.ranges = []                                 # (start, end, group0)
        for first, n, g0, ng in entries:
            if n:
                start = (first - base) * 0x7C00
                self.ranges.append((start, start + n * 0x7C00, g0))
        self.size = max((r[1] for r in self.ranges), default=0)

    def read(self, off=0, n=None):
        if n is None:
            n = self.size - off
        n = max(0, min(n, self.size - off))
        out = bytearray()
        glen_full = self.spc * 0x7C00
        while n > 0:
            ent = next((r for r in self.ranges if r[0] <= off < r[1]), None)
            if ent is None:
                nxt = min([r[0] for r in self.ranges if r[0] > off] or [self.size])
                take = min(n, nxt - off)
                out += bytes(take)
            else:
                start, end, g0 = ent
                k, inner = divmod(off - start, glen_full)
                glen = min(glen_full, end - (start + k * glen_full))
                take = min(n, glen - inner)
                out += self.rvz._group(g0 + k, glen, wii=True)[inner:inner + take]
            off += take
            n -= take
        return bytes(out)


def rvz_wii_partitions(rvz: "RvzBlob") -> List[Blob]:
    """Files of every partition of a Wii RVZ, labelled like wii_partitions()."""
    types = {}
    for g in range(4):
        count, table = struct.unpack(">II", rvz.read(0x40000 + g * 8, 8))
        for i in range(min(count, 64)):
            poff, ptype = struct.unpack(">II", rvz.read((table << 2) + i * 8, 8))
            types[poff << 2] = ptype
    out: List[Blob] = []
    for idx, entries in enumerate(rvz.partitions):
        part = RvzWiiPartition(rvz, entries, "partition %d" % idx)
        if not part.size or part.u32be(0x18) != WII_MAGIC:
            continue
        gid = part.read(0, 6).decode("ascii", "replace")
        # match the partition table entry whose data starts just before ours
        start = entries[0][0] * 0x8000
        ptype = next((t for po, t in sorted(types.items(), reverse=True) if po < start), 0)
        label = {0: "DATA", 1: "UPDATE", 2: "CHANNEL"}.get(ptype, "P-" + gid[:4])
        part.name = "%s (%s)" % (label, gid)
        out.extend(_gc_system_files(part, "", shift=2))
        out.extend(_fst_files(part, part.u32be(0x424) << 2, part.u32be(0x428) << 2, shift=2))
    return out


def rvz_image(blob: Blob) -> Optional[Blob]:
    if blob.size < 0x200 or blob.read(0, 4) != RVZ_MAGIC:
        return None
    name = (blob.name or "disc").rsplit(".", 1)[0] + " [rvz].iso"
    return RvzBlob(blob, name)
