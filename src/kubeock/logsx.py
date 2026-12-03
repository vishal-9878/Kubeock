"""Logs explorer: search Docker container logs, PM2 log files, the systemd journal and Kubernetes pod logs on many
servers / a cluster at once. Filtering (text or regex, level) runs on the server with grep, so only matching lines
travel back. Read-only."""
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from kubeock.core import NeedSudo, RemoteError, q, servers, srun, text
from kubeock.pm2 import PM2

LV_ERR = r"error|fatal|panic|exception|traceback|critical|crit\b|emerg|alert\b|\bfail(ed|ure)?\b|segfault|oomkill|out of memory"
LV_WARN = LV_ERR + r"|warn(ing)?\b|deprecat"
MAX_LINES = 4000
TS_ISO = re.compile(r"^(\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:[.,]\d+)?)(Z|[+-]\d\d:?\d\d)?")


def _ts(s):
    """leading ISO time -> epoch seconds (None if there is none)"""
    m = TS_ISO.match(s)
    if not m:
        return None, s
    base = m[1].replace(",", ".").replace(" ", "T")
    if "." in base:
        a, b = base.split(".", 1)
        base = a + "." + b[:6]
    tz = m[2] or ""
    try:
        if tz == "Z":
            dt = datetime.fromisoformat(base).replace(tzinfo=timezone.utc)
        elif tz:
            dt = datetime.fromisoformat(base + tz[:3] + ":" + tz[-2:])
        else:
            dt = datetime.fromisoformat(base)                    # local time of the server - best guess
        return dt.timestamp(), s[m.end():].lstrip()
    except ValueError:
        return None, s


def level(line):
    if re.search(LV_ERR, line, re.I):
        return "error"
    if re.search(r"warn(ing)?\b|deprecat", line, re.I):
        return "warn"
    return ""


def _filter_sh(d):
    """shell function `flt` that keeps only the wanted lines"""
    parts = []
    if d.get("q"):
        parts.append(f"grep -a {'-E' if d.get('regex') else '-F'} {'' if d.get('case') else '-i'} -e {q(d['q'])}")
    lv = d.get("level")
    if lv in ("error", "warn"):
        parts.append(f"grep -a -E -i -e {q(LV_ERR if lv == 'error' else LV_WARN)}")
    return "flt() { " + (" | ".join(parts) or "cat") + "; }\n"


def _server(sv, d, mins, lim):
    src = set(d.get("sources") or ())
    nf = str(d.get("name") or "")
    sh = [_filter_sh(d), f"NF={q(nf)}\n"]
    if "docker" in src:
        sh.append(f"""$DK ps -a --format '{{{{.Names}}}}' 2>/dev/null | head -80 | while IFS= read -r n; do
  case "$n" in k8s_*) continue;; esac      # kubelet's own containers: use the Kubernetes source
  if [ -n "$NF" ] && ! printf '%s' "$n" | grep -qiF -e "$NF"; then continue; fi
  $DK logs --since {mins}m --timestamps "$n" 2>&1 </dev/null | flt | tail -n {lim} | awk -v n="$n" '{{print "@@D\\t" n "\\t" $0}}'
done
""")
    if "journal" in src:
        pr = {"error": "-p err", "warn": "-p warning"}.get(d.get("level"), "")
        dq = dict(d, level="")                                   # the journal's own priority does the level
        sh.append(_filter_sh(dq).replace("flt()", "jflt()"))
        sh.append(f"""$S journalctl --since "{mins} min ago" -o short-iso --no-pager -q {pr} 2>/dev/null </dev/null | jflt | tail -n {lim * 3} | awk '{{print "@@J\\tjournal\\t" $0}}'\n""")
    if "pm2" in src:
        for dm in PM2.get(sv, {}).get("daemons", []):
            for p in dm.get("procs", []):
                name = str(p.get("name") or "")
                if nf and nf.lower() not in name.lower():
                    continue
                for path in {p.get("out"), p.get("err")} - {None, "", "/dev/null"}:
                    tag = f"{name}\t{dm.get('user', '')}"
                    sh.append(f"$S tail -n 20000 {q(path)} 2>/dev/null </dev/null | flt | tail -n {lim} | awk -v n={q(tag)} '{{print \"@@P\\t\" n \"\\t\" $0}}'\n")
    sh.append("echo @@END\n")
    try:
        rc, out, err = srun(sv, "".join(sh), timeout=90, lazy=True)
    except NeedSudo:
        return [], f"{sv}: sudo password needed"
    except Exception as e:                                       # noqa: BLE001 - one server failing must not stop the search
        return [], f"{sv}: {e}"
    t = text(out)
    hits = []
    for line in t.splitlines():
        if line.startswith("@@D\t"):
            _, name, msg = line.split("\t", 2)
            ts, msg = _ts(msg)
            hits.append({"server": sv, "src": "docker", "name": name, "t": ts, "line": msg})
        elif line.startswith("@@J\t"):
            _, _, msg = line.split("\t", 2)
            ts, rest = _ts(msg)
            m = re.match(r"(\S+)\s+([^:\[\s]+)(?:\[\d+\])?:\s?(.*)", rest)   # host unit[pid]: message
            hits.append({"server": sv, "src": "journal", "name": m[2] if m else "journal", "t": ts, "line": m[3] if m else rest})
        elif line.startswith("@@P\t"):
            parts = line.split("\t", 3)
            if len(parts) == 4:
                ts, msg = _ts(re.sub(r"^\d+\|[^|]*\|\s*", "", parts[3]))     # pm2 "id|name| " prefix, if any
                hits.append({"server": sv, "src": "pm2", "name": parts[1], "user": parts[2], "t": ts, "line": msg})
    note = None
    if "@@END" not in t:
        note = f"{sv}: " + (ANSI_RE.sub("", err if isinstance(err, str) else err.decode("utf-8", "replace")).strip()[:200] or "did not answer in time")
    return hits, note


ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _k8s(d, mins, lim):
    from kubeock import k8s as K8S
    cid, ns, nf = d.get("cid"), str(d.get("ns") or ""), str(d.get("name") or "").lower()
    if ns:
        K8S.chk_ns(ns, allow_empty=False)
    pods = K8S.kjson(cid, ["get", "pods"] + (["-n", ns] if ns else ["-A"]), timeout=40).get("items", [])
    pods = [p for p in pods if (p.get("status") or {}).get("phase") != "Pending" and (not nf or nf in p["metadata"]["name"].lower())]
    pods.sort(key=lambda p: -sum(c.get("restartCount", 0) for c in (p.get("status") or {}).get("containerStatuses") or []))
    pods = pods[:40]
    flags = 0 if d.get("case") else re.I
    try:
        rx = re.compile(d["q"] if d.get("regex") else re.escape(d["q"]), flags) if d.get("q") else None
    except re.error as e:
        raise RemoteError(f"bad regular expression: {e}")
    lvrx = re.compile(LV_ERR if d.get("level") == "error" else LV_WARN, re.I) if d.get("level") in ("error", "warn") else None
    label = str(cid).split(":", 1)[-1]

    def one(p):
        m = p["metadata"]
        rc, out, err = K8S.kexec(cid, ["logs", m["name"], "-n", m["namespace"], f"--since={mins}m", "--timestamps", "--all-containers",
                                       "--prefix", f"--tail={max(lim * 20, 500)}"], timeout=40)
        res = []
        for line in K8S.U.text(out).splitlines():
            mm = re.match(r"\[pod/[^/]+/([^\]]+)\]\s+(.*)", line)
            ctr, msg = (mm[1], mm[2]) if mm else ("", line)
            if (rx and not rx.search(msg)) or (lvrx and not lvrx.search(msg)):
                continue
            ts, msg = _ts(msg)
            res.append({"server": label, "src": "k8s", "name": f"{m['namespace']}/{m['name']}" + (f" · {ctr}" if ctr else ""),
                        "ns": m["namespace"], "pod": m["name"], "t": ts, "line": msg})
        return res[-lim:]
    with ThreadPoolExecutor(8) as ex:
        return [h for r in ex.map(one, pods) for h in r], len(pods)


def r_logsearch(d):
    t0 = time.time()
    mins = max(1, min(int(d.get("since") or 60), 7 * 24 * 60))
    lim = max(10, min(int(d.get("limit") or 200), 2000))
    src = [s for s in (d.get("sources") or []) if s in ("docker", "pm2", "journal", "k8s")]
    if not src:
        raise RemoteError("choose at least one source")
    if d.get("regex") and d.get("q"):
        try:
            re.compile(d["q"])
        except re.error as e:
            raise RemoteError(f"bad regular expression: {e}")
    d = dict(d, sources=src)
    hits, notes, nsrv, npods = [], [], 0, 0
    jobs = []
    known = servers()
    if set(src) - {"k8s"}:
        srvs = [x for x in (d.get("servers") or []) if x in known][:60]
        nsrv = len(srvs)
        jobs += [("srv", x) for x in srvs]
    if "k8s" in src and d.get("cid"):
        jobs.append(("k8s", d["cid"]))

    def run_job(j):
        if j[0] == "srv":
            return _server(j[1], d, mins, lim)
        try:
            h, n = _k8s(d, mins, lim)
            return h, ("pods", n)
        except Exception as e:                                   # noqa: BLE001
            return [], f"Kubernetes: {e}"
    with ThreadPoolExecutor(12) as ex:
        for h, note in ex.map(run_job, jobs):
            hits += h
            if isinstance(note, tuple):
                npods = note[1]
            elif note:
                notes.append(note)
    for h in hits:
        h["lv"] = level(h["line"])
        h["line"] = ANSI_RE.sub("", h["line"])[:4000]
    hits.sort(key=lambda h: -(h["t"] or 0))
    return {"hits": hits[:MAX_LINES], "truncated": len(hits) > MAX_LINES, "total": len(hits), "notes": notes,
            "servers": nsrv, "pods": npods, "ms": int((time.time() - t0) * 1000), "since": mins}


ROUTES = {"/api/logsearch": r_logsearch}
