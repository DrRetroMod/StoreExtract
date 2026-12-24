"""Updates from GitHub releases.

`latest()` asks GitHub for the newest release (alphas included) and sends
nothing else. `install()` downloads that release's source zip from GitHub,
checks it really is StoreExtract at that version, and swaps the app's files in
place. Your settings, collections folder, DATs and keys are not touched: they
live outside the replaced files. A git checkout is never overwritten; update
it with `git pull`.
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import tempfile
import urllib.request
import zipfile
from typing import Optional

from storeextract import __version__

REPO = "DrRetroMod/StoreExtract"
API = "https://api.github.com/repos/%s/releases?per_page=10" % REPO
ZIP = "https://github.com/%s/archive/refs/tags/%s.zip"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Top-level things a release replaces. Anything else in the folder (dats/,
# your own files) is left alone.
REPLACED = ("romextractor", "storeextract", "docs", "tests", "macos", "README.md", "LICENSE", "StoreExtract.command", ".gitignore")


class UpdateError(Exception):
    pass


def _ver(tag: str):
    m = re.match(r"v?(\d+)\.(\d+)\.(\d+)", tag or "")
    return tuple(int(x) for x in m.groups()) if m else None


def _get(url: str, timeout=20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "StoreExtract/" + __version__,
                                               "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def latest() -> dict:
    """{'version', 'tag', 'newer', 'notes', 'url'} for the newest release."""
    try:
        rels = json.loads(_get(API))
    except Exception as e:
        raise UpdateError("Couldn't reach GitHub (%s)" % e)
    best = None
    for r in rels:
        v = _ver(r.get("tag_name", ""))
        if r.get("draft") or v is None:
            continue
        if best is None or v > best[0]:
            best = (v, r)
    if best is None:
        raise UpdateError("No releases found")
    v, r = best
    return {"version": "%d.%d.%d" % v, "tag": r["tag_name"], "name": r.get("name") or r["tag_name"],
            "newer": v > (_ver(__version__) or (0, 0, 0)), "notes": r.get("body") or "",
            "url": r.get("html_url")}


def can_install() -> Optional[str]:
    """None if this copy can update itself, else the reason it can't."""
    if os.path.isdir(os.path.join(ROOT, ".git")):
        return "This copy is a git checkout. Update it with 'git pull'."
    if not os.access(ROOT, os.W_OK):
        return "StoreExtract's folder can't be written to."
    return None


def install(tag: str, log=print) -> str:
    """Download and install release `tag`. Returns the installed version."""
    why = can_install()
    if why:
        raise UpdateError(why)
    want = _ver(tag)
    if want is None:
        raise UpdateError("Bad release tag %r" % tag)
    log("Downloading %s…" % tag)
    try:
        data = _get(ZIP % (REPO, tag), timeout=120)
    except Exception as e:
        raise UpdateError("Download failed (%s)" % e)
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise UpdateError("The download isn't a valid zip")
    names = zf.namelist()
    top = names[0].split("/", 1)[0] if names else ""
    init = "%s/storeextract/__init__.py" % top
    if init not in names:
        raise UpdateError("The download doesn't look like StoreExtract")
    m = re.search(r'__version__\s*=\s*"([^"]+)"', zf.read(init).decode("utf-8", "replace"))
    if not m or _ver(m.group(1)) != want:
        raise UpdateError("The download's version doesn't match %s" % tag)
    for n in names:                       # no absolute paths or ../ tricks
        parts = n.split("/")
        if n.startswith("/") or ".." in parts:
            raise UpdateError("Unsafe path in the download: %s" % n)

    stage = tempfile.mkdtemp(prefix="storeextract-update-", dir=ROOT)
    backup = os.path.join(stage, "previous")
    try:
        zf.extractall(stage)
        new_root = os.path.join(stage, top)
        os.makedirs(backup)
        moved = []
        try:
            for item in REPLACED:
                cur = os.path.join(ROOT, item)
                if os.path.exists(cur):
                    shutil.move(cur, os.path.join(backup, item))
                    moved.append(item)
                src = os.path.join(new_root, item)
                if os.path.exists(src):
                    shutil.move(src, cur)
            launcher = os.path.join(ROOT, "StoreExtract.command")
            if os.path.exists(launcher):
                os.chmod(launcher, 0o755)
        except Exception as e:            # put the old files back
            for item in REPLACED:
                cur = os.path.join(ROOT, item)
                if item in moved:
                    if os.path.isdir(cur):
                        shutil.rmtree(cur, ignore_errors=True)
                    elif os.path.exists(cur):
                        os.remove(cur)
                    shutil.move(os.path.join(backup, item), cur)
            raise UpdateError("Couldn't replace the app's files (%s); nothing was changed" % e)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    log("Installed StoreExtract %s" % m.group(1))
    return m.group(1)
