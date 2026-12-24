"""Nintendo Switch packages: NSP (PFS0), XCI (HFS0), NCA and RomFS.

Requires the user's own prod.keys (header_key, key_area_key_application_XX,
titlekek_XX) and, for retail NSPs, the ticket inside the NSP or title.keys.
Base games and DLC (AddOnContent) are supported; update patches (BKTR) are
not, because collection ROMs live in the base/DLC RomFS.
"""
from __future__ import annotations

import struct
from typing import List, Optional

from .blob import Blob, TransformBlob
from . import crypto


class SwitchError(Exception):
    pass


def pfs0_entries(blob: Blob, magic=b"PFS0", entry_size=0x18):
    h = blob.read(0, 16)
    if h[:4] != magic:
        return []
    n, strsz = struct.unpack("<II", h[4:12])
    if n > 100000:
        return []
    ents = blob.read(16, n * entry_size)
    strtab = blob.read(16 + n * entry_size, strsz)
    data_start = 16 + n * entry_size + strsz
    out = []
    for i in range(n):
        off, size, noff = struct.unpack("<QQI", ents[i * entry_size:i * entry_size + 20])
        e = strtab.find(b"\0", noff)
        name = strtab[noff:e if e >= 0 else None].decode("utf-8", "replace")
        out.append((name, data_start + off, size))
    return out


def pfs0_files(blob: Blob) -> List[Blob]:
    return [blob.slice(o, s, n) for n, o, s in pfs0_entries(blob)
            if o + s <= blob.size]


def xci_files(blob: Blob) -> List[Blob]:
    if blob.read(0x100, 4) != b"HEAD":
        return []
    root_off = blob.u64le(0x130)
    root = blob.slice(root_off, blob.size - root_off, "")
    out = []
    for name, off, size in pfs0_entries(root, b"HFS0", 0x40):
        if name == "update":   # Nintendo system firmware that ships on carts; no games in it
            continue
        part = root.slice(off, size, name)
        for pn, po, ps in pfs0_entries(part, b"HFS0", 0x40):
            out.append(part.slice(po, ps, pn))
    return out


# ------------------------------------------------------------------ NCA ---
CONTENT_TYPES = {0: "Program", 1: "Meta", 2: "Control", 3: "Manual", 4: "Data", 5: "PublicData"}


def _ticket_title_keys(siblings: List[Blob]):
    keys = {}
    for b in siblings:
        if b.basename.lower().endswith(".tik") and b.size >= 0x2C0:
            t = b.read(0, 0x2C0)
            sig = struct.unpack("<I", t[:4])[0]
            sig_len = {0x10000: 0x200, 0x10001: 0x100, 0x10002: 0x3C,
                       0x10003: 0x200, 0x10004: 0x100, 0x10005: 0x3C}.get(sig, 0x100)
            pad = 0x40 - ((4 + sig_len) % 0x40) if (4 + sig_len) % 0x40 else 0
            base = 4 + sig_len + pad
            tkey = t[base + 0x40:base + 0x50]
            rights = t[base + 0x160:base + 0x170]
            keys[bytes(rights)] = bytes(tkey)
    return keys


def nca_sections(blob: Blob, keyring: crypto.Keyring, siblings: List[Blob] = ()) -> List[Blob]:
    """Return decrypted section blobs (RomFS / PFS0 regions) of an NCA."""
    if blob.size < 0xC00:
        return []
    if not crypto.available():
        raise crypto.CryptoMissing("Switch files need the 'cryptography' module")
    hk = keyring.get("header_key")
    if not hk:
        raise crypto.KeyMissing("Switch header_key (prod.keys)")
    hdr = crypto.aes_xts_decrypt_nintendo(hk, blob.read(0, 0xC00))
    if hdr[0x200:0x204] not in (b"NCA3", b"NCA2"):
        return []
    ctype = hdr[0x205]
    kaek_index = hdr[0x207]
    keygen = max(hdr[0x206], hdr[0x220])
    rev = keygen - 1 if keygen > 0 else 0
    rights = hdr[0x230:0x240]
    title_id = struct.unpack("<Q", hdr[0x210:0x218])[0]
    label = "%s %016X" % (CONTENT_TYPES.get(ctype, "NCA"), title_id)

    if any(rights):
        tk = _ticket_title_keys(siblings).get(bytes(rights)) or keyring.title_keys.get(bytes(rights))
        if tk is None:
            raise crypto.KeyMissing("title key for rights ID %s (ticket or title.keys)" % rights.hex())
        kek = keyring.get("titlekek_%02x" % rev)
        if not kek:
            raise crypto.KeyMissing("titlekek_%02x (prod.keys)" % rev)
        ctr_key = crypto.aes_ecb_decrypt(kek, tk)
    else:
        kname = "key_area_key_%s_%02x" % (("application", "ocean", "system")[min(kaek_index, 2)], rev)
        kak = keyring.get(kname)
        if not kak:
            raise crypto.KeyMissing(kname + " (prod.keys)")
        area = crypto.aes_ecb_decrypt(kak, hdr[0x300:0x340])
        ctr_key = area[0x20:0x30]

    out = []
    for i in range(4):
        start, end = struct.unpack("<II", hdr[0x240 + i * 0x10:0x248 + i * 0x10])
        if not end:
            continue
        sec_off, sec_size = start * 0x200, (end - start) * 0x200
        fsh = hdr[0x400 + i * 0x200:0x600 + i * 0x200]
        fs_type, hash_type, enc = fsh[2], fsh[3], fsh[4]
        section_ctr = fsh[0x140:0x148]
        if enc == 4:
            continue  # BKTR patch section (updates) – not supported
        if enc == 1:
            sec = blob.slice(sec_off, sec_size, "")
        elif enc == 3:
            sec = _ctr_blob(blob, sec_off, sec_size, ctr_key, section_ctr)
        else:
            continue
        hd = fsh[8:0x100]
        if fs_type == 0 and hash_type == 3 and hd[:4] == b"IVFC":
            lvl = 0x10 + 5 * 0x18
            r_off, r_size = struct.unpack("<QQ", hd[lvl:lvl + 16])
            data = sec.slice(r_off, r_size, "%s RomFS" % label)
        elif fs_type == 1 and hash_type == 2:
            p_off, p_size = struct.unpack("<QQ", hd[0x38:0x48])
            data = sec.slice(p_off, p_size, "%s ExeFS/PFS0 %d" % (label, i))
        else:
            continue
        data.parent = blob
        out.append(data)
    return out


def _ctr_blob(nca: Blob, off: int, size: int, key: bytes, section_ctr: bytes) -> Blob:
    upper = bytes(reversed(section_ctr))
    bs = 0x10000

    def block(i):
        o = i * bs
        ct = nca.read(off + o, min(bs, size - o))
        ctr = upper + ((off + o) >> 4).to_bytes(8, "big")
        return crypto.aes_ctr_decrypt(key, ctr, ct)

    return TransformBlob(size, bs, block, name="", parent=nca, cache=32)


# ---------------------------------------------------------------- RomFS ---
def romfs_files(blob: Blob) -> List[Blob]:
    h = blob.read(0, 0x50)
    if len(h) < 0x50:
        return []
    vals = struct.unpack("<10Q", h)
    hsize, _dh, _dhs, dmeta, dmeta_s, _fh, _fhs, fmeta, fmeta_s, data_off = vals
    if hsize != 0x50 or fmeta_s > 64 << 20 or dmeta_s > 64 << 20:
        return []
    dm = blob.read(dmeta, dmeta_s)
    fm = blob.read(fmeta, fmeta_s)

    def dir_path(o, depth=0):
        if o == 0 or o >= len(dm) or depth > 64:
            return ""
        parent, _sib, _cd, _cf, _hash, nl = struct.unpack("<IIIIII", dm[o:o + 24])
        name = dm[o + 24:o + 24 + nl].decode("utf-8", "replace")
        return dir_path(parent, depth + 1) + name + "/"

    out = []
    p = 0
    while p + 0x20 <= len(fm):
        parent, _sib, foff, fsize, _hash, nl = struct.unpack("<IIQQII", fm[p:p + 0x20])
        name = fm[p + 0x20:p + 0x20 + nl].decode("utf-8", "replace")
        o = data_off + foff
        if fsize and o + fsize <= blob.size:
            out.append(blob.slice(o, fsize, dir_path(parent) + name))
        p += 0x20 + ((nl + 3) & ~3)
    return out
