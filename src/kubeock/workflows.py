"""Workflows: saved lists of steps run one after another with one click (deploy, restart, maintenance).

Step types:
  cmd     run a shell command on one or more servers            {servers, cmd, sudo, timeout}
  docker  restart / stop / start a container                    {server, name, action}
  k8s     rollout restart or scale a workload                   {cid, kind, ns, name, op, replicas}
  wait    pause                                                 {seconds}
Each step reuses the normal Kubeock action, so protected servers and dangerous commands are asked about once,
before the run starts. A run happens in the background; the page polls its status. Kept in CONF/workflows.json.

Schedule (optional): {on, kind: interval|daily, minutes, time "HH:MM", days [0=Mon..6]} in the computer's local time.
Protected servers / dangerous commands are asked about when the schedule is saved, and that answer is kept for the
scheduled runs (saving the workflow again asks again). Runs only while Kubeock is open; a run more than LATE seconds
late (computer asleep, Kubeock closed) is skipped, not caught up. Finished runs are kept in CONF/workflow_runs.json."""
import json
import os
import re
import secrets
import threading
import time
from datetime import datetime, timedelta

from kubeock import audit
from kubeock.core import CONF, Danger, NeedSudo, Protected, RemoteError, danger_check, guard

WF_JSON = os.path.join(CONF, "workflows.json")
RUNS_JSON = os.path.join(CONF, "workflow_runs.json")
RUNS = {}
NEXT = {}                  # workflow id -> (schedule signature, next run time)
MISSED = {}                # workflow id -> time of the last skipped run
LATE = 15 * 60
KEEP_RUNS = 40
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


def _load_runs():
    try:
        for r in json.load(open(RUNS_JSON)):
            if isinstance(r, dict) and r.get("id"):
                RUNS[r["id"]] = r
    except (OSError, ValueError):
        pass


def _save_runs():
    done = sorted((r for r in RUNS.values() if r["status"] != "running"), key=lambda r: -r["t0"])[:KEEP_RUNS]
    os.makedirs(CONF, exist_ok=True)
    tmp = RUNS_JSON + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump([{**r, "steps": [{**x, "output": x.get("output", "")[-20000:]} for x in r["steps"]]} for r in done], f)
    os.replace(tmp, RUNS_JSON)
    keep = {r["id"] for r in done}
    for k in [k for k, r in RUNS.items() if r["status"] != "running" and k not in keep]:
        del RUNS[k]


def clean_schedule(s):
    if not isinstance(s, dict) or not s.get("on"):
        return {"on": False}
    if s.get("kind") == "interval":
        return {"on": True, "kind": "interval", "minutes": max(5, min(int(s.get("minutes") or 60), 7 * 24 * 60))}
    t = str(s.get("time") or "")
    if not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", t):
        raise RemoteError("schedule time: HH:MM, e.g. 02:30")
    days = sorted({int(x) for x in (s.get("days") or []) if str(x).isdigit() and 0 <= int(x) <= 6})
    return {"on": True, "kind": "daily", "time": "%02d:%s" % (int(t.split(":")[0]), t.split(":")[1]), "days": days or list(range(7))}


def next_after(s, t):
    """next run time strictly after t (local time) for a cleaned schedule"""
    if s["kind"] == "interval":
        return t + s["minutes"] * 60
    hh, mm = map(int, s["time"].split(":"))
    base = datetime.fromtimestamp(t)
    for off in range(8):
        dt = (base + timedelta(days=off)).replace(hour=hh, minute=mm, second=0, microsecond=0)
        if dt.timestamp() > t and dt.weekday() in s["days"]:
            return dt.timestamp()
    return t + 86400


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
    from kubeock import k8s as K8S
    from kubeock.docker import r_action
    from kubeock.tools import r_multirun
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
            ok, out = False, f"sudo password needed on {e} - unlock that server in Kubeock first"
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
    try:
        audit.write({"what": "Workflow finished" + (" (scheduled)" if R.get("trigger") == "schedule" else ""), "route": "workflow",
                     "status": R["status"], "workflow": wf["name"]})
    except OSError:
        pass
    with _LOCK:
        try:
            _save_runs()
        except OSError:
            pass


def checks(d, wf, why):
    """ask (raise Danger / Protected) about everything the workflow touches"""
    from kubeock.k8s import gkey
    srv, cl, cmds = targets(wf)
    if cmds:
        danger_check(d, "\n".join(cmds))            # asked once for all its commands
    for x in srv:
        guard(d, x, why)
    for c in cl:
        guard(d, gkey(c), why)


def start_run(wf, auth, trigger="manual"):
    rid = secrets.token_hex(4)
    RUNS[rid] = {"id": rid, "wid": wf["id"], "name": wf["name"], "status": "running", "stop": False, "t0": time.time(), "trigger": trigger,
                 "steps": [{"text": describe(s), "status": "waiting", "output": ""} for s in wf["steps"]]}
    threading.Thread(target=_run, args=(rid, wf, auth), daemon=True).start()
    return rid


def _failed_run(wf, why, trigger):
    rid = secrets.token_hex(4)
    t = time.time()
    RUNS[rid] = {"id": rid, "wid": wf["id"], "name": wf["name"], "status": "failed", "stop": True, "t0": t, "t1": t, "trigger": trigger,
                 "steps": [{"text": describe(s), "status": "skipped", "output": why if i == 0 else ""} for i, s in enumerate(wf["steps"])]}
    with _LOCK:
        _save_runs()


def running(wid):
    return any(r["wid"] == wid and r["status"] == "running" for r in RUNS.values())


def tick(now=None):
    """start the scheduled workflows that are due; called every ~20 s"""
    now = now or time.time()
    lst = load()
    ids = {w["id"] for w in lst}
    for k in [k for k in NEXT if k not in ids]:
        del NEXT[k]
    for wf in lst:
        s = wf.get("schedule") or {}
        if not s.get("on"):
            NEXT.pop(wf["id"], None)
            continue
        sig = json.dumps(s, sort_keys=True)
        if NEXT.get(wf["id"], (None,))[0] != sig:          # new / changed schedule: count from now
            NEXT[wf["id"]] = (sig, next_after(s, now))
            continue
        due = NEXT[wf["id"]][1]
        if now < due:
            continue
        NEXT[wf["id"]] = (sig, next_after(s, now))
        if now - due > LATE:
            MISSED[wf["id"]] = due
            try:
                audit.write({"what": "Scheduled workflow skipped", "route": "workflow", "status": "skipped", "workflow": wf["name"],
                             "step": "Kubeock was closed or the computer was asleep at " + time.strftime("%Y-%m-%d %H:%M", time.localtime(due))})
            except OSError:
                pass
            continue
        if running(wf["id"]):
            continue
        auth = wf.get("sched_auth") or {}
        try:
            checks(auth, wf, f"run workflow {wf['name']}")
        except (Danger, Protected) as e:
            why = "a server it uses is now protected" if isinstance(e, Protected) else "a command now needs confirming"
            _failed_run(wf, f"Not run: {why} since the schedule was saved. Open the workflow and save it again to confirm.", "schedule")
            continue
        start_run(wf, {"confirm_server": auth.get("confirm_server") or "", "danger_ok": bool(auth.get("danger_ok"))}, "schedule")


def _scheduler():
    while True:
        time.sleep(20)
        try:
            tick()
        except Exception:                           # noqa: BLE001 - never let the scheduler die
            pass


def start_scheduler():
    _load_runs()
    try:
        tick()                                      # next run times are known right away
    except Exception:                               # noqa: BLE001
        pass
    threading.Thread(target=_scheduler, daemon=True, name="kubeock-wf-scheduler").start()


def r_workflow(d):
    op = d.get("op", "list")
    lst = load()
    if op == "list":
        runs = sorted(RUNS.values(), key=lambda r: -r["t0"])[:20]
        return {"workflows": [{**{k: v for k, v in w.items() if k != "sched_auth"}, "next": NEXT.get(w["id"], (0, None))[1] if (w.get("schedule") or {}).get("on") else None,
                                                                              "missed": MISSED.get(w["id"])} for w in lst],
                "runs": [{k: v for k, v in r.items() if k != "steps"} for r in runs]}
    if op == "save":
        name = str(d.get("name") or "").strip()[:80]
        if not name:
            raise RemoteError("give the workflow a name")
        steps = [clean_step(s) for s in (d.get("steps") or [])][:50]
        if not steps:
            raise RemoteError("add at least one step")
        wid = d.get("id") or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] + "-" + secrets.token_hex(2)
        wf = {"id": wid, "name": name, "note": str(d.get("note") or "")[:300], "steps": steps, "stop_on_error": d.get("stop_on_error", True) is not False,
              "schedule": clean_schedule(d.get("schedule"))}
        if wf["schedule"]["on"]:                        # asked now, the answer is kept for the scheduled runs
            checks(d, wf, f"schedule workflow {name}")
            wf["sched_auth"] = {"confirm_server": d.get("confirm_server") or "", "danger_ok": bool(d.get("danger_ok"))}
        with _LOCK:
            lst = [w for w in load() if w["id"] != wid] + [wf]
            save(lst)
        NEXT.pop(wid, None)
        tick()                                          # computes the next run time right away
        return {"workflow": {k: v for k, v in wf.items() if k != "sched_auth"}}
    if op == "delete":
        save([w for w in lst if w["id"] != d.get("id")])
        return {}
    if op == "run":
        wf = next((w for w in lst if w["id"] == d.get("id")), None)
        if not wf:
            raise RemoteError("workflow not found")
        if running(wf["id"]):
            raise RemoteError("this workflow is already running")
        checks(d, wf, f"run workflow {wf['name']}")
        d["workflow"] = wf["name"]                      # so the activity history names it
        auth = {"confirm_server": d.get("confirm_server") or "", "danger_ok": bool(d.get("danger_ok"))}
        return {"run": start_run(wf, auth)}
    if op == "status":
        r = RUNS.get(d.get("run"))
        if not r:
            raise RemoteError("run not found (Kubeock was restarted?)")
        return {"run": r}
    if op == "stop":
        r = RUNS.get(d.get("run"))
        if r and r["status"] == "running":
            r["stop"], r["stopped_by"] = True, "user"
        return {}
    raise RemoteError("bad op")


ROUTES = {"/api/workflow": r_workflow}
