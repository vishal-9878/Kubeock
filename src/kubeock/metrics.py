"""Metrics history: CPU / memory / disk of each server, sampled in the background while Kubeock runs (the same small
probe the dashboard uses, over SSH, only on servers the dashboard checks). Kept 7 days in CONF/metrics.json.
Disk forecast: a straight line through the last 3 days of disk use -> "full in about N days"."""
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from kubeock.core import CONF, INFO, KEEP, SETTINGS, RemoteError, probe, servers

MET_JSON = os.path.join(CONF, "metrics.json")
CFG_JSON = os.path.join(CONF, "metrics_cfg.json")
HIST = {}                          # server -> [[t, cpu%, mem%, disk%], ...]
KEEP_S = 7 * 86400
_LOCK = threading.Lock()


def cfg():
    try:
        v = json.load(open(CFG_JSON))
        return {"on": v.get("on", True) is not False, "every": max(1, min(int(v.get("every") or 5), 60))}
    except (OSError, ValueError):
        return {"on": True, "every": 5}


def _save():
    os.makedirs(CONF, exist_ok=True)
    tmp = MET_JSON + ".tmp"
    with open(tmp, "w") as f:
        json.dump(HIST, f, separators=(",", ":"))
    os.replace(tmp, MET_JSON)


def _load():
    try:
        v = json.load(open(MET_JSON))
        if isinstance(v, dict):
            HIST.update(v)
    except (OSError, ValueError):
        pass


def record(sv):
    m = (INFO.get(sv) or {}).get("m") or {}
    if m.get("mem") is None and m.get("disk") is None:
        return
    cpu = round(m["load"] / m["nproc"] * 100, 1) if m.get("load") is not None and m.get("nproc") else None
    with _LOCK:
        h = HIST.setdefault(sv, [])
        h.append([int(time.time()), cpu, m.get("mem"), m.get("disk")])
        cut = time.time() - KEEP_S
        while h and h[0][0] < cut:
            h.pop(0)


def targets():
    from kubeock.servers import ensure_layout, page_servers
    lay = ensure_layout()
    s = list(dict.fromkeys(page_servers(lay, "docker") + page_servers(lay, "pm2")))
    if not SETTINGS.get("homecheck"):
        s = [x for x in s if x in KEEP]
        try:                                                 # servers the dashboard watches are checked anyway
            from kubeock.tools import WATCH_T
            s += [x for x, t in list(WATCH_T.items()) if time.time() - t < 600 and x not in s]
        except ImportError:
            pass
    known = servers()
    return [x for x in s if x in known]


def sample():
    srv = targets()

    def one(sv):
        try:
            if probe(sv):
                record(sv)
        except Exception:                                    # noqa: BLE001 - an offline server just has a gap
            pass
    with ThreadPoolExecutor(12) as ex:
        list(ex.map(one, srv))
    with _LOCK:
        try:
            _save()
        except OSError:
            pass


def _loop():
    last = 0
    while True:
        c = cfg()
        if c["on"] and not SETTINGS.get("ondemand", True) and time.time() - last >= c["every"] * 60:
            last = time.time()
            try:
                sample()
            except Exception:                                # noqa: BLE001
                pass
        time.sleep(20)


def start():
    _load()
    threading.Thread(target=_loop, daemon=True, name="kubeock-metrics").start()


def forecast(h):
    """days until the disk is full (None when it is not growing / not enough data)"""
    pts = [(p[0], p[3]) for p in h if p[3] is not None and p[0] > time.time() - 3 * 86400]
    for i in range(len(pts) - 1, 0, -1):                     # a cleanup (a drop of 3% or more): only what came after it
        if pts[i - 1][1] - pts[i][1] >= 3:
            pts = pts[i:]
            break
    if len(pts) < 12 or pts[-1][0] - pts[0][0] < 6 * 3600:
        return None, None
    n = len(pts)
    mx = sum(t for t, _ in pts) / n
    my = sum(v for _, v in pts) / n
    den = sum((t - mx) ** 2 for t, _ in pts)
    if not den:
        return None, None
    slope = sum((t - mx) * (v - my) for t, v in pts) / den * 86400          # % per day
    if slope <= 0.05:
        return None, round(slope, 2)
    cur = pts[-1][1]
    return round(max(0.0, (100 - cur) / slope), 1), round(slope, 2)


def summary(sv):
    h = HIST.get(sv, [])
    day = [p for p in h if p[0] > time.time() - 86400]
    col = lambda i: [p[i] for p in day if p[i] is not None]
    fc, slope = forecast(h)
    d3 = [(p[0], p[3]) for p in h if p[3] is not None and p[0] > time.time() - 3 * 86400]
    st = max(1, len(d3) // 60)
    return {"server": sv, "last": h[-1] if h else None, "points": len(h), "full_in": fc, "slope": slope,
            "full_at": int(time.time() + fc * 86400) if fc is not None else None,
            "since": d3[0][0] if d3 else None, "dtrend": d3[::st] + ([d3[-1]] if d3 and (len(d3) - 1) % st else []),
            "cpu24": [round(sum(col(1)) / len(col(1)), 1), max(col(1))] if col(1) else None,
            "mem24": [round(sum(col(2)) / len(col(2)), 1), max(col(2))] if col(2) else None,
            "spark": [[p[0], p[1], p[2], p[3]] for p in day[-96:]]}


def r_metrics(d):
    op = d.get("op", "summary")
    if op == "summary":
        with _LOCK:
            return {"servers": [summary(s) for s in sorted(HIST) if s in servers()], "cfg": cfg()}
    if op == "get":
        sv = d.get("server")
        rng = {"1h": 3600, "6h": 6 * 3600, "24h": 86400, "7d": 7 * 86400}.get(d.get("range"), 86400)
        with _LOCK:
            h = [p for p in HIST.get(sv, []) if p[0] > time.time() - rng]
            s = summary(sv) if sv in HIST else None
        step = max(1, len(h) // 600)                          # at most ~600 points to draw
        return {"points": h[::step], "summary": s}
    if op == "cfg":
        c = {"on": d.get("on", True) is not False, "every": max(1, min(int(d.get("every") or 5), 60))}
        os.makedirs(CONF, exist_ok=True)
        with open(CFG_JSON, "w") as f:
            json.dump(c, f)
        return {"cfg": c}
    if op == "now":
        sample()
        return {}
    raise RemoteError("bad op")


ROUTES = {"/api/metrics": r_metrics}
