"""Uptime monitors: HTTP(S) URLs (status code, response time, optional keyword) and SSL certificate expiry.

Checked in the background while Kubeock runs, from this computer or through one of your servers (for internal URLs:
curl / openssl run there over SSH). The last 24 h of results are kept in CONF/monitor_history.json for the uptime
percentage and the little latency chart; problems become alerts on the page (and in alert channels)."""
import json
import os
import re
import secrets
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from kubeock.core import CONF, RemoteError, ondemand, q, servers, ssh

MON_JSON = os.path.join(CONF, "monitors.json")
HIST_JSON = os.path.join(CONF, "monitor_history.json")
HIST = {}                      # id -> [[t, ok, ms, code_or_days, err], ...] (24 h)
LAST = {}                      # id -> last result dict
_LOCK = threading.Lock()
DAY = 86400


def load():
    try:
        v = json.load(open(MON_JSON))
        return v if isinstance(v, list) else []
    except (OSError, ValueError):
        return []


def save(lst):
    os.makedirs(CONF, exist_ok=True)
    tmp = MON_JSON + ".tmp"
    with open(tmp, "w") as f:
        json.dump(lst, f, indent=2)
    os.replace(tmp, MON_JSON)


def _save_hist():
    cut = time.time() - DAY
    data = {k: [p for p in v if p[0] > cut] for k, v in HIST.items()}
    os.makedirs(CONF, exist_ok=True)
    tmp = HIST_JSON + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"hist": data, "last": LAST}, f)
    os.replace(tmp, HIST_JSON)


def _load_hist():
    try:
        v = json.load(open(HIST_JSON))
        HIST.update(v.get("hist") or {})
        LAST.update(v.get("last") or {})
    except (OSError, ValueError):
        pass


def clean(d, old=None):
    t = d.get("type") if d.get("type") in ("http", "ssl") else "http"
    m = {"id": (old or {}).get("id") or secrets.token_hex(4), "type": t, "name": str(d.get("name") or "").strip()[:80],
         "every": max(1, min(int(d.get("every") or 5), 1440)), "on": d.get("on", True) is not False,
         "via": d.get("via") if d.get("via") in servers() else ""}
    if t == "http":
        url = str(d.get("url") or "").strip()
        u = urllib.parse.urlparse(url)
        if u.scheme not in ("http", "https") or not u.netloc or any(c in url for c in " \n'\"`$\\"):
            raise RemoteError("enter a full URL, e.g. https://example.com/health")
        m.update(url=url, expect=str(d.get("expect") or "2xx-3xx")[:20], keyword=str(d.get("keyword") or "")[:200],
                 timeout=max(2, min(int(d.get("timeout") or 10), 60)))
        if not re.fullmatch(r"2xx-3xx|\d{3}(,\d{3})*", m["expect"]):
            raise RemoteError("expected status: 2xx-3xx or codes like 200,204")
        m["name"] = m["name"] or u.netloc
    else:
        host = str(d.get("host") or "").strip().lower()
        host = re.sub(r"^https?://", "", host).split("/")[0]
        port = 443
        if ":" in host:
            host, p = host.rsplit(":", 1)
            port = int(p) if p.isdigit() else 443
        if not re.fullmatch(r"[a-z0-9.-]{1,253}", host):
            raise RemoteError("enter a host name, e.g. example.com")
        m.update(host=host, port=max(1, min(int(d.get("port") or port), 65535)), warn=max(1, min(int(d.get("warn") or 14), 180)))
        m["name"] = m["name"] or f"SSL {host}"
        m["every"] = max(m["every"], 60)                     # certificates change slowly
    return m


def _code_ok(expect, code):
    if expect == "2xx-3xx":
        return 200 <= code < 400
    return str(code) in expect.split(",")


def _http_local(m):
    t0 = time.time()
    req = urllib.request.Request(m["url"], headers={"User-Agent": "Kubeock-monitor"})
    try:
        with urllib.request.urlopen(req, timeout=m["timeout"]) as r:
            body = r.read(200000) if m.get("keyword") else b""
            code = r.status
    except urllib.error.HTTPError as e:
        code, body = e.code, b""
    ms = int((time.time() - t0) * 1000)
    return code, ms, body.decode("utf-8", "replace")


def _http_via(m):
    kw = f" | grep -c -F -e {q(m['keyword'])}" if m.get("keyword") else ""
    script = (f"curl -sS -L -o /tmp/.vxmon.$$ -w 'VXR %{{http_code}} %{{time_total}}\\n' --max-time {m['timeout']} {q(m['url'])} 2>&1; "
              + (f"echo @@K $(cat /tmp/.vxmon.$$ {kw}); " if kw else "") + "rm -f /tmp/.vxmon.$$")
    rc, out, err = ssh(m["via"], "sh -c " + q(script), timeout=m["timeout"] + 15)
    t = out.decode("utf-8", "replace") if isinstance(out, bytes) else out
    r = re.search(r"VXR (\d{3}) ([\d.]+)", t)       # (curl -w '@…' would mean "read the format from a file")
    if not r or r[1] == "000":
        raise RemoteError((re.sub(r"(VXR|@@K)\b.*", "", t).strip() or "no answer")[:200] + f" (checked from {m['via']})")
    k = re.search(r"@@K (\d+)", t)
    return int(r[1]), int(float(r[2]) * 1000), ("found" if k and int(k[1]) > 0 else "") if m.get("keyword") else ""


def _ssl_days_local(host, port):
    ctx = ssl.create_default_context()
    with socket.create_connection((host, port), timeout=10) as s:
        with ctx.wrap_socket(s, server_hostname=host) as ss:
            cert = ss.getpeercert()
    exp = datetime.strptime(cert["notAfter"], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
    issuer = dict(x[0] for x in cert.get("issuer", ()))
    return (exp.timestamp() - time.time()) / DAY, exp.timestamp(), issuer.get("organizationName") or issuer.get("commonName", "")


def _ssl_days_via(m):
    script = (f"echo | openssl s_client -servername {q(m['host'])} -connect {q(m['host'] + ':' + str(m['port']))} 2>/dev/null "
              "| openssl x509 -noout -enddate -issuer 2>&1")
    rc, out, err = ssh(m["via"], "sh -c " + q(script), timeout=30)
    t = out.decode("utf-8", "replace") if isinstance(out, bytes) else out
    e = re.search(r"notAfter=(.+)", t)
    if not e:
        raise RemoteError("could not read the certificate (openssl missing on the server?)")
    exp = datetime.strptime(e[1].strip().replace("  ", " "), "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
    iss = re.search(r"O ?= ?([^,\n]+)", t)
    return (exp.timestamp() - time.time()) / DAY, exp.timestamp(), iss[1].strip() if iss else ""


def check(m):
    """-> result dict; never raises"""
    r = {"t": time.time(), "ok": False, "ms": None, "code": None, "err": "", "days": None}
    try:
        if m["type"] == "http":
            code, ms, body = (_http_via if m.get("via") else _http_local)(m)
            r.update(code=code, ms=ms)
            ok = _code_ok(m["expect"], code)
            if ok and m.get("keyword"):
                found = body == "found" if m.get("via") else m["keyword"] in body
                if not found:
                    ok, r["err"] = False, f"keyword “{m['keyword']}” not in the page"
            if not ok and not r["err"]:
                r["err"] = f"HTTP {code}"
            r["ok"] = ok
        else:
            days, exp, issuer = _ssl_days_via(m) if m.get("via") else _ssl_days_local(m["host"], m["port"])
            r.update(days=round(days, 1), exp=exp, issuer=issuer, ok=days > m.get("warn", 14))
            if days <= 0:
                r["err"] = "certificate expired"
            elif not r["ok"]:
                r["err"] = f"certificate expires in {int(days)} day{'s' if int(days) != 1 else ''}"
    except ssl.SSLCertVerificationError as e:
        r["err"] = "certificate problem: " + (e.verify_message or str(e))[:160]
    except (urllib.error.URLError, OSError, ValueError, RemoteError) as e:
        r["err"] = str(getattr(e, "reason", None) or e)[:200]
    except Exception as e:                                   # noqa: BLE001
        r["err"] = f"{type(e).__name__}: {e}"[:200]
    return r


def run_one(m):
    r = check(m)
    with _LOCK:
        LAST[m["id"]] = r
        HIST.setdefault(m["id"], []).append([round(r["t"]), r["ok"], r["ms"], r["code"] if m["type"] == "http" else r["days"], r["err"][:80]])
        HIST[m["id"]] = [p for p in HIST[m["id"]] if p[0] > time.time() - DAY][-1500:]
    return r


def tick():
    if ondemand():                       # no monitoring: connect only to what the user opens
        return
    now = time.time()
    due = [m for m in load() if m.get("on") and now - (LAST.get(m["id"]) or {}).get("t", 0) >= m["every"] * 60 - 5]
    if not due:
        return
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(run_one, due))
    with _LOCK:
        try:
            _save_hist()
        except OSError:
            pass


def _loop():
    while True:
        try:
            tick()
        except Exception:                                    # noqa: BLE001 - never let the loop die
            pass
        time.sleep(30)


def start():
    _load_hist()
    threading.Thread(target=_loop, daemon=True, name="kubeock-monitors").start()


def summary(m):
    h = HIST.get(m["id"], [])
    last = LAST.get(m["id"])
    ms = [p[2] for p in h if p[1] and p[2] is not None]
    return {**m, "last": last, "uptime": round(100 * sum(1 for p in h if p[1]) / len(h), 2) if h else None,
            "avg_ms": int(sum(ms) / len(ms)) if ms else None, "checks": len(h),
            "spark": [[p[0], p[1], p[2]] for p in h[-60:]],
            "down_since": next((p[0] for p in reversed(h) if p[1]), None) if last and not last["ok"] else None}


def r_monitors(d):
    op = d.get("op", "list")
    lst = load()
    if op == "list":
        return {"monitors": [summary(m) for m in lst]}
    if op == "save":
        old = next((m for m in lst if m["id"] == d.get("id")), None) if d.get("id") else None
        m = clean(d, old)
        lst = [x for x in lst if x["id"] != m["id"]] + [m]
        save(lst)
        run_one(m)
        with _LOCK:
            _save_hist()
        return {"monitor": summary(m)}
    if op == "delete":
        save([x for x in lst if x["id"] != d.get("id")])
        with _LOCK:
            HIST.pop(d.get("id"), None)
            LAST.pop(d.get("id"), None)
            _save_hist()
        return {}
    if op == "check":
        m = next((x for x in lst if x["id"] == d.get("id")), None)
        if not m:
            raise RemoteError("monitor not found")
        run_one(m)
        with _LOCK:
            _save_hist()
        return {"monitor": summary(m)}
    raise RemoteError("bad op")


ROUTES = {"/api/monitors": r_monitors}
