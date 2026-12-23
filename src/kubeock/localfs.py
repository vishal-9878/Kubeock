"""Two-pane file transfer: this computer <-> a server (like Termius / WinSCP SFTP).

The local side is limited to your home folder. Files and whole folders go as a tar stream over SSH (one pass,
permissions and dates kept), as your SSH user on the server (no sudo). Nothing is overwritten unless asked.
"""
import os
import re
import secrets
import subprocess
import threading
import time

from kubeock.core import HOME, IS_WIN, RemoteError, servers, ssh_argv, srun
from kubeock.files import _clean_path, _rpath

JOBS = {}
LOCK = threading.Lock()
NAME_RE = re.compile(r"[^/\0]{1,255}")


def _lpath(p):
    """A local path inside the home folder (symlinks resolved), or an error."""
    p = os.path.expanduser(str(p or "~").strip() or "~")
    if not os.path.isabs(p):
        p = os.path.join(HOME, p)
    real, home = os.path.realpath(p), os.path.realpath(HOME)
    if real != home and not real.startswith(home + os.sep):
        raise RemoteError("only folders inside your home folder can be used here")
    return real


def r_lls(d):
    p = _lpath(d.get("path"))
    if not os.path.isdir(p):
        raise RemoteError(f"{p}: not a folder")
    items = []
    try:
        names = os.listdir(p)
    except OSError as e:
        raise RemoteError(f"{p}: {e.strerror}")
    for n in names[:3000]:
        f = os.path.join(p, n)
        try:
            st = os.lstat(f)
        except OSError:
            continue
        t = "dir" if os.path.isdir(f) else "link" if os.path.islink(f) else "file"
        items.append({"name": n, "type": t, "size": st.st_size, "mtime": int(st.st_mtime)})
    items.sort(key=lambda x: (x["type"] != "dir", x["name"].lower()))
    return {"path": p, "home": os.path.realpath(HOME), "items": items}


def _size_local(p):
    if os.path.isfile(p):
        return os.path.getsize(p)
    tot = 0
    for root, _, files in os.walk(p):
        for f in files:
            try:
                tot += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return tot


def _pump(src, dst, job):
    while True:
        b = src.read(1 << 16)
        if not b:
            break
        dst.write(b)
        job["done"] += len(b)
        if job.get("cancel"):
            raise RemoteError("cancelled")
    dst.close()


def _run(job, a, b):
    """a | (count bytes) | b"""
    try:
        _pump(a.stdout, b.stdin, job)
        ra, rb = a.wait(), b.wait()
        err = (b.stderr.read() or b"").decode("utf-8", "replace").strip() or (a.stderr.read() or b"").decode("utf-8", "replace").strip()
        if ra or rb:
            raise RemoteError(err.splitlines()[-1] if err else f"tar failed ({ra}/{rb})")
        job["state"] = "done"
    except Exception as e:
        for p in (a, b):
            try:
                p.kill()
            except OSError:
                pass
        job["state"], job["error"] = "failed", str(e)
    job["t1"] = time.time()


def _start(kind, server, name, total, a_argv, b_argv):
    a = subprocess.Popen(a_argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    b = subprocess.Popen(b_argv, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    jid = secrets.token_hex(4)
    job = {"id": jid, "kind": kind, "server": server, "name": name, "total": total, "done": 0, "state": "running", "error": "", "t0": time.time()}
    with LOCK:
        JOBS[jid] = job
    threading.Thread(target=_run, args=(job, a, b), daemon=True).start()
    return job


def r_lxfer(d):
    op = d.get("op")
    if op == "status":
        with LOCK:
            return {"jobs": sorted(JOBS.values(), key=lambda j: -j["t0"])[:20]}
    if op == "cancel":
        j = JOBS.get(d.get("id"))
        if j:
            j["cancel"] = True
        return {}
    if IS_WIN:
        raise RemoteError("copying between this computer and a server needs Linux or macOS")
    server = d.get("server")
    if server not in servers():
        raise RemoteError("unknown server")
    over = bool(d.get("overwrite"))
    if op == "upload":                             # local file / folder -> remote folder
        src = _lpath(d.get("src"))
        if not os.path.exists(src):
            raise RemoteError("no such file or folder here")
        name, parent = os.path.basename(src), os.path.dirname(src)
        dest = _clean_path(d.get("dest"))
        P = _rpath(dest)
        rc, out, _ = srun(server, f'P={P}; cd "$P" 2>/dev/null || {{ echo @@NODIR; exit 0; }}; [ -w . ] || echo @@RO; [ -e {shq(name)} ] && echo @@EXISTS; true', timeout=30, lazy=True)
        if b"@@NODIR" in out:
            raise RemoteError(f"{server}: {dest} is not a folder")
        if b"@@RO" in out:
            raise RemoteError(f"{server}: no permission to write in {dest}")
        if b"@@EXISTS" in out and not over:
            return {"exists": True, "name": name}
        total = _size_local(src)
        return {"job": _start("upload", server, name, total, ["tar", "-C", parent, "-cf", "-", "--", name],
                              ssh_argv(server) + [f'P={P}; cd "$P" && tar -xf - --no-same-owner'])}
    if op == "download":                           # remote file / folder -> local folder
        rsrc = _clean_path(d.get("src"))
        name = rsrc.rstrip("/").rsplit("/", 1)[-1]
        if not NAME_RE.fullmatch(name) or name in (".", ".."):
            raise RemoteError("pick a file or folder")
        dest = _lpath(d.get("dest"))
        if not os.path.isdir(dest):
            raise RemoteError(f"{dest}: not a folder")
        if not os.access(dest, os.W_OK):
            raise RemoteError(f"no permission to write in {dest}")
        if os.path.lexists(os.path.join(dest, name)) and not over:
            return {"exists": True, "name": name}
        P = _rpath(rsrc)
        rc, out, _ = srun(server, f'P={P}; [ -r "$P" ] || {{ echo @@NOREAD; exit 0; }}; du -sb "$P" 2>/dev/null | cut -f1', timeout=60, lazy=True)
        if b"@@NOREAD" in out:
            raise RemoteError(f"{server}: cannot read {rsrc} as your SSH user")
        try:
            total = int(out.decode().strip().splitlines()[-1])
        except (ValueError, IndexError):
            total = 0
        return {"job": _start("download", server, name, total,
                              ssh_argv(server) + [f'P={P}; cd "$(dirname "$P")" && tar -cf - -- "$(basename "$P")"'],
                              ["tar", "-C", dest, "-xf", "-", "--no-same-owner"])}
    raise RemoteError("bad op")


def shq(s):
    return "'" + str(s).replace("'", "'\\''") + "'"


ROUTES = {"/api/lls": r_lls, "/api/lxfer": r_lxfer}
