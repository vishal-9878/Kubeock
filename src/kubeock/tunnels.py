"""Port forwarding: a remote port of a server on localhost (ssh -L) while Kubeock runs."""
import base64, time, difflib, hashlib, hmac, json, os, re, secrets, select, shlex, signal, struct, subprocess, threading, webbrowser  # noqa: F401
import socket  # noqa: F401
import urllib.parse  # noqa: F401
from urllib.parse import urlparse, parse_qs  # noqa: F401
from concurrent.futures import ThreadPoolExecutor  # noqa: F401
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler  # noqa: F401
from .core import RemoteError, SSH, servers, ssh, target


# ---- port forwarding: a remote port of a server on localhost (ssh -L), while Kubeock runs ----
TUNNELS = {}      # id -> {"server", "lport", "rhost", "rport", "proc", "err", "started"}
TUN_LOCK = threading.Lock()


def _port_free(p):
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", p))
        return s.getsockname()[1]
    except OSError:
        return 0
    finally:
        s.close()


def _tun_pub(i, t):
    alive = t["proc"].poll() is None
    return {"id": i, "type": t.get("type", "L"), "server": t["server"], "lport": t["lport"], "rhost": t["rhost"], "rport": t["rport"],
            "alive": alive, "err": "" if alive else (t["err"].strip().splitlines() or ["stopped"])[-1], "started": t["started"]}


def _tun_start(server, lport, rhost, rport, kind="L"):
    """kind L: a port of the server on this computer (ssh -L). D: a SOCKS proxy on this computer that goes out
    through the server (ssh -D). R: a port on the server (its 127.0.0.1 only) that leads to rhost:lport as seen
    from this computer (ssh -R)."""
    # its own connection (not the shared one): it must not keep the shared connection open, nor die with it
    h = '[' + rhost + ']' if ':' in rhost else rhost
    fwd = {"L": ["-L", f"127.0.0.1:{lport}:{h}:{rport}"], "D": ["-D", f"127.0.0.1:{lport}"],
           "R": ["-R", f"127.0.0.1:{rport}:{h}:{lport}"]}[kind]
    argv = (["ssh", "-o", "ControlMaster=no", "-o", "ControlPath=none"] + SSH[1:] +
            ["-N", "-o", "ExitOnForwardFailure=yes"] + fwd + target(server))
    pr = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    t = {"type": kind, "server": server, "lport": lport, "rhost": rhost, "rport": rport, "proc": pr, "err": "", "started": time.time()}

    def drain():
        for line in pr.stderr:
            t["err"] = (t["err"] + line.decode("utf-8", "replace"))[-2000:]
    threading.Thread(target=drain, daemon=True).start()
    if kind == "R":                # nothing listens here: ssh exits within a few seconds if the server refuses the port
        for _ in range(25):
            if pr.poll() is not None:
                time.sleep(.1)
                raise RemoteError(f"{server}: " + ((t["err"].strip().splitlines() or ["ssh exited"])[-1]))
            time.sleep(.2)
        return t
    for _ in range(40):            # up to ~8 s: wait until the local port answers or ssh gives up
        if pr.poll() is not None:
            time.sleep(.1)
            raise RemoteError(f"{server}: " + ((t["err"].strip().splitlines() or ["ssh exited"])[-1]))
        c = socket.socket(); c.settimeout(.2)
        try:
            c.connect(("127.0.0.1", lport)); c.close(); return t
        except OSError:
            c.close(); time.sleep(.2)
    pr.kill()
    raise RemoteError(f"{server}: the tunnel did not come up (timed out)")


def tunnels_close():
    for t in list(TUNNELS.values()):
        if t["proc"].poll() is None:
            t["proc"].terminate()


def r_tunnel(d):
    op = d.get("op", "list")
    if op == "list":
        with TUN_LOCK:
            return {"tunnels": [_tun_pub(i, t) for i, t in TUNNELS.items()]}
    if op in ("stop", "forget"):
        with TUN_LOCK:
            t = TUNNELS.get(d.get("id"))
            if not t:
                raise RemoteError("no such tunnel")
            if t["proc"].poll() is None:
                t["proc"].terminate()
                try:
                    t["proc"].wait(3)
                except subprocess.TimeoutExpired:
                    t["proc"].kill()
            if op == "forget":
                TUNNELS.pop(d["id"], None)
            return {"tunnels": [_tun_pub(i, t) for i, t in TUNNELS.items()]}
    server = d.get("server")
    if server not in servers():
        raise RemoteError("unknown server")
    if op == "ports":              # what listens on the server, to pick from
        rc, out, err = ssh(server, "ss -ltnH 2>/dev/null || netstat -ltn 2>/dev/null", timeout=20)
        ports = {}
        for line in out.decode("utf-8", "replace").splitlines():
            f = line.split()
            for i in range(len(f) - 1):        # local address = the field before the peer address (…:* )
                m = re.fullmatch(r"\[?(.*?)\]?:(\d{1,5})", f[i])
                if m and re.fullmatch(r".*:(\d+|\*)", f[i + 1]):
                    a, pnum = m.group(1).split("%")[0], int(m.group(2))
                    if pnum not in ports or a in ("127.0.0.1", "::1", "localhost"):
                        ports[pnum] = a
                    break
        return {"ports": [{"port": k, "addr": v} for k, v in sorted(ports.items()) if k < 32768]}   # not client-side ephemeral ports
    if op != "start":
        raise RemoteError("bad op")
    kind = d.get("type") or "L"
    if kind not in ("L", "D", "R"):
        raise RemoteError("type: L, D or R")
    try:
        rport, lport = int(d.get("rport") or 0), int(d.get("lport") or 0)
    except (TypeError, ValueError):
        raise RemoteError("ports must be numbers")
    rhost = str(d.get("rhost") or "127.0.0.1").strip()
    if kind == "D":
        rport, rhost = 0, "socks"
        if not 0 <= lport < 65536:
            raise RemoteError("port must be 1-65535")
    elif kind == "R":
        if not 0 < rport < 65536 or not 0 < lport < 65536:
            raise RemoteError("give the port on the server and the port on this computer (1-65535)")
    elif not 0 < rport < 65536 or not 0 <= lport < 65536:
        raise RemoteError("port must be 1-65535")
    if not re.fullmatch(r"[A-Za-z0-9._:-]{1,253}", rhost):
        raise RemoteError("remote host: an IP or hostname")
    with TUN_LOCK:
        for i, t in TUNNELS.items():
            if t["proc"].poll() is None and (t.get("type", "L"), t["server"], t["rhost"], t["rport"]) == (kind, server, rhost, rport) and lport in (0, t["lport"]):
                return {"tunnel": _tun_pub(i, t), "existed": True}
    if kind == "R":
        pass                       # the port is opened on the server; lport is where it leads on this computer
    elif kind == "D" and not lport:
        lport = _port_free(1080) or _port_free(0)
    elif lport:
        if lport < 1024:
            raise RemoteError("local port: use 1024 or higher")
        if not _port_free(lport):
            raise RemoteError(f"local port {lport} is already in use on this computer")
    else:                          # the same number if it is free here, else any free port
        lport = (rport >= 1024 and _port_free(rport)) or _port_free(0)
    t = _tun_start(server, lport, rhost, rport, kind)
    with TUN_LOCK:
        i = secrets.token_hex(4)
        TUNNELS[i] = t
        return {"tunnel": _tun_pub(i, t)}
