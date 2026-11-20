"""Workflows: saved lists of steps run one after another with one click (deploy, restart, maintenance).

Step types:
  cmd     run a shell command on one or more servers            {servers, cmd, sudo, timeout}
  docker  restart / stop / start a container                    {server, name, action}
  k8s     rollout restart or scale a workload                   {cid, kind, ns, name, op, replicas}
  wait    pause                                                 {seconds}
Each step reuses the normal Vexora action, so protected servers and dangerous commands are asked about once,
before the run starts. A run happens in the background; the page polls its status. Kept in CONF/workflows.json."""
import json
import os
import re
import secrets
import threading
import time

from vexora import audit
from vexora.core import CONF, NeedSudo, RemoteError, danger_check, guard

WF_JSON = os.path.join(CONF, "workflows.json")
RUNS = {}
_LOCK = threading.Lock()
TYPES = ("cmd", "docker", "k8s", "wait")


def load():
    try:
        v = json.load(open(WF_JSON))
        return v if isinstance(v, list) else []
    except (OSError, ValueError):
        return []


def save(lst):
    os.makedirs(CONF, exist_ok=True)
    tmp = WF_JSON + ".tmp"
    with open(tmp, "w") as f:
        json.dump(lst, f, indent=2)
    os.replace(tmp, WF_JSON)


def clean_step(s):
    if not isinstance(s, dict) or s.get("type") not in TYPES:
        raise RemoteError("unknown step type")
    t = s["type"]
    if t == "cmd":
        srvs = [str(x) for x in (s.get("servers") or []) if str(x).strip()][:50]
        cmd = str(s.get("cmd") or "").strip()
        if not srvs or not cmd:
            raise RemoteError("a command step needs servers and a command")
        return {"type": t, "servers": srvs, "cmd": cmd[:5000], "sudo": bool(s.get("sudo")),
                "timeout": max(5, min(int(s.get("timeout") or 300), 1800))}
    if t == "docker":
        if s.get("action") not in ("restart", "stop", "start") or not s.get("server") or not s.get("name"):
            raise RemoteError("a container step needs a server, a container and restart / stop / start")
        return {"type": t, "server": str(s["server"]), "name": str(s["name"]), "action": s["action"]}
    if t == "k8s":
        if s.get("op") not in ("restart", "scale") or not s.get("cid") or not s.get("name"):
            raise RemoteError("a Kubernetes step needs a cluster, a workload and restart / scale")
        kind = s.get("kind") if s.get("kind") in ("deployments", "statefulsets", "daemonsets") else "deployments"
        out = {"type": t, "cid": str(s["cid"]), "kind": kind, "ns": str(s.get("ns") or "default"), "name": str(s["name"]), "op": s["op"]}
        if s["op"] == "scale":
            out["replicas"] = max(0, min(int(s.get("replicas") or 0), 1000))
        return out
    return {"type": "wait", "seconds": max(1, min(int(s.get("seconds") or 10), 3600))}


def targets(wf):
    """(servers, k8s clusters, all commands) a workflow touches - asked about before it runs."""
    srv, cl, cmds = [], [], []
    for s in wf["steps"]:
        if s["type"] == "cmd":
            srv += s["servers"]
            cmds.append(s["cmd"])
        elif s["type"] == "docker":
            srv.append(s["server"])
        elif s["type"] == "k8s":
            cl.append(s["cid"])
    return list(dict.fromkeys(srv)), list(dict.fromkeys(cl)), cmds


def run_step(s, auth):
    """-> (ok, output)"""
    from vexora import k8s as K8S
    from vexora.docker import r_action
    from vexora.tools import r_multirun
    if s["type"] == "wait":
        time.sleep(s["seconds"])
        return True, f"waited {s['seconds']} s"
    if s["type"] == "cmd":
        r = r_multirun({**auth, "servers": s["servers"], "cmd": s["cmd"], "sudo": s["sudo"], "timeout": s["timeout"]})["results"]
        missing = [x for x in s["servers"] if x not in {y["server"] for y in r}]
        out = "\n".join(f"── {x['server']} ({'exit ' + str(x['rc']) if x['rc'] is not None else 'not run'}, {x.get('ms', 0)} ms)\n{x['output']}" for x in r)
        if missing:
            out += "\n── unknown servers: " + ", ".join(missing)
        return bool(r) and not missing and all(x["rc"] == 0 for x in r), out
    if s["type"] == "docker":
        r = r_action({**auth, "server": s["server"], "name": s["name"], "action": s["action"]})
        return r.get("rc") == 0, f"$ docker {s['action']} {s['name']}  ({s['server']})\n{r.get('output', '')}"
    r = K8S.r_action({**auth, "cid": s["cid"], "kind": s["kind"], "op": s["op"], "replicas": s.get("replicas"),
                      "items": [{"ns": s["ns"], "name": s["name"]}]})
    return True, r.get("output", "")


def describe(s):
    if s["type"] == "cmd":
        return f"Run on {', '.join(s['servers'])}: {s['cmd']}"
    if s["type"] == "docker":
        return f"{s['action'].capitalize()} container {s['name']} on {s['server']}"
    if s["type"] == "k8s":
        return f"{'Rollout restart' if s['op'] == 'restart' else 'Scale to ' + str(s.get('replicas'))} {s['kind'][:-1]} {s['ns']}/{s['name']}"
    return f"Wait {s['seconds']} s"


def _run(rid, wf, auth):
    R = RUNS[rid]
    for i, s in enumerate(wf["steps"]):
        st = R["steps"][i]
        if R["stop"]:
            st["status"] = "skipped"
            continue
        st["status"], st["t0"] = "running", time.time()
        try:
            ok, out = run_step(s, auth)
        except NeedSudo as e:
            ok, out = False, f"sudo password needed on {e} - unlock that server in Vexora first"
        except Exception as e:                      # noqa: BLE001 - a failing step ends up in the run's report
            ok, out = False, str(e)
        st.update(status="ok" if ok else "failed", output=out[-100000:], ms=int((time.time() - st["t0"]) * 1000))
        try:
            audit.write({"what": "Workflow step", "route": "workflow", "status": "ok" if ok else "failed", "workflow": wf["name"],
                         "step": f"{i + 1}. {describe(s)}"[:300]})
        except OSError:
            pass
        if not ok and wf.get("stop_on_error", True):
            R["stop"] = True
            R["stopped_by"] = "error"
    R["status"] = "failed" if any(x["status"] == "failed" for x in R["steps"]) else "stopped" if R["stop"] and R.get("stopped_by") == "user" else "ok"
    R["t1"] = time.time()


def r_workflow(d):
    op = d.get("op", "list")
    lst = load()
    if op == "list":
        runs = sorted(RUNS.values(), key=lambda r: -r["t0"])[:20]
        return {"workflows": lst, "runs": [{k: v for k, v in r.items() if k != "steps"} for r in runs]}
    if op == "save":
        name = str(d.get("name") or "").strip()[:80]
        if not name:
            raise RemoteError("give the workflow a name")
        steps = [clean_step(s) for s in (d.get("steps") or [])][:50]
        if not steps:
            raise RemoteError("add at least one step")
        wid = d.get("id") or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] + "-" + secrets.token_hex(2)
        wf = {"id": wid, "name": name, "note": str(d.get("note") or "")[:300], "steps": steps, "stop_on_error": d.get("stop_on_error", True) is not False}
        lst = [w for w in lst if w["id"] != wid] + [wf]
        save(lst)
        return {"workflow": wf}
    if op == "delete":
        save([w for w in lst if w["id"] != d.get("id")])
        return {}
    if op == "run":
        wf = next((w for w in lst if w["id"] == d.get("id")), None)
        if not wf:
            raise RemoteError("workflow not found")
        if any(r["wid"] == wf["id"] and r["status"] == "running" for r in RUNS.values()):
            raise RemoteError("this workflow is already running")
        from vexora.k8s import gkey
        srv, cl, cmds = targets(wf)
        if cmds:
            danger_check(d, "\n".join(cmds))            # asked once for all its commands
        for s in srv:
            guard(d, s, f"run workflow {wf['name']}")
        for c in cl:
            guard(d, gkey(c), f"run workflow {wf['name']}")
        d["workflow"] = wf["name"]                      # so the activity history names it
        auth = {"confirm_server": d.get("confirm_server") or "", "danger_ok": bool(d.get("danger_ok"))}
        rid = secrets.token_hex(4)
        RUNS[rid] = {"id": rid, "wid": wf["id"], "name": wf["name"], "status": "running", "stop": False, "t0": time.time(),
                     "steps": [{"text": describe(s), "status": "waiting", "output": ""} for s in wf["steps"]]}
        threading.Thread(target=_run, args=(rid, wf, auth), daemon=True).start()
        return {"run": rid}
    if op == "status":
        r = RUNS.get(d.get("run"))
        if not r:
            raise RemoteError("run not found (Vexora was restarted?)")
        return {"run": r}
    if op == "stop":
        r = RUNS.get(d.get("run"))
        if r and r["status"] == "running":
            r["stop"], r["stopped_by"] = True, "user"
        return {}
    raise RemoteError("bad op")


ROUTES = {"/api/workflow": r_workflow}
