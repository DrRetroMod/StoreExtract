"""Started by StoreExtract.app (through run.sh).

The app's Python files are copied out of the .app to
~/Library/Application Support/StoreExtract/app and run from there. That way
in-app updates never modify the signed .app, and a newer .app you download
replaces an older installed copy. Your own files in that folder (such as
dats/) are left alone.
"""
import os
import re
import runpy
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BUNDLED = os.path.join(HERE, "app")
DEST = os.path.join(os.path.expanduser("~/Library/Application Support/StoreExtract"), "app")


def version(root):
    try:
        with open(os.path.join(root, "storeextract", "__init__.py"), encoding="utf-8") as f:
            m = re.search(r'__version__\s*=\s*"(\d+)\.(\d+)\.(\d+)"', f.read())
    except OSError:
        return None
    return tuple(int(x) for x in m.groups()) if m else None


def install():
    os.makedirs(DEST, exist_ok=True)
    for item in os.listdir(BUNDLED):
        src, cur = os.path.join(BUNDLED, item), os.path.join(DEST, item)
        new, old = cur + ".new", cur + ".old"
        for p in (new, old):
            if os.path.isdir(p):
                shutil.rmtree(p)
            elif os.path.exists(p):
                os.remove(p)
        if os.path.isdir(src):
            shutil.copytree(src, new, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy2(src, new)
        if os.path.exists(cur):
            os.rename(cur, old)
        os.rename(new, cur)
        if os.path.isdir(old):
            shutil.rmtree(old)
        elif os.path.exists(old):
            os.remove(old)


bundled, installed = version(BUNDLED), version(DEST)
if installed is None or (bundled and bundled > installed):
    print("Installing StoreExtract %s into %s" % (".".join(map(str, bundled)), DEST))
    install()

sys.path.insert(0, DEST)
os.chdir(DEST)
sys.argv = ["storeextract"] + sys.argv[1:]
runpy.run_module("storeextract", run_name="__main__", alter_sys=True)
