"""Desktop UI: a small local web server (127.0.0.1 only) and a single page.

Every request must carry the per-launch token, so other web pages open in the
browser cannot drive the extractor."""
from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from storeextract import VERSION_LABEL, __version__

from .. import app, modules, update

STATIC = os.path.join(os.path.dirname(__file__), "static")
INSTALL_LOCK = threading.Lock()   # held from install until restart
REWORK_LOCK = threading.Lock()
TOKEN = os.environ.get("ROMEXTRACTOR_TOKEN") or secrets.token_urlsafe(18)
HTTPD = None
DAY = 24 * 3600


class Job:
    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        self.running = False
        self.logs = []
        self.progress = {}
        self.report = None
        self.error = None
        self.scanner = []
        self.stop = threading.Event()
        self.started = None

    def log(self, msg):
        with self.lock:
            self.logs.append(msg)

    def snapshot(self, since):
        with self.lock:
            return {"running": self.running, "logs": self.logs[since:], "next": len(self.logs),
                    "progress": self.progress, "report": self.report, "error": self.error,
                    "elapsed": round(time.time() - self.started, 1) if self.started else 0}


JOB = Job()


def _run(settings):
    try:
        JOB.report = app.run_scan(settings, log=JOB.log,
                                  progress=lambda p: JOB.progress.update(p),
                                  scanner_holder=JOB.scanner, stop=JOB.stop)
    except Exception as e:  # report, don't crash the server
        JOB.error = str(e)          # run_scan has already logged it
    finally:
        JOB.running = False


def _osascript(script):
    try:
        out = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=600)
        return out.stdout.strip() if out.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def copy_text(text, board="general"):
    """Put text on the macOS clipboard. True if it worked."""
    if sys.platform != "darwin":
        return False
    try:
        r = subprocess.run(["/usr/bin/pbcopy", "-pboard", board], input=text.encode("utf-8"),
                           env=dict(os.environ, LC_CTYPE="UTF-8"), timeout=10)
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def pick(kind, prompt):
    if sys.platform != "darwin":
        return []
    prompt = prompt.replace('"', "'")
    if kind == "folder":
        r = _osascript('POSIX path of (choose folder with prompt "%s")' % prompt)
        return [r] if r else []
    if kind == "files":
        r = _osascript('set fs to choose file with prompt "%s" with multiple selections allowed\n'
                       'set out to ""\nrepeat with f in fs\nset out to out & POSIX path of f & linefeed\nend repeat\nreturn out' % prompt)
        return [l for l in (r or "").splitlines() if l]
    r = _osascript('POSIX path of (choose file with prompt "%s")' % prompt)
    return [r] if r else []


def new_collection(d):
    cid = "".join(ch if ch.isalnum() else "-" for ch in d.get("title", "new").lower()).strip("-") or "new"
    folder = modules.user_dir()
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, cid + ".json")
    tpl = {"id": cid, "title": d.get("title", "New collection"), "group": d.get("group", "Other"),
           "platform": d.get("platform", ""), "source": d.get("source", ""), "how": d.get("how", ""),
           "needs": [], "status": "supported", "match": [w.strip().lower() for w in d.get("match", "").split(",") if w.strip()],
           "expected": [l.strip() for l in d.get("expected", "").splitlines() if l.strip()],
           "notes": d.get("notes", "")}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(tpl, f, indent=2, ensure_ascii=False)
    return path


class Handler(BaseHTTPRequestHandler):
    server_version = "StoreExtract/" + __version__

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        if not isinstance(body, (bytes, bytearray)):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _authed(self):
        return secrets.compare_digest(self.headers.get("X-Token", ""), TOKEN)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path in ("/", "/index.html"):
            if q.get("t", [""])[0] != TOKEN:
                return self._send(403, b"Open StoreExtract from its launcher.", "text/plain")
            with open(os.path.join(STATIC, "index.html"), "rb") as f:
                st = app.load_settings()
                theme = st.get("theme") if st.get("theme") in ("light", "dark") else ""
                accent = st.get("accent") if st.get("accent") in app.ACCENTS else "blue"
                html = (f.read().replace(b"__TOKEN__", TOKEN.encode())
                        .replace(b"__VERSION__", VERSION_LABEL.encode())
                        .replace(b"__THEME__", theme.encode()).replace(b"__ACCENT__", accent.encode()))
            return self._send(200, html, "text/html; charset=utf-8")
        if u.path == "/logo.svg":   # public: just the icon
            with open(os.path.join(STATIC, "logo.svg"), "rb") as f:
                return self._send(200, f.read(), "image/svg+xml")
        if not self._authed():
            return self._send(403, {"error": "forbidden"})
        if u.path == "/api/state":
            s = app.load_settings()
            return self._send(200, {"settings": s, "env": app.environment(s, log=lambda m: None),
                                    "version": __version__})
        if u.path == "/api/update/check":
            s = app.load_settings()
            force = q.get("force", ["0"])[0] == "1"
            if not force and (not s.get("update_check", True) or time.time() - s.get("update_last", 0) < DAY):
                return self._send(200, {"skipped": True, "version": __version__})
            try:
                info = update.latest()
            except update.UpdateError as e:
                return self._send(200, {"error": str(e), "version": __version__})
            s["update_last"] = int(time.time())
            app.save_settings(s)
            info.update(current=__version__, blocked=update.can_install(),
                        auto=s.get("update_auto", True))
            return self._send(200, info)
        if u.path == "/api/checklists":
            return self._send(200, app.checklists(app.load_settings()))
        if u.path == "/api/dats":
            return self._send(200, app.daily_dats().status())
        if u.path == "/api/job":
            return self._send(200, JOB.snapshot(int(q.get("since", ["0"])[0])))
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        if not self._authed():
            return self._send(403, {"error": "forbidden"})
        n = int(self.headers.get("Content-Length", 0) or 0)
        try:
            d = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self._send(400, {"error": "bad json"})
        p = urlparse(self.path).path
        if p == "/api/settings":
            s = app.load_settings()
            s.update(d)
            app.save_settings(s)
            return self._send(200, {"ok": True})
        if p == "/api/pick":
            return self._send(200, {"paths": pick(d.get("kind", "folder"), d.get("prompt", "Choose"))})
        if p == "/api/scan":
            if REWORK_LOCK.locked():
                return self._send(409, {"error": "Make it match is still working. Try again in a moment."})
            if JOB.running:
                return self._send(409, {"error": "a scan is already running"})
            s = app.load_settings()
            s.update(d)
            app.save_settings(s)
            if not s.get("inputs"):
                return self._send(400, {"error": "Add at least one file or folder to scan."})
            JOB.reset()
            JOB.running = True
            JOB.started = time.time()
            threading.Thread(target=_run, args=(s,), daemon=True).start()
            return self._send(200, {"ok": True})
        if p == "/api/update/install":
            if JOB.running:
                return self._send(409, {"error": "Wait for the scan to finish first."})
            if RESTART or not INSTALL_LOCK.acquire(blocking=False):
                return self._send(409, {"error": "An update is already being installed."})
            try:
                ver = update.install(str(d.get("tag", "")), log=lambda m: None)
            except update.UpdateError as e:
                INSTALL_LOCK.release()
                return self._send(200, {"error": str(e)})
            threading.Thread(target=_restart, daemon=True).start()
            return self._send(200, {"ok": True, "version": ver})
        if p == "/api/dats/update":
            app.daily_dats().start()
            return self._send(200, app.daily_dats().status())
        if p == "/api/rework":
            if JOB.running:
                return self._send(409, {"error": "Wait for the scan to finish first."})
            if not REWORK_LOCK.acquire(blocking=False):
                return self._send(409, {"error": "Already checking. Try again in a moment."})
            try:
                paths = [x for x in d.get("paths") or [] if isinstance(x, str)]
                res = app.rework_saved(app.load_settings(), paths, JOB.report, JOB.log)
                if res["made"] and JOB.report:
                    res["report"] = JOB.report
                return self._send(200, res)
            except Exception as e:
                return self._send(200, {"error": "That didn't work: %s" % e})
            finally:
                REWORK_LOCK.release()
        if p == "/api/cancel":
            JOB.stop.set()
            for sc in JOB.scanner:
                sc.cancelled.set()
            return self._send(200, {"ok": True})
        if p == "/api/reveal":
            path = d.get("path", "")
            if path and os.path.exists(path):
                subprocess.run(["open", "-R", path] if os.path.isfile(path) else ["open", path])
            return self._send(200, {"ok": True})
        if p == "/api/logs/copy":       # when the page itself isn't allowed to copy
            return self._send(200, {"ok": copy_text("\n".join(JOB.snapshot(0)["logs"]) + "\n")})
        if p == "/api/logs/folder":
            folder = app.logs_dir()
            os.makedirs(folder, exist_ok=True)
            subprocess.run(["open", folder])
            return self._send(200, {"path": folder})
        if p == "/api/collections/folder":
            folder = modules.user_dir()
            os.makedirs(folder, exist_ok=True)
            subprocess.run(["open", folder])
            return self._send(200, {"path": folder})
        if p == "/api/collections/new":
            return self._send(200, {"path": new_collection(d)})
        return self._send(404, {"error": "not found"})


RESTART = False


def _restart():
    """Stop serving; serve() then starts the newly installed version on the
    same port and token, so the open window only has to reload."""
    global RESTART
    time.sleep(0.4)
    RESTART = True
    HTTPD.shutdown()


def _spawn_new_version(port):
    env = dict(os.environ, ROMEXTRACTOR_TOKEN=TOKEN, ROMEXTRACTOR_RESTARTED="1")
    if os.environ.get("ROMEXTRACTOR_APP"):
        # Inside StoreExtract.app: replace this process so the app keeps
        # watching the same one (and can stop it on Quit).
        sys.stdout.flush()
        os.chdir(update.ROOT)
        os.execve(sys.executable, [sys.executable, "-m", "storeextract", "ui", "--port", str(port),
                                   "--no-browser"], env)
    subprocess.Popen([sys.executable, "-m", "storeextract", "ui", "--port", str(port), "--no-browser"],
                     cwd=update.ROOT, env=env, start_new_session=True)


def serve(port=0, open_browser=True):
    global HTTPD
    for attempt in range(50):      # after a restart the old process may still hold the port
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
            break
        except OSError:
            if not os.environ.get("ROMEXTRACTOR_RESTARTED") or attempt == 49:
                raise
            time.sleep(0.2)
    HTTPD = httpd
    if app.load_settings().get("dat_auto", True):
        app.daily_dats().start()
    url = "http://127.0.0.1:%d/?t=%s" % (httpd.server_address[1], TOKEN)
    print("StoreExtract %s running at %s" % (VERSION_LABEL, url))
    print("Close this window (or press Ctrl+C) to quit.")
    if open_browser:
        threading.Timer(0.3, lambda: _open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    if RESTART:
        port = httpd.server_address[1]
        httpd.server_close()
        print("Restarting into the new version…")
        _spawn_new_version(port)
    return 0


def _open(url):
    # Prefer a chromeless app window when Chrome/Edge is installed.
    if sys.platform == "darwin":
        for b in ("Google Chrome", "Microsoft Edge", "Brave Browser"):
            if os.path.isdir("/Applications/%s.app" % b):
                if subprocess.run(["open", "-na", b, "--args", "--app=" + url,
                                   "--window-size=1280,860"]).returncode == 0:
                    return
    webbrowser.open(url)
