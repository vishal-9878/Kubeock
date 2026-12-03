"""Pod troubleshooter: finds unhealthy pods and explains why (CrashLoopBackOff, OOMKilled, image pull errors,
missing ConfigMap / Secret, unschedulable, failing readiness probe, evicted, ...) with the evidence (events, the
last run's logs) and what to do about it. Read-only - fixes are done with the normal actions."""
import re

from kubeock import k8s as K8S

EXIT = {0: "finished normally", 1: "the app stopped with an error", 2: "wrong usage / shell error",
        126: "the command is not executable", 127: "the command was not found in the image",
        128: "invalid exit argument", 130: "stopped with Ctrl+C (SIGINT)", 134: "aborted (SIGABRT)",
        137: "killed (SIGKILL) - out of memory or stopped by force", 139: "crashed: segmentation fault (SIGSEGV)",
        143: "stopped (SIGTERM)", 255: "exit status out of range"}


def _owner(p):
    for o in (p["metadata"].get("ownerReferences") or []):
        if o.get("kind") == "ReplicaSet":
            return "deployments", re.sub(r"-[a-z0-9]{6,10}$", "", o["name"])
        if o.get("kind") in ("StatefulSet", "DaemonSet", "Job"):
            return o["kind"].lower() + "s", o["name"]
    return None, None


def _limits(p, cname):
    for c in p["spec"].get("containers", []):
        if c["name"] == cname:
            return (c.get("resources") or {}).get("limits") or {}, c.get("image", ""), c
    return {}, "", {}


def diagnose(p, evs):
    """-> list of problems for one pod (empty when it is healthy)"""
    md, st, sp = p["metadata"], p.get("status") or {}, p.get("spec") or {}
    out = []
    pev = [e for e in evs if (e.get("involvedObject") or {}).get("name") == md["name"]]
    evmsg = lambda rx: next((e.get("message", "") for e in pev if re.search(rx, (e.get("reason") or "") + " " + (e.get("message") or ""), re.I)), "")

    def add(sev, ctr, title, why, fixes, evidence=""):
        out.append({"sev": sev, "ctr": ctr, "title": title, "why": why, "fixes": fixes, "evidence": evidence})

    if st.get("reason") == "Evicted":
        add("bad", "", "Evicted", "The node ran short of resources (memory or disk) and Kubernetes removed this pod to protect it.",
            ["Check the node's memory / disk pressure on the Nodes page", "Set memory requests close to real use so the scheduler places it well",
             "Clean up old images / logs on the node, or add capacity", "Evicted pods are not deleted automatically - delete them when done"],
            st.get("message", ""))
        return out
    if st.get("phase") == "Pending":
        sched = next((c for c in st.get("conditions") or [] if c.get("type") == "PodScheduled"), {})
        if sched.get("status") == "False":
            msg = sched.get("message", "") or evmsg("FailedScheduling")
            fixes = []
            if re.search(r"Insufficient (cpu|memory)", msg):
                fixes += ["The cluster has no node with enough free CPU / memory for this pod's requests",
                          "Lower resources.requests, scale down something else, or add a node"]
            if re.search(r"taint", msg, re.I):
                fixes.append("Nodes have taints this pod does not tolerate - add a toleration or use another node")
            if re.search(r"node affinity|selector", msg, re.I):
                fixes.append("No node matches its nodeSelector / affinity - check the node labels")
            if re.search(r"persistentvolumeclaim|unbound|volume", msg, re.I):
                fixes.append("A PersistentVolumeClaim is missing or not bound - check Storage › PVCs and the StorageClass")
            add("bad", "", "Cannot be scheduled", "No node can run this pod right now.",
                fixes or ["Read the scheduler message below"], msg)
    for kind in ("initContainerStatuses", "containerStatuses"):
        for cs in st.get(kind) or []:
            cn, w = cs["name"], (cs.get("state") or {}).get("waiting") or {}
            term = (cs.get("lastState") or {}).get("terminated") or (cs.get("state") or {}).get("terminated") or {}
            lim, img, _ = _limits(p, cn)
            rs, rc = w.get("reason", ""), cs.get("restartCount", 0)
            label = f"{'init container ' if kind.startswith('init') else ''}{cn}"
            if term.get("reason") == "OOMKilled":
                add("bad", cn, "Out of memory (OOMKilled)",
                    f"Container {label} used more memory than its limit ({lim.get('memory', 'no limit set')}) and was killed" + (f" - {rc} restarts so far." if rc else "."),
                    [f"Raise resources.limits.memory (now {lim.get('memory', 'not set')}) to what the app really needs",
                     "Look for a memory leak or a cache that grows without bound", "For JVM / Node apps cap the heap below the limit (-Xmx, --max-old-space-size)"],
                    f"exit code {term.get('exitCode')}, finished {term.get('finishedAt', '')}")
            elif rs == "CrashLoopBackOff" or (rc >= 3 and term and term.get("exitCode", 0) != 0):
                code = term.get("exitCode")
                fixes = ["Read the last run's logs below - the reason is usually in the last lines"]
                if code in (126, 127):
                    fixes.append("The command / entrypoint does not exist in the image - check command:, args: and the image tag")
                elif code == 137:
                    fixes.append("Killed by force: memory limit, or a liveness probe that fails - check both")
                else:
                    fixes += ["Check environment variables, ConfigMaps and Secrets the app expects", "Run the same image locally with the same command to reproduce"]
                if evmsg(r"Liveness probe failed"):
                    fixes.append("The liveness probe fails and restarts it - give it a longer initialDelaySeconds or fix the health endpoint")
                add("bad", cn, "Crash loop (CrashLoopBackOff)" if rs == "CrashLoopBackOff" else "Keeps restarting",
                    f"Container {label} starts and exits again ({rc} restarts). Last exit code {code}: {EXIT.get(code, 'see the logs')}. Kubernetes waits longer before each new try.",
                    fixes, (w.get("message") or "") + (" · " if w.get("message") else "") + (evmsg(r"Liveness probe failed|BackOff") or ""))
            elif rs in ("ImagePullBackOff", "ErrImagePull", "InvalidImageName", "ErrImageNeverPull"):
                msg = w.get("message", "") or evmsg(r"Failed|pull")
                fixes = []
                if rs == "ErrImageNeverPull":
                    fixes.append("imagePullPolicy is Never but the image is not on the node - load it there or change the policy")
                elif re.search(r"not found|manifest unknown|does not exist", msg, re.I):
                    fixes.append(f"The image or tag does not exist - check the spelling of {img}")
                elif re.search(r"unauthorized|denied|authentication|forbidden", msg, re.I):
                    fixes.append("The registry needs a login - add imagePullSecrets with a docker-registry Secret")
                elif re.search(r"no such host|timeout|i/o timeout|connection refused", msg, re.I):
                    fixes.append("The node cannot reach the registry - check DNS / proxy / firewall on the node")
                else:
                    fixes += [f"Check that {img} exists and the tag is right", "Private registry? add imagePullSecrets"]
                add("bad", cn, "Image cannot be pulled" if rs != "InvalidImageName" else "Invalid image name",
                    f"Container {label} cannot start because the image {img} is not available ({rs}).", fixes, msg)
            elif rs in ("CreateContainerConfigError", "CreateContainerError", "RunContainerError"):
                msg = w.get("message", "")
                fixes = ["Read the message below"]
                m = re.search(r'(configmap|secret) "([^"]+)" not found', msg, re.I)
                if m:
                    fixes = [f"Create the {m[1]} \"{m[2]}\" in namespace {md['namespace']}, or fix its name in the pod spec"]
                elif re.search(r"couldn't find key", msg):
                    fixes = ["A key referenced from a ConfigMap / Secret is missing - add it or fix the key name"]
                add("bad", cn, "Container cannot be created", f"Kubernetes cannot create container {label} ({rs}).", fixes, msg)
            elif rs == "ContainerCreating" and evmsg(r"FailedMount|FailedAttachVolume|NetworkNotReady|FailedCreatePodSandBox"):
                add("warn", cn, "Stuck while creating", "The container is waiting for a volume or the network.",
                    ["Check the events below - usually a volume that cannot mount or a CNI problem"], evmsg(r"Failed|NetworkNotReady"))
            elif st.get("phase") == "Running" and not cs.get("ready") and kind == "containerStatuses" and (cs.get("state") or {}).get("running"):
                msg = evmsg(r"Readiness probe failed")
                if msg:
                    add("warn", cn, "Not ready (readiness probe failing)",
                        f"Container {label} runs but its readiness probe fails, so Services send it no traffic.",
                        ["Check the probe's path / port and that the app listens there", "Give it more time: initialDelaySeconds / failureThreshold"], msg)
    if st.get("phase") == "Failed" and not out:
        add("bad", "", "Pod failed", st.get("message") or "All containers stopped and at least one failed.", ["Read the logs below"], st.get("reason", ""))
    return out


def r_k8s_diag(d):
    cid, ns, name = d.get("cid"), str(d.get("ns") or ""), str(d.get("name") or "")
    if ns:
        K8S.chk_ns(ns, allow_empty=False)
    if name:
        K8S.chk_name(name)
        p = K8S.kjson(cid, ["get", "pod", name, "-n", ns])
        evs = K8S.kjson(cid, ["get", "events", "-n", ns, "--field-selector", f"involvedObject.name={name}"]).get("items", [])
        probs = diagnose(p, evs)
        restarted = any((c.get("restartCount") or 0) > 0 for c in (p.get("status") or {}).get("containerStatuses") or [])
        logs = ""
        for prev in ([True, False] if restarted else [False]):
            rc, out, err = K8S.kexec(cid, ["logs", name, "-n", ns, "--all-containers", "--prefix", "--tail=60"] + (["--previous"] if prev else []), timeout=30)
            txt = K8S.U.text(out) if rc == 0 else ""
            useful = "\n".join(l for l in txt.splitlines() if "unable to retrieve container logs" not in l).strip()
            if useful:
                logs = ("(last run, before the restart)\n" if prev else "") + txt
                break
        ok, oname = _owner(p)
        evs.sort(key=lambda o: -(K8S.ev_time(o) or 0))
        return {"pod": {"name": name, "ns": ns, "phase": (p.get("status") or {}).get("phase"), "node": (p.get("spec") or {}).get("nodeName", ""),
                        "owner": {"kind": ok, "name": oname} if ok else None}, "problems": probs, "logs": logs[-20000:],
                "events": [{"type": e.get("type"), "reason": e.get("reason"), "message": e.get("message", "")[:500], "count": e.get("count") or 1,
                            "t": K8S.ev_time(e)} for e in evs[:20]]}
    pods = K8S.kjson(cid, ["get", "pods"] + (["-n", ns] if ns else ["-A"]), timeout=40).get("items", [])
    try:
        evs = K8S.kjson(cid, ["get", "events", "--field-selector", "type=Warning"] + (["-n", ns] if ns else ["-A"]), timeout=40).get("items", [])
    except Exception:                                   # noqa: BLE001 - events are only extra evidence
        evs = []
    res = []
    for p in pods:
        if p["metadata"].get("deletionTimestamp"):
            continue
        probs = diagnose(p, [e for e in evs if (e.get("involvedObject") or {}).get("namespace") == p["metadata"]["namespace"]])
        if probs:
            ok, oname = _owner(p)
            res.append({"name": p["metadata"]["name"], "ns": p["metadata"]["namespace"], "phase": (p.get("status") or {}).get("phase"),
                        "restarts": sum(c.get("restartCount", 0) for c in (p.get("status") or {}).get("containerStatuses") or []),
                        "owner": {"kind": ok, "name": oname} if ok else None, "problems": probs})
    res.sort(key=lambda r: (r["problems"][0]["sev"] != "bad", r["ns"], r["name"]))
    return {"pods": res, "total": len(pods)}


ROUTES = {"/api/k8s_diag": r_k8s_diag}
