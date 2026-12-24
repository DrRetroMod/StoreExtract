"""Finding command-line tools such as 7-Zip and zstd.

Apps opened from Finder (including RomExtract.app) get a short search path
that leaves out Homebrew and MacPorts, so those folders are also checked.
"""
from __future__ import annotations

import os
import shutil
from typing import Optional

EXTRA_DIRS = ("/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin",
              os.path.expanduser("~/.local/bin"), os.path.expanduser("~/bin"))


def which(*names: str) -> Optional[str]:
    """Full path of the first of `names` that is installed, else None."""
    path = os.environ.get("PATH", os.defpath)
    extra = os.pathsep.join(d for d in EXTRA_DIRS if d not in path.split(os.pathsep))
    for n in names:
        p = shutil.which(n, path=path + (os.pathsep + extra if extra else ""))
        if p:
            return p
    return None
