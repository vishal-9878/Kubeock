"""Backup manager: database dumps (PostgreSQL / MySQL / MariaDB / MongoDB running in a Docker container), Docker
volumes and folders, written as .gz files to a folder on the same server, checked with gzip -t, with retention
(keep the newest N) and an optional schedule (same format as workflows). Restore puts a backup back - asked about
twice (and protected servers by name). Jobs in CONF/backups.json; runs in the background like workflows."""
import json
import os
import re
import secrets
import threading
import time

from kubeock import audit
from kubeock.core import CONF, NeedSudo, RemoteError, guard, q, servers, srun, text

BK_JSON = os.path.join(CONF, "backups.json")
RUNS = {}
NEXT = {}
_LOCK = threading.Lock()
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
ENGINES = ("postgres", "mysql", "mongo")
RCMARK = '; echo "@@DUMPRC $?" >&2'          # the dump's own exit code (a pipeline only reports its last command)
PIPEFAIL = "(set -o pipefail) 2>/dev/null && set -o pipefail\n"   # dash may not have it: never let `set` stop the script


def load():
    try:
        v = json.load(open(BK_JSON))
        return v if isinstance(v, list) else []
    except (OSError, ValueError):
        return []


def save(lst):
    os.makedirs(CONF, exist_ok=True)
    tmp = BK_JSON + ".tmp"
    with open(tmp, "w") as f:
        json.dump(lst, f, indent=2)
    os.replace(tmp, BK_JSON)


def clean(d, old=None):
    from kubeock.workflows import clean_schedule
    name = str(d.get("name") or "").strip()
    if not NAME_RE.fullmatch(name):
        raise RemoteError("name: letters, digits, . _ - (it becomes part of the file name)")
    if d.get("server") not in servers():
        raise RemoteError("choose a server")
    kind = d.get("kind")
    j = {"id": (old or {}).get("id") or secrets.token_hex(4), "name": name, "server": d["server"], "kind": kind,
         "dest": str(d.get("dest") or "/var/backups/kubeock").rstrip("/") or "/var/backups/kubeock",
         "keep": max(1, min(int(d.get("keep") or 7), 365)), "schedule": clean_schedule(d.get("schedule"))}
    if not re.fullmatch(r"/[A-Za-z0-9._/-]+", j["dest"]) or "/.." in j["dest"] or j["dest"] in ("/", "/etc", "/usr", "/bin", "/boot"):
        raise RemoteError("backup folder: an absolute path like /var/backups/kubeock")
    if kind == "db":
        if d.get("engine") not in ENGINES:
            raise RemoteError("choose PostgreSQL, MySQL / MariaDB or MongoDB")
        if not NAME_RE.fullmatch(str(d.get("container") or "")):
            raise RemoteError("choose the database container")
        db = str(d.get("db") or "").strip()
        if db and not re.fullmatch(r"[A-Za-z0-9_.$-]{1,64}", db):
            raise RemoteError("bad database name")
        user = str(d.get("user") or "").strip()
        if user and not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", user):
            raise RemoteError("bad user name")
        j.update(engine=d["engine"], container=d["container"], db=db, user=user)
    elif kind == "volume":
        if not NAME_RE.fullmatch(str(d.get("volume") or "")):
            raise RemoteError("choose the Docker volume")
        j["volume"] = d["volume"]
    elif kind == "files":
        p = str(d.get("path") or "").rstrip("/")
        if not re.fullmatch(r"/[^\n'\"`$\\]+", p) or "/.." in p or p in ("", "/"):
            raise RemoteError("folder: an absolute path like /srv/app/uploads")
        j["path"] = p
    else:
        raise RemoteError("choose what to back up")
    return j


def _dump_cmd(j):
    """shell command writing the gzip stream of the backup to stdout"""
    if j["kind"] == "db":
        C, db, u = q(j["container"]), j.get("db", ""), j.get("user", "")
        if j["engine"] == "postgres":
            inner = (f"pg_dump -U {q(u or 'postgres')} {q(db)}" if db else f"pg_dumpall -U {q(u or 'postgres')}") + RCMARK
            return f"$DK exec {C} sh -c {q(inner)} | gzip"
        if j["engine"] == "mysql":
            who = f"-u{q(u)} -p\"${{MYSQL_PASSWORD:-$MARIADB_PASSWORD}}\"" if u else "-uroot -p\"${MYSQL_ROOT_PASSWORD:-$MARIADB_ROOT_PASSWORD}\""
            tool = 'D=$(command -v mysqldump || command -v mariadb-dump); "$D"'
            inner = f"{tool} {who} --single-transaction --routines --triggers " + (q(db) if db else "--all-databases") + RCMARK
            return f"$DK exec {C} sh -c {q(inner)} | gzip"
        auth = '${MONGO_INITDB_ROOT_USERNAME:+-u "$MONGO_INITDB_ROOT_USERNAME" -p "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin}'
        inner = f"mongodump --archive --gzip {auth}" + (f" --db {q(db)}" if db else "") + RCMARK
        return f"$DK exec {C} sh -c {q(inner)}"
    if j["kind"] == "volume":
        return (f"MP=$($DK volume inspect -f '{{{{.Mountpoint}}}}' {q(j['volume'])}) && [ -n \"$MP\" ] && $S tar czf - -C \"$MP\" .")
    return f"$S tar czf - -C {q(os.path.dirname(j['path']) or '/')} {q(os.path.basename(j['path']))}"


def ext(j):
    if j["kind"] == "db":
        return ".archive.gz" if j["engine"] == "mongo" else ".sql.gz"
    return ".tar.gz"


def run_backup(j, auth):
    """-> dict(ok, file, size, output)"""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    D, f = j["dest"], f"{j['dest']}/{j['name']}-{stamp}{ext(j)}"
    script = (PIPEFAIL + f"$S mkdir -p {q(D)} && $S chmod 700 {q(D)} || exit 3\n"
              f"( {_dump_cmd(j)}{RCMARK if j['kind'] != 'db' else ''} ) 2>/tmp/.vxbk.$$ | $S tee {q(f)} >/dev/null; RC=$?\n"
              f"cat /tmp/.vxbk.$$; grep -q '@@DUMPRC [1-9]' /tmp/.vxbk.$$ && RC=9; rm -f /tmp/.vxbk.$$\n"
              f"if [ $RC -ne 0 ]; then echo \"@@FAIL the dump failed (exit $RC)\"; $S rm -f {q(f)}; exit 4; fi\n"
              f"$S gzip -t {q(f)} 2>&1 || {{ echo '@@FAIL the backup file is not a valid gzip'; $S rm -f {q(f)}; exit 5; }}\n"
              f"echo \"@@SIZE $($S stat -c %s {q(f)})\"\n"
              # (the folder is root-only: let find, run with sudo, list it - a glob in our shell would see nothing)
              f"$S find {q(D)} -maxdepth 1 -type f -name {q(j['name'] + '-*' + ext(j))} -printf '%T@ %p\\n' 2>/dev/null | sort -rn | tail -n +{j['keep'] + 1} "
              f"| cut -d' ' -f2- | while IFS= read -r o; do $S rm -f \"$o\" && echo \"@@PRUNED $o\"; done\n")
    rc, out, err = srun(j["server"], script, timeout=3600)
    t = text(out)
    size = re.search(r"@@SIZE (\d+)", t)
    ok = rc == 0 and size is not None and int(size[1]) > 20
    pruned = re.findall(r"@@PRUNED (.+)", t)
    msg = "\n".join(l for l in (t + (err if isinstance(err, str) else "")).splitlines() if not l.startswith(("@@SIZE", "@@PRUNED", "@@DUMPRC 0"))).strip()
    if size and int(size[1]) <= 20 and rc == 0:
        msg = (msg + "\nthe dump is empty - check the database name / user").strip()
    return {"ok": ok, "file": f if ok else "", "size": int(size[1]) if size else 0, "pruned": pruned, "output": msg[-4000:]}


def list_files(j):
    rc, out, err = srun(j["server"], f"$S find {q(j['dest'])} -maxdepth 1 -type f -name {q(j['name'] + '-*' + ext(j))} -printf '%T@\\t%s\\t%p\\n' 2>/dev/null | sort -rn | head -200", timeout=30, lazy=True)
    res = []
    for l in text(out).splitlines():
        p = l.split("\t", 2)
        if len(p) == 3:
            res.append({"t": float(p[0]), "size": int(p[1]), "path": p[2]})
    return res


def _restore_cmd(j, f):
    F = q(f)
    if j["kind"] == "db":
        C, db, u = q(j["container"]), j.get("db", ""), j.get("user", "")
        if j["engine"] == "postgres":
            inner = f"psql -v ON_ERROR_STOP=1 -U {q(u or 'postgres')} " + (q(db) if db else "postgres")
            return f"$S gzip -dc {F} | $DK exec -i {C} sh -c {q(inner)}"
        if j["engine"] == "mysql":
            who = f"-u{q(u)} -p\"${{MYSQL_PASSWORD:-$MARIADB_PASSWORD}}\"" if u else "-uroot -p\"${MYSQL_ROOT_PASSWORD:-$MARIADB_ROOT_PASSWORD}\""
            inner = f'M=$(command -v mysql || command -v mariadb); "$M" {who} ' + (q(db) if db else "")
            return f"$S gzip -dc {F} | $DK exec -i {C} sh -c {q(inner)}"
        auth = '${MONGO_INITDB_ROOT_USERNAME:+-u "$MONGO_INITDB_ROOT_USERNAME" -p "$MONGO_INITDB_ROOT_PASSWORD" --authenticationDatabase admin}'
        return f"$S cat {F} | $DK exec -i {C} sh -c {q('mongorestore --archive --gzip --drop ' + auth)}"
    if j["kind"] == "volume":
        return f"MP=$($DK volume inspect -f '{{{{.Mountpoint}}}}' {q(j['volume'])}) && [ -n \"$MP\" ] && $S tar xzf {F} -C \"$MP\""
    return f"$S tar xzf {F} -C {q(os.path.dirname(j['path']) or '/')}"


def _bg(rid, j, auth, what):
    R = RUNS[rid]
    try:
        if what == "backup":
            r = run_backup(j, auth)
        else:
            rc, out, err = srun(j["server"], PIPEFAIL + f"{_restore_cmd(j, R['file'])} 2>&1", timeout=3600)
            r = {"ok": rc == 0, "output": (text(out) + (err if isinstance(err, str) else ""))[-4000:]}
    except NeedSudo:
        r = {"ok": False, "output": f"sudo password needed on {j['server']} - unlock it in Kubeock first"}
    except Exception as e:                                   # noqa: BLE001
        r = {"ok": False, "output": str(e)}
    R.update(r, status="ok" if r["ok"] else "failed", t1=time.time())
    j2 = next((x for x in load() if x["id"] == j["id"]), None)
    if j2 is not None and what == "backup":
        with _LOCK:
            lst = load()
            for x in lst:
                if x["id"] == j["id"]:
                    x["last"] = {"t": R["t0"], "ok": r["ok"], "size": r.get("size", 0), "trigger": R.get("trigger"), "error": "" if r["ok"] else r["output"][-300:]}
            save(lst)
    try:
        audit.write({"what": ("Backup" if what == "backup" else "Restore") + (" (scheduled)" if R.get("trigger") == "schedule" else ""),
                     "route": "backups", "status": R["status"], "server": j["server"], "name": j["name"],
                     "file": R.get("file") or r.get("file", "")})
    except OSError:
        pass


def start(j, auth, what="backup", file="", trigger="manual"):
    rid = secrets.token_hex(4)
    RUNS[rid] = {"id": rid, "job": j["id"], "name": j["name"], "what": what, "status": "running", "t0": time.time(), "file": file, "trigger": trigger}
    threading.Thread(target=_bg, args=(rid, j, auth, what), daemon=True).start()
    return rid


def tick(now=None):
    from kubeock.workflows import next_after
    now = now or time.time()
    for j in load():
        s = j.get("schedule") or {}
        if not s.get("on"):
            NEXT.pop(j["id"], None)
            continue
        sig = json.dumps(s, sort_keys=True)
        if NEXT.get(j["id"], (None,))[0] != sig:
            NEXT[j["id"]] = (sig, next_after(s, now))
            continue
        due = NEXT[j["id"]][1]
        if now < due:
            continue
        NEXT[j["id"]] = (sig, next_after(s, now))
        if now - due > 15 * 60 or any(r["job"] == j["id"] and r["status"] == "running" for r in RUNS.values()):
            continue
        try:
            guard(j.get("sched_auth") or {}, j["server"], f"backup {j['name']}")
        except Exception:                                    # noqa: BLE001 - protected since it was scheduled: skip
            continue
        start(j, j.get("sched_auth") or {}, trigger="schedule")


def _loop():
    while True:
        time.sleep(30)
        try:
            tick()
        except Exception:                                    # noqa: BLE001
            pass


def start_scheduler():
    threading.Thread(target=_loop, daemon=True, name="kubeock-backups").start()


def r_backups(d):
    op = d.get("op", "list")
    lst = load()
    if op == "list":
        return {"jobs": [{**{k: v for k, v in j.items() if k != "sched_auth"}, "next": NEXT.get(j["id"], (0, None))[1]} for j in lst],
                "runs": sorted(RUNS.values(), key=lambda r: -r["t0"])[:30]}
    if op == "detect":
        s = d.get("server")
        if s not in servers():
            raise RemoteError("unknown server")
        rc, out, err = srun(s, "$DK ps --format '{{.Names}}|{{.Image}}' 2>/dev/null; echo @@VOL; $DK volume ls -q 2>/dev/null", timeout=30, lazy=True)
        t = text(out)
        a, _, b = t.partition("@@VOL")
        dbs = []
        for l in a.splitlines():
            n, _, img = l.partition("|")
            eng = "postgres" if re.search(r"postgres|postgis|timescale", img) else "mysql" if re.search(r"mysql|mariadb|percona", img) else "mongo" if "mongo" in img else ""
            if eng:
                dbs.append({"container": n, "image": img, "engine": eng})
        return {"dbs": dbs, "containers": [l.split("|")[0] for l in a.splitlines() if "|" in l], "volumes": [v for v in b.split() if v]}
    if op == "save":
        old = next((j for j in lst if j["id"] == d.get("id")), None) if d.get("id") else None
        j = clean(d, old)
        guard(d, j["server"], f"set up backup {j['name']}")
        if j["schedule"]["on"]:
            j["sched_auth"] = {"confirm_server": d.get("confirm_server") or ""}
        if old and old.get("last"):
            j["last"] = old["last"]
        with _LOCK:
            lst = [x for x in load() if x["id"] != j["id"]] + [j]
            save(lst)
        NEXT.pop(j["id"], None)
        tick()
        return {"job": {k: v for k, v in j.items() if k != "sched_auth"}}
    if op == "delete":
        with _LOCK:
            save([x for x in load() if x["id"] != d.get("id")])
        return {}
    if op == "status":
        r = RUNS.get(d.get("run"))
        if not r:
            raise RemoteError("run not found")
        return {"run": r}
    j = next((x for x in lst if x["id"] == d.get("id")), None)
    if not j:
        raise RemoteError("backup job not found")
    if op == "files":
        return {"files": list_files(j)}
    if op == "run":
        guard(d, j["server"], f"back up {j['name']}")
        if any(r["job"] == j["id"] and r["status"] == "running" for r in RUNS.values()):
            raise RemoteError("this backup is already running")
        return {"run": start(j, {"confirm_server": d.get("confirm_server") or ""})}
    if op == "restore":
        f = str(d.get("file") or "")
        if not f.startswith(j["dest"] + "/" + j["name"] + "-") or "/.." in f or not f.endswith(ext(j)) or "\n" in f:
            raise RemoteError("choose one of this job's backup files")
        guard(d, j["server"], f"restore {j['name']} from a backup")
        if not d.get("danger_ok"):
            from kubeock.core import Danger
            raise Danger([f"restore overwrites the current {'database' if j['kind'] == 'db' else 'files'} with the backup"])
        return {"run": start(j, {}, "restore", f)}
    raise RemoteError("bad op")


ROUTES = {"/api/backups": r_backups}
