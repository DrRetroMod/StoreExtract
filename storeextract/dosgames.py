"""DOS and ScummVM games: the game's own files, without the DOSBox or ScummVM that ships beside them.

GOG, Steam and Amazon sell old DOS and SCUMM games packed with an emulator (DOSBox, ScummVM). The
game data is what a standalone ScummVM or DOSBox needs, so that is what gets copied, whether the game
is installed or still inside its GOG installer (read from the installer's file list, not unpacked).

A game is recognised by the emulator that ships with it, or, for ScummVM, by ScummVM itself when it is
installed (``scummvm --detect``). There is no hash list to check these against, so unless ScummVM
confirmed the game they are marked as recognised by their files, not hash-checked."""
import fnmatch
import os
import re
import subprocess
import time
from typing import Callable, Iterable, List, Optional

from . import ports
from .stores import folder_games

BUDGET = 240          # seconds ScummVM may spend looking at games in one scan
PORTS = {"ScummVM": ["ScummVM"], "DOSBox": ["DOSBox", "DOSBox Staging", "DOSBox-X"]}

# what ships beside the game and is not the game
EXCLUDE = ["dosbox/*", "scummvm/*", "common/scummvm/*", "common/dosbox/*", "graphics/*", "__redist/*", "tmp/*",
           "app/__support/*", "__support/*", "app/webcache.zip", "webcache.zip", "launcher.exe", "fuel.json",
           "goggame-*", "app/goggame-*", "unins0*", "gogdosconfig.exe", "*.lnk", ".ds_store", "thumbs.db",
           "app/saves/*", "saves/dummy.txt", "commonappdata/*", "dependencies/*", "app/dependencies/*", "dosbox.exe", "scummvm.exe", "sdl*.dll"]
SCUMMVM_PATHS = ("/Applications/ScummVM.app/Contents/MacOS/scummvm", "/opt/homebrew/bin/scummvm",
                 "/usr/local/bin/scummvm", os.path.expanduser("~/Applications/ScummVM.app/Contents/MacOS/scummvm"))


def scummvm_tool() -> Optional[str]:
    from shutil import which
    for p in [which("scummvm")] + list(SCUMMVM_PATHS):
        if p and os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


_DETECT_ROW = re.compile(r"^(\S+)\s{2,}(.+?)\s{2,}(\S.*)$")


def scummvm_detect(folder: str, timeout: int = 30) -> List[tuple]:
    """[(game id, description)] ScummVM recognises under ``folder``."""
    tool = scummvm_tool()
    if not tool:
        return []
    try:
        r = subprocess.run([tool, "--detect", "--recursive", "--path=" + folder], capture_output=True, text=True,
                           errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return []
    out = []
    for line in r.stdout.splitlines():
        m = _DETECT_ROW.match(line)
        if m and m.group(1) != "GameID" and not set(m.group(1)) <= {"-"}:
            out.append((m.group(1), m.group(2).strip()))
    return out


def kind_of(rel_names: Iterable[str]) -> Optional[str]:
    """"ScummVM", "DOSBox" or None, from a game's relative file paths (forward slashes).
    Only the places an emulator is shipped count, so a library holding many games is never one game."""
    scumm = dos = False
    for n in rel_names:
        low = n.lower()
        parts = low.split("/")
        base = parts[-1]
        if low.startswith(("scummvm/", "common/scummvm/")) or (base in ("scummvm.exe", "scummvm.ini") and len(parts) <= 2):
            scumm = True
        elif low.startswith(("dosbox/", "common/dosbox/")) or (len(parts) <= 2 and (
                base == "dosbox.exe" or fnmatch.fnmatch(base, "dosbox*.conf"))):
            dos = True
    return "ScummVM" if scumm else "DOSBox" if dos else None


def wanted(rel: str) -> bool:
    low = rel.lower().replace("\\", "/")
    if low.startswith("app/"):
        low = low[4:]
    return not any(fnmatch.fnmatch(low, x) or fnmatch.fnmatch(low.rsplit("/", 1)[-1], x) for x in EXCLUDE) \
        and not low.endswith("/")


def _shallow(path: str) -> List[str]:
    """Relative paths of the files within two folders of ``path``."""
    out = []
    try:
        for n in os.listdir(path):
            p = os.path.join(path, n)
            if os.path.isfile(p):
                out.append(n)
            elif os.path.isdir(p) and not os.path.islink(p):
                for m in os.listdir(p):
                    q = os.path.join(p, m)
                    if os.path.isfile(q):
                        out.append(n + "/" + m)
                    elif os.path.isdir(q) and not os.path.islink(q):
                        out += [n + "/" + m + "/" + k for k in os.listdir(q)]
    except OSError:
        pass
    return out


def _release(kind: str, name: str, folder: str, note: str, verified: bool, strip: str = "") -> ports.Release:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return ports.Release("dos-%s-%s" % (kind.lower(), slug), name, "Original", kind, PORTS[kind], [],
                         tree={"folder": folder, "exclude": EXCLUDE, "note": note, "verified": verified,
                               "strip": strip})


def _pretty(setup_name: str) -> str:
    """"setup_wolfenstein_3d_1.4_(58806).exe" -> "Wolfenstein 3D": the words before the version."""
    words = re.sub(r"^setup_", "", os.path.splitext(setup_name)[0]).replace("_", " ").split()
    keep = []
    for w in words:
        if re.fullmatch(r"\(?\d+(\.\d+)+[a-z]?\)?|\(\d+\)", w):
            break
        keep.append(w)
    while keep and re.fullmatch(r"gog(-\d+)?", keep[-1], re.I):
        keep.pop()
    return " ".join(w.upper() if re.fullmatch(r"\d+d|ii+|iv|vi{0,3}|ix", w) else w.capitalize() if w.islower() else w
                    for w in keep) or setup_name


def scan(folders: Iterable[str], log: Callable[[str], None] = lambda m: None, stop=None) -> List[ports.Found]:
    folders = [os.path.abspath(os.path.expanduser(f)) for f in folders if os.path.isdir(os.path.expanduser(f))]
    found: List[ports.Found] = []
    seen_dirs: List[str] = []
    have_scummvm = bool(scummvm_tool())
    spent = 0.0
    # --- installed games: each game folder of a library, or the folder chosen if that is itself a game
    cands = {}
    for g in folder_games(folders):
        cands[os.path.realpath(g.path)] = g.name
    for f in folders:
        cands.setdefault(os.path.realpath(f), os.path.basename(f))
    for path in sorted(cands, key=len):
        if stop is not None and stop.is_set():
            break
        if any(path == d or path.startswith(d + os.sep) for d in seen_dirs):
            continue
        shallow = _shallow(path)
        kind = kind_of(shallow)
        verified, note = False, "recognised by its %s files, not hash-checked" % (kind or "")
        # ScummVM confirms its own games, and the Amazon ones that ship as plain Windows games
        # (an Amazon install has a fuel.json); asking it about every folder would take minutes
        if have_scummvm and spent < BUDGET and (kind == "ScummVM" or (
                kind is None and "fuel.json" in shallow and len(shallow) < 400)):
            t0 = time.time()
            det = scummvm_detect(path, timeout=20)
            spent += time.time() - t0
            if det:
                kind, verified = "ScummVM", True
                descs = [d for _, d in det if d]
                note = "ScummVM recognised: " + "; ".join(descs[:3]) + ("…" if len(descs) > 3 else "")
        if not kind:
            continue
        seen_dirs.append(path)
        name = cands[path]
        log("%s game: %s" % (kind, name))
        r = _release(kind, name, os.path.basename(path), note, verified)
        found.append(ports.Found(r, [ports.Hit(path, 0, False)]))
    # --- installers: the file list in the installer's header says what is inside
    installed_ids = {f.release.id for f in found}
    roots = {os.path.realpath(f) for f in folders}
    for path, name in ports._walk(folders):
        if stop is not None and stop.is_set():
            break
        try:
            size = os.path.getsize(path)
        except OSError:
            continue
        if not ports.looks_like_inno(path, name, size) or not ports.inno_tool():
            continue
        listing = ports.inno_list(path)
        names = [n for e in listing for n in e["names"]]
        kind = kind_of(n.replace("\\", "/") for n in names) or kind_of(
            n.replace("\\", "/")[4:] for n in names if n.lower().startswith("app/"))
        if not kind:
            continue
        parent = os.path.dirname(path)
        # the folder's name when it holds this one game, else the installer's own name
        # (a folder with a Doom installer, a Final Doom installer... must not make them one game)
        try:
            setups = [n for n in os.listdir(parent) if n.lower().startswith("setup") and n.lower().endswith(".exe")]
        except OSError:
            setups = [name]
        title = _pretty(name) if os.path.realpath(parent) in roots or len(setups) > 1 else os.path.basename(parent)
        r = _release(kind, title, title, "recognised by its %s files in the installer, not hash-checked" % kind,
                     False, strip="app/")
        if r.id in installed_ids or any(f.release.id == r.id for f in found):
            continue
        hits = [ports.Hit(path + ports.SEP + n, 0, False) for n in names if wanted(n)]
        if hits:
            log("%s game in installer %s: %s (%d files)" % (kind, name, title, len(hits)))
            found.append(ports.Found(r, hits))
    return found


def _covered(game: ports.Found, taken: List[ports.Found]) -> bool:
    """True if a source port's game data already came from this game's installer or install folder."""
    sources = [h.path for f in taken for h in f.hits + [ports.Hit(e, 0) for e in f.extras]]
    exes = {p.split(ports.SEP, 1)[0] for p in sources if ports.is_virtual(p)}
    real = [os.path.realpath(p) for p in sources if not ports.is_virtual(p)]
    for h in game.hits:
        if ports.is_virtual(h.path):
            if h.path.split(ports.SEP, 1)[0] in exes:
                return True
        else:
            d = os.path.realpath(h.path)
            if any(p == d or p.startswith(d + os.sep) for p in real):
                return True
    return False


def scan_all(folders: Iterable[str], log: Callable[[str], None] = lambda m: None, stop=None) -> List[ports.Found]:
    """Source port game data, then ScummVM and DOSBox games in the same folders. A DOSBox or ScummVM
    game that a source port already covers (Doom, Wolfenstein 3D...) is left to the source port."""
    folders = list(folders)
    taken = ports.scan(folders, log=log, stop=stop)
    games = []
    for g in scan(folders, log=log, stop=stop):
        if _covered(g, taken):
            log("%s is covered by source port data, so it is not copied as a %s game too" % (g.release.title, g.release.family))
        else:
            games.append(g)
    return taken + games
