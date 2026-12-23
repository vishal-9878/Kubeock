"""Docker: containers, compose files, actions, images / volumes / networks, logs and exec."""
import base64, time, difflib, hashlib, hmac, json, os, re, secrets, select, shlex, signal, struct, subprocess, threading, webbrowser  # noqa: F401
import socket  # noqa: F401
import urllib.parse  # noqa: F401
from urllib.parse import urlparse, parse_qs  # noqa: F401
from concurrent.futures import ThreadPoolExecutor  # noqa: F401
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler  # noqa: F401
from .core import (ANSI, CONTAINERS, INFO, LOCK, NeedSudo, RemoteError, SUDO_PW, check_file, compose_prefix, danger_check,
    dk, drun, file_run, get_c, guard, q, servers, ssh, text)


def r_sudo(d):
    s, pw = d["server"], d.get("password", "")
    rc, _, err = ssh(s, "sudo -k -S -p '' true", (pw + "\n").encode(), timeout=20)
    if rc != 0:
        if "tty" in err:
            raise RemoteError("this server's sudo requires a TTY (requiretty); ask admin to disable it for your user")
        raise RemoteError("wrong password" if re.search(r"incorrect|Sorry", err) else (err.strip() or "sudo failed"))
    SUDO_PW[s] = pw
    INFO.setdefault(s, {})["sudo"] = "pass"
    return {}


def r_file(d):
    c = get_c(d); check_file(c, d["path"])
    rc, out, err, elev = file_run(c["server"], f'f={q(d["path"])}; [ -r "$f" ] || exit 77; cat "$f"',
                                  f'f={q(d["path"])}; $S cat -- "$f"')
    if rc != 0:
        raise RemoteError(err.strip() or "cannot read file")
    return {"content": out.decode("utf-8", "replace"), "sha": hashlib.sha256(out).hexdigest(), "elevated": elev}


def r_validate(d):
    c = get_c(d); path = d["path"]; check_file(c, path)
    content = d["content"]
    diff = "".join(difflib.unified_diff(d.get("orig", "").splitlines(True), content.splitlines(True),
                                        f"{c['server']}:{path} (current)", "edited"))
    if not diff:
        return {"diff": "", "valid": True, "output": "", "tmp": None}
    rc, out, err = ssh(c["server"], 'sh -c ' + q('t=$(mktemp /tmp/kubeock.XXXXXXXX) && cat > "$t" && echo "$t"'),
                       content.encode())
    if rc != 0:
        raise RemoteError("upload to /tmp failed: " + err)
    tmp = out.decode().strip()
    files = [tmp if f == path else f for f in c["files"]]
    rc, out, err = drun(c["server"], compose_prefix(c, files, project_dir=True) + " config -q 2>&1")
    return {"diff": diff, "valid": rc == 0, "output": text(out) + err, "tmp": tmp}


def r_save(d):
    c = get_c(d); path = d["path"]; check_file(c, path)
    tmp = d["tmp"]
    if not re.fullmatch(r"/tmp/kubeock\.[A-Za-z0-9]+", tmp or ""):
        raise RemoteError("bad temp file")
    guard(d, c["server"], f"save {path}")
    script = (f'f={q(path)}; t={q(tmp)}; '
              'if [ "$(id -u)" != 0 ] && { [ ! -w "$f" ] || [ ! -r "$f" ] || [ ! -w "$(dirname "$f")" ]; }; then exit 77; fi; '
              f'[ "$(sha256sum "$f" | cut -d" " -f1)" = {q(d["sha"])} ] || exit 75; '
              'b="$f.bak.$(date +%Y%m%d-%H%M%S)"; cp -p "$f" "$b" && cat "$t" > "$f" && rm -f "$t" && echo "$b" && sha256sum "$f" | cut -d" " -f1')
    per_cmd = (f'f={q(path)}; t={q(tmp)}; '
               f'[ "$($S sha256sum "$f" | cut -d" " -f1)" = {q(d["sha"])} ] || exit 75; '
               'b="$f.bak.$(date +%Y%m%d-%H%M%S)"; $S cp -p "$f" "$b" && $S tee "$f" < "$t" > /dev/null && rm -f "$t" '
               '&& echo "$b" && $S sha256sum "$f" | cut -d" " -f1')
    rc, out, err, elev = file_run(c["server"], script, per_cmd)
    if rc == 75:
        raise RemoteError("the file was changed on the server by someone else after you opened it. Reload and redo your edit.")
    if rc != 0:
        raise RemoteError(err.strip() or f"save failed (exit {rc})")
    backup, sha = (out.decode().split() + ["", ""])[:2]
    return {"backup": backup, "sha": sha, "elevated": elev}


def r_discard(d):
    tmp = d.get("tmp") or ""
    if re.fullmatch(r"/tmp/kubeock\.[A-Za-z0-9]+", tmp):
        ssh(d["server"], "rm -f " + q(tmp), timeout=15)
    return {}


def out_of(rc, out, err):
    return {"rc": rc, "output": (text(out) + ANSI.sub("", err)).strip()}


def r_action(d):
    c = get_c(d); a = d["action"]
    if a not in ("restart", "stop", "start", "pause", "unpause", "kill"):
        raise RemoteError("bad action")
    guard(d, c["server"], f"{a} container {c['name']}")
    return out_of(*drun(c["server"], f"$D {a} {q(c['name'])}", timeout=180))


def r_remove(d):
    """docker rm a container. Must type the exact name; running containers need force=True."""
    c = get_c(d)
    if d.get("confirm") != c["name"]:
        raise RemoteError("confirmation name does not match")
    if c["running"] and not d.get("force"):
        raise RemoteError("container is running - stop it first or tick 'force'")
    guard(d, c["server"], f"remove container {c['name']}")
    flags = (" -f" if d.get("force") else "") + (" -v" if d.get("volumes") else "")
    rc, out, err = dk(c["server"], f"$DK rm{flags} {q(c['name'])} 2>&1")
    if rc == 0:
        CONTAINERS.pop((c["server"], c["name"]), None)
    return out_of(rc, out, err)


def r_bulk(d):
    """restart/stop/start/remove many containers; one ssh call per server, servers in parallel."""
    a = d.get("action")
    if a not in ("restart", "stop", "start", "remove"):
        raise RemoteError("bad action")
    items = [get_c(x) for x in (d.get("items") or [])[:300]]
    if not items:
        raise RemoteError("nothing selected")
    for sv in dict.fromkeys(c["server"] for c in items):
        guard(d, sv, f"{a} {sum(c['server'] == sv for c in items)} container(s)")
    if a == "remove":
        if d.get("confirm") != "delete":
            raise RemoteError("type delete to confirm")
        if any(c["running"] for c in items) and not d.get("force"):
            raise RemoteError("some selected containers are running - tick 'force'")
        cmd = "$D rm" + (" -f" if d.get("force") else "") + (" -v" if d.get("volumes") else "")
    else:
        cmd = "$D " + a
    by = {}
    for c in items:
        by.setdefault(c["server"], []).append(c["name"])
    results = []

    def one(sv, names):
        script = ("for n in " + " ".join(q(n) for n in names) + '; do printf "@@C %s\\n" "$n"; '
                  + cmd + ' "$n" 2>&1; echo "@@RC $?"; done')
        try:
            if a == "remove":
                rc, out, err = dk(sv, script.replace("$D ", "$DK "), timeout=300)
            else:
                rc, out, err = drun(sv, script, timeout=300)
        except NeedSudo:
            return [{"server": sv, "name": n, "rc": -1, "output": "sudo password needed - unlock this server first"} for n in names]
        except RemoteError as e:
            return [{"server": sv, "name": n, "rc": -1, "output": str(e)} for n in names]
        res, cur = [], None
        for line in text(out).splitlines():
            if line.startswith("@@C "):
                cur = {"server": sv, "name": line[4:], "rc": -1, "output": ""}
                res.append(cur)
            elif line.startswith("@@RC ") and cur:
                cur["rc"] = int(line[5:] or 1)
            elif cur:
                cur["output"] += line + "\n"
        if not res:
            res = [{"server": sv, "name": n, "rc": rc or 1, "output": err.strip() or "failed"} for n in names]
        return res

    ths, outs = [], {}
    for sv, names in by.items():
        t = threading.Thread(target=lambda sv=sv, names=names: outs.__setitem__(sv, one(sv, names)))
        t.start(); ths.append(t)
    for t in ths:
        t.join()
    for sv in by:
        results += outs.get(sv, [])
    if a == "remove":
        with LOCK:
            for r in results:
                if r["rc"] == 0:
                    CONTAINERS.pop((r["server"], r["name"]), None)
    return {"results": results}


# ---- images / volumes / networks ----
_USED = ('ids=$($DK ps -aq); if [ -n "$ids" ]; then $DK inspect --format '
         + q('{{.Image}}\t{{.Name}}\t{{.State.Running}}\t{{range .Mounts}}{{if eq .Type "volume"}}{{.Name}} {{end}}{{end}}')
         + ' $ids; fi')


def _parse_used(lines):
    used = []
    for l in lines:
        f = l.split("\t")
        if len(f) >= 3:
            used.append({"image": f[0], "name": f[1].lstrip("/"), "running": f[2] == "true",
                         "vols": (f[3] if len(f) > 3 else "").split()})
    return used


def _human(sz):
    m = re.match(r"([\d.]+)\s*([kKMGT]?B)", sz or "")
    if not m:
        return 0
    return int(float(m.group(1)) * {"B": 1, "kB": 1e3, "KB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12}.get(m.group(2), 1))


def r_dres(d):
    s, kind = d.get("server"), d.get("kind")
    if s not in servers():
        raise RemoteError("unknown server")
    if kind == "images":
        script = ("$DK images --no-trunc --format " + q("{{.ID}}\t{{.Repository}}\t{{.Tag}}\t{{.Size}}\t{{.CreatedSince}}")
                  + "; echo @@USED; " + _USED)
    elif kind == "volumes":
        script = "$DK volume ls --format " + q("{{.Name}}\t{{.Driver}}") + "; echo @@USED; " + _USED
        if d.get("sizes"):
            script += "; echo @@DF; $DK system df -v 2>/dev/null"
    elif kind == "networks":
        script = ('n=$($DK network ls -q); [ -n "$n" ] && $DK network inspect --format '
                  + q("{{.Name}}\t{{.Driver}}\t{{.Scope}}\t{{range .IPAM.Config}}{{.Subnet}} {{end}}\t{{range .Containers}}{{.Name}} {{end}}")
                  + ' $n')
    else:
        raise RemoteError("bad kind")
    rc, out, err = dk(s, script, timeout=240 if d.get("sizes") else 60)
    secs, cur = {"main": [], "used": [], "df": []}, "main"
    for l in text(out).splitlines():
        if l == "@@USED":
            cur = "used"
        elif l == "@@DF":
            cur = "df"
        else:
            secs[cur].append(l)
    if rc != 0 and not secs["main"]:
        raise RemoteError(err.strip() or f"docker failed (exit {rc})")
    used, items = _parse_used(secs["used"]), []
    if kind == "images":
        for l in secs["main"]:
            f = l.split("\t")
            if len(f) == 5:
                by = [u for u in used if u["image"] == f[0]]
                items.append({"id": f[0], "repo": f[1], "tag": f[2], "size": f[3], "bytes": _human(f[3]), "created": f[4],
                              "used": [u["name"] for u in by], "running": any(u["running"] for u in by)})
    elif kind == "volumes":
        sizes, on = {}, False
        for l in secs["df"]:
            if l.startswith("Local Volumes space usage"):
                on = True
            elif on and l.strip() and not l.startswith("VOLUME NAME"):
                f = l.split()
                if len(f) >= 3:
                    sizes[f[0]] = f[-1]
            elif on and not l.strip() and sizes:
                on = False
        for l in secs["main"]:
            f = l.split("\t")
            if len(f) == 2:
                by = [u for u in used if f[0] in u["vols"]]
                items.append({"name": f[0], "driver": f[1], "used": [u["name"] for u in by], "running": any(u["running"] for u in by),
                              "size": sizes.get(f[0]), "bytes": _human(sizes.get(f[0]))})
    else:
        for l in secs["main"]:
            f = l.split("\t")
            if len(f) == 5:
                items.append({"name": f[0], "driver": f[1], "scope": f[2], "subnet": f[3].strip(), "used": f[4].split(),
                              "builtin": f[0] in ("bridge", "host", "none")})
    return {"items": items}


def r_dres_rm(d):
    s, kind, ident = d.get("server"), d.get("kind"), d.get("id") or ""
    if s not in servers():
        raise RemoteError("unknown server")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/@<>-]{0,300}", ident) or "<none>" in ident:
        raise RemoteError("bad name")
    guard(d, s, f"delete {str(kind).rstrip('s')} {ident}")
    if kind == "images":
        cmd = "$DK rmi " + q(ident)
    elif kind == "volumes":
        if d.get("confirm") != ident:
            raise RemoteError("confirmation name does not match")
        cmd = "$DK volume rm " + q(ident)
    elif kind == "networks":
        if ident in ("bridge", "host", "none"):
            raise RemoteError("built-in network cannot be removed")
        cmd = "$DK network rm " + q(ident)
    else:
        raise RemoteError("bad kind")
    return out_of(*dk(s, cmd + " 2>&1", timeout=180))


def r_dres_bulk(d):
    """delete many images / volumes / networks on one server in one ssh call."""
    s, kind, ids = d.get("server"), d.get("kind"), [str(x) for x in (d.get("ids") or [])][:300]
    if s not in servers():
        raise RemoteError("unknown server")
    if not ids:
        raise RemoteError("nothing selected")
    guard(d, s, f"delete {len(ids)} {kind}")
    if d.get("confirm") != "delete":
        raise RemoteError("type delete to confirm")
    for i in ids:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/@-]{0,300}", i):
            raise RemoteError(f"bad name: {i}")
    if kind == "networks" and any(i in ("bridge", "host", "none") for i in ids):
        raise RemoteError("built-in networks cannot be removed")
    cmd = {"images": "$DK rmi", "volumes": "$DK volume rm", "networks": "$DK network rm"}.get(kind)
    if not cmd:
        raise RemoteError("bad kind")
    script = ("for n in " + " ".join(q(i) for i in ids) + '; do printf "@@C %s\\n" "$n"; '
              + cmd + ' "$n" 2>&1; echo "@@RC $?"; done')
    rc, out, err = dk(s, script, timeout=300)
    res, cur = [], None
    for line in text(out).splitlines():
        if line.startswith("@@C "):
            cur = {"id": line[4:], "rc": -1, "output": ""}
            res.append(cur)
        elif line.startswith("@@RC ") and cur:
            cur["rc"] = int(line[5:] or 1)
        elif cur:
            cur["output"] += line + "\n"
    if not res:
        raise RemoteError(err.strip() or f"failed (exit {rc})")
    return {"results": res}

def r_compose(d):
    c = get_c(d)
    if not c["files"]:
        raise RemoteError("not a docker compose container")
    p = compose_prefix(c)
    cmd = {"up": f"{p} up -d", "pull": f"{p} pull && $C -p {q(c['project'])} " + " ".join("-f " + q(f) for f in c["files"]) + " up -d",
           "ps": f"{p} ps", "restart-svc": f"{p} restart {q(c['service'])}",
           "down": f"{p} down", "stop": f"{p} stop", "start": f"{p} start", "restart": f"{p} restart",
           "logs": f"{p} logs --no-color --tail {max(10, min(int(d.get('tail') or 300), 5000))}" + (" -t" if d.get("timestamps") else "")}.get(d["cmd"])
    if d["cmd"] == "rebuild":           # up -d with options, for this service or the whole project
        o = d.get("opts") or {}
        svc = f" {q(c['service'])}" if o.get("service", True) and c.get("service") else ""
        if svc and o.get("nodeps"):
            svc = " --no-deps" + svc
        flags = (" --build" if o.get("build", True) else "") + (" --force-recreate" if o.get("recreate", True) else "")
        cmd = (f"{p} build --no-cache{svc.replace(' --no-deps', '')} && " if o.get("nocache") else "") + f"{p} up -d{flags}{svc}"
        what = f"docker compose up -d{flags}{svc} ({c['project']})"
    else:
        what = f"docker compose {d['cmd']} ({c['project']})"
    if d["cmd"] not in ("ps", "logs"):
        guard(d, c["server"], what)
    if not cmd:
        raise RemoteError("bad compose command")
    return out_of(*drun(c["server"], cmd + " 2>&1", timeout=3600 if d["cmd"] == "rebuild" else 900))


def r_logs(d):
    c = get_c(d); tail = max(10, min(int(d.get("tail", 300)), 20000))
    since = str(d.get("since") or "")
    if since and not re.fullmatch(r"\d{1,5}[smh]", since):
        raise RemoteError("since: like 10m, 2h, 30s")
    extra = (f" --since {since}" if since else "") + (" -t" if d.get("timestamps") else "")
    rc, out, err = drun(c["server"], f"$D logs --tail {tail}{extra} {q(c['name'])} 2>&1", timeout=60)
    return {"output": text(out) + err}


def r_inspect(d):
    c = get_c(d)
    rc, out, err = drun(c["server"], f"$D inspect {q(c['name'])}")
    if rc != 0:
        raise RemoteError(err)
    j = json.loads(out)
    return {"output": json.dumps(j, indent=2), "info": _inspect_info(j[0] if isinstance(j, list) and j else {})}


def _inspect_info(o):
    """The parts people look for, as tables: env, ports, mounts, networks, labels, restart policy, health."""
    cf, hc, ns = o.get("Config") or {}, o.get("HostConfig") or {}, (o.get("NetworkSettings") or {})
    st = o.get("State") or {}
    ports = []
    for k, v in (ns.get("Ports") or {}).items():
        for b in v or [None]:
            ports.append({"container": k, "host": f"{b.get('HostIp') or '0.0.0.0'}:{b.get('HostPort')}" if b else ""})
    h = st.get("Health") or {}
    return {"env": [e.split("=", 1) + ([""] if "=" not in e else []) for e in cf.get("Env") or []],
            "ports": ports,
            "mounts": [{"type": m.get("Type"), "src": m.get("Name") or m.get("Source"), "dst": m.get("Destination"), "rw": m.get("RW")} for m in o.get("Mounts") or []],
            "networks": [{"name": n, "ip": v.get("IPAddress"), "aliases": [a for a in v.get("Aliases") or [] if len(a) < 40]} for n, v in (ns.get("Networks") or {}).items()],
            "labels": sorted((cf.get("Labels") or {}).items()),
            "restart": (hc.get("RestartPolicy") or {}).get("Name") or "no",
            "health": {"status": h.get("Status"), "fails": h.get("FailingStreak"), "last": ((h.get("Log") or [{}])[-1] or {}).get("Output", "")[:500]} if h else None,
            "cmd": " ".join(cf.get("Cmd") or []), "entrypoint": " ".join(cf.get("Entrypoint") or []) if isinstance(cf.get("Entrypoint"), list) else (cf.get("Entrypoint") or ""),
            "image": cf.get("Image"), "created": o.get("Created", "")[:19], "started": st.get("StartedAt", "")[:19], "restarts": o.get("RestartCount", 0),
            "user": cf.get("User") or "root (default)", "workdir": cf.get("WorkingDir") or "/", "memory": hc.get("Memory") or 0, "cpus": (hc.get("NanoCpus") or 0) / 1e9}


def r_exec(d):
    c = get_c(d)
    danger_check(d, d.get("cmd") or "")
    guard(d, c["server"], f"run a command in container {c['name']}")
    return out_of(*drun(c["server"], f"$D exec {q(c['name'])} sh -c {q(d['cmd'])} 2>&1", timeout=120))
