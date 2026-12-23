"""The local HTTP server: API routes, the web page, the app window and main()."""
import base64, time, difflib, hashlib, hmac, json, os, re, secrets, select, shlex, signal, struct, subprocess, threading, webbrowser  # noqa: F401
import socket  # noqa: F401
import urllib.parse  # noqa: F401
from urllib.parse import urlparse, parse_qs  # noqa: F401
from concurrent.futures import ThreadPoolExecutor  # noqa: F401
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler  # noqa: F401
from .core import (CONF, CONTAINERS, DANGER_JSON, Danger, IS_WIN, KEEP, NeedSudo, PORT, Protected, RemoteError, SETTINGS,
    TOKEN, _keeper, r_settings, r_tag, servers, ssh_close)
from .servers import (PAGES, ensure_layout, export_servers, r_defaults, r_hist, r_layout, r_scan, r_server_add, r_server_edit,
    r_server_get, r_server_remove, r_servers, r_servers_import, r_stats)
from .docker import (r_action, r_bulk, r_compose, r_discard, r_dres, r_dres_bulk, r_dres_rm, r_exec, r_file, r_inspect,
    r_logs, r_remove, r_save, r_sudo, r_validate)
from .pm2 import r_pm2, r_pm2_action, r_pm2_logs, r_pm2_save, r_pm2_users
from .tools import r_bigfiles, r_cleanup, r_cleanup_fleet, r_cleanup_job, r_oldlogs, r_cmds, r_disk, r_index, r_multirun
from .terminal import terminal
from .files import (UPLOADS, _clean_path, _upname, download, download_c, r_chmod, r_cls, r_fcompose, r_fdiff, r_fgrep, r_fop, r_fread, r_fsearch, r_ftail,
    r_fwrite, r_ls, r_upcheck, upload)
from . import access
from .access import r_conns, r_disconnect, r_keep, r_lock, r_protect
from .tunnels import r_tunnel, tunnels_close
from .transfer import r_xcheck, r_xfer, r_xfer_status
from .services import r_svc, r_svc_action
from .databases import (db_shell_cmd, r_db_export, r_db_files, r_db_import, r_db_list, r_db_login, r_db_progress, r_db_query,
    r_db_restore, r_db_rmfile)


ROUTES = {"/api/servers": r_servers, "/api/server_add": r_server_add, "/api/server_remove": r_server_remove,
          "/api/server_get": r_server_get, "/api/defaults": r_defaults, "/api/servers_import": r_servers_import, "/api/server_edit": r_server_edit,
          "/api/scan": r_scan, "/api/stats": r_stats, "/api/hist": r_hist,"/api/sudo": r_sudo, "/api/file": r_file, "/api/validate": r_validate,
          "/api/save": r_save, "/api/discard": r_discard, "/api/action": r_action, "/api/remove": r_remove, "/api/bulk": r_bulk, "/api/dres": r_dres, "/api/dres_rm": r_dres_rm, "/api/dres_bulk": r_dres_bulk, "/api/compose": r_compose,
          "/api/logs": r_logs, "/api/inspect": r_inspect, "/api/exec": r_exec,
          "/api/pm2": r_pm2, "/api/disk": r_disk, "/api/cleanup": r_cleanup, "/api/cleanup_fleet": r_cleanup_fleet, "/api/oldlogs": r_oldlogs, "/api/cleanup_job": r_cleanup_job, "/api/bigfiles": r_bigfiles, "/api/multirun": r_multirun, "/api/cmds": r_cmds, "/api/index": r_index, "/api/pm2_users": r_pm2_users, "/api/layout": r_layout, "/api/layout_get": lambda d: {"layout": ensure_layout()[d.get("page") if d.get("page") in PAGES else "docker"]}, "/api/pm2_action": r_pm2_action, "/api/pm2_save": r_pm2_save, "/api/pm2_logs": r_pm2_logs}


ROUTES["/api/ls"] = r_ls


ROUTES.update({"/api/fread": r_fread, "/api/fdiff": r_fdiff, "/api/fwrite": r_fwrite, "/api/fcompose": r_fcompose})


ROUTES.update({"/api/chmod": r_chmod, "/api/lock": r_lock, "/api/tunnel": r_tunnel, "/api/settings": r_settings, "/api/tag": r_tag, "/api/keep": r_keep, "/api/disconnect": r_disconnect, "/api/conns": r_conns, "/api/protect": r_protect, "/api/upcheck": r_upcheck, "/api/fop": r_fop, "/api/fsearch": r_fsearch, "/api/fgrep": r_fgrep, "/api/ftail": r_ftail})


ROUTES.update({"/api/xcheck": r_xcheck, "/api/xfer": r_xfer, "/api/xfer_status": r_xfer_status})


ROUTES.update({"/api/cls": r_cls, "/api/svc": r_svc, "/api/svc_action": r_svc_action})


ROUTES.update({"/api/db_query": r_db_query, "/api/db_restore": r_db_restore, "/api/db_list": r_db_list, "/api/db_login": r_db_login, "/api/db_export": r_db_export, "/api/db_progress": r_db_progress,
               "/api/db_files": r_db_files, "/api/db_rmfile": r_db_rmfile, "/api/db_import": r_db_import})


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _host_ok(self):
        return self.headers.get("Host", "") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def _send(self, code, body, ctype):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, "forbidden", "text/plain")
        if urlparse(self.path).path in ("/", "/index.html"):        # "/?embed=1&server=…" = a server tab
            return self._send(200, page().replace("__TOKEN__", TOKEN).replace("__THEME__", SETTINGS["theme"]).replace("__ACCENT__", SETTINGS["accent"]).replace("__HC__", "1" if SETTINGS["homecheck"] and not SETTINGS.get("ondemand", True) else "0").replace("__OD__", "1" if SETTINGS.get("ondemand", True) else "0").replace("__NOPTY__", "true" if IS_WIN else "false").replace("__DANGER__", DANGER_JSON), "text/html; charset=utf-8")
        u = urlparse(self.path)
        if u.path in ("/logo.svg", "/favicon.svg"):
            try:
                data = open(os.path.join(WEB, u.path[1:]), "rb").read()
            except OSError:
                return self._send(404, "no logo", "text/plain")
            self.send_response(200); self.send_header("Content-Type", "image/svg+xml")
            self.send_header("Cache-Control", "max-age=86400"); self.send_header("Content-Length", str(len(data)))
            self.end_headers(); self.wfile.write(data); return
        if u.path in ("/icon.png", "/favicon.ico"):
            try:
                data = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.png"), "rb").read()
            except OSError:
                return self._send(404, "no icon", "text/plain")
            self.send_response(200); self.send_header("Content-Type", "image/png")
            self.send_header("Cache-Control", "max-age=86400"); self.send_header("Content-Length", str(len(data)))
            self.end_headers(); self.wfile.write(data); return
        if access.LOCKED and u.path in ("/export_servers", "/dl", "/ws/term"):
            return self._send(423, "Kubeock is locked - unlock it first", "text/plain")
        if u.path == "/export_servers":
            if parse_qs(u.query).get("t", [""])[0] != TOKEN:
                return self._send(403, "forbidden", "text/plain")
            body = json.dumps(export_servers(), indent=2).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Disposition", f'attachment; filename="kubeock-servers-{time.strftime("%Y%m%d")}.json"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if u.path == "/dl":
            qs = parse_qs(u.query)
            if qs.get("t", [""])[0] != TOKEN:
                return self._send(403, "forbidden", "text/plain")
            sv = qs.get("server", [""])[0]
            if sv not in servers():
                return self._send(404, "unknown server", "text/plain")
            try:
                if qs.get("c"):
                    return download_c(self, sv, qs["c"][0], qs.get("path", ["/"])[0], qs.get("k", ["file"])[0],
                                      inline=qs.get("inline", ["0"])[0] == "1")
                return download(self, sv, _clean_path(qs.get("path", [""])[0]), inline=qs.get("inline", ["0"])[0] == "1")
            except RemoteError as e:
                return self._send(400, str(e), "text/plain")
        if u.path == "/k8s_dl":
            qs = parse_qs(u.query)
            if qs.get("t", [""])[0] != TOKEN:
                return self._send(403, "forbidden", "text/plain")
            return K8S.fs_download(self, qs)
        if u.path == "/ws/term":
            if IS_WIN:
                return self._send(501, "the web terminal needs Linux, macOS or WSL", "text/plain")
            qs = parse_qs(u.query)
            origin = self.headers.get("Origin", "")
            if (qs.get("t", [""])[0] != TOKEN or origin not in (f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}")
                    or self.headers.get("Upgrade", "").lower() != "websocket"):
                return self._send(403, "forbidden", "text/plain")
            if qs.get("k8s"):
                try:
                    if qs.get("shell"):
                        argv = K8S.kubectl_shell_argv(qs["k8s"][0])
                    elif qs.get("node"):
                        argv = K8S.node_shell_argv(qs["k8s"][0], qs["node"][0], qs.get("confirm", [""])[0])
                    else:
                        argv = K8S.exec_argv(qs["k8s"][0], qs.get("ns", [""])[0], qs.get("pod", [""])[0], qs.get("c", [""])[0])
                except Exception as e:
                    return self._send(400, str(e), "text/plain")
                AUDIT.terminal("", qs.get("pod", qs.get("node", ["kubectl"]))[0], qs["k8s"][0])
                return terminal(self, None, argv=argv)
            server = qs.get("server", [""])[0]
            if server not in servers():
                return self._send(404, "unknown server", "text/plain")
            if qs.get("db"):
                try:
                    cmd, ans = db_shell_cmd(server, qs["db"][0], qs.get("dbn", [""])[0])
                except RemoteError as e:
                    return self._send(400, str(e), "text/plain")
                AUDIT.terminal(server, "db " + qs["db"][0])
                return terminal(self, server, None, cmd, ans)
            ctr = qs.get("container", [""])[0] or None
            if ctr and (server, ctr) not in CONTAINERS:
                return self._send(404, "unknown container", "text/plain")
            AUDIT.terminal(server, ctr or "")
            return terminal(self, server, ctr)
        self._send(404, "not found", "text/plain")

    def do_POST(self):
        if self.path == "/mcp" and self._host_ok() and not self.headers.get("Origin"):   # `kubeock mcp` (own token, read-only tools)
            if not MCP.check_token(self.headers.get("X-Kubeock-MCP")):
                return self._send(403, "forbidden", "text/plain")
            if access.LOCKED:
                return self._send(200, json.dumps({"ok": False, "error": "Kubeock is locked - unlock it with your PIN"}), "application/json")
            try:
                n = int(self.headers.get("Content-Length", 0))
                res = {"ok": True, **MCP.call(json.loads(self.rfile.read(n) or b"{}"))}
            except Exception as e:
                res = {"ok": False, "error": str(e)}
            return self._send(200, json.dumps(res, default=str), "application/json")
        if not self._host_ok() or self.headers.get("X-Kubeock") != TOKEN:
            return self._send(403, "forbidden", "text/plain")
        u = urlparse(self.path)
        if access.LOCKED and u.path != "/api/lock":
            return self._send(200, json.dumps({"ok": False, "locked": True}), "application/json")
        if u.path == "/upload":
            qs = parse_qs(u.query)
            try:
                tk = UPLOADS.get(qs.get("ticket", [""])[0])
                if not tk or tk["exp"] < time.time():
                    raise RemoteError("upload expired - please try again")
                n = int(self.headers.get("Content-Length", -1))
                if n < 0:
                    raise RemoteError("missing file size")
                res = {"ok": True, **upload(self, tk, _upname(qs.get("name", [""])[0]), qs.get("overwrite", ["0"])[0] == "1", n)}
            except NeedSudo as e:
                res = {"ok": False, "need_sudo": str(e)}
            except Exception as e:
                res = {"ok": False, "error": str(e)}
            self.close_connection = True
            return self._send(200, json.dumps(res), "application/json")
        if u.path == "/k8s_up":
            n = int(self.headers.get("Content-Length", -1))
            res = K8S.fs_upload(self, parse_qs(u.query), max(n, 0)) if n >= 0 else {"ok": False, "error": "missing file size"}
            self.close_connection = True
            return self._send(200, json.dumps(res), "application/json")
        fn = ROUTES.get(self.path)
        if not fn:
            return self._send(404, "not found", "text/plain")
        d = {}
        try:
            n = int(self.headers.get("Content-Length", 0))
            d = json.loads(self.rfile.read(n) or b"{}")
            res = {"ok": True, **fn(d)}
        except NeedSudo as e:
            res = {"ok": False, "need_sudo": str(e)}
        except Protected as e:
            res = {"ok": False, "protected": e.server, "what": e.what}
        except Danger as e:
            res = {"ok": False, "danger": e.reasons}
        except Exception as e:
            res = {"ok": False, "error": str(e)}
        AUDIT.record(self.path, d, res)
        self._send(200, json.dumps(res), "application/json")


# ---- the web page: src/kubeock/web/ (index.html + css/*.css + js/*.js, joined in file-name order) ----
WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")


def build_page():
    """index.html with every stylesheet and script inlined: one request, works offline (apart from the CDN editor)."""
    rd = lambda *p: open(os.path.join(WEB, *p), encoding="utf-8").read()
    css = "".join(rd("css", f) for f in sorted(os.listdir(os.path.join(WEB, "css"))) if f.endswith(".css"))
    js = "".join(rd("js", f) for f in sorted(os.listdir(os.path.join(WEB, "js"))) if f.endswith(".js"))
    return rd("index.html").replace("/*@CSS@*/", css).replace("/*@JS@*/", js)



_PAGE = {"key": None, "html": ""}


def page():
    """The built page, rebuilt only when a file in web/ changed (so editing the UI needs no restart)."""
    key = tuple(sorted((r, f, os.stat(os.path.join(r, f)).st_mtime_ns) for r, _, fs in os.walk(WEB) for f in fs))
    if key != _PAGE["key"]:
        _PAGE.update(key=key, html=build_page())
    return _PAGE["html"]

from kubeock import k8s as K8S          # Kubernetes page (Lens-like)
from kubeock import (core as _m1, servers as _m2, docker as _m3, files as _m4, pm2 as _m5, tools as _m6,
                      terminal as _m7, access as _m8, tunnels as _m9, transfer as _m10, services as _m11, databases as _m12)


class _Shared:
    """What k8s.py calls `U`: any name of the other modules (looked up when used)."""
    MODS = (_m1, _m2, _m3, _m4, _m5, _m6, _m7, _m8, _m9, _m10, _m11, _m12)

    def __getattr__(self, name):
        for m in self.MODS:
            if hasattr(m, name):
                return getattr(m, name)
        raise AttributeError(name)


K8S.init(_Shared())
ROUTES.update(K8S.ROUTES)
from kubeock import audit as AUDIT      # activity history (changes only, safe fields only)
ROUTES.update(AUDIT.ROUTES)
from kubeock import workflows as WF        # saved multi-step runs
ROUTES.update(WF.ROUTES)
from kubeock import vault as VAULT        # encrypted secrets + SSH keys
ROUTES.update(VAULT.ROUTES)
from kubeock import mcpsrv as MCP         # read-only tools for AI clients (off until turned on)
ROUTES.update(MCP.ROUTES)
from kubeock import sync as SYNC          # encrypted export / import of the setup to another computer
ROUTES.update(SYNC.ROUTES)
from kubeock import localfs as LFS        # two-pane copy: this computer <-> a server
ROUTES.update(LFS.ROUTES)
from kubeock.files import r_fgit
ROUTES["/api/fgit"] = r_fgit
from kubeock import logsx as LOGSX        # logs explorer (read-only search across servers / a cluster)
ROUTES.update(LOGSX.ROUTES)
from kubeock import k8sdiag as K8DIAG     # pod troubleshooter (read-only)
ROUTES.update(K8DIAG.ROUTES)
from kubeock import k8smap as K8MAP       # cluster traffic map (static + Cilium Hubble / Prometheus)
ROUTES.update(K8MAP.ROUTES)
from kubeock import dockmap as DKMAP      # Docker traffic map (static + open connections)
ROUTES.update(DKMAP.ROUTES)
from kubeock import alerts as ALERTS      # alert channels (Telegram / Slack / Discord / webhook) + maintenance mode
ROUTES.update(ALERTS.ROUTES)
from kubeock import monitors as MON       # uptime monitors (HTTP + SSL expiry)
ROUTES.update(MON.ROUTES)
from kubeock import security as SECURITY  # security center (read-only checks over SSH)
ROUTES.update(SECURITY.ROUTES)
from kubeock import metrics as METRICS    # metrics history + disk forecast
ROUTES.update(METRICS.ROUTES)
from kubeock import backups as BACKUPS    # backup manager
ROUTES.update(BACKUPS.ROUTES)
from kubeock import assistant as ASSIST   # AI assistant (optional, read-only tools)
ROUTES.update(ASSIST.ROUTES)
from kubeock import kubecfg as KUBECFG    # kubeconfig manager (add / update certs / split into one file per cluster)
ROUTES.update(KUBECFG.ROUTES)


def _icon_path():
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.png")
    return p if os.path.exists(p) else None


def _find_chromium():
    """A Chrome / Edge / Chromium / Brave binary, for its chromeless --app window."""
    import shutil, sys
    for n in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge",
              "microsoft-edge-stable", "brave-browser", "msedge", "chrome"):
        p = shutil.which(n)
        if p:
            return p
    cands = []
    if IS_WIN:
        for base in (os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", ""), os.environ.get("LOCALAPPDATA", "")):
            cands += [os.path.join(base, r"Microsoft\Edge\Application\msedge.exe"),
                      os.path.join(base, r"Google\Chrome\Application\chrome.exe")]
    elif sys.platform == "darwin":
        cands = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                 "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                 "/Applications/Chromium.app/Contents/MacOS/Chromium",
                 "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"]
    return next((c for c in cands if c and os.path.exists(c)), None)


def open_window(url):
    """Show the dashboard in its own application window and block until it is closed.
    Returns False if no window could be shown (caller falls back to the normal browser)."""
    import sys
    try:
        import webview                       # pywebview: native window (WebKitGTK / WebKit / Edge WebView2)
    except Exception:
        webview = None
    if webview is not None:
        try:
            if sys.platform.startswith("linux"):
                try:                         # so the taskbar matches kubeock.desktop (StartupWMClass=kubeock)
                    import gi
                    from gi.repository import GLib
                    GLib.set_prgname("kubeock"); GLib.set_application_name("Kubeock")
                except Exception:
                    pass
            for k, v in (("ALLOW_DOWNLOADS", True), ("OPEN_EXTERNAL_LINKS_IN_BROWSER", True)):
                try:
                    webview.settings[k] = v
                except Exception:
                    pass
            webview.create_window("Kubeock", url, width=1440, height=920, min_size=(960, 620), text_select=True,
                                  background_color="#0b0d18")
            kw = {"private_mode": False, "storage_path": os.path.join(CONF, "webview")}
            if _icon_path():
                kw["icon"] = _icon_path()
            if IS_WIN:
                kw["gui"] = "edgechromium"
            try:
                webview.start(**kw)
            except TypeError:                # older pywebview without some options
                webview.start()
            return True
        except Exception as e:
            print(f"kubeock-ui: native window not available ({e}); trying a browser app window", flush=True)
    exe = _find_chromium()
    if exe:
        prof = os.path.join(CONF, "appwindow")   # own profile, so the process lives exactly as long as the window
        t0 = time.time()
        try:
            subprocess.run([exe, f"--app={url}", f"--user-data-dir={prof}", "--class=kubeock", "--window-size=1440,920",
                            "--no-first-run", "--no-default-browser-check"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            return False
        if time.time() - t0 < 3:                 # browser handed the window to another process: keep serving
            print("kubeock-ui: the app window runs in your browser; press Ctrl+C here to stop Kubeock", flush=True)
            try:
                threading.Event().wait()
            except KeyboardInterrupt:
                pass
        return True
    return False


def main():
    import sys
    args = sys.argv[1:]
    if args[:1] in (["-V"], ["--version"]):
        print("kubeock-ui", __import__("kubeock").__version__); return
    if args[:1] in (["-h"], ["--help"]):
        print(__doc__.strip()); return
    mode = "window"
    if "--browser" in args or os.environ.get("KUBEOCK_BROWSER"):
        mode = "browser"
    if "--server" in args or os.environ.get("KUBEOCK_NO_BROWSER"):
        mode = "server"
    url = f"http://127.0.0.1:{PORT}/"
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    except OSError as e:
        try:                       # already running (e.g. opened again from the app menu)? just show it
            import urllib.request
            if re.search(rb"kubeock", urllib.request.urlopen(url, timeout=3).read(4096), re.I):
                print(f"Kubeock is already running at {url}", flush=True)
                if mode == "window" and not open_window(url):
                    webbrowser.open(url)
                elif mode == "browser":
                    webbrowser.open(url)
                return
        except Exception:
            pass
        raise SystemExit(f"kubeock-ui: cannot listen on 127.0.0.1:{PORT} ({e.strerror}). "
                         f"Another program uses this port. Start on another one with KUBEOCK_PORT=9000 kubeock-ui")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    WF.start_scheduler()           # scheduled workflows (only in the instance that owns the port)
    MON.start()                    # uptime monitors
    METRICS.start()                # metrics history sampler
    BACKUPS.start_scheduler()      # scheduled backups
    MCP.startup()                  # AI tools (MCP): keep the port in CONF/mcp.json current
    if not IS_WIN:
        threading.Thread(target=_keeper, daemon=True).start()

        def _term(*_):             # `kill` / logout: clean up like Ctrl+C (close tunnels and kept connections)
            raise KeyboardInterrupt
        signal.signal(signal.SIGTERM, _term)
    print(f"Kubeock running at {url}", flush=True)
    try:
        if mode == "window":
            if open_window(url):
                return             # window closed -> quit
            print("kubeock-ui: no app window available, opening your browser", flush=True)
            mode = "browser"
        if mode == "browser":
            threading.Timer(0.4, lambda: webbrowser.open(url)).start()
        print("Press Ctrl+C to stop.", flush=True)
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        srv.shutdown()
        for k in list(KEEP):         # kept connections live only while Kubeock runs
            ssh_close(k)
        tunnels_close()


if __name__ == "__main__":
    main()
