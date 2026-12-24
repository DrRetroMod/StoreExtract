"""Settings that make the RomExtract engine run as StoreExtract: its own settings
folder and output folder, so the two apps never share a list of inputs, and no
self-update (the updater in the engine would install RomExtract releases)."""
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
    app.DEFAULTS["update_check"] = False
    app.DEFAULTS["update_auto"] = False
    app.DEFAULTS["library_games"] = "all"      # folders come from the store list, chosen on purpose
