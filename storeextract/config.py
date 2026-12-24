"""Settings that make the RomExtract engine run as StoreExtract: its own settings
folder and output folder, so the two apps never share a list of inputs."""
import os

from romextractor import app

_done = False


def configure():
    global _done
    if _done:
        return
    _done = True
    app.APP_NAME = "StoreExtract"
    app.DEFAULTS["output"] = os.path.join(os.path.expanduser("~"), "StoreExtract Output")
    app.DEFAULTS["library_games"] = "all"      # folders come from the store list, chosen on purpose
