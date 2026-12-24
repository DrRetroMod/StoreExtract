"""BIOS / boot ROM identification by MD5 (well-known emulator BIOS files),
used alongside any BIOS entries in loaded DATs (isbios / resource)."""
from __future__ import annotations

import hashlib
import zlib

# md5: (emulator filename, system id, description)
KNOWN = {
    "d87d876c4391935c9d48ef352a3ff02d": ("ngp_bios.ngp", "ngp", "Neo Geo Pocket BIOS"),
    "3655aacebb43a963607d4cf821fc1301": ("ngpcbios.rom", "ngpc", "Neo Geo Pocket Color BIOS"),
    "2c66f5911e5b42b8ebe113403548eee7": ("coleco.rom", "coleco", "[BIOS] ColecoVision (USA, Europe)"),
    "62e761035cb657903761800f4437b8af": ("exec.bin", "intv", "Intellivision Executive ROM"),
    "0cd5946c6473e42e8e4c2137785e427f": ("grom.bin", "intv", "Intellivision Graphics ROM"),
    "2e72a9a2b897d330a35c8b07a6146c52": ("ecs.bin", "intv", "Intellivision ECS ROM"),
    "a860e8c0b6d573d191e4ec7db1b1e4f6": ("gba_bios.bin", "gba", "Game Boy Advance BIOS"),
    "32fbbd84168d3482956eb3c5051637f5": ("gb_bios.bin", "gb", "Game Boy boot ROM (DMG)"),
    "dbfce9db9deaa2567f6a84fde55f9680": ("gbc_bios.bin", "gbc", "Game Boy Color boot ROM"),
    # Only in Pokemon Stadium 2: 1,008 bytes, with no startup animation.
    "99ef61da48d0d05b5337b237543bc1e8": ("cgb_boot_stadium2.bin", "gbc", "Pokemon Stadium 2 GBC boot ROM"),
    "71a378e71ff30b2d8a1f02bf5c7896aa": ("mgb_boot.bin", "gb", "Game Boy Pocket boot ROM (MGB)"),
    "a8f84a0ac44da5d3f0ee19f9cea80a8c": ("dmg0_boot.bin", "gb", "Game Boy boot ROM (early DMG0)"),
    "d574d4f9c12f305074798f54c091a8b4": ("sgb_boot.bin", "gb", "Super Game Boy boot ROM"),
    "e0430bca9925fb9882148fd2dc2418c1": ("sgb2_boot.bin", "gb", "Super Game Boy 2 boot ROM"),
    "ca30b50f880eb660a320674ed365ef7a": ("disksys.rom", "fds", "Famicom Disk System BIOS"),
    "1e4fb124a3a886865acb574f388c803d": ("bios.min", "pokemini", "Pokemon mini BIOS"),
    "281f20ea4320404ec820fb7ec0693b38": ("5200.rom", "a5200", "Atari 5200 BIOS"),
    "0763f1ffb006ddbe32e52d497ee848ae": ("7800 BIOS (U).rom", "a7800", "Atari 7800 BIOS (USA)"),
    "672e104c3be3a238301aceffc3b23fd6": ("bios.gg", "gg", "Game Gear BIOS"),
    # Not a console BIOS, but emulators ask for it as one (Genesis Plus GX).
    "b4e76e416b887f4e7413ba76fa735f16": ("sk2chip.bin", "md", "Sonic & Knuckles Sonic 2 patch ROM"),
}


# Other known versions, by (CRC32, size). Official re-releases often carry a
# BIOS that differs from the original chip by a few bytes; these are named so
# they aren't mistaken for the original or left unidentified.
KNOWN_CRC = {
    (0x1C7AE5D5, 8192): ("disksys (older RAM adapter).rom", "fds", "Famicom Disk System BIOS (older RAM adapter)"),
    (0x5E607DCF, 8192): ("disksys.rom", "fds", "Famicom Disk System BIOS"),
    (0x4DF24A6C, 8192): ("disksys (Twin Famicom).rom", "fds", "Famicom Disk System BIOS (Sharp Twin Famicom)"),
    (0x0BA8D953, 8192): ("disksys (Nintendo emulator).rom", "fds", "Famicom Disk System BIOS (Animal Crossing / Wii / Wii U VC version)"),
    (0x6C1BCC70, 8192): ("disksys (Famicom Mini).rom", "fds", "Famicom Disk System BIOS (Famicom Mini, GBA version)"),
    (0x17E30673, 8192): ("disksys (3DS VC).rom", "fds", "Famicom Disk System BIOS (3DS Virtual Console version)"),
    (0x34E2B2C7, 8192): ("disksys (3DS VC Murasame).rom", "fds", "Famicom Disk System BIOS (3DS VC, Nazo no Murasamejou version)"),
    (0x7D8F0C3C, 8192): ("disksys (Game & Watch).rom", "fds", "Famicom Disk System BIOS (Game & Watch: Super Mario Bros. version)"),
}

# Emulators sometimes ship a BIOS with a few bytes changed (hooks for the
# emulator). If a file starts with one of these known patched copies, the
# original is restored by putting the listed bytes back, then checked by MD5.
# md5 of patched copy: (size, [(offset, original byte)], md5 after restoring)
PATCHED = {
    # Animal Crossing (GameCube): famicom.arc/noise.bin starts with the FDS BIOS
    # with 7 bytes changed (0x42 traps for the emulator's disk routines).
    "dbd09385a1c91eca902549fac83e2b8b": (8192, [(0x239, 0x85), (0x406, 0x85), (0x73E, 0xA2), (0x73F, 0xB2),
                                                (0x740, 0xCA), (0x7A4, 0x4C), (0xEF4, 0xA5)],
                                         "ca30b50f880eb660a320674ed365ef7a"),
    # Pokemon Box: Ruby & Sapphire (GameCube): main.dol holds the GBA BIOS used
    # by its GBA emulator, with two instructions (6 bytes) changed.
    "672ea0bf0ffb91095c7a9ed4ee512aa2": (16384, [(0x340, 0x04), (0x342, 0x00), (0x343, 0x1B),
                                                 (0x348, 0x02), (0x34A, 0x00), (0x34B, 0xEB)],
                                         "a860e8c0b6d573d191e4ec7db1b1e4f6"),
    # Intellivision Lives! (PS2/GameCube): the Executive ROM has one byte changed
    # and the GROM's title screen text reads "Intellivision presents / Copyright 1997".
    "833011704a9c05812309de8443780866": (8192, [(0x1CD3, 0xD2)], "62e761035cb657903761800f4437b8af"),
    "a4f5ef21e563c0a63bf9306e691459db": (2048, list(zip(range(0x6A8, 0x6BA), b"Mattel Electronics"))
                                         + list(zip(range(0x6CD, 0x6DC), b"r @ 1984 Mattel")),
                                         "0cd5946c6473e42e8e4c2137785e427f"),
}
_PATCHED_SIZES = sorted({v[0] for v in PATCHED.values()})

# Derived BIOS files: another console's BIOS made by editing one that was found.
# Only made when "Derive BIOS files" is switched on (off by default), and kept
# only when the result is exactly the known BIOS.
# as-found md5 -> [(patches, result md5, how)]
DERIVED = {
    # Pokemon Stadium 1/2 carry the Game Boy Pocket boot ROM; the original Game
    # Boy's differs in one byte (the value it leaves in register A: 01, not FF).
    "71a378e71ff30b2d8a1f02bf5c7896aa": [([(0xFD, 0x01)], "32fbbd84168d3482956eb3c5051637f5",
                                          "byte 0xFD changed from FF to 01, which turns the Game Boy Pocket "
                                          "boot ROM into the original Game Boy's")],
}


def derive(data: bytes):
    """[(derived bytes, how)] for a BIOS DERIVED knows."""
    out = []
    for patches, target, how in DERIVED.get(hashlib.md5(data).hexdigest(), []):
        d = bytearray(data)
        for off, val in patches:
            d[off] = val
        if hashlib.md5(d).hexdigest() == target:
            out.append((bytes(d), how))
    return out


EDITED = " (as found, edited by the collection)"      # in the name of a BIOS that matches nothing as it is


def is_match(row: dict) -> bool:
    """The one rule for a tick, everywhere: is this ROM an exact match for a
    known dump? `row` is a result, or anything with its status and name."""
    return row.get("status") == "verified" or (row.get("status") == "bios" and EDITED not in (row.get("name") or ""))


def restore_patched(chunk: bytes):
    """The original BIOS if chunk is a known emulator-patched copy, else None."""
    ent = PATCHED.get(hashlib.md5(chunk).hexdigest())
    if not ent or ent[0] != len(chunk):
        return None
    fixed = bytearray(chunk)
    for off, val in ent[1]:
        fixed[off] = val
    return bytes(fixed) if hashlib.md5(fixed).hexdigest() == ent[2] else None


def unpatch_at_start(read):
    """read(off, n) -> bytes. Returns (restored data, patched md5) or None."""
    for size in _PATCHED_SIZES:
        head = read(0, size)
        if len(head) != size:
            continue
        m = hashlib.md5(head).hexdigest()
        ent = PATCHED.get(m)
        if not ent:
            continue
        fixed = bytearray(head)
        for off, val in ent[1]:
            fixed[off] = val
        if hashlib.md5(fixed).hexdigest() == ent[2]:
            return bytes(fixed), m
    return None


# How a BIOS starts, for ones that sit in the middle of an emulator's program
# file. Found without a BIOS folder; the whole file is still checked by MD5.
SIGNATURES = [
    (bytes.fromhex("180000ea040000ea4c0000ea020000ea"), 16384, "gba_bios.bin", "gba", "Game Boy Advance BIOS"),
]


def embedded(blob):
    """Yield (offset, ref) for each BIOS in SIGNATURES, as it should be or as
    a known patched copy."""
    for sig, size, name, system, title in SIGNATURES:
        for pos in blob.iter_find(sig):
            chunk = blob.read(pos, size)
            if len(chunk) == size and (identify(chunk) or restore_patched(chunk)):
                yield pos, {"size": size, "name": name, "system": system, "title": title}


def identify(data: bytes):
    if len(data) > 1 << 20:
        return None
    m = hashlib.md5(data).hexdigest()
    k = KNOWN.get(m) or KNOWN_CRC.get((zlib.crc32(data) & 0xFFFFFFFF, len(data)))
    if k:
        return {"file": k[0], "system": k[1], "name": k[2]}
    return None


_FOLDER_SYSTEMS = (
    ("game boy advance", "gba"), ("gameboy advance", "gba"), ("game boy color", "gbc"),
    ("gameboy color", "gbc"), ("super game boy", "gb"), ("game boy", "gb"), ("gameboy", "gb"),
    ("disk system", "fds"), ("famicom disk", "fds"), ("pokemon mini", "pokemini"),
    ("pokémon mini", "pokemini"), ("game gear", "gg"), ("master system", "sms"),
    ("mega drive", "md"), ("megadrive", "md"), ("genesis", "md"), ("neo geo pocket color", "ngpc"),
    ("neo geo pocket", "ngp"), ("colecovision", "coleco"), ("intellivision", "intv"),
    ("atari 5200", "a5200"), ("atari 7800", "a7800"), ("atari lynx", "lynx"), ("lynx", "lynx"),
    ("pc engine", "pce"), ("turbografx", "pce"), ("odyssey", "odyssey2"), ("virtual boy", "vb"),
    ("gb_bios", "gb"), ("gbc_bios", "gbc"), ("gba_bios", "gba"), ("sgb", "gb"), ("dmg", "gb"),
    ("cgb", "gbc"), ("agb", "gba"),
)


def guess_system(name: str, data: bytes = b""):
    n = (name or "").lower()
    for key, sid in _FOLDER_SYSTEMS:
        if key in n:
            return sid
    for key, sid in (("ngpc", "ngpc"), ("ngp", "ngp"), ("ngc", "ngpc"), ("neopop", "ngpc"), ("coleco", "coleco"),
                     ("exec", "intv"), ("grom", "intv"), ("cgb", "gbc"), ("dmg", "gb"),
                     ("agb", "gba"), ("gba", "gba"), ("sgb", "gb"), ("disksys", "fds"),
                     ("mini", "pokemini"), ("5200", "a5200"), ("7800", "a7800")):
        if key in n:
            return sid
    return "bios"


# ------------------------------------------------- reference BIOS library ---
# Any folder of BIOS files you own (RetroArch's "system" folder, a BIOS
# collection) becomes a set of fingerprints: size, MD5 and a distinctive
# 16-byte window. Every scanned file is searched for those windows, so a BIOS
# embedded inside an emulator, executable or save state is found and checked
# by MD5. Fingerprints are built and cached locally; no BIOS data is copied.
import json
import os
from array import array

MIN_BIOS, MAX_BIOS = 256, 4 << 20


def default_system_dirs():
    home = os.path.expanduser("~")
    cands = [
        os.path.join(home, "Library/Application Support/RetroArch/system"),
        os.path.join(home, "Documents/RetroArch/system"),
        os.path.join(home, ".config/retroarch/system"),
        os.path.join(home, ".var/app/org.libretro.RetroArch/config/retroarch/system"),
        os.path.join(home, "AppData/Roaming/RetroArch/system"),
    ]
    return [d for d in cands if os.path.isdir(d)]


def _pick_window(head: bytes):
    """A distinctive 16-byte window (offset multiple of 16) and its anchor."""
    for k in range(0, len(head) - 16, 16):
        w = head[k:k + 16]
        if len(set(w)) >= 10 and len(set(w[:4])) == 4:
            return k, w
    return None


def _looks_like_text(head: bytes) -> bool:
    if not head:
        return True
    printable = sum(1 for b in head[:1024] if 32 <= b < 127 or b in (9, 10, 13))
    return printable > 0.9 * min(len(head), 1024)


class BiosLibrary:
    def __init__(self):
        self.by_anchor = {}          # uint32 (LE) -> [entry]
        self.count = 0

    @classmethod
    def build(cls, dirs, cache_path=None, log=print):
        lib = cls()
        cache = {}
        if cache_path and os.path.exists(cache_path):
            try:
                with open(cache_path) as f:
                    cache = json.load(f)
            except (OSError, ValueError):
                cache = {}
        new_cache, seen = {}, set()
        for root in dirs:
            root = os.path.expanduser(root)
            for dp, dn, fn in os.walk(root):
                dn[:] = [d for d in dn if not d.startswith(".")]
                for name in fn:
                    p = os.path.join(dp, name)
                    try:
                        st = os.stat(p)
                    except OSError:
                        continue
                    if not (MIN_BIOS <= st.st_size <= MAX_BIOS):
                        continue
                    key = "%s|%d|%d" % (p, st.st_size, int(st.st_mtime))
                    ent = cache.get(key)
                    if ent is None:
                        try:
                            with open(p, "rb") as f:
                                data = f.read()
                        except OSError:
                            continue
                        head = data[:8192]
                        pick = None if (head[:2] == b"PK" or _looks_like_text(head)) else _pick_window(head)
                        ent = None if pick is None else {
                            "md5": hashlib.md5(data).hexdigest(), "size": st.st_size,
                            "k": pick[0], "sig": pick[1].hex(), "name": name,
                            "system": guess_system(os.path.relpath(p, root) + "/" + name)}
                        ent = ent or {"skip": True}
                    new_cache[key] = ent
                    if ent.get("skip") or ent["md5"] in seen:
                        continue
                    seen.add(ent["md5"])
                    e = dict(ent, sig=bytes.fromhex(ent["sig"]))
                    lib.by_anchor.setdefault(int.from_bytes(e["sig"][:4], "little"), []).append(e)
                    lib.count += 1
        if cache_path:
            try:
                with open(cache_path, "w") as f:
                    json.dump(new_cache, f)
            except OSError:
                pass
        return lib

    def search(self, data: bytes):
        """Yield (offset, entry) for every reference BIOS found inside data."""
        if not self.by_anchor or len(data) < MIN_BIOS:
            return
        anchors = set(self.by_anchor)
        hits = set()
        for phase in range(4):
            n = (len(data) - phase) // 4 * 4
            if n <= 0:
                continue
            a = array("I")
            a.frombytes(data[phase:phase + n])
            if a.itemsize != 4:
                return
            if a.typecode and array("I", [1]).tobytes() != b"\1\0\0\0":
                a.byteswap()             # big-endian host: compare as little-endian
            hits |= anchors.intersection(a)
        done = set()
        for anchor in hits:
            word = anchor.to_bytes(4, "little")
            pos = data.find(word)
            while pos >= 0:
                for e in self.by_anchor[anchor]:
                    base = pos - e["k"]
                    if base < 0 or base + e["size"] > len(data) or (base, e["md5"]) in done:
                        continue
                    if data[pos:pos + 16] != e["sig"]:
                        continue
                    chunk = data[base:base + e["size"]]
                    if hashlib.md5(chunk).hexdigest() == e["md5"] or \
                            hashlib.md5(restore_patched(chunk) or b"").hexdigest() == e["md5"]:
                        done.add((base, e["md5"]))
                        yield base, e
                pos = data.find(word, pos + 1)
