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

    _wrap_run_scan()


def _wrap_run_scan():
    """Every scan, from the window or the command line, goes through the store games first."""
    orig = app.run_scan

    def run_scan(settings, log=print, *a, **k):
        if settings.get("store_expand", True):
            from .scan import expand_inputs
            settings = dict(settings)
            settings["inputs"] = expand_inputs(list(settings.get("inputs", [])), log)
            if not settings["inputs"]:
                log("Nothing to scan: no store game with known ROMs in what you chose.")
        return orig(settings, log, *a, **k)

    app.run_scan = run_scan
