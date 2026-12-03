"""Traffic map for Docker servers: who can talk to whom, and who is connected right now.

Static: published ports (Internet -> container), compose depends_on, and container -> container links found in the
environment (DB_HOST=postgres, redis:6379, http://api:8080 - other containers, compose services and network
aliases). Environment values are only read here, never sent to the page.
Live: the open TCP connections of each running container (its /proc/<pid>/net/tcp, read over SSH): container ->
container, clients reaching published ports, connections to outside addresses and - with several servers - to
containers on another server through its published ports. A snapshot of connections open right now."""
import ipaddress
import json
import re
import socket
import struct
from concurrent.futures import ThreadPoolExecutor

from kubeock.core import NeedSudo, RemoteError, servers, srun, text

SEP = "|~|"
FMT = SEP.join(["{{.Name}}", "{{.State.Status}}", "{{if .State.Health}}{{.State.Health.Status}}{{end}}", "{{.Config.Image}}",
                '{{index .Config.Labels "com.docker.compose.project"}}', '{{index .Config.Labels "com.docker.compose.service"}}',
                '{{index .Config.Labels "com.docker.compose.depends_on"}}', "{{.HostConfig.NetworkMode}}", "{{.State.Pid}}",
                "{{.State.ExitCode}}", "{{json .NetworkSettings.Networks}}", "{{json .NetworkSettings.Ports}}", "{{json .Config.Env}}"])


def script():
    return (f"echo @@IPS; hostname -I 2>/dev/null; echo\n"
            f"echo @@CTRS; $DK ps -aq 2>/dev/null | head -200 | xargs -r $DK inspect --format '{FMT}' 2>/dev/null\n"
            "echo @@CONN\n"
            "for p in $($DK ps -q 2>/dev/null | head -200 | xargs -r $DK inspect --format '{{.State.Pid}}:{{.Name}}:{{.HostConfig.NetworkMode}}' 2>/dev/null); do\n"
            "  pid=${p%%:*}; r=${p#*:}; n=${r%%:*}; m=${r#*:}\n"
            '  [ "$m" = host ] && continue; [ "$pid" -gt 0 ] 2>/dev/null || continue\n'
            '  echo "@@C $n"; $S cat /proc/$pid/net/tcp /proc/$pid/net/tcp6 2>/dev/null | awk \'$4=="01"||$4=="0A"{print $2, $3, $4}\'\n'
            "done\necho @@END\n")


def _hexaddr(h):
    """'0100007F:1F90' / 32-hex IPv6 -> (ip, port)"""
    a, p = h.split(":")
    port = int(p, 16)
    if len(a) == 8:
        return socket.inet_ntoa(struct.pack("<I", int(a, 16))), port
    raw = b"".join(struct.pack("<I", int(a[i:i + 8], 16)) for i in range(0, 32, 8))
    ip = ipaddress.IPv6Address(raw)
    return (str(ip.ipv4_mapped) if ip.ipv4_mapped else str(ip)), port


def _sections(t):
    out, cur = {}, None
    for line in t.splitlines():
        if re.fullmatch(r"@@[A-Z]+", line):
            cur = line[2:]
            out[cur] = []
        elif cur:
            out[cur].append(line)
    return out


def scan(sv):
    rc, out, err = srun(sv, script(), timeout=60, lazy=True)
    t = text(out)
    if "@@END" not in t:
        raise RemoteError((err if isinstance(err, str) else "").strip()[:200] or "no answer")
    S = _sections(t)
    ips = [x for x in " ".join(S.get("IPS", [])).split() if x]
    ctrs = []
    for line in S.get("CTRS", []):
        f = line.split(SEP)
        if len(f) != 13 or f[0].lstrip("/").startswith("k8s_"):      # kubelet's own containers: see the Kubernetes map
            continue
        try:
            nets, ports, env = json.loads(f[10] or "null") or {}, json.loads(f[11] or "null") or {}, json.loads(f[12] or "null") or []
        except ValueError:
            nets, ports, env = {}, {}, []
        ctrs.append({"name": f[0].lstrip("/"), "status": f[1], "health": f[2], "image": f[3], "project": f[4], "service": f[5],
                     "depends": f[6], "netmode": f[7], "exit": f[9], "nets": nets, "ports": ports, "env": env})
    conns, cur = {}, None
    for line in S.get("CONN", []):
        if line.startswith("@@C "):
            cur = line[4:].lstrip("/")
            cur = None if cur.startswith("k8s_") else cur
            if cur:
                conns[cur] = {"listen": set(), "est": []}
        elif cur and line.count(" ") == 2:
            a, b, st = line.split()
            try:
                la, ra = _hexaddr(a), _hexaddr(b)
            except (ValueError, struct.error):
                continue
            if st == "0A":
                conns[cur]["listen"].add(la[1])
            else:
                conns[cur]["est"].append((la, ra))
    return {"server": sv, "ips": ips, "ctrs": ctrs, "conns": conns}


def _health(c):
    if c["status"] == "running":
        return "warn" if c["health"] == "unhealthy" else "ok"
    if c["status"] == "restarting":
        return "bad"
    if c["status"] == "exited" and c["exit"] not in ("0", ""):
        return "bad"
    return "dim"


def build(scans):
    nodes, edges, live = {}, {}, {}
    multi = len(scans) > 1
    cip, gw, alias, hostip, pub = {}, {}, {}, {}, {}     # ip -> node; gateway ip -> server; (server, name) -> node; host ip -> server; (server, port) -> node

    def edge(store, a, b, kind, label=None, **kw):
        e = store.setdefault((a, b), {"from": a, "to": b, "kind": kind, "labels": [], **kw})
        if label and label not in e["labels"]:
            e["labels"].append(label)
        return e

    for sc in scans:
        sv = sc["server"]
        for ip in sc["ips"]:
            hostip[ip] = sv
        for c in sc["ctrs"]:
            nid = f"c:{sv}/{c['name']}"
            nets = {}
            for nn, nv in (c["nets"] or {}).items():
                nv = nv or {}
                nets[nn] = nv.get("IPAddress") or ""
                if nv.get("IPAddress"):
                    cip[nv["IPAddress"]] = nid
                if nv.get("Gateway"):
                    gw[nv["Gateway"]] = sv
                for a in (nv.get("Aliases") or []) + (nv.get("DNSNames") or []):
                    alias[(sv, a)] = nid
            alias[(sv, c["name"])] = nid
            if c["service"]:
                alias.setdefault((sv, c["service"]), nid)
            published = []
            for cport, binds in (c["ports"] or {}).items():
                for b in binds or []:
                    hip, hp = b.get("HostIp") or "0.0.0.0", b.get("HostPort")
                    published.append({"host": hip, "hport": hp, "cport": cport})
                    if hp:
                        pub[(sv, int(hp))] = nid
            nodes[nid] = {"id": nid, "type": "container", "server": sv, "name": c["service"] or c["name"], "cname": c["name"],
                          "project": c["project"], "ns": (sv + " · " if multi else "") + (c["project"] or ""), "status": c["status"],
                          "health": _health(c), "image": c["image"], "networks": nets, "netmode": c["netmode"],
                          "ports": list(dict.fromkeys(f"{p['host'] if p['host'] not in ('0.0.0.0', '::') else ''}:{p['hport']}→{p['cport']}" for p in published))}
            for p in published:
                local = p["host"].startswith("127.") or p["host"] == "::1"
                src = f"h:{sv}" if local else "internet"
                if local:
                    nodes.setdefault(src, {"id": src, "type": "reserved", "name": f"{sv} (this server)", "server": sv, "ns": ""})
                else:
                    nodes.setdefault("internet", {"id": "internet", "type": "internet", "name": "Internet", "ns": ""})
                edge(edges, src, nid, "entry", f":{p['hport']} → {p['cport']}" + (" (this server only)" if local else ""))
    # static: compose depends_on + names found in the environment
    for sc in scans:
        sv = sc["server"]
        names = {k[1]: v for k, v in alias.items() if k[0] == sv}
        for c in sc["ctrs"]:
            nid = f"c:{sv}/{c['name']}"
            for dep in (c["depends"] or "").split(","):
                d = dep.split(":")[0].strip()
                t = alias.get((sv, d))
                if d and t and t != nid:
                    edge(edges, nid, t, "depends", "depends_on")
            vals = []
            for kv in c["env"] or []:
                k, _, v = str(kv).partition("=")
                if v:
                    vals.append((k, v))
            for name, t in names.items():
                if t == nid or len(name) < 2:
                    continue
                n_ = re.escape(name)
                for k, v in vals:
                    m = re.search(rf"(?:://|@)(?:[^/@\s]*@)?{n_}(?=[:/?\s]|$)(?::(\d{{2,5}}))?|(?<![\w.-]){n_}:(\d{{2,5}})(?!\d)", v)
                    exact = v.strip() == name and re.search(r"HOST|ADDR|SERVER|URL|URI|ENDPOINT", k, re.I)
                    if m or exact:
                        port = m and (m.group(1) or m.group(2))
                        edge(edges, nid, t, "inferred", f"{k}" + (f" :{port}" if port else ""))
                        break
    # live: open TCP connections
    for sc in scans:
        sv = sc["server"]
        for cname, cn in sc["conns"].items():
            me = f"c:{sv}/{cname}"
            if me not in nodes:
                continue
            for (lip, lp), (rip, rp) in cn["est"]:
                if rip.startswith("127.") or rip in ("::1",):
                    continue
                inbound = lp in cn["listen"]
                if inbound:
                    if rip in cip or (multi and hostip.get(rip) not in (None, sv)):
                        continue                         # the client (a container here, or another scanned server) counts it from its side
                    if rip in gw or rip in hostip:
                        src = "internet"                 # through a published port (docker-proxy / host)
                    else:
                        src = "internet" if ipaddress.ip_address(rip).is_global else f"x:{rip}"
                    nodes.setdefault(src, {"id": src, "type": "internet" if src == "internet" else "external",
                                           "name": "Internet" if src == "internet" else rip, "ns": "", "seen_only": True})
                    e = edge(live, src, me, "live", conns=0, ports=set())
                else:
                    if rip in cip:
                        dst = cip[rip]
                    elif rip in hostip and multi and (hostip[rip], rp) in pub:
                        dst = pub[(hostip[rip], rp)]     # another server's published port -> its container
                    elif rip in hostip or rip in gw:
                        dst = f"h:{hostip.get(rip) or gw.get(rip)}"
                        nodes.setdefault(dst, {"id": dst, "type": "reserved", "name": f"{dst[2:]} (host)", "ns": ""})
                    else:
                        dst = f"x:{rip}"
                        nodes.setdefault(dst, {"id": dst, "type": "external", "name": rip, "ns": "",
                                               "public": ipaddress.ip_address(rip).is_global, "seen_only": True})
                    if dst == me:
                        continue
                    e = edge(live, me, dst, "live", conns=0, ports=set())
                e["conns"] += 1
                e["ports"].add(lp if inbound else rp)
    # many outside addresses: keep the busiest 15 by name, fold the rest into "other outside addresses"
    ext = sorted({e["to"] for e in live.values() if e["to"].startswith("x:")}, key=lambda x: -sum(e["conns"] for e in live.values() if e["to"] == x))
    for x in ext[15:]:
        for k in [k for k in live if k[1] == x]:
            e = live.pop(k)
            o = edge(live, e["from"], "x:other", "live", conns=0, ports=set())
            o["conns"] += e["conns"]
            o["ports"] |= e["ports"]
        nodes.pop(x, None)
    if ext[15:]:
        nodes["x:other"] = {"id": "x:other", "type": "external", "name": f"{len(ext) - 15} other addresses", "ns": ""}
    for e in live.values():
        e["ports"] = sorted(e["ports"])[:6]
        e.update(udp=0, http={}, dropped=0, reasons={}, methods={})
    return list(nodes.values()), list(edges.values()), list(live.values())


def r_docker_map(d):
    known = servers()
    srvs = [s for s in (d.get("servers") or []) if s in known][:30]
    if not srvs:
        raise RemoteError("choose a server")
    notes, scans = [], []

    def one(sv):
        try:
            return scan(sv), None
        except NeedSudo:
            return None, f"{sv}: sudo password needed (unlock it, then refresh)"
        except Exception as e:                               # noqa: BLE001
            return None, f"{sv}: {e}"
    with ThreadPoolExecutor(8) as ex:
        for sc, note in ex.map(one, srvs):
            if sc:
                scans.append(sc)
                if any(c["status"] == "running" and c["netmode"] != "host" for c in sc["ctrs"]) and not any(v["est"] or v["listen"] for v in sc["conns"].values()):
                    notes.append(f"{sc['server']}: could not read open connections (needs sudo on this server) - showing the static map")
            if note:
                notes.append(note)
    if not scans:
        raise RemoteError("; ".join(notes) or "no answer")
    nodes, edges, live = build(scans)
    return {"nodes": nodes, "edges": edges, "live": {"source": "connections", "edges": live} if d.get("live", True) else None,
            "notes": notes, "minutes": None, "counts": {"containers": sum(len(s["ctrs"]) for s in scans), "servers": len(scans)}}


ROUTES = {"/api/docker_map": r_docker_map}
