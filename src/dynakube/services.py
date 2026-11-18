"""systemd services: list, status and start / stop / restart."""
import base64, time, difflib, hashlib, hmac, json, os, re, secrets, select, shlex, signal, struct, subprocess, threading, webbrowser  # noqa: F401
import socket  # noqa: F401
import urllib.parse  # noqa: F401
from urllib.parse import urlparse, parse_qs  # noqa: F401
from concurrent.futures import ThreadPoolExecutor  # noqa: F401
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler  # noqa: F401
from .core import INFO, RemoteError, guard, q, servers, srun, text
from .docker import out_of


# ---- systemd services ----
UNIT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9@._:\\-]{0,200}\.service")


def r_svc(d):
    s = d.get("server")
    if s not in servers():
        raise RemoteError("unknown server")
    rc, out, err = srun(s, "systemctl list-units --type=service --all --no-legend --no-pager --plain 2>&1; echo @@FILES; "
                           "systemctl list-unit-files --type=service --no-legend --no-pager 2>/dev/null", timeout=40, lazy=True)
    o = text(out)
    if "@@FILES" not in o or (rc != 0 and not o.split("@@FILES")[0].strip()):
        raise RemoteError("systemctl not available on this server: " + (o + err).strip()[:300])
    units, files = o.split("@@FILES", 1)
    en = {}
    for l in files.splitlines():
        f = l.split()
        if len(f) >= 2:
            en[f[0]] = f[1]
    items, seen = [], set()
    for l in units.splitlines():
        f = l.split(None, 4)
        if len(f) >= 4 and f[0].endswith(".service"):
            if f[1] == "not-found" and f[2] != "failed":
                continue
            seen.add(f[0])
            items.append({"unit": f[0], "load": f[1], "active": f[2], "sub": f[3], "desc": f[4] if len(f) > 4 else "",
                          "enabled": en.get(f[0], "")})
    for u, e in en.items():   # enabled units that are not loaded (never started)
        if u not in seen and "@" not in u and e == "enabled":
            items.append({"unit": u, "load": "loaded", "active": "inactive", "sub": "dead", "desc": "", "enabled": e})
    return {"items": items, "sudo": INFO.get(s, {}).get("sudo")}


def r_svc_action(d):
    s, u, a = d.get("server"), d.get("unit") or "", d.get("action")
    if s not in servers():
        raise RemoteError("unknown server")
    if not UNIT_RE.fullmatch(u):
        raise RemoteError("bad service name")
    if a in ("start", "stop", "restart", "reload"):
        guard(d, s, f"{a} service {u}")
        cmd = f"$S systemctl {a} {q(u)} 2>&1; r=$?; echo \"now: $(systemctl is-active {q(u)})\"; exit $r"
        lazy = False
    elif a == "status":
        cmd = f"SYSTEMD_COLORS=0 systemctl status {q(u)} --no-pager -l -n 0 2>&1; true"
        lazy = True
    elif a == "logs":
        n = max(20, min(int(d.get("tail", 300)), 10000))
        cmd = f"$S journalctl -u {q(u)} -n {n} --no-pager 2>&1"
        lazy = False     # full journal needs sudo; asks for the password if not unlocked yet
    else:
        raise RemoteError("bad action")
    return out_of(*srun(s, cmd, timeout=120, lazy=lazy))
