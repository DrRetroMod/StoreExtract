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
        chosen = [p for p in settings.get("inputs", []) if os.path.isdir(os.path.expanduser(p))]
        settings = dict(settings, _chosen=chosen)
        if settings.get("store_expand", True):
            from .scan import expand_inputs
            settings["inputs"] = expand_inputs(list(settings.get("inputs", [])), log)
            if not settings["inputs"]:
                log("Nothing to scan for ROMs: no store game with known ROMs in what you chose.")
                rep = _empty_report(settings)
                _port_data(chosen, settings, log)
                return rep
        return orig(settings, log, *a, **k)

    app.run_scan = run_scan
    app.AFTER_SCAN.append(_after_scan)


def _after_scan(settings, log, report):
    if not report.get("cancelled"):
        _port_data(settings.get("_chosen", []), settings, log)


def _empty_report(settings):
    return {"results": [], "coverage": [], "error": None, "log_file": None, "summary": "No ROMs to look for."}


def _port_data(folders, settings, log):
    """After the ROM scan: the original files that source ports need (Doom's WADs, Quake's PAKs...),
    found in the folders chosen, installed or still inside a GOG installer, and copied next to the ROMs."""
    if not folders or settings.get("ports", True) is False:
        return
    try:
        from . import ports
        log("Looking for source port game data (WADs, PAKs, GRPs...) and ScummVM / DOSBox games in %d folder(s)" % len(folders))
        from . import dosgames
        found = dosgames.scan_all(folders, log=lambda m: log("  " + m))
        ports.LAST_FOUND[:] = found
        if not found:
            log("  No source port game data found")
            return
        out = os.path.abspath(os.path.expanduser(settings["output"]))
        for f in found:
            if f.release and f.release.tree:
                log("  %s: %s" % (f.release.title, f.count))
            else:
                log("  %s: %s of its files (%s)" % (f.release.title if f.release else f.unverified_name, f.count,
                                                     ", ".join(f.release.ports[:2]) if f.release else "unverified"))
        rep = ports.extract(found, out, dry_run=bool(settings.get("dry_run")), log=lambda m: log("  " + m))
        n = sum(1 for r in rep["files"] if r["state"] in ("saved", "linked", "would copy"))
        log("Source port game data: %d file(s) %s %s" % (n, "would go to" if settings.get("dry_run") else "saved in",
                                                          rep["output"]))
    except Exception as e:                                  # never lose the ROM results over this
        log("Source port game data could not be searched: %s" % e)
