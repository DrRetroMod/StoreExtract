"""Systems the scanner can fingerprint, with the No-Intro / RetroArch names
used for database lookup and output folders."""

SYSTEMS = {
    # id: (display/No-Intro name, default extension, strong_header)
    "nes":      ("Nintendo - Nintendo Entertainment System", "nes", True),
    "fds":      ("Nintendo - Family Computer Disk System", "fds", True),
    "snes":     ("Nintendo - Super Nintendo Entertainment System", "sfc", True),
    "n64":      ("Nintendo - Nintendo 64", "z64", True),
    "gb":       ("Nintendo - Game Boy", "gb", True),
    "gbc":      ("Nintendo - Game Boy Color", "gbc", True),
    "gba":      ("Nintendo - Game Boy Advance", "gba", True),
    "gbamb":    ("Nintendo - Game Boy Advance (Multiboot)", "mb", True),
    "pokemini": ("Nintendo - Pokemon Mini", "min", True),
    "md":       ("Sega - Mega Drive - Genesis", "md", True),
    "32x":      ("Sega - 32X", "32x", True),
    "sms":      ("Sega - Master System - Mark III", "sms", True),
    "gg":       ("Sega - Game Gear", "gg", True),
    "sg1000":   ("Sega - SG-1000", "sg", False),
    "ngp":      ("SNK - Neo Geo Pocket", "ngp", True),
    "ngpc":     ("SNK - Neo Geo Pocket Color", "ngc", True),
    "coleco":   ("Coleco - ColecoVision", "col", False),
    "intv":     ("Mattel - Intellivision", "int", False),
    "a2600":    ("Atari - 2600", "a26", False),
    "a5200":    ("Atari - 5200", "a52", False),
    "a7800":    ("Atari - 7800", "a78", True),
    "lynx":     ("Atari - Lynx", "lnx", True),
    "pce":      ("NEC - PC Engine - TurboGrafx 16", "pce", False),
    "odyssey2": ("Magnavox - Odyssey2", "bin", False),
    "vb":       ("Nintendo - Virtual Boy", "vb", False),
    "bios":     ("BIOS", "bin", False),
}

# Systems that have no reliable header: only emitted when a hash matches.
HEADERLESS = {"coleco", "intv", "a2600", "a5200", "pce", "odyssey2", "sg1000", "vb"}

EXT_TO_SYSTEM = {
    "nes": "nes", "unf": "nes", "fds": "fds", "qd": "fds", "sfc": "snes", "smc": "snes",
    "z64": "n64", "n64": "n64", "v64": "n64", "gb": "gb", "gbc": "gbc", "gba": "gba",
    "mb": "gbamb", "min": "pokemini", "md": "md", "gen": "md", "smd": "md", "68k": "md",
    "sgd": "md", "32x": "32x", "sms": "sms", "gg": "gg", "sg": "sg1000", "ngp": "ngp",
    "ngc": "ngpc", "col": "coleco", "cv": "coleco", "rom": None, "int": "intv",
    "a26": "a2600", "a52": "a5200", "a78": "a7800", "lnx": "lynx", "pce": "pce", "vb": "vb",
}


def system_name(sid):
    return SYSTEMS.get(sid, (sid,))[0]


def system_ext(sid):
    return SYSTEMS.get(sid, ("", "bin"))[1]


def system_from_dbname(name):
    """Map a RetroArch .rdb / DAT header name to a system id."""
    low = name.lower()
    for sid, (full, _e, _s) in SYSTEMS.items():
        if full.lower() == low:
            return sid
    if "multiboot" in low:
        return "gbamb"
    for sid, (full, _e, _s) in SYSTEMS.items():
        if full.lower() in low:
            return sid
    return None
