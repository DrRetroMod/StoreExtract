"""Decide which installed store games hold ROMs RomExtract knows how to get.

A collection module lists words that identify it (``match``). Long words are
specific ("castlevania anniversary"); short ones are not ("jaws", "rayman",
"bubsy"), and would catch Rayman Legends or Jaws Unleashed. So a short word
only counts when the store title is essentially the collection's own title.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from typing import List, Optional

from romextractor.modules import Collection, load_collections, norm

from .stores import InstalledGame

STRONG_LEN = 8
GENERIC = {"volume", "collector", "bios", "atari", "wb3", "zamn", "suzy"}
STOP = {"the", "a", "of", "and", "edition", "collection", "classic", "classics", "special", "retro", "games", "game"}


@dataclass
class Match:
    game: InstalledGame
    collection: Collection
    score: float

    @property
    def extractable(self) -> bool:
        return self.collection.status != "not-a-rom"


def _words(s: str):
    return [w for w in re.findall(r"[a-z0-9]+", norm(s)) if w not in STOP]


def _has_word(text: str, kw: str) -> bool:
    return re.search(r"(?<![a-z0-9])%s(?![a-z0-9])" % re.escape(kw), text) is not None


def _same_title(game: str, title: str) -> bool:
    g, t = set(_words(game)), set(_words(title))
    if g and g <= t:
        return True
    return difflib.SequenceMatcher(None, norm(game), norm(title)).ratio() >= 0.7


def score(game: InstalledGame, coll: Collection) -> float:
    """0 = not this collection. Higher is a more specific match."""
    if coll.id == "bios":
        return 0.0
    text = norm(game.name)
    folder = norm(game.path.rstrip("/\\").replace("\\", "/").rsplit("/", 1)[-1])
    best = 0.0
    for kw in coll.match:
        k = norm(kw)
        if not k or "." in kw or "_" in kw:         # file names: only meaningful inside the folder
            continue
        if not (_has_word(text, k) or _has_word(folder, k)):
            continue
        if len(k) >= STRONG_LEN and k not in GENERIC:
            best = max(best, float(len(k)))
        elif k not in GENERIC and (_same_title(game.name, coll.title) or _same_title(folder, coll.title)):
            best = max(best, len(k) / 2.0)
    return best


def _volume(s: str):
    m = re.search(r"(?i)\bvol(?:ume)?\.?\s*(\d+)\b", s)
    return m.group(1) if m else None


def _break_tie(g: InstalledGame, cands: List[Collection]) -> List[Collection]:
    """Two collections with the same name apart from the volume (NGPC Selection Vol. 1 and 2):
    the game's own volume number picks one."""
    vol = _volume(g.name) or _volume(g.path.rstrip("/\\").replace("\\", "/").rsplit("/", 1)[-1])
    if vol and len(cands) > 1:
        same = [c for c in cands if _volume(c.title) == vol]
        if same:
            return same
    return cands


def match_games(games: List[InstalledGame], colls: Optional[List[Collection]] = None) -> List[Match]:
    """Best collection(s) for each game. Two volumes sharing a name both come back."""
    colls = colls if colls is not None else load_collections(log=lambda m: None)
    out: List[Match] = []
    for g in games:
        scored = [(score(g, c), c) for c in colls]
        top = max((s for s, _ in scored), default=0)
        if top <= 0:
            continue
        out += [Match(g, c, top) for c in _break_tie(g, [c for s, c in scored if s == top])]
    return out
