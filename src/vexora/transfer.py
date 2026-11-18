"""Copy a file or folder from one server to another, streamed through this computer (tar | tar)."""
import base64, time, difflib, hashlib, hmac, json, os, re, secrets, select, shlex, signal, struct, subprocess, threading, webbrowser  # noqa: F401
import socket  # noqa: F401
import urllib.parse  # noqa: F401
from urllib.parse import urlparse, parse_qs  # noqa: F401
from concurrent.futures import ThreadPoolExecutor  # noqa: F401
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler  # noqa: F401
from .core import (NeedSudo, PRELUDE, RemoteError, SUDO_PW, _sudo_pre, get_c, guard, need_docker_root, q, servers, srun,
    ssh_argv)
from .files import _clean_path, _cpath, _rpath, _sudo_locked


# ---- copy a file or folder from one server to another, streamed through this computer (tar | tar) ----
XFERS = {}        # job -> {"src","path","dst","dir","name","total","done","state","error","procs","cancel","t0"}


def _xfer_src_info(s, p):
    """kind, apparent size and readability of a path on the source server."""
    script = (f'P={_rpath(p)}; if [ ! -e "$P" ] && ! $S test -e "$P" 2>/dev/null; then echo "@@ERR no such file or folder"; exit 0; fi; '
              'cd / ; echo "@@PATH $(readlink -f "$P" 2>/dev/null || $S readlink -f "$P")"; '
              'if [ -d "$P" ] || $S test -d "$P" 2>/dev/null; then echo "@@KIND dir"; else echo "@@KIND file"; fi; '
              'if [ -r "$P" ] && { [ ! -d "$P" ] || [ -x "$P" ]; }; then F=; echo @@R; elif [ -n "$S" ]; then F=$S; echo @@RSUDO; else F=; echo @@RNO; fi; '
              'echo "@@SIZE $($F du -sb "$P" 2>/dev/null | cut -f1)"; '
              'command -v tar >/dev/null 2>&1 || echo @@NOTAR')
    rc, out, err = srun(s, script, timeout=60, lazy=True)
    kv = {}
    for line in out.decode("utf-8", "replace").splitlines():
        if line.startswith("@@ERR "):
            raise RemoteError(f"{s}: {p}: {line[6:]}")
        if line.startswith("@@") and " " in line:
            k, _, v = line[2:].partition(" "); kv[k] = v
        elif line.startswith("@@"):
            kv[line[2:]] = True
    if "PATH" not in kv:
        raise RemoteError(err.strip()[-300:] or f"{s}: could not check {p}")
    if "NOTAR" in kv:
        raise RemoteError(f"{s} has no tar command")
    if "RNO" in kv:
        if _sudo_locked(s):
            raise NeedSudo(s)
        raise RemoteError(f"{s}: you have no permission to read {kv['PATH']}, and no sudo there")
    return {"path": kv["PATH"], "kind": kv.get("KIND", "file"), "sudo": "RSUDO" in kv,
            "size": int(kv["SIZE"]) if (kv.get("SIZE") or "").isdigit() else None}


def _xfer_dst_info(s, d, name):
    script = (f'D={_rpath(d)}; if [ -d "$D" ] || $S test -d "$D" 2>/dev/null; then :; else echo "@@ERR folder does not exist"; exit 0; fi; '
              'cd / ; echo "@@PATH $(readlink -f "$D" 2>/dev/null || $S readlink -f "$D")"; '
              'if [ -w "$D" ] && [ -x "$D" ]; then echo @@W; elif [ -n "$S" ]; then echo @@WSUDO; else echo @@WNO; fi; '
              f'N={q(name)}; if [ -e "$D/$N" ] || $S test -e "$D/$N" 2>/dev/null; then '
              'if [ -d "$D/$N" ] || $S test -d "$D/$N" 2>/dev/null; then echo "@@EXISTS dir"; else echo "@@EXISTS file"; fi; fi; '
              'echo "@@FREE $(df -PB1 "$D" 2>/dev/null | awk "NR==2{print \\$4}")"; '
              'command -v tar >/dev/null 2>&1 || echo @@NOTAR')
    rc, out, err = srun(s, script, timeout=40, lazy=True)
    kv = {}
    for line in out.decode("utf-8", "replace").splitlines():
        if line.startswith("@@ERR "):
            raise RemoteError(f"{s}: {d}: {line[6:]}")
        if line.startswith("@@") and " " in line:
            k, _, v = line[2:].partition(" "); kv[k] = v
        elif line.startswith("@@"):
            kv[line[2:]] = True
    if "PATH" not in kv:
        raise RemoteError(err.strip()[-300:] or f"{s}: could not check {d}")
    if "NOTAR" in kv:
        raise RemoteError(f"{s} has no tar command")
    if "WNO" in kv:
        if _sudo_locked(s):
            raise NeedSudo(s)
        raise RemoteError(f"{s}: you have no permission to write in {kv['PATH']}, and no sudo there")
    return {"path": kv["PATH"], "sudo": "WSUDO" in kv, "exists": kv.get("EXISTS"),
            "free": int(kv["FREE"]) if (kv.get("FREE") or "").isdigit() else None}


def _xfer_args(d):
    src, dst = d.get("server"), d.get("dst")
    known = servers()
    if src not in known or dst not in known:
        raise RemoteError("unknown server")
    c = d.get("c") or None
    p = _cpath(d.get("path")) if c else _clean_path(d.get("path"))
    return src, p, dst, _clean_path(d.get("dir") or "~"), c


def r_xcheck(d):
    src, p, dst, ddir, c = _xfer_args(d)
    if c:                                   # out of a container: docker cp streams it as tar (works when stopped too)
        get_c({"server": src, "name": c})
        if need_docker_root(src) and _sudo_locked(src):
            raise NeedSudo(src)
        si = {"path": p.rstrip("/") or "/", "kind": "dir" if d.get("kind") == "dir" else "file",
              "sudo": need_docker_root(src), "size": d.get("size") if isinstance(d.get("size"), int) else None}
    else:
        si = _xfer_src_info(src, p)
    name = si["path"].rstrip("/").rsplit("/", 1)[-1]
    if not name:
        raise RemoteError("can't copy the whole / folder")
    di = _xfer_dst_info(dst, ddir, name)
    if not c and src == dst and (di["path"].rstrip("/") + "/").startswith(si["path"].rstrip("/") + "/"):
        raise RemoteError("the target folder is inside what you are copying")
    if not c and src == dst and di["path"].rstrip("/") == si["path"].rsplit("/", 1)[0]:
        raise RemoteError("that is the folder it is already in")
    return {"src": si, "dst": di, "name": name, "c": c}


def _xfer_run(job):
    j = XFERS[job]
    src, dst, sp, dd, name = j["src"], j["dst"], j["path"], j["dir"], j["name"]
    parent = sp.rsplit("/", 1)[0] or "/"
    spre, sin = _sudo_pre(src, lazy=True)
    dpre, din = _sudo_pre(dst, lazy=True)
    sscript = (f'cd {q(parent)} || exit 70; N={q(name)}; '
               'if [ -r "$N" ] && { [ ! -d "$N" ] || [ -x "$N" ]; }; then F=; else F=$S; fi; '
               'exec $F tar -cf - -- "$N"')
    if j.get("c"):
        sscript = ('if docker info </dev/null >/dev/null 2>&1; then DK=docker; else DK="$S docker"; fi; '
                   f'exec $DK cp {q(j["c"] + ":" + sp)} -')
    # root extracts with --no-same-owner, then hands the copy to the owner of the target folder
    dscript = (f'cd {q(dd)} || exit 70; N={q(name)}; '
               'if [ -w . ] && [ -x . ]; then F=; elif [ -n "$S" ]; then F=$S; else exit 77; fi; '
               '$F tar -xf - --no-same-owner || exit $?; '
               'if [ -n "$F" ]; then $F chown -R "$(stat -c %u:%g .)" -- "$N" 2>/dev/null; fi; echo @@DONE')
    ps = pd = None
    try:
        ps = subprocess.Popen(ssh_argv(src) + ["sh -c " + q(PRELUDE + spre + sscript)], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        pd = subprocess.Popen(ssh_argv(dst) + ["sh -c " + q(PRELUDE + dpre + dscript)], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        j["procs"] = [ps, pd]
        bufs = {}
        def drain(k, f):
            bufs[k] = f.read()
        th = [threading.Thread(target=drain, args=(k, f), daemon=True)
              for k, f in (("se", ps.stderr), ("do", pd.stdout), ("de", pd.stderr))]
        for t in th:
            t.start()
        if sin:
            ps.stdin.write(sin)
        ps.stdin.close()
        if din:
            pd.stdin.write(din)
        broken = False
        while True:
            chunk = ps.stdout.read1(262144) if hasattr(ps.stdout, "read1") else ps.stdout.read(262144)
            if not chunk or j["cancel"]:
                break
            try:
                pd.stdin.write(chunk)
            except (BrokenPipeError, OSError):
                broken = True
                break
            j["done"] += len(chunk)
        try:
            pd.stdin.close()
        except (BrokenPipeError, OSError):
            pass
        if j["cancel"] or broken:
            ps.kill()
        ps.wait(); pd.wait()
        for t in th:
            t.join(10)
        serr, dout, derr = (bufs.get(k, b"").decode("utf-8", "replace") for k in ("se", "do", "de"))
        for srv, o in ((src, serr), (dst, dout)):
            if "@@SUDOFAIL" in o:
                SUDO_PW.pop(srv, None)
        if j["cancel"]:
            j["state"], j["error"] = "cancelled", "cancelled - part of it may already be on " + dst
        elif ps.returncode != 0 or pd.returncode != 0 or "@@DONE" not in dout:
            why = ((serr.strip() if ps.returncode not in (0, None) else "") or derr.strip() or serr.strip()).splitlines()[-3:]
            if pd.returncode == 77:
                why = [f"no permission to write in {dd}"]
            j["state"] = "error"
            j["error"] = ("; ".join(why) or f"copy failed (exit {ps.returncode}/{pd.returncode})")[-400:]
            if ps.returncode not in (0, None) and pd.returncode == 0 and "@@DONE" in dout:
                j["error"] = "some files could not be read on " + src + ": " + j["error"]
        else:
            j["state"] = "done"
    except Exception as e:
        j["state"], j["error"] = "error", str(e)[-400:]
        for pr in (ps, pd):
            if pr and pr.poll() is None:
                pr.kill()
    j["procs"] = []
    j["t1"] = time.time()


def r_xfer(d):
    src, p, dst, ddir, c = _xfer_args(d)
    chk = r_xcheck(d)
    guard(d, dst, f"copy {chk['name']} into {chk['dst']['path']}")
    if chk["dst"]["exists"] and not d.get("overwrite"):
        raise RemoteError(f"{chk['name']} already exists in {chk['dst']['path']} on {dst}")
    if chk["dst"]["exists"] and chk["dst"]["exists"] != chk["src"]["kind"]:
        raise RemoteError(f"a {chk['dst']['exists']} named {chk['name']} is already there - it can't be replaced by a {chk['src']['kind']}")
    now = time.time()
    for k in [k for k, v in XFERS.items() if v.get("t1") and v["t1"] < now - 3600]:
        del XFERS[k]
    job = secrets.token_urlsafe(12)
    XFERS[job] = {"src": src, "c": c, "path": chk["src"]["path"], "dst": dst, "dir": chk["dst"]["path"], "name": chk["name"],
                  "total": chk["src"]["size"], "done": 0, "state": "running", "error": "", "procs": [], "cancel": False, "t0": now}
    threading.Thread(target=_xfer_run, args=(job,), daemon=True).start()
    return {"job": job, "name": chk["name"], "to": chk["dst"]["path"]}


def r_xfer_status(d):
    j = XFERS.get(str(d.get("job") or "")[:64])
    if not j:
        raise RemoteError("unknown copy job")
    if d.get("cancel") and j["state"] == "running":
        j["cancel"] = True
        for pr in j["procs"]:
            try:
                pr.kill()
            except Exception:
                pass
    return {k: j.get(k) for k in ("src", "c", "dst", "path", "dir", "name", "total", "done", "state", "error", "t0", "t1")}
