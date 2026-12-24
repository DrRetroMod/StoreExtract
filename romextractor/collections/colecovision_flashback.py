"""ColecoVision Flashback (Steam): the 40 cartridges are stored back-to-back
in a single file called AUTO. This module shows the Python module format: it
adds an unpacker that cuts the file at known offsets. The generic scanner then
verifies each piece by hash (No-Intro, or the RED-Project DAT for the [b]
dumps), and falls back to the names below for pieces no DAT knows.

Offsets from the community extractor by ZetTheLegendaryHero.
"""

MODULE = {
    "id": "colecovision-flashback",
    "title": "ColecoVision Flashback",
    "group": "Coleco",
    "platform": "Steam",
    "source": "Steam install folder (contains the file AUTO)",
    "how": "Point at the Steam install folder. The 40 cartridges are packed back-to-back in the file AUTO; "
           "they are cut out at known offsets and verified. The collection ships some bad dumps ([b]); "
           "add the RED-Project DAT to name those exactly.",
    "needs": [],
    "status": "supported",
    "versions": [
        {"label": "Installer (CV40-121514.exe)", "ids": [], "tested": True, "found": "40/40 + BIOS"},
        {"label": "Steam", "ids": [], "tested": False},
    ],
    "match": ["colecovision flashback", "coleco"],
    "expected": [],  # filled below
}

_PIECES = [
    (0x01740, 0x0573F, "Antarctic Adventure"), (0x05740, 0x0973F, "Aquattack"),
    (0x09740, 0x0D73F, "Brain Strainers"), (0x0D740, 0x1373F, "Bump 'n' Jump"),
    (0x13740, 0x1773F, "Choplifter!"), (0x17740, 0x1B73F, "Cosmic Avenger"),
    (0x1B740, 0x1F73F, "Evolution"), (0x1F740, 0x2373F, "Fathom"),
    (0x23740, 0x2773F, "Flipper Slipper"), (0x27740, 0x2F73F, "Fortune Builder"),
    (0x2F740, 0x3373F, "Frantic Freddy"), (0x33740, 0x3973F, "Frenzy"),
    (0x39740, 0x3D73F, "Gateway to Apshai"), (0x3D740, 0x4173F, "Gust Buster"),
    (0x41740, 0x4573F, "Jumpman Junior"), (0x45740, 0x4B73F, "Jungle Hunt"),
    (0x4B740, 0x5173F, "Miner 2049er Starring Bounty Bob"), (0x51740, 0x5573F, "Moonsweeper"),
    (0x55740, 0x5973F, "Mountain King"), (0x59740, 0x6153F, "Ms. Space Fury"),
    (0x61540, 0x6553F, "Nova Blast"), (0x65540, 0x6953F, "Oil's Well"),
    (0x69540, 0x6D53F, "Omega Race"), (0x6D540, 0x7153F, "Pepper II"),
    (0x71540, 0x7553F, "Quest for Quintana Roo"), (0x75540, 0x7953F, "Rolloverture"),
    (0x79540, 0x7D53F, "Sammy Lightfoot"), (0x7D540, 0x8153F, "Sir Lancelot"),
    (0x81540, 0x8753F, "Slurpy"), (0x87540, 0x8B53F, "Space Fury"),
    (0x8B540, 0x8F53F, "Space Panic"), (0x8F540, 0x9353F, "Squish'em Featuring Sam"),
    (0x93540, 0x9753F, "Super Cross Force"), (0x97540, 0x9D53F, "The Heist"),
    (0x9D540, 0xA153F, "Threshold"), (0xA1540, 0xA553F, "Tournament Tennis"),
    (0xA5540, 0xA953F, "Venture"), (0xA9540, 0xAF53F, "War Room"),
    (0xAF540, 0xB353F, "Wing War"), (0xB3540, 0xB953F, "Zaxxon"),
]

MODULE["expected"] = [
    "Antarctic Adventure (USA, Europe)", "Aquattack (USA)", "Brain Strainers (USA)",
    "Bump 'n' Jump (USA, Europe)", "Choplifter! (USA)", "Cosmic Avenger (USA, Europe)",
    "Evolution (Canada)", "Fathom (USA)", "Flipper Slipper (USA, Europe)", "Fortune Builder (USA)",
    "Frantic Freddy (USA)", "Frenzy (USA, Europe)", "Gateway to Apshai (USA, Europe)",
    "Gust Buster (USA)", "Heist, The (USA)", "Jumpman Junior (USA, Europe)", "Jungle Hunt (USA)",
    "Miner 2049er Starring Bounty Bob (USA, Europe) (v1.1)", "Moonsweeper (USA, Europe)",
    "Mountain King (USA)", "Ms. Space Fury", "Nova Blast (USA, Europe)", "Oil's Well (USA)",
    "Omega Race (USA, Europe)", "Pepper II (USA, Europe)", "Quest for Quintana Roo (USA)",
    "Rolloverture (USA)", "Sammy Lightfoot (USA)", "Sir Lancelot (USA)", "Slurpy (USA)",
    "Space Fury (USA, Europe)", "Space Panic (USA, Europe)", "Squish'em Featuring Sam (USA)",
    "Super Cross Force (USA, Europe)", "Threshold (USA)", "Tournament Tennis (USA)",
    "Venture (USA, Europe)", "War Room (USA)", "Wing War (USA)", "Zaxxon (USA, Europe)",
]

# The Steam installer itself (CV40-121514.exe, version 121514) holds the BIOS
# and all 40 cartridges uncompressed. Offsets and the edit tables below are from
# the same community extractor; every piece is still verified by hash.
MODULE["splices"] = [{"file": "CV40-121514.exe", "size": 5944320, "games": [
        {"name": 'ColecoVision BIOS', "system": "coleco", "sections": [["0x4772C", "0x2000"]]},
        {"name": 'Antarctic Adventure (USA, Europe)', "system": "coleco", "sections": [["0x54D40", "0x4000"]]},
        {"name": 'Aquattack (USA)', "system": "coleco", "sections": [["0x58D40", "0x4000"]]},
        {"name": 'Brain Strainers (USA)', "system": "coleco", "sections": [["0x5CD40", "0x4000"]]},
        {"name": "Bump 'N' Jump (USA, Europe)", "system": "coleco", "sections": [["0x60D40", "0x5000"]]},
        {"name": 'Choplifter! (USA)', "system": "coleco", "sections": [["0x66D40", "0x4000"]]},
        {"name": 'Cosmic Avenger (USA, Europe)', "system": "coleco", "sections": [["0x6AD40", "0x4000"]]},
        {"name": 'Evolution (Canada)', "system": "coleco", "sections": [["0x6ED40", "0x4000"]]},
        {"name": 'Fathom (USA)', "system": "coleco", "sections": [["0x72D40", "0x4000"]]},
        {"name": 'Flipper Slipper (USA, Europe)', "system": "coleco", "sections": [["0x76D40", "0x4000"]]},
        {"name": 'Fortune Builder (USA)', "system": "coleco", "sections": [["0x7AD40", "0x8000"]]},
        {"name": 'Frantic Freddy (USA)', "system": "coleco", "sections": [["0x82D40", "0x4000"]]},
        {"name": 'Frenzy (USA, Europe)', "system": "coleco", "sections": [["0x86D40", "0x5000"]]},
        {"name": 'Gateway to Apshai (USA, Europe)', "system": "coleco", "sections": [["0x8CD40", "0x3000"]]},
        {"name": 'Gust Buster (USA)', "system": "coleco", "sections": [["0x90D40", "0x4000"]]},
        {"name": 'Jumpman Junior (USA, Europe)', "system": "coleco", "sections": [["0x94D40", "0x4000"]]},
        {"name": 'Jungle Hunt (USA)', "system": "coleco", "sections": [["0x98D40", "0x6000"]]},
        {"name": 'Miner 2049er Starring Bounty Bob (USA, Europe) (v1.1)', "system": "coleco", "sections": [["0x9ED40", "0x6000"]]},
        {"name": 'Moonsweeper (USA, Europe)', "system": "coleco", "sections": [["0xA4D40", "0x4000"]]},
        {"name": 'Mountain King (USA)', "system": "coleco", "sections": [["0xA8D40", "0x4000"]]},
        {"name": 'Ms. Space Fury', "system": "coleco", "sections": [["0xACD40", "0x7E00"]]},
        {"name": 'Nova Blast (USA, Europe)', "system": "coleco", "sections": [["0xB4B40", "0x3000"]]},
        {"name": "Oil's Well (USA)", "system": "coleco", "sections": [["0xB8B40", "0x4000"]]},
        {"name": 'Omega Race (USA, Europe)', "system": "coleco", "sections": [["0xBCB40", "0x4000"]]},
        {"name": 'Pepper II (USA, Europe)', "system": "coleco", "sections": [["0xC0B40", "0x4000"]]},
        {"name": 'Quest for Quintana Roo (USA)', "system": "coleco", "sections": [["0xC4B40", "0x4000"]]},
        {"name": 'Rolloverture (USA)', "system": "coleco", "sections": [["0xC8B40", "0x4000"]]},
        {"name": 'Sammy Lightfoot (USA)', "system": "coleco", "sections": [["0xCCB40", "0x4000"]]},
        {"name": 'Sir Lancelot (USA)', "system": "coleco", "sections": [["0xD0B40", "0x4000"]]},
        {"name": 'Slurpy (USA)', "system": "coleco", "sections": [["0xD4B40", "0x39C0"]]},
        {"name": 'Space Fury (USA, Europe)', "system": "coleco", "sections": [["0xDAB40", "0x4000"]]},
        {"name": 'Space Panic (USA, Europe)', "system": "coleco", "sections": [["0xDEB40", "0x4000"]]},
        {"name": "Squish'em Featuring Sam (USA)", "system": "coleco", "sections": [["0xE2B40", "0x4000"]]},
        {"name": 'Super Cross Force (USA, Europe)', "system": "coleco", "sections": [["0xE6B40", "0x3000"]]},
        {"name": 'Heist, The (USA)', "system": "coleco", "sections": [["0xEAB40", "0x6000"]]},
        {"name": 'Threshold (USA)', "system": "coleco", "sections": [["0xF0B40", "0x4000"]]},
        {"name": 'Tournament Tennis (USA)', "system": "coleco", "sections": [["0xF4B40", "0x4000"]]},
        {"name": 'Venture (USA, Europe).', "system": "coleco", "sections": [["0xF8B40", "0x4000"]]},
        {"name": 'War Room (USA)', "system": "coleco", "sections": [["0xFCB40", "0x6000"]]},
        {"name": 'Wing War (USA)', "system": "coleco", "sections": [["0x102B40", "0x4000"]]},
        {"name": 'Zaxxon (USA, Europe)', "system": "coleco", "sections": [["0x106B40", "0x6000"]]},
]}]

# Bytes the collection changed in 13 games. With "Undo known collection edits"
# on, they are put back and the game then matches No-Intro; the as-found copy
# matches the RED-Project DAT (as "(Alt)") and is kept in _As Found.
MODULE["repairs"] = [
    {"crc": "275a7013", "patch": [[6779, 255], [16383, 127]], "why": "changed by the collection: Aquattack (USA)"},
    {"crc": "dff01cf7", "patch": [[16382, 255]], "why": "changed by the collection: Evolution (Canada)"},
    {"crc": "9eb58823", "patch": [[16383, 0]], "why": "changed by the collection: Fathom (USA)"},
    {"crc": "7e97a22e", "patch": [[16383, 9]], "why": "changed by the collection: Flipper Slipper (USA, Europe)"},
    {"crc": "f2cac67c", "patch": [[7545, 255], [7547, 255], [7548, 255], [7549, 255], [8187, 255], [8189, 255], [16383, 0]], "why": "changed by the collection: Gust Buster (USA)"},
    {"crc": "e8858484", "patch": [[17533, 255]], "why": "changed by the collection: Jungle Hunt (USA)"},
    {"crc": "9921ecb5", "patch": [[16382, 255]], "why": "changed by the collection: Omega Race (USA, Europe)"},
    {"crc": "e4585c0a", "patch": [[6909, 255], [8573, 255], [16383, 79]], "why": "changed by the collection: Rolloverture (USA)"},
    {"crc": "c5f69a1b", "patch": [[16369, 255], [16370, 255], [16371, 255], [16372, 255], [16373, 255], [16374, 255], [16375, 255], [16376, 255], [16377, 255], [16378, 255], [16379, 255], [16380, 255], [16381, 255], [16382, 255]], "why": "changed by the collection: Sammy Lightfoot (USA)"},
    {"crc": "dd76775d", "patch": [[6605, 255], [8697, 255], [16382, 65], [16383, 57]], "why": "changed by the collection: Sir Lancelot (USA)"},
    {"crc": "6c82e0cc", "patch": [[16382, 110], [16383, 32]], "why": "changed by the collection: Squish'em Featuring Sam (USA)"},
    {"crc": "6f2e2d84", "patch": [[4198, 72], [24574, 112], [24575, 102]], "why": "changed by the collection: Heist, The (USA)"},
    {"crc": "04eeef44", "patch": [[16383, 0]], "why": "changed by the collection: Wing War (USA)"},
]
MODULE["source"] = "Steam install folder (contains the file AUTO) or the installer CV40-121514.exe"
MODULE["bios"] = ["[BIOS] ColecoVision (USA, Europe)"]


def register(api):
    def probe(blob, ctx):
        return blob.basename == "AUTO" and 0xB9540 <= blob.size <= 0xC0000

    def open_(blob, ctx):
        out = []
        for start, end, name in _PIECES:
            piece = blob.slice(start, end - start + 1, "%s (AUTO @0x%X)" % (name, start))
            piece.assumed_system = "coleco"
            piece.assumed_name = name + " (ColecoVision Flashback)"
            out.append(piece)
        return out

    api.register_unpacker(api.Unpacker("coleco-flashback-auto", probe, open_,
                                       description="ColecoVision Flashback AUTO file"), first=True)
