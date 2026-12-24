"""Engine tests. Synthetic containers are built here so no game data is
needed; tests that use real ROMs from ~/Games are skipped when absent.

Run:  /usr/bin/python3 -m unittest discover -s tests -v
"""
import io
import hashlib
import json
import os
import plistlib
import random
import struct
import sys
import tempfile
import unittest
import zipfile
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from romextractor import app, codecs, containers, crypto, detect, modules, rework, snesaudio  # noqa: E402
from romextractor.blob import BytesBlob, FileBlob  # noqa: E402
from romextractor.db import Entry, HashDB  # noqa: E402
from romextractor.scanner import Scanner  # noqa: E402

GAMES = os.path.expanduser("~/Games")
EMERALD = os.path.join(GAMES, "Pokemon - Emerald Version (USA, Europe).gba")
Z64 = os.path.join(GAMES, "Retroid - Transfer Folder/To-RP5/baserom.us.z64")

_DB = None


def full_db():
    global _DB
    if _DB is None:
        colls = modules.load_collections(log=lambda m: None)
        _DB = app.build_database(app.DEFAULTS, colls, log=lambda m: None)
    return _DB


def zipped(data):
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("inner.dat", data)
    return z.getvalue()


def scan(data_or_path, name="input.bin", db=None, **opts):
    """Scan bytes (written to a temp file) or a path; return result rows."""
    sc = Scanner(db or HashDB(), crypto.Keyring(), dict({"unverified": True}, **opts), log=lambda m: None)
    with tempfile.TemporaryDirectory() as d:
        if isinstance(data_or_path, (bytes, bytearray)):
            p = os.path.join(d, name)
            with open(p, "wb") as f:
                f.write(data_or_path)
        else:
            p = data_or_path
        sc.scan_paths([p])
        return sc.write(os.path.join(d, "out"), dry_run=True)["results"]


def m2_pack(data, name, seed="25G/xpvTbsb+6"):
    """An M2 "*.m" file: mdf header, zlib, XOR key from the seed + file name."""
    from romextractor import marchive
    key = marchive._key(seed, name, 64)
    z = zlib.compress(data)
    return b"mdf\0" + struct.pack("<I", len(data)) + bytes(a ^ key[i % 64] for i, a in enumerate(z))


def psb_archive(file_info):
    """A minimal PSB v3 document {"id": "archive", "version": 1, "file_info": {...}}."""
    names = ["file_info", "id", "version"] + sorted(file_info)
    vals, tree, nodes = {0: 1}, {0: 0}, {(): 0}
    tails = []
    nxt = [1]

    def node_for(prefix):
        if prefix not in nodes:
            parent = node_for(prefix[:-1])
            idx = vals[parent] + prefix[-1]
            nodes[prefix], tree[idx] = idx, parent
            nxt[0] += 300
            vals[idx] = nxt[0]
        return nodes[prefix]
    for n in names:
        b = tuple(n.encode())
        last = node_for(b)
        term = vals[last]                      # terminating "\0" child
        tree[term] = last
        vals[term] = len(tails)
        tails.append(term)
    size = max(max(tree), max(vals)) + 1

    def uarr(xs):
        return bytes([16]) + struct.pack("<I", len(xs)) + bytes([16]) + b"".join(struct.pack("<I", x) for x in xs)
    strings = ["archive"]

    def val(v):
        if isinstance(v, str):
            return bytes([21, strings.index(v)])
        if isinstance(v, int):
            return bytes([8]) + struct.pack("<i", v)
        if isinstance(v, list):
            parts = [val(x) for x in v]
            offs = [sum(len(q) for q in parts[:i]) for i in range(len(parts))]
            return bytes([32]) + uarr(offs) + b"".join(parts)
        keys = sorted(v)
        parts = [val(v[k]) for k in keys]
        offs = [sum(len(q) for q in parts[:i]) for i in range(len(parts))]
        return bytes([33]) + uarr([names.index(k) for k in keys]) + uarr(offs) + b"".join(parts)
    root = val({"id": "archive", "version": 1, "file_info": file_info})
    keys = uarr([vals.get(i, 0) for i in range(size)]) + uarr([tree.get(i, 0) for i in range(size)]) + uarr(tails)
    sblob = b"archive\0"
    soffs = uarr([0])
    hdr_len = 8 + 36
    keys_off = hdr_len
    str_offs_off = keys_off + len(keys)
    str_blob = str_offs_off + len(soffs)
    root_off = str_blob + len(sblob)
    hdr = b"PSB\0" + struct.pack("<HH", 3, 0) + struct.pack("<9I", keys_off, keys_off, str_offs_off, str_blob,
                                                               root_off, root_off, root_off, root_off, 0)
    return hdr + keys + soffs + sblob + root


def nds(files):
    """A minimal DS cartridge with a flat NitroFS."""
    from romextractor import containers
    hdr = bytearray(0x200)
    hdr[:12] = b"TESTCART\0\0\0\0"
    fnt = bytearray(struct.pack("<IHH", 8, 0, 1))
    for name, _ in files:
        fnt += bytes([len(name)]) + name.encode()
    fnt += b"\0"
    fnt_off = 0x200
    fat_off = fnt_off + len(fnt)
    data_off = fat_off + 8 * len(files)
    fat, blob, pos = b"", b"", data_off
    for _, d in files:
        fat += struct.pack("<II", pos, pos + len(d))
        blob += d
        pos += len(d)
    struct.pack_into("<IIII", hdr, 0x40, fnt_off, len(fnt), fat_off, len(fat))
    struct.pack_into("<H", hdr, 0x15E, containers._crc16(bytes(hdr[:0x15E])))
    return bytes(hdr) + bytes(fnt) + fat + blob


# ----------------------------------------------------------- builders ---
def fake_nes(prg_banks=2, chr_banks=1, seed=1):
    r = random.Random(seed)
    hdr = b"NES\x1a" + bytes([prg_banks, chr_banks]) + bytes(10)
    return hdr + bytes(r.getrandbits(8) for _ in range(prg_banks * 16384 + chr_banks * 8192))


def fake_gb(seed=2):
    r = random.Random(seed)
    rom = bytearray(r.getrandbits(8) for _ in range(32768))
    logo = bytes.fromhex("CEED6666CC0D000B03730083000C000D0008111F8889000EDCCC6EE6DDDDD999BBBB67636E0EECCCDDDC999FBBB9333E")
    rom[0x104:0x134] = logo
    rom[0x134:0x143] = b"TESTGAME".ljust(15, b"\0")
    rom[0x147] = 0
    rom[0x148] = 0
    chk = 0
    for b in rom[0x134:0x14D]:
        chk = (chk - b - 1) & 0xFF
    rom[0x14D] = chk
    return bytes(rom)


def yaz0_literal(data):
    out = bytearray(b"Yaz0" + struct.pack(">I", len(data)) + bytes(8))
    for i in range(0, len(data), 8):
        out.append(0xFF)
        out += data[i:i + 8]
    return bytes(out)


def prs_literal(data):
    out, bits, nbits, cmd_pos, payload = bytearray(), 0, 0, 0, bytearray()
    groups = []
    # emit 1-bits for literals, then the end marker 0,1 + word 0
    seq = [(1, bytes([b])) for b in data] + [(0, b""), (1, b"\0\0")]
    for bit, extra in seq:
        if nbits == 0:
            cmd_pos = len(out)
            out.append(0)
        out[cmd_pos] |= bit << nbits
        nbits = (nbits + 1) % 8
        out += extra
    return bytes(out)


def rarc(files):
    """Minimal RARC with one directory node."""
    names = b".\0..\0" + b"".join(n.encode() + b"\0" for n, _ in files)
    ents, data, noff = bytearray(), bytearray(), 5
    for i, (n, d) in enumerate(files):
        ents += struct.pack(">HHHHII", i, 0, 0x1100, noff, len(data), len(d)) + bytes(4)
        noff += len(n) + 1
        data += d + bytes((-len(d)) % 32)
    nodes = b"ROOT" + struct.pack(">IHHI", 0, 0, len(files), 0)
    node_off = 0x40 - 0x20
    ent_off = node_off + 0x20 + 16
    ent_off += (-ent_off) % 32
    str_off = ent_off + len(ents)
    str_off += (-str_off) % 32
    data_off = str_off + len(names)
    data_off += (-data_off) % 32
    h = bytearray(0x40)
    h[0:4] = b"RARC"
    struct.pack_into(">II", h, 4, 0x20 + data_off + len(data), 0x20)
    struct.pack_into(">I", h, 0x0C, data_off)
    struct.pack_into(">IIIIII", h, 0x20, 1, node_off, len(files), ent_off, len(names), str_off)
    body = bytearray(data_off + 0x20)
    body[0:0x40] = h
    body[0x20 + node_off:0x20 + node_off + len(nodes)] = nodes
    body[0x20 + ent_off:0x20 + ent_off + len(ents)] = ents
    body[0x20 + str_off:0x20 + str_off + len(names)] = names
    return bytes(body) + bytes(data)


def gcm(files):
    """Minimal GameCube disc image with files in the root of the FST."""
    names = b"".join(n.encode() + b"\0" for n, _ in files)
    fst_off = 0x2000
    fst_size = 12 * (len(files) + 1) + len(names)
    data_off = (fst_off + fst_size + 0x7FFF) & ~0x7FFF
    fst = bytearray(struct.pack(">III", 0x01000000, 0, len(files) + 1))
    pos, noff, blobs = data_off, 0, bytearray()
    for n, d in files:
        fst += struct.pack(">III", noff, pos, len(d))
        noff += len(n) + 1
        pad = bytes((-len(d)) % 0x8000)
        blobs += d + pad
        pos += len(d) + len(pad)
    fst += names
    img = bytearray(data_off)
    img[0:6] = b"GAFE01"
    struct.pack_into(">I", img, 0x1C, 0xC2339F3D)
    struct.pack_into(">III", img, 0x420, 0, fst_off, fst_size)
    img[fst_off:fst_off + len(fst)] = fst
    return bytes(img) + bytes(blobs)


# -------------------------------------------------------------- tests ---
class Codecs(unittest.TestCase):
    def test_yaz0(self):
        d = bytes(range(256)) * 9 + b"tail"
        self.assertEqual(codecs.yaz0_decompress(yaz0_literal(d)), d)

    def test_prs(self):
        d = b"Sonic the Hedgehog Game Gear ROM" * 5
        self.assertEqual(codecs.prs_decompress(prs_literal(d)), d)

    def test_pie_roundtrip(self):
        key = codecs.PIE_KEYS[next(iter(codecs.PIE_KEYS))]
        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_STORED) as z:
            z.writestr("roms/test.nes", fake_nes())
        plain = zbuf.getvalue()
        enc = codecs.pie_decrypt_range(plain, 0, key)      # XOR stream: same op
        self.assertEqual(codecs.pie_find_key(enc[:4]), key)
        self.assertEqual(codecs.pie_decrypt_range(enc[1000:2000], 1000, key), plain[1000:2000])

    def test_smc_dat(self):
        plain = bytearray(random.Random(5).getrandbits(8) for _ in range(5000))
        shuffled = bytearray(plain)
        size, se, k = len(shuffled), 156, 0
        while k < size:
            if k + se >= size:
                se = size - k - 1
            j = 0
            while j * 3 < se:
                shuffled[k + j], shuffled[k + se - j] = shuffled[k + se - j], shuffled[k + j]
                j += 1
            k += 157
        lz = bytearray()
        for i in range(0, len(shuffled), 8):
            lz.append(0xFF)
            lz += shuffled[i:i + 8]
        buf = bytearray(struct.pack("<I", len(lz) + 4)) + lz
        for j in range(4, len(buf)):
            buf[j] ^= 0x54
        swapend = 0x702
        i = 0
        while 3 * i < swapend:
            buf[i], buf[swapend - i] = buf[swapend - i], buf[i]
            i += 1
        self.assertEqual(codecs.smc_dat_decompress(bytes(buf)), bytes(plain))

    def test_qd_to_fds(self):
        side = bytearray(0x10000)
        side[0:0x38] = b"\x01*NINTENDO-HVC*" + bytes(0x38 - 15)
        p = 0x3A
        side[p:p + 2] = b"\x02\x01"
        p += 4
        hdr = bytearray(16)
        hdr[0] = 3
        hdr[0xD:0xF] = struct.pack("<H", 4)
        side[p:p + 16] = hdr
        p += 18
        side[p:p + 5] = b"\x04ABCD"
        fds = codecs.qd_to_fds(bytes(side))
        self.assertEqual(len(fds), 65500)
        self.assertEqual(fds[0x38:0x3A], b"\x02\x01")
        self.assertEqual(fds[0x3A], 3)
        self.assertEqual(fds[0x4A:0x4F], b"\x04ABCD")


class Detection(unittest.TestCase):
    def test_nes_inside_noise(self):
        rom = fake_nes()
        blob = os.urandom(12345) + rom + os.urandom(999)
        rows = scan(blob, "savestate.p2s")
        self.assertTrue(any(r["system"] == "nes" and r["size"] == len(rom) for r in rows), rows)

    def test_gb_inside_noise(self):
        rom = fake_gb()
        rows = scan(os.urandom(4096) + rom + os.urandom(100), "memory.dmp")
        self.assertTrue(any(r["system"] in ("gb", "gbc") for r in rows), rows)

    def test_gcm_rarc_yaz0_nes(self):
        """Animal Crossing layout: disc -> famicom.arc (RARC) -> Yaz0 -> NES."""
        rom = fake_nes(seed=9)
        arc = rarc([("game01.szs", yaz0_literal(rom))])
        disc = gcm([("famicom.arc", arc), ("opening.bnr", os.urandom(6000))])
        rows = scan(disc, "Animal Crossing.iso")
        self.assertTrue(any(r["system"] == "nes" and r["size"] == len(rom) for r in rows), rows)
        self.assertIn("famicom.arc", rows[0]["sources"][0])

    def test_ciso_gamecube(self):
        """Compact ISO: only used blocks stored, unused ones read as zeros."""
        rom = fake_nes(seed=11)
        disc = gcm([("pad.bin", bytes(0x30000)), ("game.nes", rom)])
        bs = 0x8000
        disc += bytes((-len(disc)) % bs)
        blocks = [disc[i:i + bs] for i in range(0, len(disc), bs)]
        used = [any(b) for b in blocks]
        hdr = b"CISO" + struct.pack("<I", bs) + bytes(used) + bytes(0x8000 - 8 - len(used))
        ciso = hdr + b"".join(b for b, u in zip(blocks, used) if u)
        self.assertLess(len(ciso), len(disc) + 0x8000)
        rows = scan(ciso, "game.ciso")
        self.assertTrue(any(r["system"] == "nes" and r["size"] == len(rom) for r in rows), rows)

    def test_rvz_gamecube(self):
        """Dolphin RVZ: raw, packed (filler left out) and empty groups."""
        rom = fake_nes(seed=12)
        disc = bytearray(gcm([("game.nes", rom)]))
        chunk = 0x8000
        disc += bytes((-len(disc)) % chunk) + bytes(chunk)          # a trailing all-zero group
        groups, data = [], bytearray()
        base = 0x48 + 0xDC
        for i in range(0, len(disc), chunk):
            g = bytes(disc[i:i + chunk])
            if not any(g):
                groups.append((0, 0, 0))
                continue
            if i == 0:   # packed: real bytes up to 0x2400, then filler (zeros here)
                packed = struct.pack(">I", 0x2400) + g[:0x2400]
                packed += struct.pack(">I", 0x80000000 | (chunk - 0x2400)) + bytes(68)
                assert not any(g[0x2400:])
                body, psize = packed, len(packed)
            else:
                body, psize = g, 0
            off = base + len(data)
            data += body + bytes((-len(body)) % 4)
            groups.append((off >> 2, len(body), psize))
        raw_tab = struct.pack(">QQII", 0x80, len(disc) - 0x80, 0, len(groups))
        grp_tab = b"".join(struct.pack(">III", *g) for g in groups)
        tables_off = base + len(data)
        h2 = bytearray(0xDC)
        struct.pack_into(">IIiI", h2, 0, 1, 0, 0, chunk)
        h2[16:0x90] = disc[:0x80]
        struct.pack_into(">IQI", h2, 0xB4, 1, tables_off, len(raw_tab))
        struct.pack_into(">IQI", h2, 0xC4, len(groups), tables_off + len(raw_tab), len(grp_tab))
        h1 = bytearray(0x48)
        h1[0:4] = b"RVZ\x01"
        struct.pack_into(">III", h1, 4, 0x01000000, 0x00030000, len(h2))
        struct.pack_into(">QQ", h1, 0x24, len(disc), 0)
        rvz = bytes(h1) + bytes(h2) + bytes(data) + raw_tab + grp_tab
        from romextractor import discs
        img = discs.rvz_image(BytesBlob(rvz, "t.rvz"))
        self.assertEqual(img.read(0, len(disc)), bytes(disc))
        rows = scan(rvz, "game.rvz")
        self.assertTrue(any(r["system"] == "nes" and r["size"] == len(rom) for r in rows), rows)

    def test_sega_cpt_tables_and_roundtrip(self):
        """.CPT: Blowfish tables from pi, 4-round decrypt of 16-round-keyed data."""
        import struct
        from romextractor import sega_cpt
        p, s = sega_cpt._pi_tables()
        self.assertEqual((p[0], p[17], s[0][0], s[3][255]),
                         (0x243F6A88, 0x8979FB1B, 0xD1310BA6, 0x3AC372E6))
        key = bytes(range(16))
        bf = sega_cpt._Blowfish(key)
        plain = struct.unpack("<4I", b"PRS-test-block!!")
        # encrypt with the inverse of decrypt_words (rounds 2..n+1 forwards)
        enc = []
        for k in range(0, 4, 2):
            l, r = plain[k + 1] ^ bf.P[1], plain[k] ^ bf.P[0]
            for i in range(2, bf.n + 2):
                l, r = r, l
                r ^= bf._f(l)
                l ^= bf.P[i]
            enc += [l, r]
        blob = bytes(16) + key + bytes(32) + struct.pack("<4I", *enc) + b"xyz"
        self.assertEqual(sega_cpt.decrypt(blob), b"PRS-test-block!!xyz")

    def test_namco_fc_decoder(self):
        """Star Fox Assault's Famicom packer: prefix code over a 329-byte table."""
        import random
        from romextractor import namco_fc
        rnd = random.Random(5)
        table = bytes(rnd.randrange(256) for _ in range(256))
        want = bytes(rnd.choice(table[:73]) for _ in range(3000))
        bits = []
        for b in want:
            i = table.index(b)
            if i == 0:
                bits += [0, 0, 0]
            elif i < 9:
                bits += [0, 0, 1] + [(i - 1) >> k & 1 for k in (2, 1, 0)]
            else:
                bits += [0, 1] + [(i - 9) >> k & 1 for k in range(5, -1, -1)]
        bits += [0] * (-len(bits) % 8)
        stream = bytes(int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8))
        seed, u = 0x4C, table[::-1]
        head = bytes([(u[0] - seed) & 255] + [(u[i] - u[i - 1]) & 255 for i in range(1, 256)])
        sec = bytes(7) + head + stream + bytes(80)
        self.assertEqual(namco_fc.decode(sec, 7, len(want), seed, 0, 0), want)

    def test_gb_boot_rom_inside_bigger_file(self):
        """A known GB boot ROM inside another file is saved as BIOS; a dummy
        cartridge header next to it is not reported as a game."""
        from romextractor import bios
        boot = bytes.fromhex("31FEFFAF21FF9F32CB7C20FB") + bytes(244)
        md5 = hashlib.md5(boot).hexdigest()
        bios.KNOWN[md5] = ("test_boot.bin", "gb", "Test GB boot ROM")
        try:
            rows = scan(os.urandom(5000) + boot + os.urandom(3000), "emu.bin")
        finally:
            del bios.KNOWN[md5]
        self.assertTrue(any(r["status"] == "bios" and r["size"] == 256 for r in rows), rows)

    def test_bios_library_finds_embedded_copy(self):
        """A file from a reference BIOS folder is found inside another file."""
        import tempfile
        from romextractor import bios
        ref = os.urandom(4096)
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "Nintendo Game Boy"))
            with open(os.path.join(d, "Nintendo Game Boy", "boot.bin"), "wb") as f:
                f.write(ref)
            lib = bios.BiosLibrary.build([d], None)
            self.assertEqual(lib.count, 1)
            for shift in range(4):        # any alignment
                host = os.urandom(1000 + shift) + ref + os.urandom(777)
                hits = list(lib.search(host))
                self.assertEqual([(o, e["system"]) for o, e in hits], [(1000 + shift, "gb")])

    def test_splice_from_module(self):
        """A module's splice table cuts a headerless ROM out of an executable."""
        from romextractor.db import Entry
        prg = os.urandom(0x8000)
        rom = bytes.fromhex("4E45531A020000000000000000000000") + prg
        crc = "%08X" % (zlib.crc32(rom) & 0xFFFFFFFF)
        exe = os.urandom(0x1234) + prg + os.urandom(999)
        coll = modules.Collection({"id": "t", "splices": [{"file": "game.exe", "size": len(exe), "games": [
            {"name": "Test Game (USA)", "system": "nes", "crc": crc, "header": "4E45531A020000000000000000000000",
             "sections": [["0x1234", "0x8000"]]}]}]}, "/x/t.json")
        db = HashDB()
        db.add([Entry(int(crc, 16), len(rom), None, None, "Test Game (USA)", "Test Game (USA).nes", "nes",
                      False, "module t")], "module t")
        sc = Scanner(db, crypto.Keyring(), {"unverified": True}, log=lambda m: None, modules=[coll])
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "game.exe")
            with open(p, "wb") as fh:
                fh.write(exe)
            sc.scan_paths([p])
            rows = sc.write(os.path.join(d, "out"), dry_run=True)["results"]
        self.assertIn(("Test Game (USA)", "verified"), [(r["name"], r["status"]) for r in rows])

    def test_m2_marchive_collection(self):
        nes = fake_nes(seed=7)
        rom_m = m2_pack(nes, "contra.nes.m")
        bin_data = bytes(2048) + rom_m
        index = {"system/roms/contra.nes.m": [2048, len(rom_m)]}
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "alldata.psb.m"), "wb") as f:
                f.write(m2_pack(psb_archive(index), "alldata.psb.m"))
            with open(os.path.join(d, "alldata.bin"), "wb") as f:
                f.write(bin_data)
            rows = scan(os.path.join(d, "alldata.psb.m"))
        self.assertTrue(any(r["sha1"] == hashlib.sha1(nes).hexdigest() for r in rows), rows)

    def test_nds_nitrofs(self):
        nes = fake_nes(seed=8)
        rows = scan(nds([("readme.txt", b"hi"), ("game.nes", nes)]), "cart.nds")
        self.assertTrue(any(r["sha1"] == hashlib.sha1(nes).hexdigest() for r in rows), rows)

    def test_patched_bios_restored_mid_file(self):
        from romextractor import bios
        orig = bytes(range(256)) * 64
        patched = bytearray(orig)
        patched[0x340] ^= 0xFF
        pm = hashlib.md5(bytes(patched)).hexdigest()
        bios.PATCHED[pm] = (len(orig), [(0x340, orig[0x340])], hashlib.md5(orig).hexdigest())
        try:
            self.assertEqual(bios.restore_patched(bytes(patched)), orig)
        finally:
            del bios.PATCHED[pm]

    def test_gba_bios_inside_a_program_file(self):
        """Pokemon Box: the GBA BIOS is in the middle of main.dol, patched. It's
        found without a BIOS folder, kept as found or restored."""
        from unittest import mock
        from romextractor import bios
        rnd = random.Random(5)
        orig = bios.SIGNATURES[0][0] + bytes(rnd.getrandbits(8) for _ in range(16384 - 16))
        patched = orig[:0x340] + bytes([orig[0x340] ^ 1]) + orig[0x341:]
        md5 = lambda b: hashlib.md5(b).hexdigest()
        dol = os.urandom(0x1234) + patched + os.urandom(5000)
        with mock.patch.dict(bios.PATCHED, {md5(patched): (16384, [(0x340, orig[0x340])], md5(orig))}), \
                mock.patch.dict(bios.KNOWN, {md5(orig): ("gba_bios.bin", "gba", "Game Boy Advance BIOS")}):
            for on, want in ((False, patched), (True, orig)):
                sc = Scanner(HashDB(), crypto.Keyring(), {"fix_bios": on}, log=lambda m: None)
                sc.process(BytesBlob(dol, "main.dol"), 1)
                f, = sc.found.values()
                self.assertEqual((f.status, f.system, f.data == want), ("bios" if on else "unverified", "gba", True))
                self.assertEqual(f.folder(), os.path.join(*(["BIOS"] if on else ["_Unverified", "BIOS"]), "Nintendo - Game Boy Advance"))
                self.assertEqual(f.filename() == "gba_bios.bin", on)
                self.assertEqual(f.to_dict()["kind"], "bios")
                self.assertEqual((bool(f.originals), bool(f.fixable)), (on, not on))
                self.assertIn("Game Boy Advance BIOS", f.to_dict()["aka"] + [f.display_name()])
                coll = modules.Collection({"id": "box", "bios": ["Game Boy Advance BIOS"]}, "")
                self.assertEqual(modules.coverage(coll, [f.to_dict()])["found"], 1)
        # The signature alone isn't enough.
        sc = Scanner(HashDB(), crypto.Keyring(), {}, log=lambda m: None)
        sc.process(BytesBlob(dol, "main.dol"), 1)
        self.assertEqual(sc.found, {})

    def test_rpf_and_named_blob(self):
        nes = fake_nes(seed=9)
        ent = struct.pack("<I", len(nes)) + bytes(16) + b"game.nes".ljust(64, b"\0")
        body = ent + nes
        rpf = struct.pack("<II", 64 + len(body), 1) + bytes(56) + body
        rows = scan(rpf, "pack.rpf")
        self.assertTrue(any(r["sha1"] == hashlib.sha1(nes).hexdigest() for r in rows), rows)
        name = b"Bomberman.nes"
        wrapped = struct.pack("<I", len(name)) + name.ljust(16, b"\0") + struct.pack("<I", len(nes)) + nes
        from romextractor import containers
        b = BytesBlob(wrapped, "bomb.bin")
        self.assertTrue(containers._named_blob_probe(b, None))
        self.assertEqual(containers._named_blob_open(b, None)[0].read(0, len(nes)), nes)

    def test_unityfs_bundle(self):
        nes = fake_nes(seed=10)
        info = bytes(16) + struct.pack(">i", 1) + struct.pack(">IIH", len(nes), len(nes), 0)
        info += struct.pack(">i", 1) + struct.pack(">qqI", 0, len(nes), 4) + b"CAB-test\0"
        hdr = b"UnityFS\0" + struct.pack(">I", 6) + b"5.x.x\0" + b"2020.3.1f1\0"
        total = len(hdr) + 20 + len(info) + len(nes)
        bundle = hdr + struct.pack(">qIII", total, len(info), len(info), 0) + info + nes
        rows = scan(bundle, "rom.bundle")
        self.assertTrue(any(r["sha1"] == hashlib.sha1(nes).hexdigest() for r in rows), rows)
        self.assertEqual(codecs.lz4_block_decompress(bytes([0x44]) + b"abcd" + bytes([4, 0]), 12), b"abcd" * 3)

    def test_kvq_roundtrip(self):
        from romextractor import containers
        rom = bytearray(os.urandom(0x4000))
        rom[0x100:0x110] = b"SEGA MEGA DRIVE "
        key = containers._KVQ_KEYS[0]
        enc = bytearray(8)
        for i, v in enumerate(rom):
            enc.append((((v + 6 + 3 * i) & 0xFF) ^ key[i % len(key)] ^ 0x80))
        self.assertEqual(containers.kvq_decode(bytes(enc), key), bytes(rom))

    def test_yay0(self):
        # literal "ABC", then a back-reference copying 6 bytes from distance 3
        mask = (0b1110 << 28).to_bytes(4, "big")
        link = ((6 - 2) << 12 | (3 - 1)).to_bytes(2, "big")
        hdr = b"Yay0" + (9).to_bytes(4, "big")
        link_off, chunk_off = 16 + 4, 16 + 4 + 2
        data = hdr + link_off.to_bytes(4, "big") + chunk_off.to_bytes(4, "big") + mask + link + b"ABC"
        self.assertEqual(codecs.yay0_decompress(data), b"ABCABCABC")

    def test_release_and_versioned_coverage(self):
        from romextractor import releases
        hdr = bytearray(0x440)
        hdr[:6] = b"GAFE01"
        hdr[7] = 1
        hdr[0x1C:0x20] = (0xC2339F3D).to_bytes(4, "big")
        r = releases.from_blob(BytesBlob(bytes(hdr), "x.iso"))
        self.assertEqual((r["id"], r["region"], r["rev"]), ("GAFE01", "USA", 1))
        coll = modules.Collection({"id": "ac", "expected": ["A (Europe)"], "versions": [
            {"label": "USA", "ids": ["GAFE01"], "expected": ["A (USA)"], "tested": True}]}, "/x/ac.json")
        cov = modules.coverage(coll, [{"name": "A (USA)", "status": "verified", "sources": []}], [r])
        self.assertEqual((cov["found"], cov["total"], cov["version"]), (1, 1, "USA"))

    def test_update_version_compare(self):
        from romextractor import update
        self.assertEqual(update._ver("v0.0.10"), (0, 0, 10))
        self.assertGreater(update._ver("v0.1.0"), update._ver("v0.0.9"))
        self.assertIsNone(update._ver("nightly"))

    def test_zip_and_bplist(self):
        rom = fake_gb(seed=3)
        pl = plistlib.dumps({"$objects": [{"Aladdin.gb": rom}]}, fmt=plistlib.FMT_BINARY)
        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("Bundle/game.mbundle", pl)
        rows = scan(zbuf.getvalue(), "pack.zip")
        self.assertTrue(any(r["system"] in ("gb", "gbc") for r in rows), rows)

    def test_zlib_embedded(self):
        rom = fake_nes(seed=4)
        rows = scan(os.urandom(777) + zlib.compress(rom) + os.urandom(55), "data.bin")
        self.assertTrue(any(r["system"] == "nes" and r["size"] == len(rom) for r in rows), rows)

    def test_sega_in_text_is_not_a_rom(self):
        junk = bytearray(os.urandom(0x1000))
        junk[0x100:0x110] = b"SEGA_Togepy.brre"
        junk[0x1A0:0x1A8] = bytes(4) + (0xFFF).to_bytes(4, "big")
        junk[4:8] = b"\xff\xff\xff\xff"
        self.assertEqual([r for r in scan(bytes(junk), "x.bin") if r["system"] == "md"], [])

    def test_sonic_adventure_dx_pc_archive(self):
        rom = fake_gb(seed=9)
        packed = prs_literal(rom)
        key, body = 0x5A, bytearray()
        for i in range(0, len(packed), 8):      # LZSS, literals only
            body += b"\xff" + packed[i:i + 8]
        comp = b"compress v1.0\0\0" + bytes([key]) + len(packed).to_bytes(4, "little") + bytes(b ^ key for b in body)
        # name offset, data offset, size
        head = b"archive  V2.2".ljust(16, b"\0") + (1).to_bytes(4, "little")
        head += b"".join(n.to_bytes(4, "little") for n in (32, 48, len(comp)))
        rows = scan(head + b"GAME.PRS".ljust(16, b"\0") + comp, "SYSTEM.DAT")
        self.assertTrue(any(r["system"] in ("gb", "gbc") for r in rows), rows)
        # Copies from the window, overlapping: "ab" then 6 more bytes of it.
        enc = bytes([3]) + b"ab" + bytes([0xEE, 0xF3])
        data = b"compress v1.0\0\0\0" + (8).to_bytes(4, "little") + enc
        self.assertEqual(codecs.sadx_decompress(data), b"abababab")

    def test_prs_file(self):
        rom = fake_gb(seed=6)
        rows = scan(prs_literal(rom), "sonic.prs")
        self.assertTrue(any(r["system"] in ("gb", "gbc") for r in rows), rows)


class Modules(unittest.TestCase):
    def test_all_collections_load(self):
        colls = modules.load_collections(log=self.fail)
        ids = {c.id for c in colls}
        for want in ("animal-crossing-gc", "disney-classic-games", "colecovision-flashback",
                     "sonic-mega-collection", "pokemon-channel", "kirby-dream-collection", "bios"):
            self.assertIn(want, ids)
        self.assertNotIn("sega-mega-drive-mini", ids)

    def test_coleco_auto(self):
        modules.load_collections(log=lambda m: None)   # registers the AUTO unpacker
        auto = bytearray(os.urandom(0xB9540))
        rows = scan(bytes(auto), "AUTO")
        self.assertEqual(len(rows), 40)
        self.assertTrue(all(r["system"] == "coleco" for r in rows))

    def test_coverage(self):
        c = next(c for c in modules.load_collections() if c.id == "animal-crossing-gc")
        row = {"name": "Excitebike (Japan, USA) (En) (Animal Crossing)", "status": "verified"}
        cov = modules.coverage(c, [dict(row, sources=["Animal Crossing (USA).iso › famicom.arc"])])
        self.assertTrue(cov["active"])
        self.assertEqual(cov["found"], 1)
        # One shared title from some other input doesn't make the module show up.
        self.assertFalse(modules.coverage(c, [dict(row, sources=["x/famicom.arc"])])["active"])


class Saving(unittest.TestCase):
    """Results are saved after each input, then their memory is freed."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = t.name
        self.out = os.path.join(t.name, "out")
        self.lines = []

    def rom(self, i, name=None, size=0x20000):
        d = bytearray(os.urandom(size))
        d[4:8] = (0x200).to_bytes(4, "big")
        d[0x100:0x110] = b"SEGA MEGA DRIVE "
        d[0x150:0x180] = (b"TEST GAME %d" % i).ljust(0x30)
        d[0x1A0:0x1A4] = bytes(4)
        d[0x1A4:0x1A8] = (size - 1).to_bytes(4, "big")
        p = os.path.join(self.dir, "games", (name or "game%d.md0" % i).split(".")[0])
        os.makedirs(p, exist_ok=True)       # a game in a folder: a ROM given directly isn't copied
        with open(os.path.join(p, name or "game%d.md0" % i), "wb") as f:
            f.write(d)
        return p, bytes(d)

    def scanner(self, db=None, **opts):
        return Scanner(db or HashDB(), crypto.Keyring(), dict({"out_dir": self.out}, **opts), log=self.lines.append)

    def files(self, root=None):
        return sorted(os.path.relpath(os.path.join(r, f), root or self.out)
                      for r, _d, fs in os.walk(root or self.out) for f in fs)

    def test_saved_after_each_game(self):
        paths = [self.rom(i)[0] for i in range(3)]
        sc = self.scanner()
        seen, scan_file = [], sc._scan_file

        def spy(*a):
            scan_file(*a)
            seen.append(len(self.files()))
            self.assertTrue(all(f.data is None for f in sc.found.values()))
        sc._scan_file = spy
        sc.scan_paths(paths)
        self.assertEqual(seen, [1, 2, 3])
        rep = sc.write(self.out)
        self.assertEqual((rep["saved"], rep["inputs_done"], rep["complete"]), (3, 3, True))
        for r in rep["results"]:
            with open(r["path"], "rb") as f:
                self.assertEqual(hashlib.sha1(f.read()).hexdigest(), r["sha1"])

    def test_stop_keeps_what_was_found(self):
        paths = [self.rom(i)[0] for i in range(3)]
        sc = self.scanner()
        scan_file = sc._scan_file
        sc._scan_file = lambda *a: (scan_file(*a), sc.cancelled.set())
        sc.scan_paths(paths)
        rep = sc.write(self.out)
        self.assertEqual((rep["saved"], rep["inputs_done"], rep["inputs_total"], rep["complete"]), (1, 0, 3, False))

    def test_preview_writes_nothing(self):
        sc = self.scanner(dry_run=True)
        sc.scan_paths([self.rom(1)[0]])
        rep = sc.write(self.out, dry_run=True)
        self.assertEqual(rep["counts"]["unverified"], 1)
        self.assertTrue(rep["results"][0]["path"])
        self.assertFalse(os.path.exists(self.out))

    def test_never_replaces_a_different_file(self):
        (p1, d1), (p2, d2) = self.rom(1), self.rom(2)
        db = HashDB()
        for d in (d1, d2):
            db.add([Entry(zlib.crc32(d), len(d), None, None, "Same Name", "Same Name.md", "md", False, "No-Intro")])
        for p in (p1, p2, p1, p2):      # separate runs into one folder
            sc = self.scanner(db)
            sc.scan_paths([p])
            sc.write(self.out)
        got = [f for f in self.files() if f.endswith(".md")]
        self.assertEqual(len(got), 2)
        self.assertEqual({open(os.path.join(self.out, f), "rb").read() for f in got}, {d1, d2})

    def test_every_different_original_is_kept(self):
        rom = self.rom(1)[1][:0x18000] + b"\xff" * 0x8000
        db = HashDB()
        db.add([Entry(zlib.crc32(rom), len(rom), None, None, "Pad Test", "Pad Test.md", "md", False, "No-Intro")])
        cuts = {"clean": rom, "a": rom[:0x18000], "b": rom[:0x1C000], "b2": rom[:0x1C000]}
        paths = {}
        for n, d in cuts.items():
            paths[n] = os.path.join(self.dir, n)
            os.makedirs(paths[n])
            with open(os.path.join(paths[n], "rom.md0"), "wb") as f:
                f.write(d)
        for order in (("clean", "a", "b", "b2"), ("a", "b", "b2", "clean")):
            for live in (True, False):      # saved after each game, or all at the end
                for dry in (False, True):
                    with self.subTest(order=order, live=live, dry=dry), tempfile.TemporaryDirectory() as out:
                        opts = {"dry_run": dry, **({"out_dir": out} if live else {})}
                        sc = Scanner(db, crypto.Keyring(), opts, log=lambda m: None)
                        sc.scan_paths([paths[n] for n in order])
                        rep = sc.write(out, dry_run=dry)
                        r, = rep["results"]
                        self.assertEqual((r["status"], len(r["sources"])), ("verified", 4))
                        kept = [r["as_found"]] + r["also_as_found"]
                        self.assertEqual([len(a["sources"]) for a in kept], [1, 2])
                        self.assertTrue(all(a["changes"] and a["path"] for a in kept))
                        self.assertEqual(len({a["path"] for a in kept}), 2)
                        if dry:
                            self.assertEqual(os.listdir(out), [])
                            continue
                        self.assertEqual(rep["saved"], 1)
                        for a, want in zip(kept, (cuts["a"], cuts["b"])):
                            with open(a["path"], "rb") as f:
                                self.assertEqual(f.read(), want)
                        with open(r["path"], "rb") as f:
                            self.assertEqual(f.read(), rom)

    def test_the_scanned_rom_is_not_copied(self):
        (p, d), logged = self.rom(1), self.lines
        sc = self.scanner()
        sc.scan_paths([os.path.join(p, "game1.md0")])
        rep = sc.write(self.out)
        self.assertEqual(rep["results"], [])
        self.assertEqual(len(rep["parents"]), 1)
        self.assertTrue(any("isn't copied" in m for m in logged), logged)
        # A ROM inside something is still saved, and so is one in a folder.
        z = os.path.join(self.dir, "pack.zip")
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("inner.md0", d)
        for path in (z, p):
            sc = self.scanner()
            sc.scan_paths([path])
            self.assertEqual(len(sc.write(self.out)["results"]), 1)

    def test_one_bad_piece_keeps_the_rest(self):
        z = os.path.join(self.dir, "pack.zip")
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("bad.bin", b"x" * 64)
            f.writestr("good.md0", self.rom(1)[1])
        sc = self.scanner()
        real = sc.process

        def process(blob, depth):
            if blob.basename == "bad.bin":
                raise TypeError("boom")
            return real(blob, depth)
        sc.process = process
        sc.scan_paths([z])
        rep = sc.write(self.out)
        self.assertEqual(len(rep["results"]), 1)
        self.assertTrue(any("bad.bin" in m for m in rep["problems"]), rep["problems"])

    def test_edited_bios_with_restore_off(self):
        from unittest import mock
        from romextractor import bios
        clean = os.urandom(2048)
        edited = bytes([clean[0] ^ 1]) + clean[1:]
        md5 = lambda b: hashlib.md5(b).hexdigest()
        path = os.path.join(self.dir, "edited.bin")
        with open(path, "wb") as f:
            f.write(edited + os.urandom(512))
        with mock.patch.dict(bios.PATCHED, {md5(edited): (2048, [(0, clean[0])], md5(clean))}), \
                mock.patch.object(bios, "_PATCHED_SIZES", [2048]), \
                mock.patch.dict(bios.KNOWN, {md5(clean): ("t.bin", "intv", "Test BIOS")}):
            sc = self.scanner(fix_bios=False)
            sc.scan_paths([path])
            rep = sc.write(self.out)
        self.assertEqual(rep["problems"], [])
        r, = rep["results"]
        self.assertEqual((r["status"], r["kind"], r["matched"]), ("unverified", "bios", False))
        self.assertTrue(r["fixable"])
        self.assertIn(os.path.join("_Unverified", "BIOS"), r["path"])
        self.assertFalse(os.path.exists(os.path.join(self.out, "BIOS")))
        from romextractor import saved
        rows = saved._by_name(self.out, set())      # recognised without the report, too
        self.assertEqual([(x["kind"], x["status"]) for x in rows], [("bios", "unverified")])

    def test_names_say_which_game_it_came_from(self):
        from romextractor.scanner import _parent_name, _with_tag
        for src, want in (
                ("Nintendo - Nintendo Wii/Super Smash Bros. Brawl (Europe) (En,Fr) (Rev 1).iso › P-HBEP (HBEP01) › sys/main.dol",
                 ("Super Smash Bros. Brawl", "Europe")),
                ("Gold Edition (Australia)/Gold Edition (Australia).bin › SCCGE.EXE › g0.pak", ("Gold Edition", "Australia")),
                ("Gold Edition/data/Volume 1/g0000.pak › g0000", ("Gold Edition", "")),
                ("Nintendo - Nintendo 64/Game (USA).z64", ("Game", "USA")), ("", ("", ""))):
            self.assertEqual(_parent_name(src), want)
        self.assertEqual(_with_tag("SMB 2 (Europe)", "Brawl"), "SMB 2 (Europe) (Brawl)")
        self.assertEqual(_with_tag("Ice Climber (Super Smash Bros Brawl)", "Super Smash Bros. Brawl, Europe"),
                         "Ice Climber (Super Smash Bros Brawl)")
        game = os.path.join(self.dir, "Some Collection (Europe)")
        os.makedirs(game)
        rom = self.rom(1)[1][:0x18000] + b"\xff" * 0x8000
        hack = self.rom(2)[1]
        for n, d in (("a.md0", rom[:0x18000]), ("b.md0", hack)):
            with open(os.path.join(game, n), "wb") as f:
                f.write(d)
        db = HashDB()
        db.add([Entry(zlib.crc32(rom), len(rom), None, None, "Pad Test (USA)", "Pad Test (USA).md", "md", False, "No-Intro")])
        sc = self.scanner(db)
        sc.scan_paths([game])
        sc.write(self.out)
        md = "Sega - Mega Drive - Genesis"
        got = self.files()
        self.assertIn(os.path.join(md, "Pad Test (USA).md"), got)
        self.assertIn(os.path.join("_As Found", md, "Pad Test (USA) (Some Collection).md"), got)
        self.assertIn(os.path.join("_Unverified", md, "TEST GAME 2 (Some Collection, Europe) (unverified %08X).md"
                                   % zlib.crc32(hack)), got)

    def test_nes_edit_undone_under_an_unusual_header(self):
        body = os.urandom(0x4000) + os.urandom(0x2000)
        head = b"NES\x1a\x01\x01\x42" + bytes(9)
        edited = bytearray(head + body)
        edited[100] ^= 1
        db = HashDB()
        db.add([Entry(zlib.crc32(body), len(body), None, None, "Edit Test (Europe)", "Edit Test (Europe).unh", "nes",
                      False, "No-Intro: Nintendo - Nintendo Entertainment System (Headerless)")])
        coll = modules.Collection({"id": "c", "title": "C", "expected": [], "repairs": [
            {"crc": "%08x" % zlib.crc32(edited), "patch": [[100, body[84]]], "why": "colours"}]}, "")
        game = os.path.join(self.dir, "C (Europe)")
        os.makedirs(game)
        with open(os.path.join(game, "main.dat"), "wb") as f:
            f.write(b"x" * 64 + bytes(edited) + b"y" * 64)
        for fix in (True, False):
            out = os.path.join(self.dir, "o%d" % fix)
            sc = Scanner(db, crypto.Keyring(), {"out_dir": out, "fix_edits": fix}, log=self.lines.append, modules=[coll])
            sc.scan_paths([game])
            r, = sc.write(out)["results"]
            if fix:
                self.assertEqual((r["status"], r["name"]), ("verified", "Edit Test (Europe)"))
                with open(r["path"], "rb") as f:
                    self.assertEqual(f.read()[16:], body)
                self.assertEqual(os.path.basename(r["as_found"]["path"]), "Edit Test (Europe) (C).nes")
                with open(r["as_found"]["path"], "rb") as f:
                    self.assertEqual(f.read(), bytes(edited))
            else:
                self.assertEqual(os.path.basename(r["path"]),
                                 "Edit Test (Europe) (C, Europe) (unverified %08X).nes" % zlib.crc32(edited))

    def test_encrypted_pieces_are_decrypted_once(self):
        from romextractor.blob import TransformBlob
        plain, n = os.urandom(0x100000) + fake_nes(seed=4) + os.urandom(0x8000), []
        plain += bytes(-len(plain) % 0x1000)
        part = TransformBlob(len(plain), 0x1000, lambda i: n.append(i) or plain[i * 0x1000:(i + 1) * 0x1000], "disc")
        piece = part.slice(0, len(plain), "main.bin")
        sc = self.scanner()
        sc.process(piece, 1)
        self.assertLessEqual(len(n), len(plain) // 0x1000 + 1)      # and its first bytes, to see what it is
        self.assertTrue(sc.found)
        self.assertIs(piece._root, part)        # and not kept in memory afterwards
        self.assertEqual(piece.read(5, 9), plain[5:14])

    def test_video_and_music_are_not_searched(self):
        rom = fake_nes(seed=5)
        thp = b"THP\0\0\1\x10\0" + bytes(0x100) + rom
        rstm = b"RSTM\xfe\xff\1\0" + (0x100 + len(rom)).to_bytes(4, "big") + bytes(0xF4) + rom
        fake = b"RSTM\xfe\xff\1\0" + bytes(0xF8) + rom       # the size in its header is wrong
        z = os.path.join(self.dir, "disc.zip")
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("a.thp", thp)
            f.writestr("b.brstm", rstm)
        for deep, want in ((False, 0), (True, 1)):
            sc = self.scanner(deep=deep)
            sc.scan_paths([z])
            rep = sc.write(self.out + str(deep))
            self.assertEqual(sum(1 for r in rep["results"] if r["system"] == "nes"), want)
            self.assertEqual([n[0] for n in rep["media"].values()], [] if deep else [2])
        rows = scan(fake, "c.dat")
        self.assertTrue(any(r["system"] == "nes" for r in rows))

    def test_joined_game_wins_over_its_first_part(self):
        first = self.rom(1, size=0x20000)[1]
        joined = first + os.urandom(0x20000)
        over = joined + bytes(0x10000)
        db = HashDB()
        for d, n, src in ((first, "First", "No-Intro"), (joined, "First + Second", "No-Intro"), (over, "Over [o]", "GoodTools")):
            db.add([Entry(zlib.crc32(d), len(d), None, None, n, n + ".md", "md", False, src)])
        for data, want in ((over + bytes(0x10000), ["First", "First + Second"]), (first + os.urandom(0x8000), ["First"])):
            rows = scan(data, "KNU_P2.bin", db)
            got = sorted((r for r in rows if r["status"] == "verified"), key=lambda r: r["name"])
            self.assertEqual([r["name"] for r in got], want)
            got = got[-1]
            self.assertEqual(got["as_found"]["size"], len(data))        # the whole file is kept as well
            self.assertIn("after the end of the ROM left out", got["changes"][0])

    @staticmethod
    def classic_pak(games):
        """Sonic Classic Collection's Game.pak: 64 KB blocks, plain or LZ11."""
        mem, cart = 0x23D7000, 0x20B6000
        blocks, tables = [], []
        for g in games:
            g = codecs.byteswap16(g)
            tables.append([g[i:i + 0x10000] for i in range(0, len(g), 0x10000)])
        at = 8 + 8 * sum(map(len, tables))
        names = at + 72 * len(games)
        pos, table, recs, body = 0x1000, b"", b"", b""
        for t in tables:
            recs += struct.pack("<18I", mem + names, 0, 0, len(t) * 0x10000, *([0] * 12), len(t), mem + 8 + len(table))
            for d in t:
                if d == d[:1] * 0x10000:    # LZ11: one byte, then a copy of it 0xFFFF times
                    d = b"\x11\0\0\x01\x40" + d[:1] + b"\x1f\xee\xe0\0"
                table += struct.pack("<II", cart + pos + len(body), len(d))
                body += d
        head = struct.pack("<II", len(games), mem + at) + table + recs + b"SONIC\0"
        return head.ljust(pos, b"\0") + body + bytes(-len(body) % 16)

    def test_sonic_classic_collection_pak(self):
        from romextractor import containers
        games = [os.urandom(0x10000) + b"\xaa" * 0x10000, b"\xbb" * 0x10000 + os.urandom(0x20000)]
        pak = BytesBlob(self.classic_pak(games), "Game.pak")
        got = containers._scc_open(pak, None)
        self.assertEqual([g.data() for g in got], games)
        self.assertEqual(got[0].name, "1 SONIC.bin")
        for bad in (os.urandom(0x3000), self.classic_pak(games)[:-64]):
            self.assertEqual(containers._scc_games(BytesBlob(bad, "Game.pak")), [])

    def test_known_edit_of_a_joined_game_is_undone(self):
        def rom(size):
            d = bytearray(os.urandom(size))
            d[4:8], d[0x100:0x110] = (0x200).to_bytes(4, "big"), b"SEGA MEGA DRIVE "
            d[0x120:0x180], d[0x1A0:0x1A8] = b"JOINED".ljust(0x60), bytes(4) + (0x1FFFF).to_bytes(4, "big")
            return bytes(d)
        whole = rom(0x30000)
        edited = whole[:0x400] + bytes([whole[0x400] ^ 1]) + whole[0x401:]
        db = HashDB()
        db.add([Entry(zlib.crc32(whole), len(whole), None, None, "Joined", "Joined.md", "md", False, "No-Intro")])
        c = modules.Collection({"id": "x", "title": "X", "repairs": [
            {"crc": "%08x" % zlib.crc32(edited), "patch": [[0x400, whole[0x400]]], "why": "test"}]}, "x")
        sc = Scanner(db, crypto.Keyring(), {"unverified": True}, log=lambda m: None, modules=[c])
        sc.process(BytesBlob(edited + bytes(0x8000), "a.bin"), 1)
        f, = sc.results()
        self.assertEqual((f.entry.name, f.data, f.status), ("Joined", whole, "verified"))

    def test_lock_on_is_rebuilt_only_when_not_stored(self):
        def rom(name, size):
            d = bytearray(os.urandom(size))
            d[4:8], d[0x100:0x110] = (0x200).to_bytes(4, "big"), b"SEGA MEGA DRIVE "
            d[0x120:0x180] = name.ljust(0x30) * 2
            d[0x1A0:0x1A8] = bytes(4) + (size - 1).to_bytes(4, "big")
            return bytes(d)
        sk, eu, us = rom(b"SONIC & KNUCKLES", 0x200000), rom(b"SONIC 3", 0x80000), rom(b"SONIC   3", 0x80000)
        db = HashDB()
        for n, d in (("SK", sk), ("S3 EU", eu), ("S3 US", us), ("SK+S3 EU", sk + eu), ("SK+S3 US", sk + us)):
            db.add([Entry(zlib.crc32(d), len(d), None, None, n, n + ".md", "md", False, "No-Intro")])
        for stored in (False, True):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                for n, d in [("a", sk), ("b", eu)] + ([("c", sk + us)] if stored else []):
                    z.writestr(n + ".dat", d)
            rows = {r["name"]: r for r in scan(buf.getvalue(), "disc.zip", db)}
            self.assertEqual("SK+S3 EU" in rows, not stored, list(rows))
            self.assertIn("S3 EU", rows)
            if stored:
                self.assertEqual(rows["SK+S3 US"]["changes"], [])
            else:
                self.assertIn("Rebuilt", rows["SK+S3 EU"]["changes"][0])

    def test_sonic_2_patch_rom_is_saved_for_emulators(self):
        from unittest import mock
        from romextractor import bios
        chip = detect._SK2CHIP + os.urandom(0x40000 - 16)
        db = HashDB()
        db.add([Entry(zlib.crc32(chip), len(chip), None, None, "Sonic & Knuckles (World) (Lock-On)", "S.md", "md", False,
                      "No-Intro")])
        key = hashlib.md5(chip).hexdigest()
        with mock.patch.dict(bios.KNOWN, {key: bios.KNOWN["b4e76e416b887f4e7413ba76fa735f16"]}):
            for data in (os.urandom(0x3000) + chip + os.urandom(0x3000), chip):
                row, = scan(data, "SANDK.dat", db) or scan(zipped(data), "SANDK.zip", db)
                self.assertEqual((row["status"], row["system"], row["file"]), ("bios", "md", "sk2chip.bin"))

    def test_full_disk(self):
        from unittest import mock
        from romextractor import scanner as scmod
        paths = [self.rom(i)[0] for i in range(4)]
        real, n = scmod._write_file, []

        def full(path, data, sha1=None):
            n.append(path)
            if len(n) > 2:
                raise OSError(28, "No space left on device")
            return real(path, data, sha1)
        sc = self.scanner()
        with mock.patch.object(scmod, "_write_file", full):
            sc.scan_paths(paths)
            rep = sc.write(self.out)
        self.assertIn("No space left", rep["error"])
        self.assertEqual((rep["saved"], rep["inputs_done"]), (2, 2))
        self.assertEqual([r["path"] for r in rep["results"] if not r["path"]], [None])
        self.assertFalse([f for f in self.files() if f.endswith(".part")])

    def test_output_inside_input_is_not_scanned(self):
        self.rom(1)
        for _ in range(2):
            sc = self.scanner()
            sc.scan_paths([self.dir])
            rep = sc.write(self.out)
        self.assertEqual(sc.stats["files"], 1)
        self.assertEqual(len(rep["results"][0]["sources"]), 1)

    def test_better_identity_moves_the_file(self):
        p, d = self.rom(1)
        sc = self.scanner()
        sc.scan_paths([p])
        self.assertTrue(self.files()[0].startswith("_Unverified"))
        from romextractor.blob import BytesBlob
        sc._emit(d, "md", "verified", Entry(zlib.crc32(d), len(d), None, None, "Good", "Good.md", "md", False,
                                            "No-Intro"), BytesBlob(d, "x"))
        rep = sc.write(self.out)
        self.assertEqual([os.path.basename(f) for f in self.files()], ["Good.md", "extraction-report.json"])
        self.assertEqual(rep["counts"]["verified"], 1)

    def test_7z_temp_is_in_output_and_removed(self):
        from unittest import mock
        from romextractor import containers
        tool = containers._sevenz_tool()
        if not tool:
            self.skipTest("7-Zip not installed")
        import subprocess
        p, d = self.rom(1)
        arc = os.path.join(self.dir, "pack.7z")
        subprocess.run([tool, "a", arc, p], capture_output=True, check=True)
        for dry in (False, True):
            self.out = os.path.join(self.dir, "out-%s" % dry)
            seen = []
            sc = self.scanner(dry_run=dry)
            real = containers.Context.clear_temp
            with mock.patch.object(containers.Context, "clear_temp", autospec=True,
                                   side_effect=lambda c: (seen.append(c._tmp), real(c))[1]):
                sc.scan_paths([arc])
            rep = sc.write(self.out, dry_run=dry)
            self.assertEqual(rep["results"][0]["sha1"], hashlib.sha1(d).hexdigest())
            tmp = [t for t in seen if t]
            self.assertTrue(tmp and tmp[0].startswith(self.out + os.sep))
            self.assertFalse(os.path.exists(tmp[0]))
            self.assertEqual(os.path.exists(self.out), not dry)
        with mock.patch.object(containers.shutil, "disk_usage", lambda p: mock.Mock(free=1 << 20)):
            sc = self.scanner()
            sc.scan_paths([arc])
        self.assertTrue(any("temporary space" in w for w in sc.ctx.warnings))

    def test_stale_temp(self):
        dead, live, other = ".romextract-temp-99999999-a", ".romextract-temp-%d-b" % os.getppid(), "mine"
        for n in (dead, live, other):
            os.makedirs(os.path.join(self.out, n))
        self.scanner().scan_paths([])
        self.assertEqual(sorted(os.listdir(self.out)), sorted([live, other]))


class DailyDats(unittest.TestCase):
    """The updater, against a made-up release (nothing is downloaded)."""

    def setUp(self):
        from romextractor import dats
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root, self.dats, self.urls = t.name, dats, []
        self.body = os.urandom(0x4000)
        self.hdr = bytes.fromhex("4E45531A010002080000070000000001")
        self.files = {"No-Intro": self.zip(self.nes("Game One (USA)"), "Nintendo - Nintendo Entertainment System "
                                           "(Headered) (20260101-000000).dat"),
                      "Redump": self.zip(self.filler(), "Sony - PlayStation - Datfile (1) (2026-01-01 00-00-00).dat")}

    def rom(self, name, data, extra=""):
        return '<game name="%s"><rom name="%s.nes" size="%d" crc="%08x" sha1="%s" %s/></game>' % (
            name, name, len(data), zlib.crc32(data), hashlib.sha1(data).hexdigest(), extra)

    def filler(self):
        return "".join('<game name="F%d"><rom name="F%d.bin" size="%d" crc="%08x"/></game>' % (i, i, 5000 + i, i)
                       for i in range(1100))

    def nes(self, name):
        return self.rom(name, self.hdr + self.body, 'header="%s"' % self.hdr.hex(" ")) + \
            self.rom("[BIOS] Thing (World)", b"b" * 512) + self.filler()

    def zip(self, games, name):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr(name, "<datafile><header><name>x</name></header>%s</datafile>" % games)
        return b.getvalue()

    def update(self, corrupt=False, offline=False):
        import json
        from unittest import mock

        def opener(url, timeout):
            self.urls.append(url)
            if offline:
                raise OSError("offline")
            if url == self.dats.API:
                return io.BytesIO(json.dumps({"tag_name": "t", "assets": [
                    {"name": self.dats.ASSETS[k], "size": len(v), "digest": "sha256:" + hashlib.sha256(v).hexdigest(),
                     "updated_at": "2026-01-01T00:00:00Z", "browser_download_url": self.dats.DOWNLOADS + k}
                    for k, v in self.files.items()]}).encode())
            d = self.files[url.rsplit("/", 1)[1]]
            return io.BytesIO(b"x" + d[1:] if corrupt else d)
        d = self.dats.Dats(self.root)
        self.urls.clear()
        with mock.patch.object(self.dats, "_open", opener):
            return d, d.update()

    def test_update_only_downloads_changes(self):
        d, changed = self.update()
        self.assertEqual(changed, ["No-Intro", "Redump"])
        self.assertEqual(self.update()[1], [])
        self.assertEqual(len(self.urls), 1)
        self.files["No-Intro"] = self.zip(self.nes("Game One (USA) (Rev 1)"), "Nintendo - Nintendo Entertainment "
                                          "System (Headered) (20260102-000000).dat")
        d, changed = self.update()
        self.assertEqual(changed, ["No-Intro"])
        names = [e.name for e in dict(d.load())["No-Intro daily DATs (2026-01-01)"]]
        self.assertIn("Game One (USA) (Rev 1)", names)
        self.assertFalse([f for f in os.listdir(self.root) if f.endswith(".part")])

    def test_bundled_dats(self):
        d, _ = self.update()
        packed, mine = os.path.join(self.root, "packed"), os.path.join(self.root, "mine")
        d.export(packed)
        self.assertFalse([f for f in os.listdir(packed) if f.endswith(".zip")])
        m = self.dats.Dats(mine)
        m.seed(packed)
        self.assertEqual(len(m.load()), 2)
        s = m.state()
        s["sets"]["Redump"].update(tag="z-newer", date="2030-01-01")
        m._save_state(s)
        m.seed(packed)                  # never goes back to older ones
        self.assertEqual(m.installed()["Redump"]["date"], "2030-01-01")
        m.seed(os.path.join(self.root, "nowhere"))

    def test_bad_download_keeps_the_old_dats(self):
        self.update()
        self.files["No-Intro"] = self.zip(self.nes("New Name (USA)"), "Nintendo - Nintendo Entertainment System "
                                          "(Headered) (20260102-000000).dat")
        for kw in ({"corrupt": True}, {"offline": True}):
            with self.assertRaises(self.dats.DatError):
                self.update(**kw)
            got = self.dats.Dats(self.root).load()
            self.assertEqual(len(got), 2)
            self.assertIn("Game One (USA)", [e.name for e in got[0][1]])
        self.assertFalse([f for f in os.listdir(self.root) if f.endswith(".part")])

    def test_names_headers_and_bios(self):
        from romextractor.db import is_reference
        d, _ = self.update()
        db = HashDB()
        for label, ents in d.load():
            db.add(ents, label)
        bios = db.lookup(b"b" * 512)
        self.assertTrue(bios.bios and is_reference(bios))
        db.add([Entry(zlib.crc32(self.body), len(self.body), None, None, "Game One (USA)", "Game One (USA).unh",
                      "nes", False, "No-Intro: x")])
        bad = b"NES\x1a" + bytes([1, 0, 0xF0, 0xF0]) + bytes(8)
        rows = scan(bad + self.body, "a.nes", db)
        self.assertEqual(rows[0]["sha1"], hashlib.sha1(self.hdr + self.body).hexdigest())
        self.assertEqual(rows[0]["file"], "Game One (USA).nes")

    def test_redump_disc_is_reported_not_copied(self):
        data = os.urandom(0x8000)
        db = HashDB()
        db.add([Entry(zlib.crc32(data), len(data), None, None, "Disc (Europe)", "Disc (Europe).iso", "Nintendo - Wii",
                      False, "Redump: Nintendo - Wii")])
        with tempfile.NamedTemporaryFile(suffix=".iso") as f:
            f.write(data)
            f.flush()
            sc = Scanner(db, crypto.Keyring(), {"check_discs": True}, log=lambda m: None)
            sc.scan_paths([f.name])
            rep = sc.write("/nonexistent", dry_run=True)
            self.assertEqual((rep["results"], rep["discs"][0]["name"]), ([], "Disc (Europe)"))
            from unittest import mock
            from romextractor import scanner as scmod
            with mock.patch.object(scmod, "WHOLE_LIMIT", 0x1000):   # a big disc, read in pieces
                sc = Scanner(db, crypto.Keyring(), {"check_discs": True}, log=lambda m: None)
                sc.scan_paths([f.name])
                self.assertEqual(sc.discs[0]["name"], "Disc (Europe)")


class Logs(unittest.TestCase):
    def test_scan_log(self):
        import tempfile
        from unittest import mock
        from romextractor import app
        d = tempfile.mkdtemp()
        with mock.patch.object(app, "logs_dir", lambda: d), mock.patch.object(app, "LOGS_KEPT", 3):
            for i in range(5):
                lines = []
                log = app.ScanLog(lines.append)
                home = os.path.expanduser("~")
                log("Scanning %s/Games/a.iso" % home)
                log("Scanning %s-other/b.iso" % home)
                log.close()
                log("after close")          # still shown, never an error
            self.assertEqual(lines[0], "Scanning ~/Games/a.iso")
            self.assertEqual(lines[1], "Scanning %s-other/b.iso" % home)
            self.assertEqual(open(log.path, encoding="utf-8").read().splitlines(), lines[:2])
            self.assertEqual(len(os.listdir(d)), 3)
            self.assertIn(os.path.basename(log.path), os.listdir(d))


class Checklists(unittest.TestCase):
    """They follow the output folder, not only the last scan."""

    def test_kept_over_scans(self):
        from romextractor import saved
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        out, db, colls = os.path.join(t.name, "out"), HashDB(), []
        for g in ("Alpha", "Beta"):
            d = bytearray(os.urandom(0x20000))
            d[0x100:0x110], d[0x1A0:0x1A8] = b"SEGA MEGA DRIVE ", bytes(4) + (0x1FFFF).to_bytes(4, "big")
            db.add([Entry(zlib.crc32(d), len(d), None, None, g + " (USA)", g + " (USA).md", "md", False, "No-Intro")])
            os.makedirs(os.path.join(t.name, g + " Collection"))
            with open(os.path.join(t.name, g + " Collection", "rom.md0"), "wb") as f:
                f.write(d)
            colls.append(modules.Collection({"id": g, "match": [g.lower() + " collection"],
                                             "expected": [g + " (USA)"] + ["%s %d" % (g, i) for i in range(4)]}, ""))

        def scan_one(g):
            sc = Scanner(db, crypto.Keyring(), {"out_dir": out, "earlier": saved.earlier(out)}, log=lambda m: None)
            sc.scan_paths([os.path.join(t.name, g + " Collection")])
            return sc.write(out)

        def state(where=out):
            return [(c["found"], c["active"]) for c in saved.checklists(where, colls)]
        self.assertEqual(state(), [(0, False), (0, False)])
        first, = scan_one("Alpha")["results"]
        self.assertEqual(state(), [(1, True), (0, False)])
        for _ in range(2):              # and after scanning the same game again
            scan_one("Beta")
            self.assertEqual(state(), [(1, True), (1, True)])
        moved = out + " moved"
        os.rename(out, moved)
        self.assertEqual(state(moved), [(1, True), (1, True)])
        os.remove(os.path.join(moved, os.path.relpath(first["path"], out)))
        self.assertEqual(state(moved), [(0, False), (1, True)])
        os.remove(os.path.join(moved, "extraction-report.json"))
        # Recognised by name and folder, but not known to be from Beta.
        self.assertEqual(state(moved)[1], (0, False))
        self.assertEqual(saved.checklists(moved, colls)[1]["items"][0]["elsewhere"], "")

    def coll(self, cid, titles, *match):
        return modules.Collection({"id": cid, "match": list(match), "expected": titles}, "")

    def row(self, name, *sources):
        return {"name": name, "status": "verified", "sources": list(sources)}

    def test_same_game_in_another_collection(self):
        games = ["Sonic", "Flicky", "Ristar"]
        colls = [self.coll("mega", games, "mega collection"), self.coll("plus", games + ["Vectorman"], "mega collection plus"),
                 self.coll("other", games[:2] + ["Columns"], "smash pack")]
        rows = [self.row(g, "PS2/Sonic Mega Collection Plus (Europe).iso › a/%s.bin" % g) for g in games]
        mega, plus, other = modules.checklists(colls, rows)
        self.assertEqual([(c["found"], c["active"]) for c in (mega, plus, other)], [(0, False), (3, True), (0, False)])
        self.assertEqual(plus["scanned"], ["PS2/Sonic Mega Collection Plus (Europe).iso"])
        self.assertIn("Plus", mega["items"][0]["elsewhere"])
        self.assertNotIn("elsewhere", other["items"][2])
        rows[0]["sources"].append("GC/Sonic Mega Collection (USA).iso › x")      # the parent itself had it too
        mega, plus, _ = modules.checklists(colls, rows)
        self.assertEqual((mega["found"], mega["active"], plus["found"]), (1, True, 3))

    def test_extracted_but_not_on_the_list(self):
        src = "GC/Pokemon Channel (Europe).iso › pch/%d.bin"
        c = self.coll("mini", ["Judge (Europe)", "Judge (USA)"], "pokemon channel")
        rows = [self.row("Judge (Europe)", src % 1), self.row("Pinball (World)", src % 2)]
        rows += [dict(self.row("Party Mini", src % i), status="unverified", path="/out/_Unverified/%d.min" % i) for i in (3, 4)]
        rows.append(self.row("Sonic", "GC/Other.iso › x"))
        cv, = modules.checklists([c], rows)
        self.assertEqual([(x["name"], x["status"], x["file"]) for x in cv["extra"]], [
            ("Pinball (World)", "verified", ""), ("Party Mini", "unverified", "3.min"), ("Party Mini", "unverified", "4.min")])

    def test_one_rule_for_a_tick(self):
        from romextractor import bios, saved
        for status, name, want in (("verified", "A", True), ("unverified", "A", False), ("bios", "A", True),
                                   ("bios", "A" + bios.EDITED, False)):
            self.assertEqual(bios.is_match({"status": status, "name": name}), want)
        c = self.coll("g", ["One (USA)", "Two (USA)", "Three (USA)"], "game")
        rows = [dict(self.row("One (USA)", "Game/g.iso › a"), status="verified"),
                dict(self.row("Two (USA)", "Game/g.iso › b"), status="unverified"),
                dict(self.row("Other (Japan)", "Game/g.iso › c"), status="verified")]
        cv, = modules.checklists([c], rows)
        self.assertEqual([(i["found"], i["matched"]) for i in cv["items"]], [(True, True), (True, False), (False, False)])
        self.assertEqual([x["matched"] for x in cv["extra"]], [True])
        # The log says the same, and marks from older and newer logs are both read.
        log = []
        sc = Scanner(HashDB(), crypto.Keyring(), {}, log=log.append)
        sc.process(BytesBlob(fake_nes(seed=77), "x.nes"), 1)
        self.assertTrue([l for l in log if l.startswith("  ≈ ")], log)
        self.assertFalse([l for l in log if l.startswith("  ✓ ")], log)
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "scan-1.log"), "w", encoding="utf-8") as f:
                f.write("Output: /o\nScanning g.iso (1 GB)\n  ✓ A [S] unverified\n  ≈ B [S] unverified\n")
            self.assertEqual(sorted(n for _, n in saved._logged("/o", d)), ["a", "b"])

    def test_a_copy_of_the_scanned_cartridge_is_not_an_extra(self):
        c = self.coll("stadium", ["Boot ROM"], "some stadium")
        rows = [dict(self.row("Boot ROM", "N64/Some Stadium (Europe).z64"), system="gb"),
                dict(self.row("Some Stadium (Europe)", "N64/Some Stadium (Europe).z64"), system="n64"),
                dict(self.row("Other Game (Europe)", "N64/Some Stadium (Europe).z64 › 100 › Other Game (Europe).z64"), system="n64")]
        cv, = modules.checklists([c], rows)
        self.assertEqual((cv["found"], [x["name"] for x in cv["extra"]]), (1, ["Other Game (Europe)"]))

    def test_reordered_roms_keep_their_original(self):
        n64 = bytearray(os.urandom(0x8000))
        n64[:4], n64[0x20:0x34], n64[0x3B:0x3F] = b"\x80\x37\x12\x40", b"ORDER TEST".ljust(20), b"NXXE"
        n64 = bytes(n64)
        md = bytearray(os.urandom(0x8000))
        md[:8], md[0x100:0x110] = bytes.fromhex("00FF000000000200"), b"SEGA MEGA DRIVE "
        md[0x150:0x180], md[0x1A0:0x1A8] = b"ORDER TEST".ljust(48), struct.pack(">II", 0, 0x7FFF)
        md = bytes(md)
        smd = bytearray(512)
        smd[8:10] = b"\xAA\xBB"
        for i in range(0, len(md), 16384):
            smd += md[i + 1:i + 16384:2] + md[i:i + 16384:2]
        db = HashDB()
        db.add([Entry(zlib.crc32(d), len(d), None, None, n, n + "." + s, s2, False, "No-Intro: test")
                for d, n, s, s2 in ((n64, "N64 Test (USA)", "z64", "n64"), (md, "MD Test (USA)", "md", "md"))])
        import tempfile
        for clean, found, fn, ext in ((n64, codecs.byteswap16(n64), "a.v64", ".v64"), (n64, codecs.wordswap32(n64), "a.n64", ".n64"),
                                      (md, codecs.byteswap16(md), "a.bin", ".md"), (md, bytes(smd), "a.smd", ".smd")):
            for on in (True, False):
                with self.subTest(fn=fn, on=on), tempfile.TemporaryDirectory() as out:
                    sc = Scanner(db, crypto.Keyring(), {"fix_order": on}, log=lambda m: None)
                    sc.process(BytesBlob(found, fn), 1)
                    r, = sc.write(out)["results"]
                    with open(r["path"], "rb") as f:
                        data = f.read()
                    if on:
                        self.assertEqual((r["status"], data == clean), ("verified", True))
                        self.assertTrue(any("byte order" in c for c in r["changes"]))
                        p = r["as_found"]["path"]
                        with open(p, "rb") as f:
                            self.assertEqual(f.read(), found)
                        self.assertIn("_As Found", p)
                    else:
                        p = r["path"]
                        self.assertEqual((r["status"], data == found), ("unverified", True))
                        self.assertEqual(r["fixable"]["name"], "N64 Test (USA)" if clean is n64 else "MD Test (USA)")
                    self.assertEqual(os.path.splitext(p)[1], ext)
        # A collection that stores its games swapped follows the same rule.
        b = BytesBlob(md, "game.bin", BytesBlob(b"", "c.pak"))
        b.stored = (codecs.byteswap16(md), "Put in normal byte order", None)
        sc = Scanner(db, crypto.Keyring(), {}, log=lambda m: None)
        sc.process(b, 1)
        f, = sc.found.values()
        self.assertEqual((f.status, f.originals[0]["sha1"]), ("verified", hashlib.sha1(codecs.byteswap16(md)).hexdigest()))

    def test_stadium_2_has_its_own_gbc_boot_rom(self):
        sig = next(s for s, n in detect._GB_BOOT if n == 0x3F0)
        boot = sig + os.urandom(0x3F0 - len(sig))
        e = Entry(zlib.crc32(boot), len(boot), None, None, "GBC Boot (Stadium 2)", "x.bin", "gbc", True, "No-Intro: test")
        db = HashDB()
        db.add([e])
        for blob, want in ((os.urandom(0x1000) + boot + os.urandom(0x1000), 1), (sig + os.urandom(0x1000), 0)):
            sc = Scanner(db, crypto.Keyring(), {}, log=lambda m: None)
            sc.process(BytesBlob(blob, "gbtower.bin"), 1)
            self.assertEqual([(f.status, f.system, f.size) for f in sc.found.values()], [("bios", "gbc", 0x3F0)] * want)
        coll, = [c for c in modules.load_collections() if c.id == "pokemon-stadium"]
        one, two = ({"id": i, "rev": r, "input": i, "region": "Europe", "title": ""} for i, r in (("NPOP", 1), ("NP3P", 0)))
        for rels, n in (([one], 1), ([two], 2), ([one, two], 2), ([two, one], 2)):
            self.assertEqual(modules.coverage(coll, [], rels)["total"], n)

    def test_piece_named_by_its_module(self):
        c = self.coll("cv", ["Ms. Space Fury"], "colecovision")
        cv, = modules.checklists([c], [dict(self.row("setup.exe [Ms. Space Fury]", "ColecoVision/setup.exe › x"), status="unverified")])
        self.assertEqual((cv["found"], cv["extra"]), (1, []))

    def test_inexact_names_are_on_the_list(self):
        for c in modules.load_collections(log=lambda m: None):
            self.assertLessEqual(set(c.inexact), set(c.expected), c.id)

    def test_parent_without_a_telling_name(self):
        colls = [self.coll("a", ["One", "Two", "Three", "Four"], "aaa"), self.coll("b", ["One", "Two", "Three"], "bbb")]
        rows = [self.row(n, "disc1.iso › %s" % n) for n in ("One", "Two", "Three", "Four")]
        self.assertEqual([c["active"] for c in modules.checklists(colls, rows)], [True, False])
        # A big folder of single ROMs isn't a collection.
        rows = [self.row(n, "roms/%s.md" % n) for n in ["One", "Two", "Three"] + ["Game %d" % i for i in range(40)]]
        self.assertEqual([c["active"] for c in modules.checklists(colls, rows)], [False, False])

    def test_sources_from_old_logs(self):
        from romextractor import saved
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        out, logs = os.path.join(t.name, "out"), os.path.join(t.name, "logs")
        md = "Sega - Mega Drive - Genesis"
        os.makedirs(os.path.join(out, md))
        os.makedirs(logs)
        rom = os.path.join(out, md, "One (USA).md")
        with open(rom, "wb") as f:
            f.write(b"x")
        os.utime(rom, (2000, 2000))
        for n, where, when in (("before", out, 1000), ("after", out, 3000), ("preview", out + " (preview only)", 3000)):
            p = os.path.join(logs, "scan-%s.log" % n)
            with open(p, "w", encoding="utf-8") as f:
                f.write("Output: %s\nScanning Wii/%s.iso (1.0 GB)\n  ✓ One (USA) [%s] verified\n" % (where, n, md))
            os.utime(p, (when, when))
        r, = saved.earlier(out, logs)["results"]
        self.assertEqual(r["sources"], ["Wii/after.iso"])

    def test_names_without_a_report(self):
        from romextractor import saved
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        md = "Sega - Mega Drive - Genesis"
        for p in (md + "/One (USA).md", md + "/Two (USA) (1A2B3C4D).md", "_Unverified/%s/Three [a-b] (unverified 1A2B3C4D).md" % md,
                  md + "/._Four (USA).md", "Elsewhere/Five (USA).md", "_As Found/%s/Six (USA).md" % md):
            os.makedirs(os.path.dirname(os.path.join(t.name, p)), exist_ok=True)
            with open(os.path.join(t.name, p), "wb") as f:
                f.write(b"x")
        c = modules.Collection({"id": "c", "expected": ["One (USA)", "Two (USA)", "Three", "Four (USA)", "Five (USA)",
                                                        "Six (USA)"]}, "")
        self.assertEqual(["elsewhere" in i for i in saved.checklists(t.name, [c])[0]["items"]], [True] * 3 + [False] * 3)


class PlainLog(unittest.TestCase):
    """The plain-English log in the output folder."""

    def test_after_a_scan(self):
        from unittest import mock
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        out, rom = os.path.join(t.name, "out"), bytearray(os.urandom(0x18000)) + b"\xff" * 0x8000
        rom[4:8] = (0x200).to_bytes(4, "big")
        rom[0x100:0x110], rom[0x150:0x180] = b"SEGA MEGA DRIVE ", b"PAD TEST".ljust(0x30)
        rom[0x1A0:0x1A8] = bytes(4) + (0x1FFFF).to_bytes(4, "big")
        db = HashDB()
        db.add([Entry(zlib.crc32(rom), len(rom), None, None, "Pad Test", "Pad Test.md", "md", False, "No-Intro")])
        hack = bytearray(rom)
        hack[0x9000:0x9010] = bytes(16)
        inputs = []
        for n, d in (("one", rom), ("two", rom[:0x18000]), ("three", rom[:0x1C000]), ("hack", hack)):
            inputs.append(os.path.join(t.name, n))
            os.makedirs(inputs[-1])
            with open(os.path.join(inputs[-1], "rom.md0"), "wb") as f:
                f.write(d)
        s = dict(app.DEFAULTS, inputs=inputs + [os.path.join(t.name, "gone.iso")], output=out,
                 use_retroarch=False, auto_keys=False, dat_auto=False)
        with mock.patch.object(app, "support_dir", lambda: os.path.join(t.name, "support")), \
                mock.patch.object(app, "build_database", lambda *a: db), \
                mock.patch.dict(os.environ, {"HOME": t.name}):
            os.makedirs(app.support_dir())
            app.run_scan(dict(s, dry_run=True), log=lambda m: None)
            self.assertFalse(os.path.exists(out))
            for n in (1, 2):
                rep = app.run_scan(s, log=lambda m: None)
                self.assertEqual(len(os.listdir(os.path.join(out, "Logs"))), n)
        with open(os.path.join(out, "RomExtract Log.txt"), encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(rep["summary_file"], os.path.join(out, "RomExtract Log.txt"))
        for want in ("2 files found:", "1 verified", "1 not verified", "from one/rom.md0, two/rom.md0, three/rom.md0",
                     "Not found: ~/gone.iso", "BIOS files edited by a collection were not restored"):
            self.assertIn(want, text)
        self.assertEqual(text.count("Original kept: _As Found/"), 2)
        self.assertNotIn(t.name, text)
        if os.environ.get("SHOW_LOG"):
            print(text)


class Libraries(unittest.TestCase):
    def _tree(self, layout):
        import tempfile
        root = tempfile.mkdtemp()
        for folder, files in layout.items():
            os.makedirs(os.path.join(root, folder), exist_ok=True)
            for f in files:
                open(os.path.join(root, folder, f), "wb").write(b"x" * 32)
        return root

    def _plan(self, root):
        from romextractor import library
        return library.plan(root, modules.load_collections(log=lambda m: None), log=lambda m: None)

    def test_esde(self):
        r = self._plan(self._tree({"roms/gc": ["Animal Crossing (USA, Canada).rvz", "Other Game (USA).rvz"],
                                   "roms/nes": ["Excitebike (Japan, USA) (En).nes"], "roms/gc/media": []}))
        self.assertEqual(r["kind"], "es-de")
        self.assertEqual([g["collections"] for g in r["games"]], [["animal-crossing-gc"]])
        self.assertEqual(r["skipped"][0]["system"], "nes")

    def test_launchbox(self):
        r = self._plan(self._tree({"Games/Nintendo Wii": ["Kirby's Dream Collection - Special Edition (USA).iso"],
                                   "Games/Nintendo GameCube": []}))
        self.assertEqual(r["kind"], "launchbox")
        self.assertEqual(r["games"][0]["collections"], ["kirby-dream-collection"])

    def test_maker_system(self):
        r = self._plan(self._tree({"Nintendo - Nintendo GameCube": ["Legend of Zelda, The - Collector's Edition (Europe).iso"],
                                   "Sony - PlayStation 2": ["Sonic Mega Collection Plus (Europe).iso"],
                                   "Nintendo - Nintendo DS": ["Metroid Prime - Hunters (Europe).nds"],
                                   "Windows": []}))
        self.assertEqual(r["kind"], "no-intro")
        got = {g["system"]: g["collections"] for g in r["games"]}
        self.assertEqual(got, {"gc": ["zelda-collectors-edition"], "ps2": ["sonic-mega-collection-plus"]})


@unittest.skipUnless(os.path.exists(EMERALD), "real GBA ROM not present")
class RealData(unittest.TestCase):
    def test_gba_in_fake_savestate_is_verified(self):
        with open(EMERALD, "rb") as f:
            rom = f.read()
        rows = scan(os.urandom(0x1234) + rom + os.urandom(0x4321), "emerald.state", db=full_db())
        v = [r for r in rows if r["status"] == "verified"]
        self.assertEqual(len(v), 1, rows)
        self.assertEqual(v[0]["name"], "Pokemon - Emerald Version (USA, Europe)")

    @unittest.skipUnless(os.path.exists(Z64), "real N64 ROM not present")
    def test_n64_byteswapped_in_dol(self):
        with open(Z64, "rb") as f:
            rom = f.read()
        v64 = codecs.byteswap16(rom)
        rows = scan(os.urandom(0x900) + v64, "main.dol", db=full_db())
        self.assertTrue(any(r["status"] == "verified" and r["system"] == "n64" for r in rows), rows)


class SnesSound(unittest.TestCase):
    """SNES games whose sound samples the Virtual Console stores apart."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir, self.out = t.name, os.path.join(t.name, "out")
        rnd = random.Random(7)
        rom = bytearray(rnd.randbytes(0x80000) if hasattr(rnd, "randbytes") else
                        bytes(rnd.getrandbits(8) for _ in range(0x80000)))
        rom[0x7FC0:0x7FD5] = b"SOUND TEST GAME      "
        rom[0x7FD5:0x7FDC] = b"\x20\x00\x09\x00\x01\x01\x00"
        rom[0x7FDC:0x7FE0] = b"\x34\x12\xcb\xed"
        pcm, at, p1, p2 = b"", 0x20000, 0, 0
        stripped, self.loops = bytearray(rom), b""
        for k in range(40):             # shift 8, filter 0 and 1, odd nibbles: one encoding only
            f = k & 1
            nib = [rnd.randrange(16) | 1 for _ in range(16)]
            out = []
            for n in nib:
                v = ((n - 16 if n > 7 else n) << 8) >> 1
                v = v + (p1 + ((-p1) >> 4) if f else 0)
                p2, p1 = p1, v
                out.append(v * 2)
            end = 1 if k == 39 else 0
            rom[at:at + 9] = bytes([0x80 | f << 2 | end]) + bytes(nib[i] << 4 | nib[i + 1] for i in range(0, 16, 2))
            if k == 20:                 # a loop block: its position is in the table
                self.loops = bytes([rom[at], 0, 0]) + (k * 16).to_bytes(3, "little")
                stripped[at:at + 9] = b"PCMF" + (0).to_bytes(3, "little") + bytes([0x10 | f << 2 | end, 0])
            else:
                stripped[at:at + 9] = b"PCMF" + (k * 16).to_bytes(3, "little") + bytes([f << 2 | end, 0])
            pcm += struct.pack(">16h", *out)
            at += 9
        self.rom, self.stripped, self.pcm = bytes(rom), bytes(stripped), pcm
        self.db = HashDB()
        self.db.add([Entry(zlib.crc32(self.rom), len(self.rom), None, hashlib.sha1(self.rom).digest(),
                          "Sound Test (World)", None, "snes", False, "No-Intro: test")])

    def put(self, folder, **files):
        os.makedirs(os.path.join(self.dir, folder), exist_ok=True)
        for ext, d in files.items():
            with open(os.path.join(self.dir, folder, "SF_test." + ext), "wb") as f:
                f.write(d)
        return os.path.join(self.dir, folder)

    def scan(self, path, **opts):
        sc = Scanner(self.db, crypto.Keyring(), dict({"out_dir": self.out}, **opts), log=lambda m: None)
        sc.scan_paths([path])
        return sc.write(self.out)

    def test_restore(self):
        self.assertTrue(snesaudio.is_stripped(self.stripped))
        out, st = snesaudio.restore(self.stripped, self.pcm, self.loops)
        self.assertEqual(out, self.rom)
        self.assertEqual((st["blocks"], st["missing"]), (40, 0))

    def test_missing_parts_never_crash(self):
        out, st = snesaudio.restore(self.stripped, self.pcm[:100])
        self.assertEqual(len(out), len(self.rom))
        self.assertGreater(st["missing"], 30)

    def test_folder_with_rom_pcm_var(self):
        rep = self.scan(self.put("in", rom=self.stripped, pcm=self.pcm, var=self.loops))
        r, = rep["results"]
        self.assertEqual((r["status"], r["name"]), ("verified", "Sound Test (World)"))
        self.assertIn("Sound put back", r["changes"][0])
        kept = r["as_found"]["path"]
        with open(kept, "rb") as f:
            self.assertEqual(f.read(), self.stripped)
        with open(os.path.splitext(kept)[0] + ".pcm", "rb") as f:
            self.assertEqual(f.read(), self.pcm)

    def test_switched_off_then_made_to_match(self):
        rep = self.scan(self.put("in", rom=self.stripped, pcm=self.pcm, var=self.loops), fix_sound=False)
        r, = rep["results"]
        self.assertEqual(r["status"], "unverified")
        self.assertEqual(r["fixable"]["name"], "Sound Test (World)")
        with open(r["path"], "rb") as f:
            self.assertEqual(f.read(), self.stripped)
        sc = rework.matcher(self.db, [])
        item, = rework.check(self.out, sc)["items"]
        self.assertEqual(item["state"], "fix")
        before = open(r["path"], "rb").read()
        res = rework.apply(self.out, sc, [r["path"]])
        self.assertEqual((len(res["made"]), res["errors"]), (1, []))
        with open(res["made"][0]["path"], "rb") as f:
            self.assertEqual(f.read(), self.rom)
        self.assertEqual(open(r["path"], "rb").read(), before)
        self.assertEqual(rework.check(self.out, sc)["items"][0]["state"], "done")
        rework.update_saved_report(self.out, res["made"], [])
        with open(os.path.join(self.out, "extraction-report.json")) as f:
            saved = json.load(f)
        self.assertEqual(saved["counts"]["verified"], 1)
        self.assertEqual(saved["results"][0]["matched_as"], "Sound Test (World)")

    def test_only_files_in_the_output_folder(self):
        other = self.put("elsewhere", sfc=self.stripped, pcm=self.pcm, var=self.loops)
        res = rework.apply(self.out, rework.matcher(self.db, []), [os.path.join(other, "SF_test.sfc")])
        self.assertEqual((res["made"], len(res["errors"])), ([], 1))

    def test_smash_masterpiece(self):
        a = 0x30 + len(self.stripped)
        b, c = a + len(self.pcm), a + len(self.pcm) + len(self.loops)
        d = b"\0\1\0\0" + struct.pack("<5I", c + 32, 0x30, a, b, c) + bytes(12) + b"JTSE" + bytes(8) \
            + self.stripped + self.pcm + self.loops + bytes(32)
        blob = containers._smash_snes(d, "JTSE", BytesBlob(b"", "dt00"))
        sc = Scanner(self.db, crypto.Keyring(), {}, log=lambda m: None)
        sc.process(blob, 1)
        self.assertEqual([f.status for f in sc.found.values()], ["verified"])

    def test_smash_nes_header(self):
        body = bytes(random.Random(3).getrandbits(8) for _ in range(0x6000))
        db = HashDB()
        db.add([Entry(zlib.crc32(body), len(body), None, None, "Altered Header (USA)", "Altered Header (USA).nes", "nes",
                      False, "No-Intro: test")])
        rom = b"NES\0\1\1\1" + bytes(9) + body
        end = 0x30 + len(rom)
        d = bytes(4) + struct.pack("<5I", end + 32, 0x30, end, end + 32, 0) + bytes(8) + b"FTSE" + bytes(12) + rom + bytes(32)
        blob, = containers._smash_nes(d, "FTSE", BytesBlob(b"", "dt00"))
        for on, status in ((True, "verified"), (False, "unverified")):
            sc = Scanner(db, crypto.Keyring(), {"fix_headers": on}, log=lambda m: None)
            sc.process(blob, 1)
            f, = sc.found.values()
            self.assertEqual((f.status, f.system, f.display_name()), (status, "nes", "Altered Header (USA)"))
            self.assertEqual(f.data[16:], body)

    def test_bios_copy_at_the_start_of_a_rom(self):
        """Pokemon Channel's mini games start with the console's BIOS. Both are
        saved: a game nobody lists, and a known one inside a bigger file."""
        rnd = random.Random(11)
        bios = bytes(rnd.getrandbits(8) for _ in range(0x1000))
        rom = bytearray(bios + bytes(rnd.getrandbits(8) for _ in range(0xF000)))
        rom[0x2100:0x2102] = b"MN"
        rom[0x21A4:0x21BC] = b"NINTENDOMPTEParty Mini\0\0"
        rom[0x21BC:0x21BE] = b"2P"
        rom = bytes(rom)
        b = Entry(zlib.crc32(bios), len(bios), None, None, "[BIOS] Mini (World)", "[BIOS] Mini (World).min",
                  "pokemini", True, "No-Intro: test")
        g = Entry(zlib.crc32(rom), len(rom), None, None, "Party Mini (Europe)", "Party Mini (Europe).min",
                  "pokemini", False, "No-Intro: test")
        for entries, lead, status in (([b], b"", "unverified"), ([b, g], bytes(256), "verified")):
            db = HashDB()
            db.add(entries)
            sc = Scanner(db, crypto.Keyring(), {}, log=lambda m: None)
            sc.process(BytesBlob(lead + rom, "Rom2.bin"), 1)
            self.assertEqual(sorted((f.status, len(f.data)) for f in sc.found.values()),
                             sorted([("bios", 0x1000), (status, 0x10000)]))

    def test_bios_switch(self):
        sc = Scanner(HashDB(), crypto.Keyring(), {"save_bios": False}, log=lambda m: None)
        sc._emit(b"x" * 256, "gb", "bios", None, BytesBlob(b"", "a"), title="boot")
        self.assertEqual(sc.found, {})
        sc = Scanner(HashDB(), crypto.Keyring(), {}, log=lambda m: None)
        sc._emit(b"x" * 256, "gb", "bios", None, BytesBlob(b"", "a"), title="boot")
        self.assertEqual(len(sc.found), 1)

    def test_lzh8(self):
        # Literal tree: root with leaves 'A' and "copy 3"; distance tree: root with leaves 0 and 1.
        data = b"\x40" + (7).to_bytes(3, "little") + (1).to_bytes(2, "little")
        data += int("".join(format(v, "09b") for v in (0x180, 0x41, 0x100)).ljust(48, "0"), 2).to_bytes(6, "big")
        data += b"\0" + int("".join(format(v, "05b") for v in (0x18, 0, 1)).ljust(24, "0"), 2).to_bytes(3, "big")
        # A, copy 3 from 1 back, copy 3 from 1 back
        data += int("0" "10" "10".ljust(8, "0"), 2).to_bytes(1, "big") + bytes(8)
        self.assertEqual(codecs.lzh8_decompress(data), b"A" * 7)
        for bad in (data[:6], b"\x40\xff\xff\xff" + bytes(40)):
            with self.assertRaises((ValueError, IndexError, codecs.CodecError)):
                codecs.lzh8_decompress(bad)

    def test_unreadable_folder_is_reported(self):
        d = self.put("locked", rom=self.stripped)
        os.chmod(d, 0)
        self.addCleanup(os.chmod, d, 0o700)
        if os.access(d, os.R_OK):
            self.skipTest("running as root")
        self.assertIn("Can't read", " ".join(self.scan(d)["warnings"]))
