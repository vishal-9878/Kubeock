"""PM2: processes of every user, actions, ecosystem save, logs."""
import base64, time, difflib, hashlib, hmac, json, os, re, secrets, select, shlex, signal, struct, subprocess, threading, webbrowser  # noqa: F401
import socket  # noqa: F401
import urllib.parse  # noqa: F401
from urllib.parse import urlparse, parse_qs  # noqa: F401
from concurrent.futures import ThreadPoolExecutor  # noqa: F401
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler  # noqa: F401
from .core import INFO, NeedSudo, RemoteError, guard, probe, q, run, server_list, servers, ssh, text
from .servers import LAYOUT_LOCK, ensure_layout, load_layout, save_layout
from .docker import out_of


# ---------------- PM2 ----------------
PM2 = {}   # server -> {"me": user, "daemons": [ {user, home, pid, mine, locked, error, procs} ]}

# Finds node + pm2 for a running daemon (uses the daemon's own node, so nvm installs work) and runs
# pm2 as the daemon's owner. As root: sudo -u <owner>. Secrets never leave the server: jlist is
# filtered on the server with node, env vars are dropped.
PM2_SH = r"""
pm2res() { N=$(readlink /proc/$1/exe 2>/dev/null); [ -x "$N" ] || N=$(command -v node || command -v nodejs)
  [ -n "$N" ] || { echo "node not found on PATH"; return 70; }
  ND=$(dirname "$N"); B=
  for c in "$ND/pm2" "$ND/../lib/node_modules/pm2/bin/pm2" "$(command -v pm2)" /usr/local/bin/pm2 /usr/bin/pm2 \
           /usr/local/lib/node_modules/pm2/bin/pm2 /usr/lib/node_modules/pm2/bin/pm2; do
    [ -n "$c" ] && [ -e "$c" ] && { B=$c; break; }; done
  [ -n "$B" ] || { echo "pm2 binary not found"; return 70; }; }
pm2x() { u=$1 h=$2; shift 2
  if [ "$u" = "$(id -un)" ]; then HOME=$(dirname "$h") PM2_HOME=$h PATH="$ND:$PATH" "$N" "$B" "$@"
  else sudo -n -u "$u" env HOME="$(dirname "$h")" PM2_HOME="$h" PATH="$ND:$PATH" "$N" "$B" "$@"; fi; }
pm2list() { echo "@@PM2 $1 $3"; R=$(pm2res "$2") || { echo "{\"error\":\"$R\"}"; return; }
  pm2res "$2"; pm2x "$1" "$3" jlist 2>&1 | "$N" -e "$F"; }
"""
PM2_FILTER = r"""let s="";process.stdin.on("data",d=>s+=d).on("end",()=>{let a=null;
for(const l of s.split("\n")){if(/^\[(\{|\])/.test(l)){try{a=JSON.parse(l);break}catch(e){}}}
if(!a){console.log(JSON.stringify({error:s.replace(/\x1b\[[0-9;]*m/g,"").trim().slice(-400)||"no output from pm2"}));return}
console.log(JSON.stringify(a.map(p=>{const e=p.pm2_env||{},m=p.monit||{};return{name:p.name,id:p.pm_id,pid:p.pid,
status:e.status,cpu:m.cpu,mem:m.memory,uptime:e.pm_uptime,created:e.created_at,restarts:e.restart_time,unstable:e.unstable_restarts,
mode:e.exec_mode,instances:e.instances,version:e.version,script:e.pm_exec_path,cwd:e.pm_cwd,interp:e.exec_interpreter,
node:e.node_version,args:Array.isArray(e.args)?e.args.join(" "):(e.args||""),out:e.pm_out_log_path,err:e.pm_err_log_path,
watch:!!e.watch,autorestart:e.autorestart!==false,maxmem:e.max_memory_restart||null,cron:e.cron_restart||null}})))})"""
PM2_DISCOVER = r"""echo "@@ME $(id -un)"; ps -eo user:40=,pid=,args= 2>/dev/null | grep 'PM2 v.*God Daemon' | grep -v grep"""


def _pm2_script(body):
    return f"F={q(PM2_FILTER)}\n" + PM2_SH + body


def _pm2_parse(out):
    res, cur = {}, None
    for line in out.decode("utf-8", "replace").splitlines():
        if line.startswith("@@PM2 "):
            _, u, h = line.split(" ", 2)
            cur = (u, h)
        elif cur and line.strip():
            try:
                v = json.loads(line)
            except ValueError:
                continue
            res[cur] = v
            cur = None
    return res


def pm2_scan(server):
    rc, out, err = ssh(server, "sh -c " + q(PM2_DISCOVER), timeout=20)
    if rc not in (0, 1):
        raise RemoteError(err.strip() or "ssh failed")
    me, daemons = "", []
    for line in out.decode("utf-8", "replace").splitlines():
        if line.startswith("@@ME "):
            me = line[5:].strip()
            continue
        m = re.match(r"\s*(\S+)\s+(\d+)\s+PM2 v(\S+): God Daemon \((.+)\)\s*$", line)
        if m:
            daemons.append({"user": m[1], "pid": int(m[2]), "pm2ver": m[3], "home": m[4], "procs": [],
                            "locked": False, "error": ""})
    sel = ((load_layout() or {}).get("pm2users") or {}).get(server)   # None = automatic
    for dm in daemons:
        dm["mine"] = dm["user"] == me
        dm["skip"] = bool(sel) and dm["user"] not in sel   # not selected: don't even read it
    # own daemons without sudo, other users' daemons with sudo (one call each)
    for mine in (True, False):
        grp = [dm for dm in daemons if dm["mine"] == mine and not dm["skip"]]
        if not grp:
            continue
        body = "\n".join(f"pm2list {q(dm['user'])} {dm['pid']} {q(dm['home'])}" for dm in grp)
        try:
            if not mine and INFO.get(server, {}).get("sudo") is None:
                probe(server)
            rc, o, e = run(server, _pm2_script(body), elevate=not mine, timeout=90)
            got = _pm2_parse(o)
            for dm in grp:
                v = got.get((dm["user"], dm["home"]))
                if isinstance(v, list):
                    dm["procs"] = v
                else:
                    dm["error"] = (v or {}).get("error") or (e.strip() or "could not read pm2 list")
        except NeedSudo:
            for dm in grp:
                dm["locked"] = True
        except RemoteError as ex:
            for dm in grp:
                dm["error"] = str(ex)
    PM2[server] = {"me": me, "daemons": daemons, "users": sel or None}
    return PM2[server]


def r_pm2_users(d):
    s, users = d.get("server"), d.get("users")
    if s not in servers():
        raise RemoteError("unknown server")
    if users is not None and (not isinstance(users, list) or not all(isinstance(u, str) and re.fullmatch(r"[A-Za-z0-9._@-]{1,64}", u) for u in users)):
        raise RemoteError("bad user list")
    with LAYOUT_LOCK:
        lay = ensure_layout(); pu = lay.setdefault("pm2users", {})
        if users:
            pu[s] = users
        else:
            pu.pop(s, None)
        save_layout(lay)
    return {"pm2": pm2_scan(s)}


def get_pm2(d):
    s = d.get("server")
    for dm in PM2.get(s, {}).get("daemons", []):
        if dm["user"] == d.get("user") and dm["home"] == d.get("home"):
            for p in dm["procs"]:
                if p.get("id") == d.get("id"):
                    return s, dm, p
            raise RemoteError("process not found - refresh")
    raise RemoteError("pm2 daemon not found - refresh")


def pm2_run(s, dm, args, timeout=120):
    script = _pm2_script(f"R=$(pm2res {dm['pid']}) || {{ echo \"$R\"; exit 70; }}\npm2res {dm['pid']}\n"
                         f"pm2x {q(dm['user'])} {q(dm['home'])} {args} 2>&1")
    return run(s, script, elevate=not dm["mine"], timeout=timeout)


def r_pm2(d):
    return {"pm2": pm2_scan(d["server"]), "servers": server_list()}


def r_pm2_action(d):
    s, dm, p = get_pm2(d)
    a = d.get("action")
    if a not in ("restart", "reload", "stop", "start", "flush"):
        raise RemoteError("bad action")
    guard(d, s, f"pm2 {a} {p.get('name', '')}")
    rc, out, err = pm2_run(s, dm, f"{a} {int(p['id'])}")
    out = "\n".join(l for l in text(out).splitlines() if not re.search("[\u2500-\u257f]", l)).encode()
    if a in ("stop", "start", "restart", "reload"):
        try:
            pm2_scan(s)
        except Exception:
            pass
    return {**out_of(rc, out, err), "pm2": PM2.get(s)}


def r_pm2_save(d):
    s = d.get("server")
    dm = next((x for x in PM2.get(s, {}).get("daemons", []) if x["user"] == d.get("user") and x["home"] == d.get("home")), None)
    if not dm:
        raise RemoteError("pm2 daemon not found - refresh")
    return out_of(*pm2_run(s, dm, "save"))


def r_pm2_logs(d):
    s, dm, p = get_pm2(d)
    n = max(10, min(int(d.get("tail", 300)), 20000))
    parts = []
    for label, path in (("stdout", p.get("out")), ("stderr", p.get("err"))):
        if path and path != "/dev/null":
            parts.append(f"echo '@@LOG {label} '{q(path)}; tail -n {n} {q(path)} 2>&1")
    if not parts:
        return {"logs": []}
    rc, out, err = run(s, "\n".join(parts), elevate=not dm["mine"], timeout=60)
    logs, cur = [], None
    for line in text(out).splitlines(keepends=True):
        if line.startswith("@@LOG "):
            _, lab, path = line.rstrip("\n").split(" ", 2)
            cur = {"name": lab, "path": path, "text": ""}
            logs.append(cur)
        elif cur is not None:
            cur["text"] += line
    return {"logs": logs}
