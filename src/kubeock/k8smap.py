"""Traffic map of a Kubernetes cluster: who can talk to whom, and who actually does.

Static (always): Internet -> Ingress / LoadBalancer / NodePort -> Service -> workload (its pods), from Ingress rules
and Service selectors; workload -> Service links are inferred from the pods' environment and the ConfigMaps they load
(e.g. DATABASE_URL=postgres://db.shop.svc:5432); NetworkPolicies that select a workload are listed.

Live (when available): Cilium Hubble - `hubble observe` run inside each Cilium agent (kubectl exec, read-only) for the
last minutes: new connections, HTTP status codes and dropped packets between workloads, Services, the Internet and
named outside hosts. If that is not possible, Prometheus' Hubble metrics are tried (workload labels needed).
Nothing is installed in the cluster."""
import json
import re
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from kubeock import k8s as K8S

RESERVED = {"reserved:world": "internet", "reserved:host": "host", "reserved:remote-node": "host",
            "reserved:kube-apiserver": "apiserver", "reserved:health": None, "reserved:init": None, "reserved:unmanaged": None}


def _try(fn, default):
    try:
        return fn()
    except Exception:                                        # noqa: BLE001 - missing kinds / no RBAC just leave a part out
        return default


def _owner(p):
    md = p["metadata"]
    for o in md.get("ownerReferences") or []:
        k = o.get("kind")
        if k == "ReplicaSet":
            h = (md.get("labels") or {}).get("pod-template-hash")
            n = o["name"][:-(len(h) + 1)] if h and o["name"].endswith("-" + h) else re.sub(r"-[a-z0-9]{6,10}$", "", o["name"])
            return "Deployment", n
        if k == "Job":
            return "Job", re.sub(r"-\d{8,}$", "", o["name"])
        if k in ("StatefulSet", "DaemonSet"):
            return k, o["name"]
    return "Pod", md["name"]


def _sel(sel, labels):
    return bool(sel) and all(labels.get(k) == v for k, v in sel.items())


def _lsel(ls, labels):
    """LabelSelector (matchLabels + matchExpressions) -> matches?"""
    if ls is None:
        return False
    if all(labels.get(k) == v for k, v in (ls.get("matchLabels") or {}).items()):
        for e in ls.get("matchExpressions") or []:
            k, op, vals = e.get("key"), e.get("operator"), e.get("values") or []
            if (op == "In" and labels.get(k) not in vals) or (op == "NotIn" and labels.get(k) in vals) \
                    or (op == "Exists" and k not in labels) or (op == "DoesNotExist" and k in labels):
                return False
        return True
    return False


def _pod_strings(p, cms):
    out = []
    for c in (p["spec"].get("containers") or []) + (p["spec"].get("initContainers") or []):
        for e in c.get("env") or []:
            if e.get("value"):
                out.append(e["value"])
            ref = ((e.get("valueFrom") or {}).get("configMapKeyRef") or {})
            if ref.get("name"):
                out.append((cms.get((p["metadata"]["namespace"], ref["name"])) or {}).get(ref.get("key"), ""))
        for ef in c.get("envFrom") or []:
            n = (ef.get("configMapRef") or {}).get("name")
            if n:
                out += list((cms.get((p["metadata"]["namespace"], n)) or {}).values())
        out += [a for a in (c.get("args") or []) + (c.get("command") or []) if isinstance(a, str)]
    return [s for s in out if isinstance(s, str) and s][:400]


def static(cid, ns=""):
    nsa = ["-n", ns] if ns else ["-A"]
    with ThreadPoolExecutor(6) as ex:
        f = {k: ex.submit(_try, (lambda a=a: K8S.kjson(cid, a, 60).get("items", [])), []) for k, a in {
            "pods": ["get", "pods"] + nsa, "svc": ["get", "services"] + nsa, "ing": ["get", "ingresses"] + nsa,
            "np": ["get", "networkpolicies"] + nsa, "cm": ["get", "configmaps"] + nsa}.items()}
        R = {k: v.result() for k, v in f.items()}
    cms = {(c["metadata"]["namespace"], c["metadata"]["name"]): c.get("data") or {} for c in R["cm"]}
    nodes, edges = {}, {}

    def node(i, **kw):
        nodes.setdefault(i, {"id": i, **kw})
        return nodes[i]

    def edge(a, b, kind, **kw):
        k = (a, b)
        e = edges.setdefault(k, {"from": a, "to": b, "kind": kind, "labels": []})
        lab = kw.pop("label", None)
        if lab and lab not in e["labels"]:
            e["labels"].append(lab)
        e.update(kw)

    # workloads from pods
    podw, wpods = {}, {}
    for p in R["pods"]:
        md, st = p["metadata"], p.get("status") or {}
        if md.get("deletionTimestamp") or st.get("phase") in ("Succeeded",):
            continue
        kind, name = _owner(p)
        wid = f"w:{md['namespace']}/{kind}/{name}"
        cs = st.get("containerStatuses") or []
        ready = bool(cs) and all(c.get("ready") for c in cs)
        restarts = sum(c.get("restartCount", 0) for c in cs)
        why = next((((c.get("state") or {}).get("waiting") or {}).get("reason") for c in cs if (c.get("state") or {}).get("waiting")), None)
        n = node(wid, type="workload", ns=md["namespace"], name=name, kind=kind, pods=[], labels=md.get("labels") or {})
        n["pods"].append({"name": md["name"], "ready": ready, "phase": st.get("phase"), "restarts": restarts, "why": why,
                          "node": p["spec"].get("nodeName"), "ip": st.get("podIP")})
        podw[(md["namespace"], md["name"])] = wid
        wpods.setdefault(wid, p)
    for n in nodes.values():
        P = n["pods"]
        n["health"] = "bad" if any(x["why"] in ("CrashLoopBackOff", "ImagePullBackOff", "ErrImagePull", "CreateContainerConfigError") or x["phase"] == "Failed" for x in P) \
            else "warn" if any(not x["ready"] for x in P) else "ok"
    # services
    svcip = {}
    for s in R["svc"]:
        md, sp = s["metadata"], s.get("spec") or {}
        if md["namespace"] == "default" and md["name"] == "kubernetes":
            continue
        sid = f"s:{md['namespace']}/{md['name']}"
        ports = [f"{p.get('port')}{'/' + p['protocol'].lower() if p.get('protocol') not in (None, 'TCP') else ''}" + (f"→{p.get('targetPort')}" if p.get("targetPort") not in (None, p.get("port")) else "") for p in sp.get("ports") or []]
        node(sid, type="service", ns=md["namespace"], name=md["name"], svctype=sp.get("type", "ClusterIP"), ports=ports, ip=sp.get("clusterIP"),
             selector=sp.get("selector") or {}, external=sp.get("externalName"))
        if sp.get("clusterIP") and sp["clusterIP"] != "None":
            svcip[sp["clusterIP"]] = sid
        if sp.get("type") in ("LoadBalancer", "NodePort"):
            node("internet", type="internet", name="Internet")
            lb = ",".join(i.get("ip") or i.get("hostname") or "" for i in ((s.get("status") or {}).get("loadBalancer") or {}).get("ingress") or [])
            edge("internet", sid, "entry", label=f"{sp['type']}{' ' + lb if lb else ''} :" + ",".join(str(p.get('nodePort') or p.get('port')) for p in sp.get("ports") or []))
        if sp.get("type") == "ExternalName" and sp.get("externalName"):
            x = node(f"x:{sp['externalName']}", type="external", name=sp["externalName"])
            edge(sid, x["id"], "external", label="ExternalName")
        matched = [w for w, n in nodes.items() if n["type"] == "workload" and n["ns"] == md["namespace"] and _sel(sp.get("selector"), n["labels"])]
        for w in matched:
            edge(sid, w, "selects")
        nodes[sid]["empty"] = bool(sp.get("selector")) and not matched
    # ingresses
    for i in R["ing"]:
        md, sp = i["metadata"], i.get("spec") or {}
        iid = f"i:{md['namespace']}/{md['name']}"
        hosts = [r.get("host") or "*" for r in sp.get("rules") or []]
        node(iid, type="ingress", ns=md["namespace"], name=md["name"], cls=sp.get("ingressClassName") or (md.get("annotations") or {}).get("kubernetes.io/ingress.class"),
             hosts=hosts, tls=bool(sp.get("tls")))
        node("internet", type="internet", name="Internet")
        edge("internet", iid, "entry", label=", ".join(hosts[:3]) + ("…" if len(hosts) > 3 else ""))
        backs = []
        if (sp.get("defaultBackend") or {}).get("service"):
            backs.append(("*", "(default)", sp["defaultBackend"]["service"]))
        for r in sp.get("rules") or []:
            for pth in ((r.get("http") or {}).get("paths") or []):
                if (pth.get("backend") or {}).get("service"):
                    backs.append((r.get("host") or "*", pth.get("path") or "/", pth["backend"]["service"]))
        for host, path, b in backs:
            sid = f"s:{md['namespace']}/{b['name']}"
            if sid not in nodes:
                node(sid, type="service", ns=md["namespace"], name=b["name"], svctype="missing", ports=[], missing=True)
            port = (b.get("port") or {}).get("number") or (b.get("port") or {}).get("name") or ""
            edge(iid, sid, "routes", label=f"{host}{path}" + (f" :{port}" if port else ""))
    # inferred workload -> service (env / configmaps)
    svcs = [n for n in nodes.values() if n["type"] == "service" and not n.get("missing")]
    for wid, p in wpods.items():
        text_ = "\n".join(_pod_strings(p, cms))
        if not text_:
            continue
        mine = {e["from"] for e in edges.values() if e["to"] == wid and e["kind"] == "selects"}
        wns = nodes[wid]["ns"]
        for s in svcs:
            if s["id"] in mine:
                continue
            n_, ns_ = re.escape(s["name"]), re.escape(s["ns"])
            full = re.search(rf"(?<![\w.-]){n_}\.{ns_}(\.svc(\.cluster\.local)?)?(?![\w-])", text_)
            # same namespace, short name: only as a host (scheme://name, user@name or name:port), never a bare word
            short = s["ns"] == wns and re.search(rf"(://|@){n_}(?=[:/?\s\"']|$)|(?<![\w.-]){n_}:\d{{2,5}}(?!\d)", text_, re.M)
            if full or short:
                m = re.search(rf"{n_}(?:\.[\w.-]+)?:(\d{{2,5}})", text_)
                edge(wid, s["id"], "inferred", label=f":{m[1]}" if m else None)
    # network policies
    for pol in R["np"]:
        md, sp = pol["metadata"], pol.get("spec") or {}
        for w in nodes.values():
            if w["type"] == "workload" and w["ns"] == md["namespace"] and (_lsel(sp.get("podSelector"), w["labels"]) or sp.get("podSelector") == {}):
                w.setdefault("policies", []).append({"name": md["name"], "types": sp.get("policyTypes") or ["Ingress"]})
    for n in nodes.values():
        n.pop("labels", None)
        n.pop("selector", None)
    return {"nodes": list(nodes.values()), "edges": list(edges.values()), "podw": podw, "svcip": svcip,
            "counts": {"pods": len(R["pods"]), "services": len(R["svc"]), "ingresses": len(R["ing"]), "policies": len(R["np"])}}


# ---------------- live: Cilium Hubble ----------------
def _ep(e, S, flow):
    """Hubble endpoint -> map node id (None: ignore)"""
    if not e:
        return None
    if e.get("pod_name") and e.get("namespace"):
        w = S["podw"].get((e["namespace"], e["pod_name"]))
        if w:
            return w
        wl = (e.get("workloads") or [{}])[0]
        return f"w:{e['namespace']}/{wl.get('kind') or 'Pod'}/{wl.get('name') or e['pod_name']}"
    labels = e.get("labels") or []
    for l in labels:
        if l in RESERVED:
            if RESERVED[l] == "internet":
                return "internet"
            return RESERVED[l] and f"r:{RESERVED[l]}"
    return None


def parse_flows(lines, S):
    edges = {}
    via = {}                      # (client, server) -> the Service the requests went through (responses carry no service)
    n = 0
    for line in lines:
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            j = json.loads(line)
        except ValueError:
            continue
        f = j.get("flow", j)
        if not isinstance(f, dict) or not f.get("source") and not f.get("IP"):
            continue
        n += 1
        if f.get("is_reply") is True:
            continue
        l7 = f.get("l7") or {}
        resp = l7.get("type") == "RESPONSE"
        src, dst = f.get("source"), f.get("destination")
        if resp:
            src, dst = dst, src
        a, b = _ep(src, S, f), _ep(dst, S, f)
        if b == "internet" or (b is None and (f.get("destination_names") or [])):
            names = f.get("destination_names") or []
            b = f"x:{names[0].rstrip('.')}" if names else "internet"
        if a is None and (f.get("source_names") or []):
            a = f"x:{f['source_names'][0].rstrip('.')}"
        if not a or not b or a == b:
            continue
        dsvc = f.get("destination_service") or {}
        svc = f"s:{dsvc['namespace']}/{dsvc['name']}" if dsvc.get("name") and dsvc.get("namespace") else None
        if not svc and (f.get("IP") or {}).get("destination") in S["svcip"]:
            svc = S["svcip"][(f.get("IP") or {})["destination"]]
        if svc and not resp:
            via[(a, b)] = svc
        elif resp and (a, b) in via:
            svc = via[(a, b)]
        hops = [(a, svc), (svc, b)] if svc else [(a, b)]
        l4 = f.get("l4") or {}
        tcp, udp = l4.get("TCP"), l4.get("UDP")
        port = (tcp or udp or {}).get("destination_port")
        flags = (tcp or {}).get("flags") or {}
        dropped = f.get("verdict") == "DROPPED"
        new_conn = bool(tcp) and flags.get("SYN") and not flags.get("ACK")
        # count one direction only: the egress side of a pod, or the ingress side when the source is not a pod
        side_ok = f.get("traffic_direction") == "EGRESS" or not (src or {}).get("pod_name")
        for x, y in hops:
            e = edges.setdefault((x, y), {"from": x, "to": y, "conns": 0, "udp": 0, "http": {}, "dropped": 0, "reasons": {}, "ports": set(), "methods": {}})
            if port and not resp:
                e["ports"].add(port)
            if dropped:
                e["dropped"] += 1
                r = f.get("drop_reason_desc") or str(f.get("drop_reason") or "dropped")
                e["reasons"][r] = e["reasons"].get(r, 0) + 1
                continue
            if l7.get("http"):
                h = l7["http"]
                if resp and h.get("code"):
                    k = f"{int(h['code']) // 100}xx"
                    e["http"][k] = e["http"].get(k, 0) + 1
                elif not resp and h.get("method"):
                    e["methods"][h["method"]] = e["methods"].get(h["method"], 0) + 1
                continue
            if side_ok and new_conn:
                e["conns"] += 1
            elif side_ok and udp:
                e["udp"] += 1
    out = []
    for e in edges.values():
        if e["conns"] or e["udp"] or e["dropped"] or e["http"] or e["methods"]:
            e["ports"] = sorted(e["ports"])[:6]
            out.append(e)
    return out, n


def hubble(cid, mins, S):
    agents = _try(lambda: K8S.kjson(cid, ["get", "pods", "-A", "-l", "k8s-app=cilium"], 30).get("items", []), [])
    agents = [a for a in agents if (a.get("status") or {}).get("phase") == "Running"]
    if not agents:
        return None, ["no Cilium agent pods found (label k8s-app=cilium)"]
    notes, lines = [], []

    def one(a):
        md = a["metadata"]
        rc, out, err = K8S.kexec(cid, ["exec", "-n", md["namespace"], md["name"], "-c", "cilium-agent", "--", "hubble", "observe",
                                       "--since", f"{mins}m", "--last", "4000", "-o", "json"], timeout=45)
        if rc != 0:
            return [], f"{(a.get('spec') or {}).get('nodeName') or md['name']}: {K8S._clean_err(err or out.decode('utf-8', 'replace'))[:200]}"
        return K8S.U.text(out).splitlines(), None
    with ThreadPoolExecutor(8) as ex:
        for ls, note in ex.map(one, agents[:16]):
            lines += ls
            if note:
                notes.append(note)
    if len(agents) > 16:
        notes.append(f"only 16 of {len(agents)} nodes were read")
    if not lines and notes:
        return None, notes
    edges, n = parse_flows(lines, S)
    return {"source": "hubble", "edges": edges, "flows": n, "nodes_read": min(len(agents), 16) - len(notes)}, notes


def prometheus(cid, mins, S):
    svcs = _try(lambda: K8S.kjson(cid, ["get", "services", "-A"], 30).get("items", []), [])
    cands = []
    for s in svcs:
        n = s["metadata"]["name"]
        if "prometheus" in n and "operator" not in n and "alertmanager" not in n and "node-exporter" not in n and "pushgateway" not in n:
            port = next((p["port"] for p in (s.get("spec") or {}).get("ports") or [] if p.get("port") in (9090, 80) or p.get("name") in ("web", "http", "http-web")), None)
            if port:
                cands.append((0 if n in ("prometheus-operated", "prometheus-server", "prometheus") else 1, s["metadata"]["namespace"], n, port))
    if not cands:
        return None, ["no Prometheus service found"]
    _, ns, name, port = sorted(cands)[0]
    q = (f"sum by (source_namespace,source_workload,destination_namespace,destination_workload,verdict) "
         f"(increase(hubble_flows_processed_total[{mins}m]))")
    path = f"/api/v1/namespaces/{ns}/services/{name}:{port}/proxy/api/v1/query?query=" + urllib.parse.quote(q)
    try:
        j = json.loads(K8S.kcall(cid, ["get", "--raw", path], timeout=30))
    except Exception as e:                                   # noqa: BLE001
        return None, [f"Prometheus {ns}/{name}: {str(e)[:200]}"]
    res = (j.get("data") or {}).get("result") or []
    if not res:
        return None, [f"Prometheus {ns}/{name} has no hubble_flows_processed_total - enable Hubble metrics (flow) in Cilium"]
    if not any("source_workload" in r["metric"] for r in res):
        return None, [f"Prometheus {ns}/{name} has Hubble metrics without workload labels - set hubble.metrics.enabled with "
                      "labelsContext=source_namespace,source_workload,destination_namespace,destination_workload"]
    wl = {(n["ns"], n["name"]): n["id"] for n in S["nodes"] if n["type"] == "workload"}
    edges = {}
    for r in res:
        m, v = r["metric"], float(r["value"][1])
        a = wl.get((m.get("source_namespace"), m.get("source_workload"))) or ("internet" if not m.get("source_workload") else None)
        b = wl.get((m.get("destination_namespace"), m.get("destination_workload")))
        if not a or not b or a == b or v < 0.5:
            continue
        e = edges.setdefault((a, b), {"from": a, "to": b, "conns": 0, "udp": 0, "http": {}, "dropped": 0, "reasons": {}, "ports": [], "methods": {}, "flows": 0})
        if m.get("verdict") == "DROPPED":
            e["dropped"] += int(v)
        else:
            e["flows"] += int(v)
    return {"source": "prometheus", "edges": list(edges.values()), "where": f"{ns}/{name}"}, []


def r_k8s_map(d):
    cid, ns = d.get("cid"), str(d.get("ns") or "")
    if ns:
        K8S.chk_ns(ns, allow_empty=False)
    mins = max(1, min(int(d.get("minutes") or 5), 60))
    S = static(cid, ns)
    live, notes = None, []
    if d.get("live", True):
        live, notes = hubble(cid, mins, S)
        if live is None:
            p, n2 = prometheus(cid, mins, S)
            if p:
                live = p
            notes += n2
        if live and ns:                                      # keep only edges that touch the namespace shown
            keep = {n["id"] for n in S["nodes"]}
            live["edges"] = [e for e in live["edges"] if e["from"] in keep or e["to"] in keep]
    known = {n["id"] for n in S["nodes"]}
    for e in (live or {}).get("edges", []):                 # endpoints only seen in traffic (outside hosts, host network)
        for x in (e["from"], e["to"]):
            if x not in known:
                known.add(x)
                S["nodes"].append({"id": x, "type": "internet" if x == "internet" else "external" if x.startswith("x:") else
                                   "reserved" if x.startswith("r:") else "workload", "name": x.split(":", 1)[-1].split("/")[-1],
                                   "ns": x[2:].split("/")[0] if x.startswith(("w:", "s:")) else "", "pods": [], "health": "dim", "seen_only": True})
    S.pop("podw", None)
    S.pop("svcip", None)
    return {**S, "live": live, "notes": notes, "minutes": mins}


ROUTES = {"/api/k8s_map": r_k8s_map}
