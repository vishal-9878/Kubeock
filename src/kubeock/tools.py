"""Tools across servers: disk analysis and cleanup, run a command on many servers, saved commands, global search."""
import base64, time, difflib, hashlib, hmac, json, os, re, secrets, select, shlex, signal, struct, subprocess, threading, webbrowser  # noqa: F401
import socket  # noqa: F401
import urllib.parse  # noqa: F401
from urllib.parse import urlparse, parse_qs  # noqa: F401
from concurrent.futures import ThreadPoolExecutor  # noqa: F401
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler  # noqa: F401
from .core import (ondemand, ANSI, CONF, CONTAINERS, INFO, KEEP, LOCK, NeedSudo, RemoteError, SETTINGS, danger_check, dk, guard,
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
    "docker_builder": ("$DK builder prune -af", ""),
    "docker_containers": ("$DK container prune -f", ""),
    "clogs_big": ("$S find /var/lib/docker/containers -name '*-json.log' -size +100M -exec truncate -s 0 {} + && echo done", ""),
    "journal": ("$S journalctl --vacuum-size=200M", ""),
    "rotated": ("$S find /var/log -type f \\( -name '*.gz' -o -name '*.[0-9]' -o -name '*.old' \\) -print -delete | wc -l | sed 's/$/ files deleted/'", ""),
}


# Container logs older than a date: Docker's json-file logs are in time order, so the old part is the start of each
# file. awk finds the first line from the chosen day; fallocate --collapse-range removes the blocks before it in place
# (atomic, no extra disk space - works on a full disk; Docker keeps appending meanwhile without losing a line).
# Rotated parts (-json.log.1 ...) last written before the day are deleted whole. Only plain commands get sudo.
OLDLOGS_SH = r"""
CUT="$1"; DRY="$2"
$DK ps -a --no-trunc --format '@@CN {{.ID}} {{.Names}}' 2>/dev/null
for f in $($S find /var/lib/docker/containers -mindepth 2 -maxdepth 2 -type f -name '*-json.log' 2>/dev/null); do
  sz=$($S stat -c %s "$f" 2>/dev/null) || continue
  off=$($S env LC_ALL=C awk -v c="${CUT}T00:00:00" 'match($0,/"time": *"[^"]*"/){t=substr($0,RSTART,RLENGTH);sub(/^"time": *"/,"",t);sub(/"$/,"",t);m=1;if(t>=c){print o;f=1;exit}}{o+=length($0)+1}END{if(!f)print(m?o+0:"none")}' "$f" 2>/dev/null)
  case "$off" in ''|*[!0-9]*) continue;; esac
  [ "$off" -gt 0 ] || continue
  [ "$off" -gt "$sz" ] && off=$sz
  id=$(basename "$(dirname "$f")")
  how=""
  if [ -z "$DRY" ]; then
    # 1) collapse-range: the kernel drops whole blocks from the start in one step - lines Docker appends meanwhile
    #    are never lost. The few old bytes left before the first kept line become spaces (JSON readers skip them).
    bs=$($S stat -f -c %S "$f" 2>/dev/null); case "$bs" in ''|*[!0-9]*|0) bs=4096;; esac
    al=$((off / bs * bs)); [ "$al" -ge "$sz" ] && al=$((al - bs)); [ "$al" -lt 0 ] && al=0
    if [ "$al" -eq 0 ] || $S fallocate -c -o 0 -l "$al" "$f" 2>/dev/null; then
      rem=$((off - al))
      if [ "$rem" -gt 0 ]; then { head -c $((rem - 1)) /dev/zero | tr '\0' ' '; echo; } | $S dd of="$f" conv=notrunc status=none || continue; fi
      how=safe
    else
      # 2) file system without collapse-range (btrfs, zfs ...): left alone - shifting the file while Docker writes
      #    to it can lose or break lines (tested), so it is reported instead
      how=unsupported
    fi
  fi
  echo "@@OLD $id $off $sz $how"
done
if [ -z "$DRY" ]; then
  $S find /var/lib/docker/containers -mindepth 2 -maxdepth 2 -type f -name '*-json.log.*' ! -newermt "$CUT" -printf '@@ROT %s %p\n' -delete 2>/dev/null
else
  $S find /var/lib/docker/containers -mindepth 2 -maxdepth 2 -type f -name '*-json.log.*' ! -newermt "$CUT" -printf '@@ROT %s %p\n' 2>/dev/null
fi
true
"""


def _day(v):
    v = str(v or "")
    try:
        time.strptime(v, "%Y-%m-%d")
    except ValueError:
        v = ""
    if not re.fullmatch(r"20\d\d-\d\d-\d\d", v):
        raise RemoteError("choose the date to keep the logs from (YYYY-MM-DD)")
    if v > time.strftime("%Y-%m-%d", time.gmtime(time.time() + 86400)):
        raise RemoteError("the date is in the future - that would delete every log")
    return v


def oldlogs(s, before, dry=True):
    """bytes of container logs written before the day (dry) or trim them; per container + rotated parts"""
    before = _day(before)
    rc, out, err = srun(s, "set -- " + q(before) + " " + ("1" if dry else "''") + "\n" + OLDLOGS_SH, timeout=900)
    names, files, rot = {}, [], []
    for ln in text(out).splitlines():
        p = ln.split(" ", 3)
        if p[0] == "@@CN" and len(p) >= 3:
            names[p[1]] = p[2]
        elif p[0] == "@@OLD" and len(p) >= 4 and p[2].isdigit():
            q4 = p[3].split()
            files.append({"id": p[1][:12], "full": p[1], "old": int(p[2]), "size": int(q4[0]), "how": q4[1] if len(q4) > 1 else ""})
        elif p[0] == "@@ROT" and len(p) >= 3 and p[1].isdigit():
            rot.append(int(p[1]))
    for f in files:
        f["name"] = names.get(f.pop("full"), f["id"])
    files.sort(key=lambda f: -f["old"])
    return {"before": before, "files": files, "rotated": sum(rot), "rotated_n": len(rot),
            "bytes": sum(f["old"] for f in files) + sum(rot), "rc": rc, "err": text(err)[-500:]}


def r_oldlogs(d):
    """preview only (nothing is changed): how much the container logs before a day take"""
    s = d["server"]
    if s not in servers():
        raise RemoteError("unknown server")
    return oldlogs(s, d.get("before"), True)


# Docker prunes can take many minutes (23 GB of build cache = hundreds of thousands of files). They run detached on the
# server (nohup, output in ~/.kubeock-jobs/<id>.log), so no SSH timeout cuts them and they finish even when Kubeock
# is closed; Kubeock polls the free space and the log. sudo stays a plain command (servers that forbid shells).
BG_CLEAN = ("docker_builder", "docker_images", "docker_containers", "docker_dangling")
JOBS = {}          # job id -> {server, action, pid, root, free0, t0}


def bg_start(s, a):
    jid = secrets.token_hex(5)
    rc, out, err = srun(s, (
        f'J="$HOME/.kubeock-jobs"; mkdir -p "$J" && chmod 700 "$J" || exit 1; L="$J/{jid}.log"; '
        'R=$($DK info -f "{{.DockerRootDir}}" 2>/dev/null); [ -n "$R" ] && df -P "$R" >/dev/null 2>&1 || R=/; echo "@@ROOT $R"; '
        'df -PB1 "$R" | awk \'NR==2{print "@@FREE "$4}\'; '
        f'nohup {CLEAN[a][0]} > "$L" 2>&1 < /dev/null & echo "@@PID $!"'), timeout=60)
    t = text(out)
    pid, root, free = (re.search(p, t) for p in (r"@@PID (\d+)", r"@@ROOT (\S+)", r"@@FREE (\d+)"))
    if not pid:
        raise RemoteError((t + text(err)).strip()[-300:] or "could not start the cleanup")
    JOBS[jid] = {"server": s, "action": a, "pid": int(pid[1]), "root": root[1] if root else "/",
                 "free0": int(free[1]) if free else None, "t0": time.time()}
    return jid


def bg_poll(jid):
    j = JOBS.get(jid)
    if not j:
        raise RemoteError("this cleanup is not known (Kubeock was restarted?) - it may still finish on the server")
    rc, out, err = srun(j["server"], (
        f'L="$HOME/.kubeock-jobs/{jid}.log"; ps -p {j["pid"]} -o args= 2>/dev/null | grep -q prune && echo @@RUN; '
        f'df -PB1 {q(j["root"])} | awk \'NR==2{{print "@@FREE "$4}}\'; echo @@LOG; tail -c 4000 "$L" 2>/dev/null'), timeout=60, lazy=True)
    t = text(out)
    run = "@@RUN" in t
    fr = re.search(r"@@FREE (\d+)", t)
    log = t.split("@@LOG", 1)[1].strip() if "@@LOG" in t else ""
    freed = max(0, int(fr[1]) - j["free0"]) if fr and j["free0"] is not None else None
    res = {"running": run, "freed": freed, "elapsed": int(time.time() - j["t0"]), "output": log[-4000:], "action": j["action"]}
    if not run:
        ok = "Total reclaimed space" in log or (log == "" and freed is not None)
        res["rc"] = 0 if ok else 1
        JOBS.pop(jid, None)
        srun(j["server"], f'rm -f "$HOME/.kubeock-jobs/{jid}.log"', timeout=30, lazy=True)
    return res


def r_cleanup_job(d):
    j = JOBS.get(d.get("job"))
    if not j or j["server"] != d.get("server"):
        raise RemoteError("this cleanup is not known (Kubeock was restarted?) - it may still finish on the server")
    return bg_poll(d["job"])


def r_cleanup(d):
    s, a, arg = d["server"], d.get("action"), d.get("arg", "")
    guard(d, s, "disk cleanup")
    if a in BG_CLEAN:
        jid = bg_start(s, a)
        if d.get("bg"):                    # the page polls /api/cleanup_job and shows the progress
            return {"job": jid}
        while True:                        # callers that wait (cleanup on many servers, workflows)
            time.sleep(5)
            r = bg_poll(jid)
            if not r["running"]:
                return {"rc": r["rc"], "output": r["output"], "freed": r["freed"]}
    if a == "clogs_old":
        r = oldlogs(s, arg, False)
        skip = [f for f in r["files"] if f.get("how") == "unsupported"]
        lines = [f"{f['name']}: {f['old'] / 1e6:.1f} MB removed (logs before {r['before']})" for f in r["files"] if f not in skip]
        lines += [f"{f['name']}: not changed - this file system cannot cut a file safely while Docker writes to it "
                  f"(btrfs / zfs?); use Empty for this container instead" for f in skip]
        if r["rotated_n"]:
            lines.append(f"{r['rotated_n']} old rotated log part(s): {r['rotated'] / 1e6:.1f} MB deleted")
        return {"rc": r["rc"] or (1 if skip else 0), "output": "\n".join(lines) or f"no container logs from before {r['before']}",
                "freed": r["bytes"] - sum(f["old"] for f in skip),
                "files": r["files"]}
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


# ---------------- disk cleanup on many servers at once ----------------
# scan: disks + logs + `docker system df` of every server in parallel, turned into "what can be freed" per action.
# run:  chosen actions per server; protected servers are asked about before anything runs.
SAFE_CLEAN = ("docker_builder", "clogs_big", "journal", "rotated", "docker_dangling", "clogs_old")
RISKY_CLEAN = ("docker_images", "docker_containers")


def _fleet_one(sv):
    try:
        d = {}
        for part in ("fast", "docker"):
            d.update(r_disk({"server": sv, "part": part}))
    except NeedSudo:
        return {"server": sv, "need_sudo": True, "error": "sudo password needed"}
    except Exception as e:                                  # noqa: BLE001 - one bad server must not stop the scan
        return {"server": sv, "error": str(e)[:300]}
    if not d.get("df"):
        return {"server": sv, "error": "could not read the disk - server offline or SSH failed?"}
    root = next((f for f in d.get("df", []) if f["mount"] == "/"), (d.get("df") or [None])[0])
    dk = {x["type"]: x for x in d.get("docker") or []}
    est = {
        "docker_builder": (dk.get("Build Cache") or {}).get("reclaim", 0),
        "clogs_big": sum(c["size"] for c in d.get("clogs", []) if c["size"] > 100e6),
        "journal": max(0, d.get("journal", 0) - 200e6) if d.get("journal", 0) > 250e6 else 0,
        "rotated": (d.get("rotated") or {}).get("size", 0),
        "docker_images": (dk.get("Images") or {}).get("reclaim", 0),
        "docker_containers": (dk.get("Containers") or {}).get("reclaim", 0),
    }
    im = dk.get("Images") or {}
    return {"server": sv, "df": d.get("df", []), "root": root, "docker": d.get("has_docker", False), "elevated": d.get("elevated"),
            "est": {k: int(v) for k, v in est.items()},
            "images": {"total": im.get("total"), "active": im.get("active")}, "t": time.time()}


def r_cleanup_fleet(d):
    op = d.get("op", "scan")
    known = servers()
    if op == "scan":
        if not d.get("servers"):
            lay = ensure_layout()
            d["servers"] = list(dict.fromkeys(page_servers(lay, "docker") + page_servers(lay, "pm2")))
        srvs = [x for x in d["servers"] if x in known][:100]
        with ThreadPoolExecutor(8) as ex:
            return {"results": list(ex.map(_fleet_one, srvs))}
    if op == "oldlogs":                                    # preview of "container logs before <day>" per server
        before = _day(d.get("before"))
        srvs = [x for x in (d.get("servers") or []) if x in known][:100]

        def est(sv):
            try:
                r = oldlogs(sv, before, True)
                return {"server": sv, "bytes": r["bytes"], "n": len(r["files"])}
            except NeedSudo:
                return {"server": sv, "error": "sudo password needed"}
            except Exception as e:                          # noqa: BLE001
                return {"server": sv, "error": str(e)[:200]}
        with ThreadPoolExecutor(8) as ex:
            return {"results": list(ex.map(est, srvs)), "before": before}
    if op == "run":
        jobs = []
        for j in d.get("jobs") or []:
            acts = [a for a in (j.get("actions") or []) if a in SAFE_CLEAN + RISKY_CLEAN]
            if j.get("server") in known and acts:
                jobs.append((j["server"], list(dict.fromkeys(acts))))
        if not jobs:
            raise RemoteError("nothing chosen to clean up")
        before = _day(d.get("before")) if any("clogs_old" in a for _, a in jobs) else ""
        for sv, _ in jobs:                                  # every protected server is asked about first
            guard(d, sv, "disk cleanup")
        d["servers"] = [sv for sv, _ in jobs]               # names them in the activity history
        d["action"] = ",".join(sorted({a for _, acts in jobs for a in acts}))

        def one(job):
            sv, acts = job
            out, freed, ok = [], 0, True
            for a in acts:
                try:
                    r = r_cleanup({"server": sv, "action": a, "arg": before if a == "clogs_old" else "",
                                   "confirm_server": d.get("confirm_server") or ""})
                    ok = ok and r["rc"] == 0
                    freed += max(0, r.get("freed") or 0)
                    out.append(f"── {a}{'' if r['rc'] == 0 else ' (exit ' + str(r['rc']) + ')'}\n{r['output']}")
                except NeedSudo:
                    ok = False
                    out.append(f"── {a}\nsudo password needed - unlock {sv} first")
                    break
                except Exception as e:                      # noqa: BLE001
                    ok = False
                    out.append(f"── {a}\n{e}")
            return {"server": sv, "ok": ok, "freed": freed, "output": "\n".join(out)[-20000:]}
        with ThreadPoolExecutor(8) as ex:
            res = list(ex.map(one, jobs))
        return {"results": res, "freed": sum(r["freed"] for r in res)}
    raise RemoteError("bad op")


# ---------------- big file finder ----------------
# find: files over N MB under a folder (largest first). Each file gets a kind; Docker / database / system files can
# never be deleted from here (checked again on delete). "Empty" truncates (frees space at once even while a program
# keeps the file open); "Delete" refuses files a running program has open (fuser), since that frees nothing.
BIG_LOCK = (("docker", r"^/var/lib/(docker|containerd)/", "managed by Docker - use Disk cleanup"),
            ("db", r"^/var/lib/(mysql|mariadb|postgresql|pgsql|mongodb|mongo|redis|elasticsearch|opensearch|clickhouse|influxdb|cassandra|etcd|kubelet|rabbitmq)/",
             "database / cluster data"),
            ("system", r"^/(usr|bin|sbin|lib|lib32|lib64|libx32|boot|etc|snap|proc|sys|dev|run)/|^/var/lib/(snapd|dpkg|apt|rpm)/|^/(swapfile|swap\.img)$",
             "system file"))
BIG_MAX = 50


def _elevated(s):
    from .core import SUDO_PW
    m = INFO.get(s, {}).get("sudo")
    return m == "nopass" or (m == "pass" and SUDO_PW.get(s) is not None)


def big_kind(p):
    """-> (kind, can_delete, can_empty, hint)"""
    if not p.startswith("/") or "\n" in p or "/../" in p + "/" or "/./" in p + "/":
        return "bad", False, False, "bad path"
    if re.search(r"^/var/lib/docker/containers/[0-9a-f]{64}/[0-9a-f]{64}-json\.log$", p):
        return "clog", False, True, "container log - empty it"
    for kind, rx, hint in BIG_LOCK:
        if re.search(rx, p):
            return kind, False, False, hint
    if re.search(r"(^/var/log/|/\.pm2/logs/|\.log(\.\d+)?$|\.out$)", p):
        return "log", True, True, "log file - empty keeps it in place"
    if re.search(r"\.(t?gz|tar|zip|7z|bz2|xz|zst|rar|iso|img|qcow2|vmdk|sql|dump|bak|backup|old|snap)(\.\d+)?$", p, re.I):
        return "archive", True, False, "backup / archive?"
    if re.search(r"(^|/)core(\.\d+)?$|\.(core|hprof|dmp)$", p):
        return "dump", True, False, "crash / heap dump"
    return "file", True, True, ""


def r_bigfiles(d):
    s, op = d.get("server"), d.get("op", "find")
    if s not in servers():
        raise RemoteError("unknown server")
    if op == "find":
        path = str(d.get("path") or "/").strip() or "/"
        if not path.startswith("/") or "\n" in path:
            raise RemoteError("give an absolute folder, e.g. / or /home")
        mb = max(10, min(int(d.get("min") or 1024), 1024 * 1024))
        xdev = "-xdev " if d.get("xdev", True) else ""
        script = (f"[ -d {q(path)} ] || {{ echo @@NODIR; exit 0; }}\n"
                  f"echo @@DF; df -PB1 {q(path)} 2>/dev/null | awk 'NR==2{{print $6\"\\t\"$2\"\\t\"$3\"\\t\"$4}}'\n"
                  f"echo @@FILES; $S timeout 100 find {q(path)} {xdev}\\( -path /proc -o -path /sys -o -path /dev -o -path /run \\) -prune "
                  f"-o -type f -size +{mb}M -printf '%s\\t%T@\\t%u\\t%p\\n' 2>/dev/null | sort -rn | head -300\necho @@END\n")
        rc, out, err = srun(s, script, timeout=130, lazy=True)     # without a sudo password: unreadable folders are skipped
        t = text(out)
        if "@@NODIR" in t:
            raise RemoteError(f"{path}: no such folder on {s}")
        if "@@END" not in t:
            raise RemoteError((ANSI.sub("", err if isinstance(err, str) else err.decode("utf-8", "replace")).strip() or "the search did not finish")[:300])
        df = re.search(r"@@DF\n([^\n]*)", t)
        dfp = df[1].split("\t") if df and df[1].count("\t") == 3 else None
        files = []
        for line in t.split("@@FILES\n", 1)[-1].split("\n@@END")[0].splitlines():
            parts = line.split("\t", 3)
            if len(parts) != 4 or not parts[0].isdigit():
                continue
            kind, cdel, cempty, hint = big_kind(parts[3])
            files.append({"size": int(parts[0]), "t": float(parts[1] or 0), "user": parts[2], "path": parts[3],
                          "kind": kind, "del": cdel, "empty": cempty, "hint": hint})
        return {"files": files, "path": path, "min": mb, "truncated": len(files) >= 300,
                "df": {"mount": dfp[0], "size": int(dfp[1]), "used": int(dfp[2]), "free": int(dfp[3])} if dfp else None,
                "elevated": _elevated(s), "can_sudo": INFO.get(s, {}).get("sudo") == "pass"}
    if op in ("delete", "empty"):
        paths = [str(x) for x in (d.get("paths") or [])][:BIG_MAX]
        if not paths:
            raise RemoteError("choose files")
        for x in paths:
            kind, cdel, cempty, hint = big_kind(x)
            if not (cdel if op == "delete" else cempty):
                raise RemoteError(f"{x}: cannot {op} from here ({hint})")
        guard(d, s, f"{op} {len(paths)} file(s)")
        lines = []
        for i, x in enumerate(paths):
            P = q(x)
            act = f"$S truncate -s 0 -- {P}" if op == "empty" else f"$S rm -f -- {P}"
            busy = (f"elif command -v fuser >/dev/null 2>&1 && $S fuser -s {P} 2>/dev/null; then echo '@@R {i} inuse'; "
                    if op == "delete" else "")
            lines.append(f"if ! $S test -f {P} || $S test -L {P}; then echo '@@R {i} skipped'; {busy}"
                         f"elif {act}; then echo '@@R {i} ok'; else echo '@@R {i} failed'; fi")
        where = q(os.path.dirname(paths[0]) or "/")             # freed space is measured on the disk the files are on
        dfc = f"df -PB1 {where} 2>/dev/null | awk 'NR==2{{print \"@@FREE \"$4\" \"$6}}'"
        script = dfc + "\n" + "\n".join(lines) + "\nsync; " + dfc + "\n"
        rc, out, err = srun(s, script, timeout=300, lazy=True)
        t = text(out)
        st = dict(re.findall(r"@@R (\d+) (\w+)", t))
        if "failed" in st.values() and not _elevated(s) and INFO.get(s, {}).get("sudo") == "pass":
            raise NeedSudo(s)                               # probably root's files: ask for the password, the UI repeats
        fr = re.findall(r"@@FREE (\d+) (\S+)", t)
        return {"results": [{"path": x, "status": st.get(str(i), "failed")} for i, x in enumerate(paths)],
                "freed": max(0, int(fr[-1][0]) - int(fr[0][0])) if len(fr) == 2 else None, "mount": fr[0][1] if fr else "", "error": (err if isinstance(err, str) else err.decode("utf-8", "replace")).strip()[-500:]}
    raise RemoteError("bad op")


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
WATCH_T = {}      # server -> when the dashboard's "watched servers" box last had it checked


def _pm2_quiet(sv):
    try:
        pm2_scan(sv)
    except Exception:
        pass


def r_index(d):
    done = set()
    if ondemand():                          # connect only to the server the user opens: show what was seen last
        d = {k: v for k, v in d.items() if k not in ("force", "watch")}
        INDEX["t"] = time.time()
    if d.get("force") or time.time() - INDEX["t"] > 90:
        lay = ensure_layout()
        dk, pm = page_servers(lay, "docker"), page_servers(lay, "pm2")
        if not SETTINGS["homecheck"]:       # only what is connected anyway; others show what was seen last
            dk, pm = [x for x in dk if x in KEEP], [x for x in pm if x in KEEP]
        with ThreadPoolExecutor(16) as ex:
            list(ex.map(scan_one, dk))
            list(ex.map(_pm2_quiet, pm))
        INDEX["t"] = time.time()
        done = set(dk) | set(pm)
    lay = ensure_layout()
    # servers the user watches on the dashboard are checked even when the status check is off (at most once a minute)
    watch = [x for x in (d.get("watch") or []) if isinstance(x, str)][:40]
    if watch:
        dk, pm, now = page_servers(lay, "docker"), page_servers(lay, "pm2"), time.time()
        due = [x for x in watch if (x in dk or x in pm) and x not in done and (d.get("force") or now - WATCH_T.get(x, 0) > 50)]

        def chk(sv):
            WATCH_T[sv] = time.time()
            if sv in dk:
                scan_one(sv)
            else:
                probe(sv)
                _pm2_quiet(sv)
        if due:
            with ThreadPoolExecutor(16) as ex:
                list(ex.map(chk, due))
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
