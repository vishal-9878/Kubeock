"""Kubernetes page for Kubeock (Lens-like): clusters from this computer's kubeconfig and from servers
reached over SSH (kubectl / k3s / microk8s on the server). Nothing is installed anywhere: everything
runs through the kubectl (and helm) that already exist locally or on the server."""
import atexit
import base64
import calendar
import json
import os
import random
import re
import secrets
import shlex
import shutil
import signal
import socket
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

U = None          # the kubeock.ui module (set by init)


def init(ui):
    global U
    U = ui


def q(s):
    return shlex.quote(str(s))


class KErr(Exception):
    pass


# ---------------- config: SSH clusters, hidden contexts ----------------
def _cfg_path():
    return os.path.join(U.CONF, "k8s.json")


def load_cfg():
    try:
        c = json.load(open(_cfg_path()))
    except (OSError, ValueError):
        c = {}
    c.setdefault("ssh", [])
    c.setdefault("hidden", [])
    return c


def save_cfg(c):
    os.makedirs(U.CONF, exist_ok=True)
    tmp = _cfg_path() + ".tmp"
    with open(tmp, "w") as f:
        json.dump(c, f, indent=2)
    os.replace(tmp, _cfg_path())


def kubectl_bin():
    return shutil.which("kubectl")


def helm_bin():
    return shutil.which("helm")


_CTX = {"t": 0, "v": None}


def contexts():
    """Contexts from the local kubeconfig (no secrets: kubectl redacts them)."""
    if _CTX["v"] is not None and time.time() - _CTX["t"] < 10:
        return _CTX["v"]
    kb = kubectl_bin()
    out = {"current": "", "list": []}
    if kb:
        try:
            p = subprocess.run([kb, "config", "view", "-o", "json"], capture_output=True, text=True, timeout=15)
            j = json.loads(p.stdout or "{}")
            out["current"] = j.get("current-context") or ""
            for c in j.get("contexts") or []:
                cx = c.get("context") or {}
                out["list"].append({"name": c.get("name", ""), "cluster": cx.get("cluster", ""),
                                    "user": cx.get("user", ""), "namespace": cx.get("namespace", "")})
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
    _CTX.update(t=time.time(), v=out)
    return out


def parse_cid(cid):
    """cid is 'ctx:<context>' (local kubeconfig) or 'ssh:<server>'. Returns (kind, name) after checking it exists."""
    cid = str(cid or "")
    if cid.startswith("ctx:"):
        n = cid[4:]
        if not any(c["name"] == n for c in contexts()["list"]):
            raise KErr(f"unknown context: {n}")
        return "ctx", n
    if cid.startswith("ssh:"):
        n = cid[4:]
        if n not in load_cfg()["ssh"] or n not in U.servers():
            raise KErr(f"unknown cluster: {n}")
        return "ssh", n
    raise KErr("bad cluster id")


def gkey(cid):
    """Name used for protection (and typed by the user to confirm): the context or server name."""
    return parse_cid(cid)[1]


# ---------------- running kubectl ----------------
KMODE = {}        # server -> how kubectl is reached there
PFX = {"kubectl": "kubectl", "k3s": "k3s kubectl", "microk8s": "microk8s kubectl",
       "sudo-kubectl": "$S kubectl", "sudo-k3s": "$S k3s kubectl", "sudo-microk8s": "$S microk8s kubectl"}
HELM_PFX = {"kubectl": "helm", "k3s": "env KUBECONFIG=/etc/rancher/k3s/k3s.yaml helm", "microk8s": "microk8s helm3",
            "sudo-kubectl": "$S helm", "sudo-k3s": "$S env KUBECONFIG=/etc/rancher/k3s/k3s.yaml helm",
            "sudo-microk8s": "$S microk8s helm3"}
RPATH = "PATH=$PATH:/usr/local/bin:/snap/bin; export PATH; "

KPROBE = r'''v(){ "$@" get --raw /version --request-timeout=8s >/dev/null 2>&1; }
has(){ command -v "$1" >/dev/null 2>&1; }
if has kubectl && v kubectl; then echo @@K=kubectl
elif has k3s && v k3s kubectl; then echo @@K=k3s
elif has microk8s && v microk8s kubectl; then echo @@K=microk8s
elif [ -n "$S" ] && has k3s && v $S k3s kubectl; then echo @@K=sudo-k3s
elif [ -n "$S" ] && has microk8s && v $S microk8s kubectl; then echo @@K=sudo-microk8s
elif [ -n "$S" ] && has kubectl && v $S kubectl; then echo @@K=sudo-kubectl
elif has kubectl || has k3s || has microk8s; then echo @@K=noaccess
else echo @@K=none; fi'''


def _ssh_sh(server, script, lazy, stdin=None, timeout=60):
    pre, sin = U._sudo_pre(server, lazy)
    data = (sin or b"") + (stdin or b"")
    rc, out, err = U.ssh(server, "sh -c " + q(RPATH + pre + script), data or None, timeout)
    if b"@@SUDOFAIL" in out:
        U.SUDO_PW.pop(server, None)
        raise U.NeedSudo(server)
    return rc, out, err


def kmode(server):
    m = KMODE.get(server)
    if m:
        return m
    rc, out, err = _ssh_sh(server, KPROBE, lazy=True, timeout=40)
    mm = re.search(rb"@@K=(\S+)", out)
    if not mm:
        raise KErr(f"{server}: " + (err.strip().splitlines() or ["could not check for kubectl"])[-1])
    m = mm.group(1).decode()
    if m == "none":
        raise KErr(f"{server}: kubectl, k3s or microk8s not found on this server")
    if m == "noaccess":
        info = U.INFO.get(server, {})
        if info.get("sudo") == "pass" and server not in U.SUDO_PW:
            raise U.NeedSudo(server)
        raise KErr(f"{server}: kubectl is installed but cannot reach the cluster as your user "
                   "(no kubeconfig, and sudo did not help)")
    KMODE[server] = m
    return m


def _clean_err(err):
    lines = [l for l in str(err).strip().splitlines() if l.strip() and not re.match(r"^[EWI]\d{4} ", l)]
    return "\n".join(lines[-4:]) or "kubectl failed"


def kexec(cid, args, stdin=None, timeout=45, helm=False):
    """Run kubectl (or helm) for a cluster. Returns (rc, stdout bytes, stderr str)."""
    kind, name = parse_cid(cid)
    if kind == "ctx":
        b = helm_bin() if helm else kubectl_bin()
        if not b:
            raise KErr(("helm" if helm else "kubectl") + " is not installed on this computer")
        argv = [b, "--kube-context" if helm else "--context", name] + list(args)
        try:
            p = subprocess.run(argv, input=stdin, capture_output=True, timeout=timeout, stdin=None if stdin else subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise KErr(f"{name}: timed out after {timeout}s")
        return p.returncode, p.stdout, p.stderr.decode("utf-8", "replace")
    m = kmode(name)
    pfx = (HELM_PFX if helm else PFX)[m]
    script = pfx + " " + " ".join(q(a) for a in args)
    rc, out, err = _ssh_sh(name, script, lazy=not m.startswith("sudo"), stdin=stdin, timeout=timeout)
    if rc == 127 and helm:
        raise KErr(f"{name}: helm is not installed on this server")
    return rc, out, err


def kcall(cid, args, stdin=None, timeout=45, helm=False):
    rc, out, err = kexec(cid, args, stdin, timeout, helm)
    if rc != 0:
        raise KErr(_clean_err(err or out.decode("utf-8", "replace")))
    return out.decode("utf-8", "replace")


def kjson(cid, args, timeout=45):
    out = kcall(cid, list(args) + ["-o", "json"], timeout=timeout)
    try:
        return json.loads(out)
    except ValueError:
        raise KErr("kubectl returned something that is not JSON")


# ---------------- kinds ----------------
# key -> (kubectl resource, namespaced, title)
KINDS = {
    "nodes": ("nodes", False, "Nodes"), "namespaces": ("namespaces", False, "Namespaces"), "events": ("events", True, "Events"),
    "pods": ("pods", True, "Pods"), "deployments": ("deployments.apps", True, "Deployments"),
    "daemonsets": ("daemonsets.apps", True, "DaemonSets"), "statefulsets": ("statefulsets.apps", True, "StatefulSets"),
    "replicasets": ("replicasets.apps", True, "ReplicaSets"), "jobs": ("jobs.batch", True, "Jobs"),
    "cronjobs": ("cronjobs.batch", True, "CronJobs"),
    "configmaps": ("configmaps", True, "ConfigMaps"), "secrets": ("secrets", True, "Secrets"),
    "resourcequotas": ("resourcequotas", True, "Resource Quotas"), "limitranges": ("limitranges", True, "Limit Ranges"),
    "hpa": ("horizontalpodautoscalers.autoscaling", True, "HPA"), "pdb": ("poddisruptionbudgets.policy", True, "Pod Disruption Budgets"),
    "priorityclasses": ("priorityclasses.scheduling.k8s.io", False, "Priority Classes"),
    "services": ("services", True, "Services"), "endpoints": ("endpoints", True, "Endpoints"),
    "ingresses": ("ingresses.networking.k8s.io", True, "Ingresses"), "ingressclasses": ("ingressclasses.networking.k8s.io", False, "Ingress Classes"),
    "networkpolicies": ("networkpolicies.networking.k8s.io", True, "Network Policies"),
    "pvc": ("persistentvolumeclaims", True, "Persistent Volume Claims"), "pv": ("persistentvolumes", False, "Persistent Volumes"),
    "storageclasses": ("storageclasses.storage.k8s.io", False, "Storage Classes"),
    "serviceaccounts": ("serviceaccounts", True, "Service Accounts"), "roles": ("roles.rbac.authorization.k8s.io", True, "Roles"),
    "clusterroles": ("clusterroles.rbac.authorization.k8s.io", False, "Cluster Roles"),
    "rolebindings": ("rolebindings.rbac.authorization.k8s.io", True, "Role Bindings"),
    "clusterrolebindings": ("clusterrolebindings.rbac.authorization.k8s.io", False, "Cluster Role Bindings"),
    "crds": ("customresourcedefinitions.apiextensions.k8s.io", False, "Custom Resource Definitions"),
    "replicationcontrollers": ("replicationcontrollers", True, "Replication Controllers"),
    "endpointslices": ("endpointslices.discovery.k8s.io", True, "Endpoint Slices"),
    "leases": ("leases.coordination.k8s.io", True, "Leases"),
    "mutatingwebhooks": ("mutatingwebhookconfigurations.admissionregistration.k8s.io", False, "Mutating Webhooks"),
    "validatingwebhooks": ("validatingwebhookconfigurations.admissionregistration.k8s.io", False, "Validating Webhooks"),
    "runtimeclasses": ("runtimeclasses.node.k8s.io", False, "Runtime Classes"),
}
NS_RE = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:@-]{0,252}")
CR_RE = re.compile(r"cr:([a-z0-9]([a-z0-9-]*[a-z0-9])?)(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+")


def resolve(kind, namespaced=None):
    """kind key -> (kubectl resource, namespaced)."""
    if kind in KINDS:
        return KINDS[kind][0], KINDS[kind][1]
    if CR_RE.fullmatch(kind or ""):
        return kind[3:], bool(namespaced)
    raise KErr(f"unknown kind: {kind}")


def chk_ns(ns, allow_empty=True):
    if not ns and allow_empty:
        return ""
    if not NS_RE.fullmatch(ns or ""):
        raise KErr("bad namespace")
    return ns


def ns_list(v):
    """One namespace, several (comma separated or a list) or none (= all)."""
    l = v if isinstance(v, list) else str(v or "").split(",")
    return list(dict.fromkeys(chk_ns(str(x).strip()) for x in l if str(x).strip()))[:50]


def kjson_ns(cid, args, nsl, timeout=45):
    """kubectl get ... -o json for all namespaces, one, or several (run in parallel and merged)."""
    if len(nsl) <= 1:
        return kjson(cid, list(args) + (["-n", nsl[0]] if nsl else ["-A"]), timeout)
    with ThreadPoolExecutor(min(8, len(nsl))) as ex:
        rs = list(ex.map(lambda n: kjson(cid, list(args) + ["-n", n], timeout), nsl))
    return {"items": [i for r in rs for i in r.get("items", [])]}


def top_ns(cid, nsl):
    if len(nsl) == 1:
        return top(cid, "pods", nsl[0])
    tp = top(cid, "pods", "")
    return {k: v for k, v in tp.items() if k[0] in nsl} if tp is not None and nsl else tp


def chk_name(n):
    if not NAME_RE.fullmatch(n or ""):
        raise KErr("bad name")
    return n


# ---------------- small parsers ----------------
def ts(s):
    if not s:
        return None
    try:
        return calendar.timegm(time.strptime(str(s)[:19], "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return None


def cpu_m(v):
    v = str(v or "0")
    try:
        if v.endswith("m"):
            return float(v[:-1])
        if v.endswith("n"):
            return float(v[:-1]) / 1e6
        if v.endswith("u"):
            return float(v[:-1]) / 1e3
        return float(v) * 1000
    except ValueError:
        return 0.0


MEMU = {"Ki": 2 ** 10, "Mi": 2 ** 20, "Gi": 2 ** 30, "Ti": 2 ** 40, "Pi": 2 ** 50, "Ei": 2 ** 60,
        "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9, "T": 1e12, "P": 1e15, "E": 1e18, "m": 1e-3, "": 1}


def mem_b(v):
    m = re.fullmatch(r"([0-9.]+(?:[eE][0-9]+)?)([A-Za-z]*)", str(v or "0"))
    if not m:
        return 0.0
    return float(m[1]) * MEMU.get(m[2], 1)


def fmt_cpu(m):
    return f"{m:.0f}m" if m < 1000 else f"{m / 1000:.2f}".rstrip("0").rstrip(".")


def fmt_mem(b):
    for u, n in (("Gi", 2 ** 30), ("Mi", 2 ** 20), ("Ki", 2 ** 10)):
        if b >= n:
            return f"{b / n:.1f}{u}" if u == "Gi" else f"{b / n:.0f}{u}"
    return f"{b:.0f}"


def owner(o):
    r = (o.get("metadata", {}).get("ownerReferences") or [{}])[0]
    return f'{r.get("kind", "")}/{r.get("name", "")}' if r.get("kind") else ""


def owner_c(o):
    """Controlled-by cell that the UI turns into a link to the owner."""
    r = (o.get("metadata", {}).get("ownerReferences") or [{}])[0]
    return {"v": r["kind"], "go": {"kind": r["kind"], "name": r.get("name", "")}, "tip": f'{r["kind"]}/{r.get("name", "")}'} if r.get("kind") else ""


def ctr_dot(c):
    """(name, class, tooltip) for one container status: running+ready ok, waiting/not ready warn, crash/error bad, completed dim.
    A container that has restarted gets " rst" (a ring, like Lens) and the restarts in the tooltip."""
    d = _ctr_dot(c)
    n = c.get("restartCount") or 0
    if n:
        last = (c.get("lastState") or {}).get("terminated") or {}
        d[1] += " rst"
        d[2] += f" · restarted {n}× (last {_ago(ts(last.get('finishedAt')))}" + (f", {last['reason']}" if last.get("reason") else "") + ")"
    return d


def _ctr_dot(c):
    s = c.get("state") or {}
    if "running" in s:
        return [c.get("name", ""), "ok" if c.get("ready") else "warn", "running" + ("" if c.get("ready") else ", not ready")]
    if "waiting" in s:
        r = s["waiting"].get("reason") or "waiting"
        return [c.get("name", ""), "bad" if re.search(r"BackOff|Err|Invalid", r) else "warn", r]
    if "terminated" in s:
        t = s["terminated"]
        r = t.get("reason") or f"exit {t.get('exitCode')}"
        return [c.get("name", ""), "dim" if t.get("exitCode") == 0 else "bad", "terminated: " + r]
    return [c.get("name", ""), "wait", "not started"]


def _ago(t):
    if not t:
        return "time unknown"
    d = max(0, int(time.time() - t))
    return (f"{d}s" if d < 60 else f"{d // 60}m" if d < 3600 else f"{d // 3600}h" if d < 86400 else f"{d // 86400}d") + " ago"


def restart_cell(p, restarts):
    """Restart count as a plain number (like Lens); the tooltip says when and why it last restarted."""
    if not restarts:
        return "0"
    cs = (p.get("status") or {}).get("containerStatuses") or []
    lasts = [(ts(((c.get("lastState") or {}).get("terminated") or {}).get("finishedAt")) or 0, c) for c in cs if c.get("restartCount")]
    t, c = max(lasts, key=lambda x: x[0]) if lasts else (0, {})
    why = (((c.get("lastState") or {}).get("terminated") or {}).get("reason")) or ""
    tip = f"{restarts} restart{'s' if restarts != 1 else ''} since the pod started · last {_ago(t)}" + (f" ({why})" if why else "")
    return {"v": str(restarts), "c": "plain", "tip": tip}


def pod_warn(p):
    """Short problems for the warning icon (what Lens shows under the triangle)."""
    st, out = p.get("status") or {}, []
    for c in (st.get("initContainerStatuses") or []) + (st.get("containerStatuses") or []):
        s = c.get("state") or {}
        if "waiting" in s and s["waiting"].get("reason") not in (None, "ContainerCreating", "PodInitializing"):
            out.append(f'{c["name"]}: {s["waiting"]["reason"]}' + (f' — {s["waiting"].get("message", "")[:160]}' if s["waiting"].get("message") else ""))
        elif "terminated" in s and s["terminated"].get("exitCode"):
            out.append(f'{c["name"]}: {s["terminated"].get("reason") or "Error"} (exit {s["terminated"].get("exitCode")})')
        elif "running" in s and not c.get("ready") and st.get("phase") == "Running":
            out.append(f'{c["name"]}: not ready')
    for cd in st.get("conditions") or []:
        if cd.get("type") == "PodScheduled" and cd.get("status") == "False":
            out.append("Not scheduled: " + (cd.get("message") or cd.get("reason") or "")[:200])
    return out[:6]


def images(spec):
    return ", ".join(c.get("image", "").split("/")[-1] for c in (spec or {}).get("containers") or [])


def sel_str(d):
    return ", ".join(f"{k}={v}" for k, v in (d or {}).items())


def C(v, c=""):
    return {"v": v, "c": c} if c else v


# ---------------- rows per kind ----------------
def pod_state(p):
    st, meta = p.get("status") or {}, p.get("metadata") or {}
    spec = p.get("spec") or {}
    cs = st.get("containerStatuses") or []
    total = len(spec.get("containers") or [])
    ready = sum(1 for c in cs if c.get("ready"))
    restarts = sum(c.get("restartCount", 0) for c in cs)
    reason = st.get("reason") or st.get("phase") or "Unknown"
    init = st.get("initContainerStatuses") or []
    for i, c in enumerate(init):
        s = c.get("state") or {}
        t = s.get("terminated")
        if t and t.get("exitCode") == 0:
            continue
        if t:
            reason = "Init:" + (t.get("reason") or f"ExitCode:{t.get('exitCode')}")
        elif s.get("waiting", {}).get("reason") not in (None, "PodInitializing"):
            reason = "Init:" + s["waiting"]["reason"]
        else:
            reason = f"Init:{i}/{len(init)}"
        break
    else:
        for c in reversed(cs):
            s = c.get("state") or {}
            if s.get("waiting", {}).get("reason"):
                reason = s["waiting"]["reason"]
            elif s.get("terminated", {}).get("reason"):
                reason = s["terminated"]["reason"]
            elif s.get("terminated"):
                reason = "ExitCode:" + str(s["terminated"].get("exitCode"))
    if meta.get("deletionTimestamp"):
        reason = "Terminating"
    if reason == "Running" and ready == total:
        cls = "ok"
    elif reason in ("Completed", "Succeeded"):
        cls = "dim"
    elif reason in ("Pending", "ContainerCreating", "PodInitializing", "Terminating", "Running") or reason.startswith("Init:") and reason[5:6].isdigit():
        cls = "warn"
    else:
        cls = "bad"
    return reason, cls, ready, total, restarts


def row_pods(p, top):
    meta, spec, st = p["metadata"], p.get("spec") or {}, p.get("status") or {}
    reason, cls, ready, total, restarts = pod_state(p)
    u = top.get((meta.get("namespace"), meta["name"])) if top else None
    cst = {c.get("name"): c for c in st.get("containerStatuses") or []}
    dots = [ctr_dot(cst[c["name"]]) if c["name"] in cst else [c["name"], "wait", "not started"] for c in spec.get("containers") or []]
    node = spec.get("nodeName", "")
    pts = tpl_ports(spec)
    pv = ", ".join(str(x["port"]) + ("/UDP" if x["proto"] == "UDP" else "") for x in pts)
    return [C(f"{ready}/{total}", "ok" if ready == total and total else "warn"), {"dots": dots, "v": str(len(dots))},
            {"v": pv, "tip": ", ".join(f'{x["port"]}{"/" + x["proto"] if x["proto"] != "TCP" else ""}' + (f' ({x["name"]})' if x["name"] else "") for x in pts)} if pv else "",
            C(reason, cls),
            restart_cell(p, restarts), fmt_cpu(u[0]) if u else "", fmt_mem(u[1]) if u else "",
            {"v": node, "go": {"kind": "Node", "name": node}} if node else "", st.get("podIP", ""), st.get("qosClass", ""), owner_c(p)], cls, {
        "warn": pod_warn(p),
        "containers": [c["name"] for c in spec.get("containers") or []],
        "init": [c["name"] for c in spec.get("initContainers") or []],
        "owner": owner(p), "ports": tpl_ports(spec)}


def tpl_ports(spec):
    """Ports a pod (template) declares, with their names: [{port, name, proto, c}] - for port forwarding."""
    return [{"port": pt.get("containerPort"), "name": pt.get("name", ""), "proto": pt.get("protocol", "TCP"), "c": c.get("name", "")}
            for c in (spec or {}).get("containers") or [] for pt in c.get("ports") or [] if pt.get("containerPort")]


def _replicas(o, ready_key="readyReplicas"):
    want = (o.get("spec") or {}).get("replicas", 1)
    st = o.get("status") or {}
    rd = st.get(ready_key, 0) or 0
    return want, rd, st


def row_deployments(o, top):
    want, rd, st = _replicas(o)
    cls = "ok" if rd >= want else ("bad" if want and not st.get("availableReplicas") else "warn")
    return [C(f"{rd}/{want}", cls), str(st.get("updatedReplicas", 0) or 0), str(st.get("availableReplicas", 0) or 0),
            images(o["spec"]["template"]["spec"])], cls, {"replicas": want, "ctrs": ctr_images(o), "ports": tpl_ports(o["spec"]["template"]["spec"])}


def ctr_images(o):
    return [[c.get("name", ""), c.get("image", "")] for c in ((o.get("spec") or {}).get("template") or {}).get("spec", {}).get("containers") or []]


IMAGE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._\-/:@]{0,250}")


def row_statefulsets(o, top):
    want, rd, st = _replicas(o)
    cls = "ok" if rd >= want else "warn"
    return [C(f"{rd}/{want}", cls), images(o["spec"]["template"]["spec"])], cls, {"replicas": want, "ports": tpl_ports(o["spec"]["template"]["spec"])}


def row_daemonsets(o, top):
    st = o.get("status") or {}
    want, rd = st.get("desiredNumberScheduled", 0), st.get("numberReady", 0)
    cls = "ok" if rd >= want else "warn"
    return [str(want), str(st.get("currentNumberScheduled", 0)), C(str(rd), cls), str(st.get("updatedNumberScheduled", 0)),
            str(st.get("numberAvailable", 0)), sel_str(o["spec"]["template"]["spec"].get("nodeSelector"))], cls, {}


def row_replicasets(o, top):
    want, rd, st = _replicas(o)
    cls = "ok" if rd >= want else "warn"
    return [str(want), str(st.get("replicas", 0) or 0), C(str(rd), cls), owner_c(o)], cls if want else "dim", {"replicas": want}


def row_jobs(o, top):
    spec, st = o.get("spec") or {}, o.get("status") or {}
    comp = spec.get("completions", 1)
    conds = {c["type"]: c.get("status") for c in st.get("conditions") or []}
    status, cls = ("Complete", "ok") if conds.get("Complete") == "True" else ("Failed", "bad") if conds.get("Failed") == "True" \
        else ("Suspended", "dim") if spec.get("suspend") else ("Running", "warn")
    a, b = ts(st.get("startTime")), ts(st.get("completionTime"))
    return [f"{st.get('succeeded', 0) or 0}/{comp}", {"dur": (b or time.time()) - a} if a else "", C(status, cls), owner_c(o)], cls, {}


def row_cronjobs(o, top):
    spec, st = o.get("spec") or {}, o.get("status") or {}
    sus = bool(spec.get("suspend"))
    return [spec.get("schedule", ""), C("Yes", "warn") if sus else "No", str(len(st.get("active") or [])),
            {"t": ts(st.get("lastScheduleTime"))} if st.get("lastScheduleTime") else ""], "dim" if sus else "", {"suspend": sus}


def _ports(sp):
    out = []
    for p in sp.get("ports") or []:
        s = str(p.get("port"))
        if p.get("nodePort"):
            s += f":{p['nodePort']}"
        out.append(s + "/" + p.get("protocol", "TCP"))
    return ", ".join(out)


def row_services(o, top):
    sp, st = o.get("spec") or {}, o.get("status") or {}
    ext = [i.get("ip") or i.get("hostname") for i in (st.get("loadBalancer") or {}).get("ingress") or []] + (sp.get("externalIPs") or [])
    if sp.get("type") == "ExternalName":
        ext = [sp.get("externalName", "")]
    return [sp.get("type", ""), sp.get("clusterIP", ""), ", ".join(x for x in ext if x) or ("<pending>" if sp.get("type") == "LoadBalancer" else ""),
            _ports(sp), sel_str(sp.get("selector"))], "", {"ports": [{"port": p.get("port"), "name": p.get("name", ""), "proto": p.get("protocol", "TCP"),
                                                             "target": p.get("targetPort")} for p in sp.get("ports") or [] if p.get("port")]}


def row_endpoints(o, top):
    eps = []
    for s in o.get("subsets") or []:
        for a in s.get("addresses") or []:
            for p in s.get("ports") or [{}]:
                eps.append(f"{a.get('ip')}:{p.get('port', '')}".rstrip(":"))
    return [", ".join(eps[:4]) + (f" +{len(eps) - 4} more" if len(eps) > 4 else "") or C("<none>", "warn")], "", {}


def row_ingresses(o, top):
    sp, st = o.get("spec") or {}, o.get("status") or {}
    hosts = [r.get("host", "*") for r in sp.get("rules") or []]
    addr = [i.get("ip") or i.get("hostname") for i in (st.get("loadBalancer") or {}).get("ingress") or []]
    return [sp.get("ingressClassName") or (o["metadata"].get("annotations") or {}).get("kubernetes.io/ingress.class", ""),
            ", ".join(hosts), ", ".join(a for a in addr if a), "80, 443" if sp.get("tls") else "80"], "", {"hosts": hosts, "tls": bool(sp.get("tls"))}


def row_networkpolicies(o, top):
    sp = o.get("spec") or {}
    return [sel_str((sp.get("podSelector") or {}).get("matchLabels")) or "(all pods)", ", ".join(sp.get("policyTypes") or [])], "", {}


def row_configmaps(o, top):
    keys = list((o.get("data") or {}).keys()) + list((o.get("binaryData") or {}).keys())
    return [", ".join(keys[:6]) + (f" +{len(keys) - 6}" if len(keys) > 6 else "")], "", {}


def row_secrets(o, top):
    return [o.get("type", ""), str(len(o.get("data") or {}))], "", {}


def row_hpa(o, top):
    sp, st = o.get("spec") or {}, o.get("status") or {}
    ref = sp.get("scaleTargetRef") or {}
    tg = []
    for m in sp.get("metrics") or []:
        r = (m.get("resource") or {})
        t = (r.get("target") or {}).get("averageUtilization")
        cur = next(((c.get("resource") or {}).get("current", {}).get("averageUtilization") for c in st.get("currentMetrics") or []
                    if (c.get("resource") or {}).get("name") == r.get("name")), None)
        if t is not None:
            tg.append(f"{r.get('name')}: {'?' if cur is None else cur}%/{t}%")
    if sp.get("targetCPUUtilizationPercentage"):
        tg.append(f"cpu: {st.get('currentCPUUtilizationPercentage', '?')}%/{sp['targetCPUUtilizationPercentage']}%")
    return [f"{ref.get('kind', '')}/{ref.get('name', '')}", ", ".join(tg), str(sp.get("minReplicas", 1)), str(sp.get("maxReplicas", "")),
            str(st.get("currentReplicas", 0))], "", {}


def row_pdb(o, top):
    sp, st = o.get("spec") or {}, o.get("status") or {}
    al = st.get("disruptionsAllowed", 0)
    return [str(sp.get("minAvailable", "")), str(sp.get("maxUnavailable", "")), C(str(al), "" if al else "warn")], "", {}


def row_priorityclasses(o, top):
    return [str(o.get("value", "")), "Yes" if o.get("globalDefault") else ""], "", {}


def row_pvc(o, top):
    sp, st = o.get("spec") or {}, o.get("status") or {}
    ph = st.get("phase", "")
    cls = {"Bound": "ok", "Pending": "warn", "Lost": "bad"}.get(ph, "")
    return [C(ph, cls), sp.get("volumeName", ""), (st.get("capacity") or {}).get("storage", ""), ", ".join(sp.get("accessModes") or []),
            sp.get("storageClassName") or ""], cls, {}


def row_pv(o, top):
    sp, st = o.get("spec") or {}, o.get("status") or {}
    ph = st.get("phase", "")
    cr = sp.get("claimRef") or {}
    cls = {"Bound": "ok", "Available": "", "Released": "warn", "Failed": "bad"}.get(ph, "")
    return [(sp.get("capacity") or {}).get("storage", ""), ", ".join(sp.get("accessModes") or []), sp.get("persistentVolumeReclaimPolicy", ""),
            C(ph, cls), f"{cr.get('namespace')}/{cr.get('name')}" if cr else "", sp.get("storageClassName") or ""], cls, {}


def row_storageclasses(o, top):
    ann = o["metadata"].get("annotations") or {}
    dflt = ann.get("storageclass.kubernetes.io/is-default-class") == "true"
    return [o.get("provisioner", ""), o.get("reclaimPolicy", ""), o.get("volumeBindingMode", ""), C("default", "ok") if dflt else ""], "", {}


def row_ingressclasses(o, top):
    return [(o.get("spec") or {}).get("controller", "")], "", {}


_NDISK = {}          # cid -> (time, {node: (used, capacity)})


def node_extras(cid, names):
    """Lens-style extras for the Nodes list: running pods per node and disk use (kubelet stats summary, cached 60 s)."""
    pods, req = {}, {}
    try:
        rc, out, _ = kexec(cid, ["get", "pods", "-A", "--field-selector=status.phase!=Succeeded,status.phase!=Failed",
                                 "-o", "jsonpath={range .items[*]}{.spec.nodeName}{\"\\t\"}{range .spec.containers[*]}"
                                 "{.resources.requests.cpu}{\",\"}{.resources.requests.memory}{\";\"}{end}{\"\\n\"}{end}"], timeout=40)
        if rc == 0:
            for l in out.decode("utf-8", "replace").splitlines():
                n, _, rq = l.partition("\t")
                n = n.strip()
                if not n:
                    continue
                pods[n] = pods.get(n, 0) + 1
                c, m = req.get(n, (0, 0))
                for part in rq.split(";"):
                    if "," in part:
                        a, b = part.split(",", 1)
                        c += cpu_m(a) if a else 0
                        m += mem_b(b) if b else 0
                req[n] = (c, m)
        else:
            pods = None
    except (KErr, U.RemoteError):
        pods = None
    c = _NDISK.get(cid)
    if c and time.time() - c[0] < 60 and set(names) <= set(c[1]):
        disk = c[1]
    else:
        disk = {}
        if len(names) <= 80:
            def one(n):
                try:
                    rc, out, _ = kexec(cid, ["get", "--raw", f"/api/v1/nodes/{n}/proxy/stats/summary?only_cpu_and_memory=false"], timeout=20)
                    if rc != 0:
                        return n, None
                    fs = (json.loads(out or b"{}").get("node") or {}).get("fs") or {}
                    return n, (fs.get("usedBytes"), fs.get("capacityBytes"))
                except (KErr, U.RemoteError, ValueError):
                    return n, None
            with ThreadPoolExecutor(8) as ex:
                for n, v in ex.map(one, names):
                    if v and v[1]:
                        disk[n] = v
        _NDISK[cid] = (time.time(), disk)
    return {"pods": pods, "disk": disk, "req": req if pods is not None else None}


def row_nodes(o, tp):
    tp = tp or {}
    top, ex = tp.get("top"), tp
    meta, sp, st = o["metadata"], o.get("spec") or {}, o.get("status") or {}
    conds = {c["type"]: c.get("status") for c in st.get("conditions") or []}
    ready = conds.get("Ready") == "True"
    bad = [t for t, v in conds.items() if t != "Ready" and v == "True"]          # MemoryPressure, DiskPressure, …
    cond = ("Ready" if ready else "NotReady" if conds.get("Ready") == "False" else "Unknown") + ("".join(", " + b for b in bad))
    cls = ("warn" if sp.get("unschedulable") or bad else "ok") if ready else "bad"
    roles = [k.split("/", 1)[1] for k in (meta.get("labels") or {}) if k.startswith("node-role.kubernetes.io/")]
    ip = next((a["address"] for a in st.get("addresses") or [] if a.get("type") == "InternalIP"), "")
    alloc, cap = st.get("allocatable") or {}, st.get("capacity") or {}
    n = meta["name"]
    u = top.get(n) if top else None
    cpu_cap, mem_cap = cpu_m(alloc.get("cpu")), mem_b(alloc.get("memory"))
    cpu = f"{fmt_cpu(u[0])} / {fmt_cpu(cpu_cap)}" if u else fmt_cpu(cpu_cap)
    mem = f"{fmt_mem(u[1])} / {fmt_mem(mem_cap)}" if u else fmt_mem(mem_cap)
    rq = (ex.get("req") or {}).get(n) if not u and ex.get("req") is not None else None
    if not u and ex.get("req") is not None:          # no metrics-server: show what the pods request instead
        rq = rq or (0, 0)
        cpu_c = {"bar": round(rq[0] / cpu_cap * 100) if cpu_cap else None, "v": f"{fmt_cpu(rq[0])} / {fmt_cpu(cpu_cap)} req",
                 "tip": "requested by the pods on this node (install metrics-server for real usage)"}
        mem_c = {"bar": round(rq[1] / mem_cap * 100) if mem_cap else None, "v": f"{fmt_mem(rq[1])} / {fmt_mem(mem_cap)} req",
                 "tip": "requested by the pods on this node (install metrics-server for real usage)"}
    else:
        cpu_c = {"bar": round(u[0] / cpu_cap * 100) if u and cpu_cap else None, "v": cpu}
        mem_c = {"bar": round(u[1] / mem_cap * 100) if u and mem_cap else None, "v": mem}
    dk = (ex.get("disk") or {}).get(n)
    dcap = mem_b(cap.get("ephemeral-storage"))
    if dk and dk[0] is not None:
        disk = {"bar": round(dk[0] / dk[1] * 100), "v": f"{fmt_mem(dk[0])} / {fmt_mem(dk[1])}"}
    else:
        disk = {"bar": None, "v": fmt_mem(dcap) if dcap else ""}
    pmax = int(alloc.get("pods", 0) or 0)
    pc = (ex.get("pods") or {}).get(n, 0) if ex.get("pods") is not None else None
    pods = {"bar": round(pc / pmax * 100) if pc is not None and pmax else None, "v": f"{pc} / {pmax}" if pc is not None else str(pmax or "")}
    ni = st.get("nodeInfo") or {}
    taints = sp.get("taints") or []
    tt = {"v": str(len(taints)), "tip": "\n".join(f"{t.get('key')}{'=' + t['value'] if t.get('value') else ''}:{t.get('effect')}" for t in taints)} if taints else "0"
    return [cpu_c, mem_c, disk, pods, ", ".join(roles), tt, ni.get("kubeletVersion", ""), ni.get("kernelVersion", ""), ip,
            C("False", "warn") if sp.get("unschedulable") else C("True", "ok"),
            C(cond, "ok" if ready and not bad else "warn" if ready else "bad"), ni.get("osImage", "")], cls, {"unschedulable": bool(sp.get("unschedulable"))}


def row_namespaces(o, top):
    ph = (o.get("status") or {}).get("phase", "")
    return [C(ph, "ok" if ph == "Active" else "warn")], "", {}


def ev_time(o):
    return ts(o.get("lastTimestamp")) or ts(o.get("eventTime")) or ts((o.get("series") or {}).get("lastObservedTime")) \
        or ts(o["metadata"].get("creationTimestamp"))


def row_events(o, top):
    io = o.get("involvedObject") or {}
    warn = o.get("type") == "Warning"
    return [C(o.get("type", ""), "warn" if warn else ""), o.get("reason", ""), f"{io.get('kind', '')}/{io.get('name', '')}",
            o.get("message", "").strip(), str(o.get("count") or (o.get("series") or {}).get("count") or 1),
            {"t": ev_time(o)}], "warn" if warn else "", {"obj": {"kind": io.get("kind"), "name": io.get("name"), "ns": io.get("namespace")}}


def row_serviceaccounts(o, top):
    return [str(len(o.get("secrets") or []))], "", {}


def row_roles(o, top):
    return [str(len(o.get("rules") or []))], "", {}


def row_bindings(o, top):
    r = o.get("roleRef") or {}
    subj = [f"{s.get('kind')}:{s.get('name')}" for s in o.get("subjects") or []]
    return [f"{r.get('kind', '')}/{r.get('name', '')}", ", ".join(subj[:3]) + (f" +{len(subj) - 3}" if len(subj) > 3 else "")], "", {}


def row_crds(o, top):
    sp = o.get("spec") or {}
    vers = [v["name"] for v in sp.get("versions") or [] if v.get("served")]
    names = sp.get("names") or {}
    return [sp.get("group", ""), ", ".join(vers), sp.get("scope", ""), names.get("kind", "")], "", {
        "resource": f"{names.get('plural')}.{sp.get('group')}", "namespaced": sp.get("scope") == "Namespaced", "kind": names.get("kind")}


def row_rc(o, top):
    want, rd, st = _replicas(o)
    cls = "ok" if rd >= want else "warn"
    return [str(want), str(st.get("replicas", 0) or 0), C(str(rd), cls), sel_str((o.get("spec") or {}).get("selector"))], cls if want else "dim", {"replicas": want}


def row_endpointslices(o, top):
    eps = o.get("endpoints") or []
    addrs = [a for e in eps for a in e.get("addresses") or []]
    ports = ", ".join(f'{p.get("port")}/{p.get("protocol", "TCP")}' for p in o.get("ports") or [])
    return [o.get("addressType", ""), ports, ", ".join(addrs[:4]) + (f" +{len(addrs) - 4}" if len(addrs) > 4 else "")], "", {}


def row_leases(o, top):
    sp = o.get("spec") or {}
    return [sp.get("holderIdentity", "")], "", {}


def row_webhooks(o, top):
    return [str(len(o.get("webhooks") or []))], "", {}


def row_runtimeclasses(o, top):
    return [o.get("handler", "")], "", {}


def row_generic(o, top):
    return [], "", {}


COLS = {
    "pods": ["Ready", "Containers", "Ports", "Status", "Restarts", "CPU", "Memory", "Node", "IP", "QoS", "Controlled by"],
    "replicationcontrollers": ["Desired", "Current", "Ready", "Selector"], "endpointslices": ["Address type", "Ports", "Endpoints"],
    "leases": ["Holder"], "mutatingwebhooks": ["Webhooks"], "validatingwebhooks": ["Webhooks"], "runtimeclasses": ["Handler"],
    "deployments": ["Ready", "Up-to-date", "Available", "Images"], "statefulsets": ["Ready", "Images"],
    "daemonsets": ["Desired", "Current", "Ready", "Up-to-date", "Available", "Node selector"],
    "replicasets": ["Desired", "Current", "Ready", "Controlled by"], "jobs": ["Completions", "Duration", "Status", "Controlled by"],
    "cronjobs": ["Schedule", "Suspended", "Active", "Last schedule"],
    "services": ["Type", "Cluster IP", "External IP", "Ports", "Selector"], "endpoints": ["Endpoints"],
    "ingresses": ["Class", "Hosts", "Address", "Ports"], "ingressclasses": ["Controller"],
    "networkpolicies": ["Pod selector", "Policy types"], "configmaps": ["Keys"], "secrets": ["Type", "Keys"],
    "hpa": ["Reference", "Targets", "Min", "Max", "Replicas"], "pdb": ["Min available", "Max unavailable", "Allowed disruptions"],
    "priorityclasses": ["Value", "Global default"],
    "pvc": ["Status", "Volume", "Capacity", "Access modes", "Storage class"],
    "pv": ["Capacity", "Access modes", "Reclaim", "Status", "Claim", "Storage class"],
    "storageclasses": ["Provisioner", "Reclaim", "Binding mode", "Default"],
    "nodes": ["CPU", "Memory", "Disk", "Pods", "Roles", "Taints", "Version", "Kernel Version", "Internal IP", "Schedulable", "Conditions", "OS"],
    "namespaces": ["Status"], "events": ["Type", "Reason", "Object", "Message", "Count", "Last seen"],
    "serviceaccounts": ["Secrets"], "roles": ["Rules"], "clusterroles": ["Rules"],
    "rolebindings": ["Role", "Subjects"], "clusterrolebindings": ["Role", "Subjects"], "crds": ["Group", "Versions", "Scope", "Kind"],
}
ROWS = {"replicationcontrollers": row_rc, "endpointslices": row_endpointslices, "leases": row_leases,
        "mutatingwebhooks": row_webhooks, "validatingwebhooks": row_webhooks, "runtimeclasses": row_runtimeclasses, "pods": row_pods, "deployments": row_deployments, "statefulsets": row_statefulsets, "daemonsets": row_daemonsets,
        "replicasets": row_replicasets, "jobs": row_jobs, "cronjobs": row_cronjobs, "services": row_services,
        "endpoints": row_endpoints, "ingresses": row_ingresses, "ingressclasses": row_ingressclasses,
        "networkpolicies": row_networkpolicies, "configmaps": row_configmaps, "secrets": row_secrets, "hpa": row_hpa,
        "pdb": row_pdb, "priorityclasses": row_priorityclasses, "pvc": row_pvc, "pv": row_pv,
        "storageclasses": row_storageclasses, "nodes": row_nodes, "namespaces": row_namespaces, "events": row_events,
        "serviceaccounts": row_serviceaccounts, "roles": row_roles, "clusterroles": row_roles, "rolebindings": row_bindings,
        "clusterrolebindings": row_bindings, "crds": row_crds}

# ---------------- metrics (metrics-server, optional) ----------------
_NOMET = {}       # cid -> time metrics were found missing


def top(cid, what, ns=""):
    if time.time() - _NOMET.get(cid, 0) < 120:
        return None
    args = ["top", what, "--no-headers"] + ((["-n", ns] if ns else ["-A"]) if what == "pods" else [])
    try:
        rc, out, err = kexec(cid, args, timeout=20)
    except (KErr, U.RemoteError):
        rc, out = 1, b""
    if rc != 0:
        _NOMET[cid] = time.time()
        return None
    res = {}
    for l in out.decode("utf-8", "replace").splitlines():
        p = l.split()
        if what == "pods":
            if ns and len(p) >= 3:
                res[(ns, p[0])] = (cpu_m(p[1]), mem_b(p[2]))
            elif len(p) >= 4:
                res[(p[0], p[1])] = (cpu_m(p[2]), mem_b(p[3]))
        elif len(p) >= 4:
            res[p[0]] = (cpu_m(p[1]), mem_b(p[3]))
    return res


# ---------------- API ----------------
def r_clusters(d):
    cfg = load_cfg()
    prot = U.protected()
    cx = contexts()
    out = []
    for c in cx["list"]:
        cid = "ctx:" + c["name"]
        out.append({"id": cid, "name": c["name"], "type": "ctx", "sub": c["cluster"] + (f" · {c['user']}" if c["user"] else ""),
                    "namespace": c["namespace"], "current": c["name"] == cx["current"], "hidden": cid in cfg["hidden"],
                    "protected": c["name"] in prot})
    srv = U.servers()
    for s in cfg["ssh"]:
        if s in srv:
            if s not in U.HOSTS:
                U.HOSTS[s] = U.host_of(s)
            out.append({"id": "ssh:" + s, "name": s, "type": "ssh", "sub": "via SSH · " + U.HOSTS.get(s, s), "namespace": "",
                        "current": False, "hidden": False, "protected": s in prot})
    known = [{"name": s, "host": U.HOSTS.get(s) or s} for s in srv if s not in cfg["ssh"]]
    return {"clusters": out, "kubectl": bool(kubectl_bin()), "helm": bool(helm_bin()), "known": known}


def r_cfg(d):
    op = d.get("op")
    cfg = load_cfg()
    if op == "add_ssh":
        s = d.get("server", "")
        if s not in U.servers():
            raise KErr("unknown server")
        KMODE.pop(s, None)
        kmode(s)                                  # checks kubectl works there (may ask for sudo)
        if s not in cfg["ssh"]:
            cfg["ssh"].append(s)
    elif op == "remove_ssh":
        cfg["ssh"] = [x for x in cfg["ssh"] if x != d.get("server")]
        KMODE.pop(d.get("server"), None)
    elif op in ("hide", "unhide"):
        cid = d.get("cid", "")
        cfg["hidden"] = [x for x in cfg["hidden"] if x != cid] + ([cid] if op == "hide" else [])
    elif op == "protect":
        key = gkey(d.get("cid"))
        p = U.protected()
        on = bool(d.get("on"))
        if not on and key in p:
            U.guard(d, key, "turn off protection")
        (p.add if on else p.discard)(key)
        U.save_protected(p)
    else:
        raise KErr("bad op")
    save_cfg(cfg)
    return {}


def r_info(d):
    cid = d.get("cid")
    kind, name = parse_cid(cid)
    with ThreadPoolExecutor(2) as ex:
        fv = ex.submit(kcall, cid, ["version", "-o", "json"], None, 25)
        fn = ex.submit(kjson, cid, ["get", "nodes"], 25)
        try:
            v = json.loads(fv.result()).get("serverVersion", {}).get("gitVersion", "")
        except ValueError:
            v = ""
        except Exception:               # noqa: BLE001 - the nodes call below reports the problem
            v = ""
        try:
            nodes = fn.result().get("items", [])
        except Exception as e:          # the cluster answers but this user may not list nodes: say so, keep the version
            if v and re.search(r"forbidden", str(e), re.I):
                return {"version": v, "nodes": None, "ready": None, "limited": str(e),
                        "mode": KMODE.get(name, "") if kind == "ssh" else ""}
            raise
    ready = sum(1 for n in nodes if any(c["type"] == "Ready" and c["status"] == "True" for c in n.get("status", {}).get("conditions") or []))
    pods = pod_phases(cid)
    return {"version": v, "nodes": len(nodes), "ready": ready, "mode": KMODE.get(name, "") if kind == "ssh" else "",
            "pods": pods, "health": health(len(nodes), ready, pods), "t": time.time()}


def pod_phases(cid):
    """Pods by phase in the whole cluster - only the phase column (light even on big clusters); None if not allowed."""
    try:
        rc, out, _ = kexec(cid, ["get", "pods", "-A", "--request-timeout=20s", "-o", "jsonpath={range .items[*]}{.status.phase}{\"\\n\"}{end}"], timeout=25)
    except (KErr, U.RemoteError):
        return None
    if rc != 0:
        return None
    n = {"running": 0, "pending": 0, "failed": 0, "succeeded": 0, "unknown": 0}
    for l in out.decode("utf-8", "replace").split():
        k = l.strip().lower()
        n[k if k in n else "unknown"] += 1
    return n


def health(nodes, ready, pods):
    """0-100: half for nodes ready, half for pods that are running or finished fine (only nodes if pods are unknown)."""
    if not nodes:
        return None
    h = ready / nodes
    if pods:
        tot = sum(pods.values())
        if tot:
            h = (h + (pods["running"] + pods["succeeded"]) / tot) / 2
    return round(h * 100)


def r_ns(d):
    j = kjson(d.get("cid"), ["get", "namespaces"], timeout=25)
    return {"namespaces": sorted(i["metadata"]["name"] for i in j.get("items", []))}


def r_list(d):
    cid, kind = d.get("cid"), d.get("kind", "")
    res, nsd = resolve(kind, d.get("namespaced"))
    nsl = ns_list(d.get("ns", "")) if nsd else []
    with ThreadPoolExecutor(2) as ex:
        fl = ex.submit(kjson_ns, cid, ["get", res], nsl, 60) if nsd else ex.submit(kjson, cid, ["get", res], 60)
        ft = ex.submit(top_ns, cid, nsl) if kind == "pods" else ex.submit(top, cid, "nodes") if kind == "nodes" else None
        items = fl.result().get("items", [])
        tp = ft.result() if ft else None
    if kind == "nodes":
        metrics = tp is not None
        tp = dict(node_extras(cid, [(o.get("metadata") or {}).get("name", "") for o in items]), top=tp)
    fn = ROWS.get(kind, row_generic)
    rows = []
    for o in items:
        m = o.get("metadata") or {}
        try:
            cells, cls, x = fn(o, tp)
        except Exception:                          # an odd object must not break the whole list
            cells, cls, x = [""] * len(COLS.get(kind, [])), "", {}
        rows.append({"name": m.get("name", ""), "ns": m.get("namespace", ""), "created": ts(m.get("creationTimestamp")),
                     "uid": m.get("uid", ""), "cells": cells, "st": cls, "x": x})
    if kind == "events":
        rows.sort(key=lambda r: -(r["cells"][-1].get("t") or 0))
    return {"cols": COLS.get(kind, []), "rows": rows, "namespaced": nsd,
            "metrics": metrics if kind == "nodes" else tp is not None if kind == "pods" else None}


def r_overview(d):
    cid = d.get("cid")
    nsl = ns_list(d.get("ns", ""))
    with ThreadPoolExecutor(5) as ex:
        fn = ex.submit(kjson, cid, ["get", "nodes"], 40)
        fp = ex.submit(kjson_ns, cid, ["get", "pods"], nsl, 60)
        fe = ex.submit(kjson_ns, cid, ["get", "events", "--field-selector", "type=Warning"], nsl, 40)
        fw = ex.submit(kjson_ns, cid, ["get", "deployments.apps,statefulsets.apps,daemonsets.apps,jobs.batch,cronjobs.batch"], nsl, 40)
        ft = ex.submit(top, cid, "nodes")
        fs = ex.submit(kjson, cid, ["get", "namespaces"], 30)
        nodes, pods = fn.result().get("items", []), fp.result().get("items", [])
        try:
            nsitems = fs.result().get("items", [])
        except KErr:
            nsitems = []
        try:
            evs = fe.result().get("items", [])
        except KErr:
            evs = []
        try:
            wl = fw.result().get("items", [])
        except KErr:
            wl = []
        tp = ft.result()
    alloc_cpu = sum(cpu_m((n.get("status") or {}).get("allocatable", {}).get("cpu")) for n in nodes)
    alloc_mem = sum(mem_b((n.get("status") or {}).get("allocatable", {}).get("memory")) for n in nodes)
    cap_pods = sum(int((n.get("status") or {}).get("allocatable", {}).get("pods", 0) or 0) for n in nodes)
    req_cpu = req_mem = lim_cpu = lim_mem = 0.0
    phase = {"ok": 0, "warn": 0, "bad": 0, "dim": 0}
    per_ns, per_node = {}, {}
    for n in nsitems:
        m = n.get("metadata") or {}
        if not nsl or m.get("name") in nsl:
            per_ns[m.get("name", "")] = {"name": m.get("name", ""), "status": (n.get("status") or {}).get("phase", ""),
                                         "ok": 0, "warn": 0, "bad": 0, "dim": 0, "cpu": 0.0, "mem": 0.0}
    for p in pods:
        reason, cls, *_ = pod_state(p)
        phase[cls] = phase.get(cls, 0) + 1
        pns = (p.get("metadata") or {}).get("namespace", "")
        e = per_ns.setdefault(pns, {"name": pns, "status": "", "ok": 0, "warn": 0, "bad": 0, "dim": 0, "cpu": 0.0, "mem": 0.0})
        e[cls] = e.get(cls, 0) + 1
        if (p.get("status") or {}).get("phase") in ("Succeeded", "Failed"):
            continue
        nn = (p.get("spec") or {}).get("nodeName")
        if nn:
            per_node[nn] = per_node.get(nn, 0) + 1
        for c in (p.get("spec") or {}).get("containers") or []:
            r = c.get("resources") or {}
            rc_, rm_ = cpu_m((r.get("requests") or {}).get("cpu")), mem_b((r.get("requests") or {}).get("memory"))
            req_cpu += rc_
            req_mem += rm_
            e["cpu"] += rc_
            e["mem"] += rm_
            lim_cpu += cpu_m((r.get("limits") or {}).get("cpu"))
            lim_mem += mem_b((r.get("limits") or {}).get("memory"))
    node_rows = []
    for n in nodes:
        meta, st = n.get("metadata") or {}, n.get("status") or {}
        conds = {c["type"]: c.get("status") for c in st.get("conditions") or []}
        al, ni = st.get("allocatable") or {}, st.get("nodeInfo") or {}
        u = tp.get(meta.get("name")) if tp else None
        pres = [k for k in ("MemoryPressure", "DiskPressure", "PIDPressure") if conds.get(k) == "True"]
        node_rows.append({"name": meta.get("name", ""), "ready": conds.get("Ready") == "True",
                          "cordon": bool((n.get("spec") or {}).get("unschedulable")), "pressure": pres,
                          "cpu": cpu_m(al.get("cpu")), "mem": mem_b(al.get("memory")),
                          "ucpu": u[0] if u else None, "umem": u[1] if u else None,
                          "pods": per_node.get(meta.get("name"), 0), "podcap": int(al.get("pods", 0) or 0),
                          "ip": next((a["address"] for a in st.get("addresses") or [] if a.get("type") == "InternalIP"), ""),
                          "os": ni.get("osImage", ""), "ver": ni.get("kubeletVersion", ""),
                          "roles": [k.split("/", 1)[1] for k in (meta.get("labels") or {}) if k.startswith("node-role.kubernetes.io/")]})
    ready = sum(1 for n in nodes if any(c["type"] == "Ready" and c["status"] == "True" for c in (n.get("status") or {}).get("conditions") or []))
    use_cpu = sum(v[0] for v in tp.values()) if tp else None
    use_mem = sum(v[1] for v in tp.values()) if tp else None
    wk = {}
    for o in wl:
        k = o.get("kind", "")
        fn_ = {"Deployment": row_deployments, "StatefulSet": row_statefulsets, "DaemonSet": row_daemonsets, "Job": row_jobs, "CronJob": row_cronjobs}.get(k)
        cls = fn_(o, None)[1] if fn_ else ""
        e = wk.setdefault(k, {"total": 0, "ok": 0, "warn": 0, "bad": 0})
        e["total"] += 1
        if cls in ("ok", "warn", "bad"):
            e[cls] += 1
    evs.sort(key=lambda o: -(ev_time(o) or 0))
    return {"nodes": len(nodes), "ready": ready, "pods": len(pods), "podcap": cap_pods, "phase": phase, "workloads": wk,
            "cpu": {"alloc": alloc_cpu, "req": req_cpu, "lim": lim_cpu, "use": use_cpu},
            "mem": {"alloc": alloc_mem, "req": req_mem, "lim": lim_mem, "use": use_mem},
            "metrics": tp is not None,
            "namespaces": sorted(per_ns.values(), key=lambda e: (-(e["ok"] + e["warn"] + e["bad"] + e["dim"]), e["name"])),
            "nodelist": sorted(node_rows, key=lambda e: (e["ready"], e["name"])),
            "warnings": [{"ns": o["metadata"].get("namespace", ""), "reason": o.get("reason", ""), "msg": (o.get("message") or "").strip(),
                          "obj": f"{(o.get('involvedObject') or {}).get('kind', '')}/{(o.get('involvedObject') or {}).get('name', '')}",
                          "count": o.get("count") or 1, "t": ev_time(o)} for o in evs[:40]]}


def _obj(d):
    res, nsd = resolve(d.get("kind", ""), d.get("namespaced"))
    ns = chk_ns(d.get("ns", ""), allow_empty=not nsd) if nsd else ""
    if nsd and not ns:
        raise KErr("namespace missing")
    return res, nsd, ns, chk_name(d.get("name", ""))


def r_yaml(d):
    res, nsd, ns, name = _obj(d)
    return {"yaml": kcall(d.get("cid"), ["get", res, name] + (["-n", ns] if ns else []) + ["-o", "yaml"])}


def r_describe(d):
    res, nsd, ns, name = _obj(d)
    return {"text": kcall(d.get("cid"), ["describe", res, name] + (["-n", ns] if ns else []), timeout=60)}


def r_events(d):
    res, nsd, ns, name = _obj(d)
    kind = d.get("objkind") or ""
    fs = f"involvedObject.name={name}" + (f",involvedObject.kind={kind}" if re.fullmatch(r"[A-Za-z]+", kind) else "")
    j = kjson(d.get("cid"), ["get", "events", "--field-selector", fs] + (["-n", ns] if ns else ["-A"]))
    evs = sorted(j.get("items", []), key=lambda o: -(ev_time(o) or 0))
    return {"events": [{"type": o.get("type", ""), "reason": o.get("reason", ""), "msg": (o.get("message") or "").strip(),
                        "count": o.get("count") or 1, "t": ev_time(o), "src": (o.get("source") or {}).get("component", "")
                        or o.get("reportingComponent", "")} for o in evs]}


def r_apply(d):
    """Save edited YAML (replace: exact edit, fails if someone changed it meanwhile) or create from YAML (apply)."""
    cid = d.get("cid")
    y = d.get("yaml") or ""
    if not y.strip():
        raise KErr("empty YAML")
    ns = chk_ns(d.get("ns", ""))
    if d.get("op") == "diff":              # what would change: kubectl diff (server-side dry run, changes nothing)
        rc, out, err = kexec(cid, ["diff", "-f", "-"] + (["-n", ns] if ns else []), stdin=y.encode(), timeout=60)
        if rc > 1:
            raise KErr(_clean_err(err or out.decode("utf-8", "replace")))
        keep = []
        for l in U.text(out).splitlines():          # readable: no temp paths, no server-set generation counter
            if l.startswith("diff -u -N "):
                continue
            m = re.match(r"(---|\+\+\+) \S*/(LIVE|MERGED)-\d+/([^\s]+)", l)
            if m:
                keep.append(f"{m.group(1)} {m.group(3)} ({'now in the cluster' if m.group(2) == 'LIVE' else 'after saving'})")
                continue
            if re.match(r"[-+]  generation: \d+$", l):
                continue
            keep.append(l)
        return {"diff": "\n".join(keep), "same": rc == 0}
    U.guard(d, gkey(cid), "change resources in this cluster")
    mode = "replace" if d.get("mode") == "replace" else "apply"
    args = [mode, "-f", "-"] + (["-n", ns] if ns and mode == "apply" else [])
    return {"output": kcall(cid, args, stdin=y.encode(), timeout=60).strip()}


def r_action(d):
    cid, op = d.get("cid"), d.get("op", "")
    kind = d.get("kind", "")
    res, nsd = resolve(kind, d.get("namespaced"))
    items = d.get("items") or [{"ns": d.get("ns", ""), "name": d.get("name", "")}]
    for it in items:
        chk_name(it.get("name", ""))
        if nsd:
            chk_ns(it.get("ns", ""), allow_empty=False)
    what = {"delete": f"delete {len(items)} {KINDS.get(kind, (kind,))[0] if len(items) > 1 else items[0]['name']}",
            "scale": f"scale {items[0]['name']}", "restart": f"restart {items[0]['name']}", "trigger": f"run job from {items[0]['name']}",
            "suspend": f"suspend {items[0]['name']}", "resume": f"resume {items[0]['name']}", "cordon": f"cordon node {items[0]['name']}",
            "uncordon": f"uncordon node {items[0]['name']}", "drain": f"drain node {items[0]['name']}",
            "image": f"change the image of {items[0]['name']}", "undo": f"roll back {items[0]['name']}",
            "pause_rollout": f"pause the rollout of {items[0]['name']}", "resume_rollout": f"resume the rollout of {items[0]['name']}"}.get(op)
    if not what:
        raise KErr("bad action")
    U.guard(d, gkey(cid), what)
    it = items[0]
    nsa = ["-n", it["ns"]] if nsd else []
    if op == "delete":
        by = {}
        for i in items:
            by.setdefault(i.get("ns", ""), []).append(i["name"])
        out = []
        for ns, names in by.items():
            out.append(kcall(cid, ["delete", res] + names + (["-n", ns] if nsd else []) + ["--wait=false"], timeout=60))
        return {"output": "".join(out).strip()}
    if op == "scale":
        n = int(d.get("replicas", -1))
        if not 0 <= n <= 1000:
            raise KErr("replicas: 0-1000")
        return {"output": kcall(cid, ["scale", res, it["name"], f"--replicas={n}"] + nsa).strip()}
    if op == "restart":
        return {"output": kcall(cid, ["rollout", "restart", res, it["name"]] + nsa).strip()}
    if op == "trigger":
        jn = (it["name"][:40] + "-manual-" + time.strftime("%H%M%S")).lower()
        return {"output": kcall(cid, ["create", "job", jn, f"--from=cronjob/{it['name']}"] + nsa).strip()}
    if op in ("suspend", "resume"):
        return {"output": kcall(cid, ["patch", res, it["name"], "--type=merge", "-p",
                                      json.dumps({"spec": {"suspend": op == "suspend"}})] + nsa).strip()}
    if op in ("cordon", "uncordon"):
        return {"output": kcall(cid, [op, it["name"]]).strip()}
    if op == "image":                         # kubectl set image <kind>/<name> <container>=<image>
        ctr, img = chk_name(d.get("container", "")), str(d.get("image", "")).strip()
        if not IMAGE_RE.fullmatch(img):
            raise KErr("not a valid image name")
        return {"output": kcall(cid, ["set", "image", f"{res}/{it['name']}", f"{ctr}={img}"] + nsa).strip()}
    if op == "undo":
        rev = int(d.get("revision") or 0)
        return {"output": kcall(cid, ["rollout", "undo", f"{res}/{it['name']}"] + ([f"--to-revision={rev}"] if rev > 0 else []) + nsa).strip()}
    if op in ("pause_rollout", "resume_rollout"):
        return {"output": kcall(cid, ["rollout", op.split("_")[0], f"{res}/{it['name']}"] + nsa).strip()}
    if op == "drain":
        return {"output": kcall(cid, ["drain", it["name"], "--ignore-daemonsets", "--delete-emptydir-data", "--timeout=120s"],
                                timeout=150).strip()}


def r_rollouts(d):
    """Revisions of a deployment (its ReplicaSets), newest first: revision, images, when, pods, change cause."""
    cid = d.get("cid")
    ns, name = chk_ns(d.get("ns", ""), allow_empty=False), chk_name(d.get("name", ""))
    dep = kjson(cid, ["get", "deployments", name, "-n", ns])
    cur = ((dep.get("metadata") or {}).get("annotations") or {}).get("deployment.kubernetes.io/revision", "")
    rs = kjson(cid, ["get", "replicasets", "-n", ns])
    out = []
    for r in rs.get("items") or []:
        m = r.get("metadata") or {}
        if not any(o.get("kind") == "Deployment" and o.get("name") == name for o in m.get("ownerReferences") or []):
            continue
        an = m.get("annotations") or {}
        rev = an.get("deployment.kubernetes.io/revision", "")
        cs = ((r.get("spec") or {}).get("template") or {}).get("spec", {}).get("containers") or []
        out.append({"revision": int(rev) if rev.isdigit() else 0, "name": m.get("name"), "created": m.get("creationTimestamp", ""),
                    "images": [c.get("image", "") for c in cs], "pods": (r.get("status") or {}).get("replicas", 0),
                    "cause": an.get("kubernetes.io/change-cause", ""), "current": rev == cur})
    out.sort(key=lambda x: -x["revision"])
    paused = bool((dep.get("spec") or {}).get("paused"))
    return {"revisions": out, "paused": paused,
            "containers": [c.get("name") for c in ((dep.get("spec") or {}).get("template") or {}).get("spec", {}).get("containers") or []]}


def r_logs(d):
    cid = d.get("cid")
    ns, pod = chk_ns(d.get("ns", ""), allow_empty=False), chk_name(d.get("name", ""))
    tail = max(10, min(int(d.get("tail", 500)), 20000))
    since = str(d.get("since") or "")
    if since and not re.fullmatch(r"\d{1,5}[smh]", since):
        raise KErr("since: like 10m, 2h, 30s")
    if d.get("workload"):                 # every pod of a deployment / statefulset / daemonset / job, merged (like stern)
        res, _ = resolve(d["workload"])
        o = kjson(cid, ["get", res, pod, "-n", ns])
        ml = ((o.get("spec") or {}).get("selector") or {}).get("matchLabels") or {}
        if not ml:
            raise KErr("this workload has no label selector")
        sel = ",".join(f"{k}={v}" for k, v in sorted(ml.items()))
        args = ["logs", "-l", sel, "-n", ns, f"--tail={max(10, tail // 4)}", "--prefix", "--all-containers", "--max-log-requests=30", "--ignore-errors"]
        if since:
            args.append(f"--since={since}")
        if d.get("timestamps"):
            args.append("--timestamps")
        rc, out, err = kexec(cid, args, timeout=90)
        if rc != 0 and not out:
            raise KErr(_clean_err(err))
        lines = U.text(out).splitlines()
        if d.get("timestamps"):         # interleave by time when timestamps are on
            lines.sort(key=lambda l: l.split("] ", 1)[-1][:35])
        return {"text": "\n".join(lines[-tail:]), "selector": sel}
    args = ["logs", pod, "-n", ns, f"--tail={tail}"] + ([f"--since={since}"] if since else [])
    c = d.get("container", "")
    if c == "*":
        args += ["--all-containers", "--prefix"]
    elif c:
        args += ["-c", chk_name(c)]
    if d.get("previous"):
        args.append("--previous")
    if d.get("timestamps"):
        args.append("--timestamps")
    rc, out, err = kexec(cid, args, timeout=60)
    if rc != 0:
        raise KErr(_clean_err(err or out.decode("utf-8", "replace")))
    return {"text": U.text(out)}


SECRET_KEY_RE = re.compile(r"^[-._a-zA-Z0-9]{1,253}$")


def r_secret(d):
    """Secret values (base64), fetched only when the Data tab is opened. op=save: set / add / remove keys.
    set: {key: text} (encoded here), remove: [key]. Fails if the secret changed since it was read (rv)."""
    cid = d.get("cid")
    ns, name = chk_ns(d.get("ns", ""), allow_empty=False), chk_name(d.get("name", ""))
    j = kjson(cid, ["get", "secret", name, "-n", ns])
    rv = (j.get("metadata") or {}).get("resourceVersion", "")
    if d.get("op") != "save":
        return {"data": j.get("data") or {}, "type": j.get("type", ""), "rv": rv}
    U.guard(d, gkey(cid), f"change secret {name}")
    if d.get("rv") and d["rv"] != rv:
        raise KErr("this secret was changed by someone else since you opened it - reopen it and try again")
    sets, rem = d.get("set") or {}, d.get("remove") or []
    if not isinstance(sets, dict) or not isinstance(rem, list) or not (sets or rem):
        raise KErr("nothing to save")
    for k in list(sets) + rem:
        if not isinstance(k, str) or not SECRET_KEY_RE.match(k):
            raise KErr(f"invalid key name: {str(k)[:60]!r} (letters, digits, - _ . only)")
    data = dict(j.get("data") or {})
    for k in rem:
        data.pop(k, None)
    for k, v in sets.items():
        data[k] = base64.b64encode(str(v).encode("utf-8")).decode()
    j["data"] = data
    j.pop("stringData", None)
    md = j.get("metadata") or {}
    for f in ("managedFields", "creationTimestamp", "uid", "generation"):
        md.pop(f, None)
    md["resourceVersion"] = rv            # replace refuses if it changed meanwhile
    kcall(cid, ["replace", "-f", "-"], stdin=json.dumps(j).encode(), timeout=60)
    j2 = kjson(cid, ["get", "secret", name, "-n", ns])
    return {"data": j2.get("data") or {}, "type": j2.get("type", ""), "rv": (j2.get("metadata") or {}).get("resourceVersion", ""),
            "changed": sorted(sets), "removed": sorted(rem)}


def r_helm(d):
    cid, op = d.get("cid"), d.get("op", "list")
    if op == "list":
        out = kcall(cid, ["list", "-A", "-a", "-o", "json"], helm=True, timeout=60)
        try:
            rel = json.loads(out or "[]")
        except ValueError:
            rel = []
        return {"releases": rel}
    ns, name = chk_ns(d.get("ns", ""), allow_empty=False), chk_name(d.get("name", ""))
    if op == "history":
        return {"history": json.loads(kcall(cid, ["history", name, "-n", ns, "-o", "json"], helm=True) or "[]")}
    if op == "values":
        return {"text": kcall(cid, ["get", "values", name, "-n", ns] + (["--all"] if d.get("all") else []), helm=True)}
    if op == "manifest":
        return {"text": kcall(cid, ["get", "manifest", name, "-n", ns], helm=True)}
    if op == "notes":
        return {"text": kcall(cid, ["get", "notes", name, "-n", ns], helm=True)}
    if op == "rollback":
        rev = int(d.get("revision", 0))
        U.guard(d, gkey(cid), f"roll back {name} to revision {rev}")
        return {"output": kcall(cid, ["rollback", name, str(rev), "-n", ns, "--wait=false"], helm=True, timeout=120)}
    if op == "uninstall":
        U.guard(d, gkey(cid), f"uninstall {name}")
        return {"output": kcall(cid, ["uninstall", name, "-n", ns], helm=True, timeout=120)}
    raise KErr("bad op")


# ---------------- port forwarding ----------------
PF = {}
PF_LOCK = threading.Lock()


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _port_free(p):
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", p))
        return True
    except OSError:
        return False
    finally:
        s.close()


def _ssh_nomux():
    out, skip = [], False
    for i, x in enumerate(U.SSH):
        if skip:
            skip = False
            continue
        if x == "-o" and i + 1 < len(U.SSH) and U.SSH[i + 1].split("=")[0] in ("ControlMaster", "ControlPath", "ControlPersist"):
            skip = True
            continue
        out.append(x)
    return out + ["-o", "ControlMaster=no", "-o", "ControlPath=none", "-o", "ExitOnForwardFailure=yes"]


def _kill(p):
    try:
        os.killpg(p.pid, signal.SIGTERM) if not U.IS_WIN else p.terminate()
    except OSError:
        pass


def pf_start(d):
    cid = d.get("cid")
    kind, cname = parse_cid(cid)
    rk = d.get("kind", "")
    if rk not in ("pods", "services", "deployments", "statefulsets"):
        raise KErr("port forwarding works for pods, services, deployments and statefulsets")
    ns, name = chk_ns(d.get("ns", ""), allow_empty=False), chk_name(d.get("name", ""))
    rport = int(d.get("port", 0))
    if not 0 < rport < 65536:
        raise KErr("port: 1-65535")
    with PF_LOCK:                        # the same forward is already running: reuse it
        for e in PF.values():
            if (e["cid"], e["kind"], e["ns"], e["name"], e["port"]) == (cid, rk, ns, name, rport) and e["proc"].poll() is None:
                return {"id": e["id"], "local": e["local"], "reused": True}
    lport = int(d.get("local") or 0)
    if not lport:                        # same number as in the cluster when it is free (15672 -> 15672), else any free port
        want = rport if rport >= 1024 else rport + 8000
        lport = want if want < 65536 and _port_free(want) else _free_port()
    if not 1024 <= lport < 65536 or not _port_free(lport):
        raise KErr(f"local port {lport} is in use - pick another")
    target = {"pods": "pod", "services": "svc", "deployments": "deploy", "statefulsets": "sts"}[rk] + "/" + name
    sin = None
    if kind == "ctx":
        kb = kubectl_bin()
        if not kb:
            raise KErr("kubectl is not installed on this computer")
        argv = [kb, "--context", cname, "port-forward", "-n", ns, target, f"{lport}:{rport}", "--address", "127.0.0.1"]
    else:
        m = kmode(cname)
        rp2 = random.randint(30000, 60000)
        pre, sin = U._sudo_pre(cname, lazy=not m.startswith("sudo"))
        script = RPATH + pre + "exec " + PFX[m] + " " + " ".join(q(a) for a in
                 ["port-forward", "--address", "127.0.0.1", "-n", ns, target, f"{rp2}:{rport}"])
        argv = _ssh_nomux() + ["-L", f"127.0.0.1:{lport}:127.0.0.1:{rp2}"] + U.target(cname) + ["sh -c " + q(script)]
    kw = {"start_new_session": True} if not U.IS_WIN else {}
    p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kw)
    if sin:
        try:
            p.stdin.write(sin)
            p.stdin.flush()
        except OSError:
            pass
    ok, t0 = False, time.time()
    buf = b""
    import select as _sel
    while time.time() - t0 < 15:
        if p.poll() is not None:
            break
        r, _, _ = _sel.select([p.stdout], [], [], 0.3) if not U.IS_WIN else ([p.stdout], [], [])
        if r:
            line = p.stdout.readline()
            buf += line
            if b"Forwarding from" in line:
                ok = True
                break
    if not ok:
        _kill(p)
        err = (p.stderr.read() if p.poll() is not None else b"").decode("utf-8", "replace")
        raise KErr("port-forward failed: " + _clean_err(err or buf.decode("utf-8", "replace") or "no answer in 15s"))
    threading.Thread(target=lambda: [None for _ in iter(p.stdout.readline, b"")], daemon=True).start()   # keep pipe drained
    threading.Thread(target=lambda: [None for _ in iter(p.stderr.readline, b"")], daemon=True).start()
    pid = f"pf{int(time.time() * 1000) % 10 ** 9}{random.randint(10, 99)}"
    with PF_LOCK:
        PF[pid] = {"id": pid, "cid": cid, "kind": rk, "ns": ns, "name": name, "port": rport, "local": lport, "proc": p, "t": int(time.time()),
                   "pname": str(d.get("pname") or "")[:40]}
    return {"id": pid, "local": lport}


def pf_list():
    with PF_LOCK:
        for k in [k for k, v in PF.items() if v["proc"].poll() is not None]:
            PF[k]["dead"] = True
        return [{k: v for k, v in e.items() if k != "proc"} for e in PF.values()]


def r_pf(d):
    op = d.get("op", "list")
    if op == "start":
        r = pf_start(d)
        return {**r, "forwards": pf_list()}
    if op == "start_many":               # several ports of one pod / service at once (e.g. RabbitMQ 5672 + 15672)
        ok, bad = [], []
        for pt in (d.get("ports") or [])[:20]:
            try:
                r = pf_start({**d, "port": pt.get("port"), "local": pt.get("local"), "pname": pt.get("name", "")})
                ok.append({"port": pt.get("port"), "name": pt.get("name", ""), **r})
            except (KErr, ValueError, TypeError) as e:
                bad.append({"port": pt.get("port"), "name": pt.get("name", ""), "error": str(e)})
        return {"started": ok, "failed": bad, "forwards": pf_list()}
    if op == "stop":
        with PF_LOCK:
            e = PF.pop(d.get("id", ""), None)
        if e:
            _kill(e["proc"])
    return {"forwards": pf_list()}


@atexit.register
def _stop_all():
    for e in list(PF.values()):
        _kill(e["proc"])


# ---------------- shell into a pod (used by the web terminal) ----------------
SHELL = "command -v bash >/dev/null && exec bash || exec sh"


def exec_argv(cid, ns, pod, container):
    kind, name = parse_cid(cid)
    ns, pod = chk_ns(ns, allow_empty=False), chk_name(pod)
    cargs = ["-c", chk_name(container)] if container else []
    if kind == "ctx":
        kb = kubectl_bin()
        if not kb:
            raise KErr("kubectl is not installed on this computer")
        return [kb, "--context", name, "exec", "-it", "-n", ns, pod] + cargs + ["--", "sh", "-c", SHELL]
    m = kmode(name)
    pfx = PFX[m].replace("$S", "sudo")                 # sudo asks its password in the terminal if needed
    remote = RPATH + pfx + " " + " ".join(q(a) for a in ["exec", "-it", "-n", ns, pod] + cargs + ["--", "sh", "-c", SHELL])
    cmd = U.SSH[:]
    i = cmd.index("BatchMode=yes")
    del cmd[i - 1:i + 1]
    return cmd + ["-tt"] + U.target(name) + [remote]


NODE_IMG = "busybox:1.36"
NODE_SHELL = "command -v bash >/dev/null && exec bash -l || exec sh -l"


def node_shell_argv(cid, node, confirm=""):
    """Root shell on a node, like Lens: a privileged helper pod on that node (host PID / network / IPC) that just
    sleeps; once it is Ready we `kubectl exec` into it and enter the node's namespaces with nsenter. (Attaching to
    a pod that runs nsenter itself - `kubectl run -it` - raced: the container could end before kubectl attached,
    "container ... is not available".) The trap deletes the pod when the shell ends or the terminal is closed."""
    kind, name = parse_cid(cid)
    node = chk_name(node)
    U.guard({"confirm_server": confirm or ""}, name, f"open a root shell on node {node}")
    pod = "kubeock-node-shell-" + secrets.token_hex(3)
    man = json.dumps({"apiVersion": "v1", "kind": "Pod", "metadata": {"name": pod, "namespace": "kube-system",
                      "labels": {"app.kubernetes.io/managed-by": "kubeock"}},
                      "spec": {"nodeName": node, "hostPID": True, "hostNetwork": True, "hostIPC": True,
                               "restartPolicy": "Never", "terminationGracePeriodSeconds": 0,
                               "activeDeadlineSeconds": 12 * 3600, "tolerations": [{"operator": "Exists"}],
                               "containers": [{"name": "shell", "image": NODE_IMG, "command": ["sleep", str(12 * 3600)],
                                               "securityContext": {"privileged": True}}]}}, separators=(",", ":"))
    create = ["create", "-f", "-"]
    wait = ["wait", "--for=condition=Ready", "pod/" + pod, "-n", "kube-system", "--timeout=180s"]
    why = ["get", "pod", pod, "-n", "kube-system", "-o",
           "jsonpath={.status.phase} {.status.containerStatuses[0].state.waiting.reason} {.status.containerStatuses[0].state.waiting.message}"
           "{.status.containerStatuses[0].state.terminated.reason} {.status.conditions[?(@.type==\"PodScheduled\")].message}"]
    ex = ["exec", "-it", "-n", "kube-system", pod, "-c", "shell", "--",
          "nsenter", "-t", "1", "-m", "-u", "-i", "-n", "-p", "--", "sh", "-c", NODE_SHELL]
    rm = ["delete", "pod", pod, "-n", "kube-system", "--wait=false", "--ignore-not-found"]
    msg = q("Starting a shell pod on node " + node + " (it is deleted when you exit)…")

    def script(kc):               # closing the terminal sends SIGHUP to the whole session: kubectl ends, then the trap deletes the pod
        return (f"trap {q(kc(rm) + ' >/dev/null 2>&1')} EXIT; trap 'exit 129' HUP INT TERM; echo {msg}; "
                f"printf %s {q(man)} | {kc(create)} >/dev/null || exit 1; "
                f"if ! {kc(wait)} >/dev/null; then echo; echo 'The shell pod did not start:'; {kc(why)}; echo; exit 1; fi; "
                f"{kc(ex)}")
    if kind == "ctx":
        kb = kubectl_bin()
        if not kb:
            raise KErr("kubectl is not installed on this computer")
        return ["sh", "-c", script(lambda args: " ".join(q(x) for x in [kb, "--context", name] + args))]
    pfx = PFX[kmode(name)].replace("$S", "sudo")
    sh = RPATH + script(lambda args: pfx + " " + " ".join(q(a) for a in args))
    cmd = U.SSH[:]
    i = cmd.index("BatchMode=yes")
    del cmd[i - 1:i + 1]
    return cmd + ["-tt"] + U.target(name) + ["sh -c " + q(sh)]


def kubectl_shell_argv(cid):
    """A shell where `kubectl` (and `k`, `helm`) already talk to this cluster - like Lens' terminal. Local contexts:
    bash on this computer with kubectl pinned to the context (the kubeconfig's current context is not changed).
    SSH clusters: bash on that server with kubectl / k3s / microk8s (sudo asks in the terminal if needed)."""
    kind, name = parse_cid(cid)
    boot = 'exec bash --rcfile <(printf %s "$0") -i'
    common = ("unalias kubectl k helm 2>/dev/null; alias k=kubectl; "
              "source <(kubectl completion bash 2>/dev/null) 2>/dev/null && complete -o default -F __start_kubectl kubectl k; "
              "PS1='\\[\\e[1;35m\\]k8s ${VX_CTX}\\[\\e[0m\\] \\w \\$ '; "
              "printf '\\033[2mkubectl, k and helm here talk to %s - type exit to close\\033[0m\\n' \"$VX_CTX\"\n")
    if kind == "ctx":
        kb = kubectl_bin()
        if not kb:
            raise KErr("kubectl is not installed on this computer")
        rc = (f"[ -f ~/.bashrc ] && . ~/.bashrc; VX_CTX={q(name)}; "
              f"kubectl(){{ command {q(kb)} --context \"$VX_CTX\" \"$@\"; }}; helm(){{ command helm --kube-context \"$VX_CTX\" \"$@\"; }}; " + common)
        bash = shutil.which("bash")
        if not bash:
            raise KErr("bash is not installed on this computer")
        return [bash, "-c", boot, rc]
    m = kmode(name)
    pfx, hpfx = PFX[m].replace("$S", "sudo"), HELM_PFX[m].replace("$S", "sudo")
    if pfx == "kubectl":
        pfx = "command kubectl"
    if hpfx == "helm":
        hpfx = "command helm"
    rc = (f"[ -f ~/.bashrc ] && . ~/.bashrc; {RPATH}VX_CTX={q(name)}; "
          f"kubectl(){{ {pfx} \"$@\"; }}; helm(){{ {hpfx} \"$@\"; }}; " + common)
    cmd = U.SSH[:]
    i = cmd.index("BatchMode=yes")
    del cmd[i - 1:i + 1]
    return cmd + ["-tt"] + U.target(name) + [RPATH + "exec bash -c " + q(boot) + " " + q(rc)]


# ---------------- files inside a pod, or on a node (kubectl exec) ----------------
# Pods: kubectl exec into the chosen container. Nodes: a small privileged helper pod on that node (busybox,
# host PID) that runs every command in the node's own filesystem with nsenter; it is deleted when the Files
# tab is closed and ends on its own after NODE_FILES_TTL seconds anyway.
NODE_FILES = {}                     # (cid, node) -> helper pod name
NODE_FILES_TTL = 3 * 3600
FS_PASTE = r"""D="$1"; M="$2"; shift 2
for s in "$@"; do b=${s%/}; b=${b##*/}; t="${D%/}/$b"
  [ "$s" = "$t" ] && [ "$M" = 1 ] && continue
  if [ -e "$t" ] || [ -L "$t" ]; then
    if [ "$M" = 1 ]; then echo "@@SKIP $b"; continue; fi
    n=1; t="${D%/}/$b (copy)"; while [ -e "$t" ]; do n=$((n+1)); t="${D%/}/$b (copy $n)"; done
  fi
  case "$t/" in "${s%/}/"*) echo "@@ERR cannot put $b inside itself"; continue;; esac
  if [ "$M" = 1 ]; then mv -- "$s" "$t" || echo "@@ERR $b"
  else cp -a -- "$s" "$t" 2>/dev/null || cp -R -- "$s" "$t" || echo "@@ERR $b"; fi
done"""


def _fs_target(d, opening=False):
    """-> (cid, kubectl exec args up to and including the command prefix, label)."""
    cid = d.get("cid")
    if d.get("node"):
        node = chk_name(d.get("node", ""))
        pod = NODE_FILES.get((cid, node))
        if not pod:
            if not opening:
                raise KErr("the node files helper has stopped - open the Files tab again")
            pod = _node_helper(cid, node, d)
        return cid, ["-n", "kube-system", pod, "--", "nsenter", "-t", "1", "-m", "--"], "node " + node
    ns, pod = chk_ns(d.get("ns", ""), allow_empty=False), chk_name(d.get("pod") or d.get("name", ""))
    c = d.get("c") or ""
    return cid, ["-n", ns, pod] + (["-c", chk_name(c)] if c else []) + ["--"], pod


def _node_helper(cid, node, d):
    U.guard(d, gkey(cid), f"open the files of node {node} (as root)")
    pod = "kubeock-node-files-" + secrets.token_hex(3)
    man = {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": pod, "namespace": "kube-system",
           "labels": {"app.kubernetes.io/managed-by": "kubeock"}},
           "spec": {"nodeName": node, "hostPID": True, "restartPolicy": "Never", "terminationGracePeriodSeconds": 0,
                    "activeDeadlineSeconds": NODE_FILES_TTL, "tolerations": [{"operator": "Exists"}],
                    "containers": [{"name": "files", "image": NODE_IMG, "command": ["sleep", str(NODE_FILES_TTL)],
                                    "securityContext": {"privileged": True}}]}}
    kcall(cid, ["create", "-f", "-"], stdin=json.dumps(man).encode(), timeout=60)
    rc, out, err = kexec(cid, ["wait", "--for=condition=Ready", f"pod/{pod}", "-n", "kube-system", "--timeout=120s"], timeout=135)
    if rc != 0:
        kexec(cid, ["delete", "pod", pod, "-n", "kube-system", "--wait=false", "--ignore-not-found"], timeout=30)
        raise KErr(f"the helper pod on {node} did not start: " + _clean_err(err or out.decode("utf-8", "replace")))
    NODE_FILES[(cid, node)] = pod
    return pod


def _node_helper_stop(cid, node):
    pod = NODE_FILES.pop((cid, node), None)
    if pod:
        try:
            kexec(cid, ["delete", "pod", pod, "-n", "kube-system", "--wait=false", "--ignore-not-found"], timeout=30)
        except Exception:
            pass


@atexit.register
def _stop_node_helpers():
    for (cid, node) in list(NODE_FILES):
        _node_helper_stop(cid, node)


def _fs_sh(cid, tgt, script, *args, stdin=None, timeout=60):
    rc, out, err = kexec(cid, ["exec"] + (["-i"] if stdin is not None else []) + tgt + ["sh", "-c", script, "sh"] + list(args),
                         stdin=stdin, timeout=timeout)
    o = U.text(out)
    if rc != 0 and "@@" not in o:
        e = _clean_err(err or o)
        if "executable file not found" in e or "no such file or directory" in e.lower() and '"sh"' in e:
            e = "this container has no shell (sh), so its files can't be browsed"
        raise KErr(e)
    return o


def _fspath(p):
    p = U._clean_path(p or "/")
    if not p.startswith("/"):
        p = "/" + p.lstrip("~/")
    return p


def r_fs(d):
    op = d.get("op", "ls")
    if op == "close":
        if d.get("node"):
            _node_helper_stop(d.get("cid"), chk_name(d.get("node", "")))
        return {}
    cid, tgt, label = _fs_target(d, opening=op == "ls")
    if op == "ls":
        p = _fspath(d.get("path"))
        o = _fs_sh(cid, tgt, U.CLS_SH, p, timeout=40)
        if "@@KIND" not in o and "@@ERR" not in o:
            raise KErr(o.strip()[-400:] or "could not list " + p)
        try:
            return U.parse_cls(o, {"path": p, "kind": "dir", "items": []})
        except U.RemoteError as e:
            raise KErr(str(e))
    if op in ("find", "grep", "tail"):                 # search by name / text, follow a file (read only)
        script, args = U.sh_args(op, d)
        o = _fs_sh(cid, tgt, script, *args, timeout=70)
        try:
            return U.sh_parse(op, o.encode("utf-8", "replace"), d)
        except U.RemoteError as e:
            raise KErr(str(e))
    paths = [_fspath(x) for x in (d.get("paths") or [])][:1000]
    if op == "mkdir":
        p = _fspath(d.get("path"))
        U.guard(d, gkey(cid), f"create a folder in {label}")
        _fs_sh(cid, tgt, 'mkdir -p -- "$1" 2>&1 || echo "@@ERR"', p)
        return {}
    if op == "rename":
        p, to = _fspath(d.get("path")), str(d.get("to") or "")
        if not to or "/" in to or to in (".", ".."):
            raise KErr("bad name")
        U.guard(d, gkey(cid), f"rename {p} in {label}")
        o = _fs_sh(cid, tgt, 't="${1%/*}/$2"; [ -e "$t" ] && { echo "@@ERR $2 is already there"; exit 0; }; mv -- "$1" "$t" 2>&1 || echo "@@ERR"', p, to)
        if "@@ERR" in o:
            raise KErr(o.replace("@@ERR", "").strip() or "rename failed")
        return {}
    if op == "rm":
        if not paths or any(x in ("/", "") for x in paths):
            raise KErr("nothing to delete")
        U.guard(d, gkey(cid), f"delete {len(paths)} item{'s' if len(paths) > 1 else ''} in {label}")
        o = _fs_sh(cid, tgt, 'for f in "$@"; do rm -rf -- "$f" 2>&1 || echo "@@ERR $f"; done', *paths, timeout=120)
        if "@@ERR" in o:
            raise KErr(o.strip()[-400:])
        return {}
    if op == "paste":
        dst, move = _fspath(d.get("dst")), bool(d.get("move"))
        if not paths:
            raise KErr("nothing to paste")
        U.guard(d, gkey(cid), f"{'move' if move else 'copy'} {len(paths)} item{'s' if len(paths) > 1 else ''} in {label}")
        o = _fs_sh(cid, tgt, FS_PASTE, dst, "1" if move else "0", *paths, timeout=600)
        skipped = [l[7:] for l in o.splitlines() if l.startswith("@@SKIP ")]
        errs = [l[6:] for l in o.splitlines() if l.startswith("@@ERR ")]
        if errs and len(errs) >= len(paths):
            raise KErr("failed: " + ", ".join(errs[:10]))
        return {"skipped": skipped, "failed": errs}
    raise KErr("bad op")


def _fs_qs(qs):
    return {k: qs.get(k, [""])[0] for k in ("cid", "ns", "pod", "c", "node", "path", "confirm_server")}


def _kpopen(cid, args):
    kind, name = parse_cid(cid)
    if kind == "ctx":
        kb = kubectl_bin()
        if not kb:
            raise KErr("kubectl is not installed on this computer")
        argv, sin = [kb, "--context", name] + args, None
    else:
        m = kmode(name)
        pre, sin = U._sudo_pre(name, lazy=not m.startswith("sudo"))
        argv = U.ssh_argv(name) + ["sh -c " + q(RPATH + pre + PFX[m] + " " + " ".join(q(a) for a in args))]
    p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if sin:
        p.stdin.write(sin)
        p.stdin.flush()
    return p


def fs_download(handler, qs):
    """GET /k8s_dl: stream a file (or a folder as .tar) out of a pod / node."""
    d = _fs_qs(qs)
    try:
        cid, tgt, label = _fs_target(d)
        path = _fspath(d["path"])
    except Exception as e:
        return handler._send(400, str(e), "text/plain; charset=utf-8")
    folder, inline = qs.get("k", ["file"])[0] == "dir", qs.get("inline", ["0"])[0] == "1"
    script = ('cd "$(dirname -- "$1")" && exec tar cf - -- "$(basename -- "$1")"' if folder
              else '[ -f "$1" ] || { echo "not a file: $1" >&2; exit 2; }; exec cat -- "$1"')
    try:
        proc = _kpopen(cid, ["exec"] + tgt + ["sh", "-c", script, "sh", path])
    except Exception as e:
        return handler._send(400, str(e), "text/plain; charset=utf-8")
    proc.stdin.close()
    first = proc.stdout.read(65536)
    if first.startswith(b"@@SUDOFAIL\n"):
        first = first[11:] or proc.stdout.read(65536)
    if not first:
        err = proc.stderr.read().decode("utf-8", "replace")
        proc.wait()
        if proc.returncode != 0:
            err = "\n".join(l for l in err.splitlines() if not l.startswith("command terminated with exit code"))
            return handler._send(404, f"could not read {path}: {_clean_err(err)}", "text/plain; charset=utf-8")
    name = (os.path.basename(path.rstrip("/")) or "root") + (".tar" if folder else "")
    handler.send_response(200)
    handler.send_header("Content-Type", "text/plain; charset=utf-8" if inline else "application/octet-stream")
    handler.send_header("Content-Disposition", ("inline" if inline else "attachment") + "; filename*=UTF-8''" + U.urllib.parse.quote(name))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    try:
        while first:
            handler.wfile.write(first)
            first = proc.stdout.read(65536)
    except (BrokenPipeError, ConnectionError):
        proc.kill()
    proc.wait()


def fs_upload(handler, qs, n):
    """POST /k8s_up: write the request body to a file in a pod / node (parent folders are created)."""
    d = _fs_qs(qs)
    left = n

    def drain():
        nonlocal left
        while left > 0:
            b = handler.rfile.read(min(left, 1 << 20))
            if not b:
                break
            left -= len(b)
    try:
        cid, tgt, label = _fs_target(d)
        path = _fspath(d["path"])
        if path.endswith("/"):
            raise KErr("bad file name")
        U.guard(d, gkey(cid), f"upload files to {label}")
        over = qs.get("overwrite", ["0"])[0] == "1"
        script = ('[ -d "$1" ] && { echo "@@ERR a folder with this name is already there"; exit 9; }; '
                  + ('' if over else '[ -e "$1" ] && { echo "@@EXISTS"; exit 9; }; ')
                  + 'mkdir -p -- "$(dirname -- "$1")" && cat > "$1" && echo "@@OK"')
        proc = _kpopen(cid, ["exec", "-i"] + tgt + ["sh", "-c", script, "sh", path])
        try:
            while left > 0:
                b = handler.rfile.read(min(left, 1 << 20))
                if not b:
                    break
                left -= len(b)
                proc.stdin.write(b)
        except (BrokenPipeError, ConnectionError):
            pass
        try:
            proc.stdin.close()
        except (BrokenPipeError, OSError):
            pass
        out, err = proc.stdout.read().decode("utf-8", "replace"), proc.stderr.read().decode("utf-8", "replace")
        proc.wait()
        drain()
        if "@@EXISTS" in out:
            return {"ok": False, "exists": True}
        if "@@OK" not in out:
            m = re.search(r"@@ERR (.*)", out)
            return {"ok": False, "error": m.group(1) if m else _clean_err(err or out or "upload failed")}
        if left > 0:
            return {"ok": False, "error": "the upload was interrupted"}
        return {"ok": True}
    except U.Protected as e:
        drain()
        return {"ok": False, "protected": e.server, "what": e.what}
    except U.NeedSudo as e:
        drain()
        return {"ok": False, "need_sudo": str(e)}
    except Exception as e:
        drain()
        return {"ok": False, "error": str(e)}


ROUTES = {"/api/k8s_clusters": r_clusters, "/api/k8s_cfg": r_cfg, "/api/k8s_info": r_info, "/api/k8s_ns": r_ns,
          "/api/k8s_list": r_list, "/api/k8s_overview": r_overview, "/api/k8s_yaml": r_yaml, "/api/k8s_describe": r_describe,
          "/api/k8s_events": r_events, "/api/k8s_apply": r_apply, "/api/k8s_action": r_action, "/api/k8s_logs": r_logs,
          "/api/k8s_secret": r_secret, "/api/k8s_helm": r_helm, "/api/k8s_pf": r_pf, "/api/k8s_fs": r_fs, "/api/k8s_rollouts": r_rollouts}
