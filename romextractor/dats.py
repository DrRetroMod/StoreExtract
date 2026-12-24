"""Daily No-Intro and Redump DATs.

The unfiltered ("Original") DATs come from the daily releases of
https://github.com/UnluckyForSome/Fresh1G1R. They are downloaded to this
computer only, never shipped with RomExtract. Each zip is fetched only when its
checksum changed, checked, read into an index, and only then put in place, so a
failed download leaves the previous DATs working.
"""
from __future__ import annotations

import hashlib
import json
import os
import pickle
import re
import shutil
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from typing import List, Optional

from . import __version__
from .db import Entry, _crcint, _hexb

REPO = "UnluckyForSome/Fresh1G1R"
API = "https://api.github.com/repos/%s/releases/latest" % REPO
DOWNLOADS = "https://github.com/%s/releases/download/" % REPO
ASSETS = {"No-Intro": "Fresh1G1R-Original-No-Intro.zip", "Redump": "Fresh1G1R-Original-Redump.zip"}
INDEX_VERSION = 1            # raise when the index below changes
MAX_ZIP = 1 << 30
MAX_DAT = 512 << 20
MIN_SIZE = 256               # smaller entries match by accident

# DAT name -> RomExtract's system id. Systems it has no id for use their own
# name, so a ROM of theirs found inside a collection is still named and filed.
NO_INTRO = {
    "Nintendo - Nintendo Entertainment System (Headered)": "nes",
    "Nintendo - Nintendo Entertainment System (Headerless)": "nes",
    "Nintendo - Family Computer Disk System (FDS)": "fds",
    "Nintendo - Family Computer Disk System (QD)": "fds",
    "Nintendo - Super Nintendo Entertainment System": "snes",
    "Nintendo - Nintendo 64 (BigEndian)": "n64",
    "Nintendo - Game Boy": "gb", "Nintendo - Game Boy Color": "gbc",
    "Nintendo - Game Boy Advance": "gba", "Nintendo - Game Boy Advance (Video)": "gba",
    "Nintendo - Game Boy Advance (Multiboot)": "gbamb",
    "Nintendo - Pokemon Mini": "pokemini", "Nintendo - Virtual Boy": "vb",
    "Sega - Mega Drive - Genesis": "md", "Sega - 32X": "32x",
    "Sega - Master System - Mark III": "sms", "Sega - Game Gear": "gg",
    "Sega - SG-1000 - SC-3000": "sg1000",
    "SNK - NeoGeo Pocket": "ngp", "SNK - NeoGeo Pocket Color": "ngpc",
    "Coleco - ColecoVision": "coleco", "Mattel - Intellivision": "intv",
    "Atari - Atari 2600": "a2600", "Atari - Atari 5200": "a5200",
    "Atari - Atari 7800 (BIN)": "a7800", "Atari - Atari 7800 (A78)": "a7800",
    "Atari - Atari Lynx (LYX)": "lynx", "Atari - Atari Lynx (LNX)": "lynx",
    "NEC - PC Engine - TurboGrafx-16": "pce", "Magnavox - Odyssey 2": "odyssey2",
}
for _n in ("Nintendo - Nintendo DS (Decrypted)", "Nintendo - Nintendo DS (Download Play)",
           "Nintendo - Nintendo 64DD", "Nintendo - Satellaview", "Nintendo - Sufami Turbo",
           "Nintendo - Family Computer Network System", "Sega - PICO", "NEC - PC Engine SuperGrafx",
           "Bandai - WonderSwan", "Bandai - WonderSwan Color", "Benesse - Pocket Challenge V2",
           "Microsoft - MSX", "Microsoft - MSX2", "Commodore - Commodore 64", "GCE - Vectrex",
           "Atari - Atari Jaguar (J64)", "Watara - Supervision", "Bit Corporation - Gamate",
           "Welback - Mega Duck", "Fairchild - Channel F", "Emerson - Arcadia 2001",
           "Philips - Videopac+", "Bally - Astrocade", "Interton - VC 4000", "Epoch - Super Cassette Vision",
           "Tiger - Game.com", "RCA - Studio II", "Entex - Adventure Vision", "VTech - CreatiVision"):
    NO_INTRO[_n] = re.sub(r" \((Decrypted|J64)\)$", "", _n)

REDUMP = {n: n for n in (
    "Sony - PlayStation", "Sony - PlayStation 2", "Sony - PlayStation Portable", "Sega - Saturn",
    "Sega - Dreamcast", "Sega - Mega CD & Sega CD", "NEC - PC Engine CD & TurboGrafx CD",
    "NEC - PC-FX & PC-FXGA", "SNK - Neo Geo CD", "Nintendo - GameCube", "Nintendo - Wii", "Nintendo - Wii U",
    "Microsoft - Xbox", "Microsoft - Xbox 360", "3DO Interactive Multiplayer", "Commodore - Amiga CD32",
    "Commodore - Amiga CDTV", "Commodore - Amiga CD", "Philips - CD-i",
    "Atari - Jaguar CD Interactive Multimedia System", "Arcade - Sega - Naomi")}
WANTED = {"No-Intro": NO_INTRO, "Redump": REDUMP}


class DatError(Exception):
    pass


def _system_name(filename: str) -> str:
    n = os.path.basename(filename)
    n = re.sub(r" - Datfile \(.*$", "", n)
    return re.sub(r"( \(\d{8}-\d{6}\))?\.dat$", "", n)


def read_zip(path: str, kind: str) -> List[Entry]:
    """The entries RomExtract uses from one of the two zips."""
    out, wanted = [], WANTED[kind]
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            name = _system_name(info.filename)
            sid = wanted.get(name)
            if sid is None or info.file_size > MAX_DAT:
                continue
            source = "%s: %s" % (kind, name)
            with zf.open(info) as fh:
                for _ev, el in ET.iterparse(fh, events=("end",)):
                    if el.tag not in ("game", "machine"):
                        continue
                    bios = (el.get("name") or "").startswith("[BIOS]")
                    for r in el.iter("rom"):
                        rn = r.get("name") or ""
                        if not (r.get("size") or "").isdigit() or r.get("status") == "nodump" \
                                or rn.lower().endswith((".cue", ".gdi", ".sav")):
                            continue
                        size, crc = int(r.get("size")), _crcint(r.get("crc"))
                        if size < MIN_SIZE or crc is None:
                            continue
                        e = Entry(crc, size, _hexb(r.get("md5")), _hexb(r.get("sha1")),
                                  os.path.splitext(os.path.basename(rn))[0], rn, sid, bios, source)
                        h = _hexb((r.get("header") or "").replace(" ", ""))
                        if h and len(h) == 16 and h[:4] == b"NES\x1a":
                            e.header = h
                        out.append(e)
                    el.clear()
    return out


class Dats:
    """The installed DATs in `root`, and the thread that updates them."""

    def __init__(self, root: str):
        self.root = root
        self.lock = threading.Lock()
        self.thread: Optional[threading.Thread] = None
        self.phase = ""              # what the updater is doing, in words
        self.error: Optional[str] = None

    def _p(self, *a):
        return os.path.join(self.root, *a)

    def state(self) -> dict:
        try:
            with open(self._p("state.json"), encoding="utf-8") as f:
                s = json.load(f)
            return s if isinstance(s, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_state(self, s: dict):
        tmp = self._p("state.json.part")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(s, f, indent=1)
        os.replace(tmp, self._p("state.json"))

    def _index(self, kind):
        return self._p("%s.v%d.index" % (kind, INDEX_VERSION))

    def installed(self) -> dict:
        st = self.state().get("sets", {})
        return {k: st[k] for k in ASSETS if k in st and os.path.exists(self._index(k))}

    def seed(self, bundled: str):
        """Use the DATs that came with the app where there are none, or older ones."""
        new = Dats(bundled).installed()
        for kind, info in new.items():
            have = self.installed().get(kind)
            if have and (have.get("tag") or "") >= (info.get("tag") or ""):
                continue
            os.makedirs(self.root, exist_ok=True)
            idx = self._index(kind)
            shutil.copyfile(Dats(bundled)._index(kind), idx + ".part")
            os.replace(idx + ".part", idx)
            s = self.state()
            s.setdefault("sets", {})[kind] = info
            self._save_state(s)

    def export(self, dest: str):
        """The installed indexes, without the downloaded zips, for packing with the app."""
        got = self.installed()
        if set(got) != set(ASSETS):
            raise DatError("both DAT sets are needed")
        os.makedirs(dest, exist_ok=True)
        for kind in got:
            shutil.copyfile(self._index(kind), Dats(dest)._index(kind))
        Dats(dest)._save_state({"sets": got})

    def running(self) -> bool:
        return bool(self.thread and self.thread.is_alive())

    def status(self) -> dict:
        return {"running": self.running(), "phase": self.phase, "error": self.error,
                "sets": self.installed(), "checked": self.state().get("checked"), "folder": self.root,
                "source": "https://github.com/" + REPO}

    def load(self, log=print) -> List[tuple]:
        """[(label, entries)] of what is installed."""
        out = []
        for kind, info in self.installed().items():
            try:
                with open(self._index(kind), "rb") as f:
                    out.append(("%s daily DATs (%s)" % (kind, info.get("date", "?")), pickle.load(f)))
            except Exception as e:
                log("Couldn't read the %s DATs (%s); they'll be downloaded again" % (kind, e))
                try:
                    os.remove(self._index(kind))
                except OSError:
                    pass
        return out

    # -- updating -------------------------------------------------------
    def start(self) -> bool:
        with self.lock:
            if self.running():
                return False
            self.error, self.phase = None, "Checking for new DATs…"
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()
            return True

    def _run(self):
        try:
            self.update()
        except Exception as e:
            self.error = str(e) if isinstance(e, DatError) else "The DAT update didn't work (%s)" % e
        finally:
            self.phase = ""

    def _say(self, msg, log):
        self.phase = msg
        if log:
            log(msg)

    def update(self, log=None) -> List[str]:
        """Bring both sets up to date. Returns the names of those that changed."""
        os.makedirs(self.root, exist_ok=True)
        self._say("Checking for new DATs…", log)
        try:
            with _open(API, 20) as r:
                rel = json.loads(r.read(4 << 20))
            assets = {a["name"]: a for a in rel["assets"]}
        except Exception as e:
            raise DatError("Couldn't reach GitHub to check for new DATs (%s)" % e)
        changed, failed = [], []
        for kind, fname in ASSETS.items():
            a = assets.get(fname)
            if not a:
                failed.append("%s isn't in the newest release" % fname)
                continue
            digest = a.get("digest") or ""
            mark = digest or "%s %s" % (a.get("size"), a.get("updated_at"))
            if self.installed().get(kind, {}).get("mark") == mark:
                continue
            try:
                self._fetch(kind, a, digest, mark, rel, log)
                changed.append(kind)
            except Exception as e:
                failed.append("%s DATs: %s" % (kind, e))
        s = self.state()
        s["checked"] = int(time.time())
        self._save_state(s)
        self._say("", None)
        if failed:
            raise DatError("; ".join(failed))
        return changed

    def _fetch(self, kind, a, digest, mark, rel, log):
        url, size = a.get("browser_download_url") or "", int(a.get("size") or 0)
        if not url.startswith(DOWNLOADS) or not 0 < size <= MAX_ZIP:
            raise DatError("unexpected download address or size")
        zpath, part = self._p(kind + ".zip"), self._p(kind + ".zip.part")
        try:
            have = digest.startswith("sha256:") and os.path.exists(zpath) and _sha256(zpath) == digest[7:]
            if not have:
                if shutil.disk_usage(self.root).free < size * 3 + (256 << 20):
                    raise DatError("not enough free space (needs about %d MB)" % ((size * 3 >> 20) + 256))
                h, got = hashlib.sha256(), 0
                with _open(url, 60) as r, open(part, "wb") as f:
                    while True:
                        buf = r.read(1 << 20)
                        if not buf:
                            break
                        got += len(buf)
                        if got > size:
                            break
                        h.update(buf)
                        f.write(buf)
                        self.phase = "Downloading %s DATs… %d of %d MB" % (kind, got >> 20, size >> 20)
                if got != size:
                    raise DatError("the download was cut short")
                if digest.startswith("sha256:") and h.hexdigest() != digest[7:]:
                    raise DatError("the download's checksum doesn't match GitHub's")
            self._say("Reading %s DATs…" % kind, log)
            entries = read_zip(zpath if have else part, kind)
            if len(entries) < 1000:
                raise DatError("the download doesn't hold the expected DATs")
            idx = self._index(kind)
            with open(idx + ".part", "wb") as f:
                pickle.dump(entries, f, protocol=4)
            if not have:
                os.replace(part, zpath)
            os.replace(idx + ".part", idx)
        finally:
            for p in (part, self._index(kind) + ".part"):
                if os.path.exists(p):
                    os.remove(p)
        for fn in os.listdir(self.root):        # indexes of older RomExtract versions
            if fn.startswith(kind + ".v") and fn.endswith(".index") and self._p(fn) != idx:
                os.remove(self._p(fn))
        s = self.state()
        s.setdefault("sets", {})[kind] = {"mark": mark, "tag": rel.get("tag_name"), "entries": len(entries),
                                          "date": (a.get("updated_at") or rel.get("published_at") or "")[:10]}
        self._save_state(s)
        if log:
            log("%s DATs: %d entries" % (kind, len(entries)))


def _open(url, timeout):
    return urllib.request.urlopen(urllib.request.Request(
        url, headers={"User-Agent": "RomExtract/" + __version__}), timeout=timeout)


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for buf in iter(lambda: f.read(1 << 20), b""):
            h.update(buf)
    return h.hexdigest()
