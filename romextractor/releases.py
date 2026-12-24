"""Which release of a game was scanned: ID, region and revision.

Collections differ between regions and revisions (different games inside,
different BIOS), so the checklist has to follow the exact release. This reads
the release from the disc or cartridge header:

- GameCube / Wii: disc ID (e.g. GAFP01; 4th letter = region), revision byte.
- Nintendo 64: cartridge ID (e.g. NPOP; 4th letter = region), revision byte.
- Nintendo DS: cartridge ID (e.g. VSOV; 4th letter = region), revision byte.
- PlayStation 2: boot serial from SYSTEM.CNF (SLES = Europe, SLUS = USA, ...).
"""
from __future__ import annotations

import re
from typing import Optional

# 4th letter of Nintendo game codes
NINTENDO_REGIONS = {
    "E": "USA", "P": "Europe", "J": "Japan", "U": "Australia", "D": "Germany", "F": "France",
    "S": "Spain", "I": "Italy", "H": "Netherlands", "K": "Korea", "W": "Taiwan", "X": "Europe",
    "Y": "Europe", "Z": "Europe", "L": "Europe", "M": "Europe", "A": "World", "B": "Brazil",
    "V": "Europe",
}
PS_REGIONS = {
    "SLES": "Europe", "SCES": "Europe", "SLUS": "USA", "SCUS": "USA", "SLPM": "Japan",
    "SLPS": "Japan", "SCPS": "Japan", "SLKA": "Korea", "SCKA": "Korea", "SLAJ": "Asia", "SCAJ": "Asia",
}
GC_MAGIC, WII_MAGIC = 0xC2339F3D, 0x5D1C9EA3


def _ascii(b: bytes) -> str:
    return b.decode("ascii", "replace") if all(0x20 <= c < 0x7F for c in b) else ""


def from_blob(blob, verified_name: str = "") -> Optional[dict]:
    """Release info if `blob` is a disc image or cartridge we can read an ID from."""
    if blob.size >= 0x440:
        h = blob.read(0, 0x20)
        magic_gc = int.from_bytes(h[0x1C:0x20], "big")
        magic_wii = int.from_bytes(h[0x18:0x1C], "big")
        if magic_gc == GC_MAGIC or magic_wii == WII_MAGIC:
            gid = _ascii(h[:6])
            if len(gid) == 6:
                return {"platform": "wii" if magic_wii == WII_MAGIC else "gc", "id": gid,
                        "region": NINTENDO_REGIONS.get(gid[3], gid[3]), "rev": h[7],
                        "title": _ascii(blob.read(0x20, 0x40).split(b"\0")[0])}
        if h[:4] == b"\x80\x37\x12\x40":            # N64, big-endian (.z64)
            hh = blob.read(0x20, 0x20)
            cart = _ascii(hh[0x1B:0x1F])
            if cart:
                return {"platform": "n64", "id": cart, "region": NINTENDO_REGIONS.get(cart[3], cart[3]),
                        "rev": hh[0x1F], "title": _ascii(hh[:0x14]).strip(), "name": verified_name}
        if blob.read(0x15C, 2) == b"\x56\xCF":       # Nintendo DS: the logo's checksum
            cart = _ascii(h[0x0C:0x10])
            if len(cart) == 4 and cart.isalnum():
                return {"platform": "nds", "id": cart, "region": NINTENDO_REGIONS.get(cart[3], cart[3]),
                        "rev": h[0x1E], "title": _ascii(h[:12].rstrip(b"\0")).strip(), "name": verified_name}
    return None


def from_system_cnf(text: str) -> Optional[dict]:
    m = re.search(r"BOOT2?\s*=\s*cdrom0?:\\?([A-Z]{4})[_-](\d{3})\.(\d{2})", text, re.I)
    if not m:
        return None
    serial = "%s-%s%s" % (m.group(1).upper(), m.group(2), m.group(3))
    return {"platform": "ps2" if "BOOT2" in text.upper() else "ps1", "id": serial,
            "region": PS_REGIONS.get(m.group(1).upper(), "?"), "rev": None, "title": ""}


def label(r: dict) -> str:
    rev = r.get("rev")
    s = "%s %s" % (r.get("region") or "?", r.get("id") or "")
    if rev:
        s += " (Rev %d)" % rev
    return s.strip()
