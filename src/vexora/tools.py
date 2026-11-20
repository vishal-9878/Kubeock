"""Tools across servers: disk analysis and cleanup, run a command on many servers, saved commands, global search."""
import base64, time, difflib, hashlib, hmac, json, os, re, secrets, select, shlex, signal, struct, subprocess, threading, webbrowser  # noqa: F401
import socket  # noqa: F401
import urllib.parse  # noqa: F401
from urllib.parse import urlparse, parse_qs  # noqa: F401
from concurrent.futures import ThreadPoolExecutor  # noqa: F401
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler  # noqa: F401
from .core import (ANSI, CONF, CONTAINERS, INFO, KEEP, LOCK, NeedSudo, RemoteError, SETTINGS, danger_check, dk, guard,
    probe, q, run, scan_one, server_list, servers, srun, text)
from .servers import ensure_layout, page_servers
from .pm2 import PM2, pm2_scan


# ---------------- elevation helper ----------------
def can_elevate(server):
    if INFO.get(server, {}).get("sudo") is None:
        probe(server)
    m = INFO.get(server, {}).get("sudo")
    return m == "nopass" or (m == "pass")      # 'pass' raises NeedSudo until unlocked -> UI asks once


# ---------------- disk analysis & cleanup ----------------
# Split in three so the dialog fills in as each part arrives (they run in parallel):
#   fast   - df, logs, journal (seconds)
#   docker - `docker system df` (slow with many images / big volumes)
#   slow   - du over /var/log and the biggest folders (up to ~45 s)
DISK_SH = {
    "fast": r"""
echo @@DF; df -PB1 / /var/lib/docker /home 2>/dev/null | awk 'NR>1{print $6"\t"$2"\t"$3"\t"$4}' | sort -u
if $DK info >/dev/null 2>&1; then echo @@HASDOCKER; echo @@CNAMES; $DK ps -a --no-trunc --format '{{.ID}}\t{{.Names}}' 2>/dev/null; fi
echo @@CLOGS; $S find /var/lib/docker/containers -name '*-json.log' -printf '%b\t%p\n' 2>/dev/null | awk -F'\t' '{print $1*512"\t"$2}' | sort -rn | head -20
echo @@JOURNAL; $S journalctl --disk-usage 2>/dev/null | grep -o '[0-9.]*[KMGT]\?B\?' | head -1
echo @@ROTATED; $S find /var/log -type f \( -name '*.gz' -o -name '*.[0-9]' -o -name '*.old' \) -printf '%b\n' 2>/dev/null | awk '{s+=$1*512;n++}END{print s+0"\t"n+0}'
echo @@BIGLOGS; $S find /var/log -type f -size +50M -printf '%b\t%p\n' 2>/dev/null | awk -F'\t' '$1*512>50000000{print $1*512"\t"$2}' | sort -rn | head -10
true
""",
    "docker": r"""
if $DK info >/dev/null 2>&1; then
  echo @@DOCKER; $DK system df --format '{{.Type}}\t{{.TotalCount}}\t{{.Active}}\t{{.Size}}\t{{.Reclaimable}}' 2>/dev/null
fi
true
""",
    "slow": r"""
echo @@VARLOG; $S du -s -B1 /var/log 2>/dev/null | cut -f1
echo @@PM2; $S du -s -B1 /root/.pm2/logs /home/*/.pm2/logs 2>/dev/null
echo @@TOPDIRS; $S timeout 45 du -x -B1 -d1 --exclude=/var/lib/docker --exclude=/var/lib/containerd /var /var/lib /home /opt /srv /root /tmp /usr/local 2>/dev/null | sort -rn | awk '!seen[$2]++' | head -20
true
""",
}
DISK_CACHE = {}          # server -> {"t": time, "data": {...}}: shown at once next time, then refreshed


def _sz(v):
    m = re.match(r"([\d.]+)\s*([KMGT]?)B?", v or "")
    if not m:
        return 0
    return int(float(m[1]) * {"": 1, "K": 1e3, "M": 1e6, "G": 1e9, "T": 1e12}[m[2]])


def r_disk(d):
    """One part ("fast" / "docker" / "slow") or all of it; with cached=1 just the last result (no SSH)."""
    s = d["server"]
    if d.get("cached"):
        return DISK_CACHE.get(s) or {}
    part = d.get("part")
    parts = [part] if part in DISK_SH else list(DISK_SH)
    script = "\n".join(DISK_SH[p] for p in parts)
    rc, out, err = srun(s, script, timeout=150)
    el = INFO.get(s, {}).get("sudo") in ("nopass", "pass")
    sec, cur = {}, None
    for line in out.decode("utf-8", "replace").splitlines():
        if line.startswith("@@"):
            cur = line[2:].strip(); sec[cur] = []
        elif cur and line.strip():
            sec[cur].append(line.split("\t"))
    res = {"elevated": el}
    if "fast" in parts:
        names = {r[0]: r[1] for r in sec.get("CNAMES", []) if len(r) > 1}
        res.update({
            "df": [{"mount": r[0], "size": int(r[1]), "used": int(r[2]), "free": int(r[3])} for r in sec.get("DF", []) if len(r) == 4],
            "has_docker": "HASDOCKER" in sec,
            "clogs": [{"size": int(r[0]), "path": r[1], "name": names.get(r[1].split("/")[-2], r[1].split("/")[-2][:12])}
                      for r in sec.get("CLOGS", []) if len(r) == 2 and r[0].isdigit()],
            "journal": _sz((sec.get("JOURNAL") or [[""]])[0][0]),
            "rotated": dict(zip(("size", "count"), map(int, (sec.get("ROTATED") or [["0", "0"]])[0][:2]))) if sec.get("ROTATED") else {"size": 0, "count": 0},
            "biglogs": [{"size": int(r[0]), "path": r[1]} for r in sec.get("BIGLOGS", []) if len(r) == 2 and r[0].isdigit()]})
    if "docker" in parts:
        res["docker"] = [{"type": r[0], "total": r[1], "active": r[2], "size": _sz(r[3]), "reclaim": _sz(r[4]),
                          "reclaim_txt": r[4]} for r in sec.get("DOCKER", []) if len(r) >= 5]
    if "slow" in parts:
        res.update({
            "varlog": int((sec.get("VARLOG") or [["0"]])[0][0] or 0),
            "pm2": [{"size": int(r[0] or 0), "path": r[1]} for r in sec.get("PM2", []) if len(r) == 2],
            "topdirs": [{"size": int(r[0]), "path": r[1]} for r in sec.get("TOPDIRS", []) if len(r) == 2 and r[0].isdigit()]})
    c = DISK_CACHE.setdefault(s, {"t": 0, "data": {}})
    c["data"].update(res)
    c["t"] = time.time()
    return res


CLEAN = {
    "docker_dangling": ("$DK image prune -f", ""),
    "docker_images": ("$DK image prune -a -f", ""),
    "docker_builder": ("$DK builder prune -f", ""),
    "docker_containers": ("$DK container prune -f", ""),
    "clogs_big": ("$S find /var/lib/docker/containers -name '*-json.log' -size +100M -exec truncate -s 0 {} + && echo done", ""),
    "journal": ("$S journalctl --vacuum-size=200M", ""),
    "rotated": ("$S find /var/log -type f \\( -name '*.gz' -o -name '*.[0-9]' -o -name '*.old' \\) -print -delete | wc -l | sed 's/$/ files deleted/'", ""),
}


def r_cleanup(d):
    s, a, arg = d["server"], d.get("action"), d.get("arg", "")
    guard(d, s, "disk cleanup")
    if a in CLEAN:
        cmd = CLEAN[a][0]
    elif a == "clog" and re.fullmatch(r"/var/lib/docker/containers/[0-9a-f]{64}/[0-9a-f]{64}-json\.log", arg):
        cmd = f"$S truncate -s 0 {q(arg)} && echo emptied {q(arg)}"
    elif a == "pm2logs" and re.fullmatch(r"(/root|/home/[A-Za-z0-9._-]+)/\.pm2/logs", arg):
        cmd = (f"$S find {q(arg)} -type f -name '*__*.log' -delete; "          # pm2-logrotate old files
               f"$S find {q(arg)} -type f -name '*.log' -exec truncate -s 0 {{}} + ; echo emptied PM2 logs in {q(arg)}")
    else:
        raise RemoteError("bad cleanup action")
    rc, out, err = srun(s, f"df -PB1 / | awk 'NR==2{{print \"@@FREE \"$4}}'; {cmd} 2>&1; df -PB1 / | awk 'NR==2{{print \"@@FREE \"$4}}'",
                        timeout=600)
    t = text(out)
    fr = re.findall(r"@@FREE (\d+)", t)
    freed = int(fr[-1]) - int(fr[0]) if len(fr) == 2 else None
    return {"rc": rc, "output": re.sub(r"@@FREE \d+\n?", "", t + err).strip(), "freed": freed}


# ---------------- run a command on many servers ----------------
def r_multirun(d):
    srvs, cmd, sudo = d.get("servers") or [], (d.get("cmd") or "").strip(), bool(d.get("sudo"))
    if not cmd:
        raise RemoteError("enter a command")
    known = servers()
    srvs = [x for x in srvs if x in known][:50]
    danger_check(d, cmd)
    for sv in srvs:
        guard(d, sv, "run a command")
    tmo = max(5, min(int(d.get("timeout") or 120), 900))

    def one(sv):
        t0 = time.time()
        try:
            rc, out, err = run(sv, cmd, elevate=sudo, timeout=tmo)
            return {"server": sv, "rc": rc, "output": (text(out) + ANSI.sub("", err)).rstrip()[-200000:], "ms": int((time.time() - t0) * 1000)}
        except NeedSudo:
            return {"server": sv, "rc": None, "need_sudo": True, "output": "sudo password needed - unlock this server first"}
        except Exception as e:
            return {"server": sv, "rc": None, "output": str(e)}
    with ThreadPoolExecutor(16) as ex:
        return {"results": list(ex.map(one, srvs))}


# ---------------- saved commands (runbooks) ----------------
CMDS_JSON = os.path.join(CONF, "commands.json")


def load_cmds():
    try:
        return json.load(open(CMDS_JSON))
    except (OSError, ValueError):
        return [{"id": "disk", "name": "Disk usage", "cmd": "df -h / && echo && du -xsh /var/log /var/lib/docker 2>/dev/null", "sudo": False},
                {"id": "docker-ps", "name": "Docker containers", "cmd": "docker ps --format 'table {{.Names}}\\t{{.Status}}\\t{{.Ports}}'", "sudo": False},
                {"id": "pm2", "name": "PM2 list", "cmd": "pm2 list", "sudo": False},
                {"id": "mem", "name": "Memory & load", "cmd": "uptime && free -h", "sudo": False},
                {"id": "top-cpu", "name": "Top CPU processes", "cmd": "ps -eo pid,user,%cpu,%mem,etime,cmd --sort=-%cpu | head -15", "sudo": False}]


def r_cmds(d):
    op = d.get("op", "list")
    lst = load_cmds()
    if op == "save":
        name, cmd = (d.get("name") or "").strip()[:60], (d.get("cmd") or "").strip()
        if not name or not cmd:
            raise RemoteError("name and command are required")
        cid = d.get("id") or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") + "-" + secrets.token_hex(2)
        lst = [c for c in lst if c["id"] != cid] + [{"id": cid, "name": name, "cmd": cmd, "sudo": bool(d.get("sudo"))}]
    elif op == "delete":
        lst = [c for c in lst if c["id"] != d.get("id")]
    if op in ("save", "delete"):
        os.makedirs(CONF, exist_ok=True)
        json.dump(lst, open(CMDS_JSON, "w"), indent=2)
    return {"cmds": lst}


# ---------------- global search index ----------------
INDEX = {"t": 0}


def r_index(d):
    if d.get("force") or time.time() - INDEX["t"] > 90:
        lay = ensure_layout()
        dk, pm = page_servers(lay, "docker"), page_servers(lay, "pm2")
        if not SETTINGS["homecheck"]:       # only what is connected anyway; others show what was seen last
            dk, pm = [x for x in dk if x in KEEP], [x for x in pm if x in KEEP]
        with ThreadPoolExecutor(16) as ex:
            list(ex.map(scan_one, dk))

            def ps(sv):
                try:
                    pm2_scan(sv)
                except Exception:
                    pass
            list(ex.map(ps, pm))
        INDEX["t"] = time.time()
    lay = ensure_layout()
    pm = page_servers(lay, "pm2")
    procs = []
    for sv in pm:
        dd = PM2.get(sv)
        if not dd:
            continue
        for dm in dd["daemons"]:
            procs += [{"server": sv, "user": dm["user"], "home": dm["home"], "id": p.get("id"), "name": p.get("name"),
                       "status": p.get("status"), "script": p.get("script") or "", "cwd": p.get("cwd") or "",
                       "restarts": p.get("restarts") or 0, "unstable": p.get("unstable") or 0, "uptime": p.get("uptime")} for p in dm["procs"]]
    with LOCK:
        cs = list(CONTAINERS.values())
    return {"containers": cs, "pm2": procs, "pages": {"docker": page_servers(lay, "docker"), "pm2": pm}, "servers": server_list()}
