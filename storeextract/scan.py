"""Turn what the user points a scan at into the games worth scanning.

RomExtract's engine looks at every file it is given. That is right for a ROM folder and wrong for
a games drive, where one folder holds hundreds of installs and 99% of the files are not ROMs. So
before any scan, folders are read as store libraries (Steam, Epic, GOG, Amazon, or a folder holding
those), each game is matched to a collection, and only the games a collection knows are scanned."""
import os
from typing import Callable, List

from .matching import match_games
from .stores import InstalledGame, _gog_info, folder_games


def expand_inputs(paths: List[str], log: Callable[[str], None] = lambda m: None, colls=None) -> List[str]:
    """Files stay as they are. A folder becomes the matched games inside it (or itself, when it is
    one game). Games no collection knows are left out, and the log says so."""
    keep: List[str] = []
    for p in paths:
        ap = os.path.abspath(os.path.expanduser(p))
        if not os.path.isdir(ap):
            keep.append(p)
            continue
        own = _gog_info(ap) or InstalledGame("folder", os.path.basename(ap.rstrip("/\\")), ap)
        found = match_games([own], colls)
        games = [own] if found else folder_games([ap])
        if not found:
            found = match_games(games, colls)
        todo, skipped = [], []
        for m in found:
            (todo if m.extractable else skipped).append(m)
        for m in skipped:
            log("Skipping %s: %s" % (m.game.name, m.collection.how or "no ROM inside"))
        paths_here = list(dict.fromkeys(m.game.path for m in todo))
        known = {m.game.path for m in found}
        left = [g for g in games if g.path not in known]
        if len(games) > 1 or (games and games[0].path != ap):
            log("%s: %d game(s) found, %d hold ROMs StoreExtract knows%s" % (
                os.path.basename(ap) or ap, len(games), len(paths_here),
                "; %d others are not looked at" % len(left) if left else ""))
        if not paths_here and not skipped:
            log("Nothing in %s matches a known ROM collection" % ap)
        keep += paths_here
    return list(dict.fromkeys(keep))
