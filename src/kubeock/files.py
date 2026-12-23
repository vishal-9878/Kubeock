"""Files on a server or in a container: browse, read / edit / save, upload, permissions, download."""
import base64, time, difflib, hashlib, hmac, json, os, re, secrets, select, shlex, signal, struct, subprocess, threading, webbrowser  # noqa: F401
import socket  # noqa: F401
import urllib.parse  # noqa: F401
from urllib.parse import urlparse, parse_qs  # noqa: F401
from concurrent.futures import ThreadPoolExecutor  # noqa: F401
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler  # noqa: F401
from .core import (CONTAINERS, FORMAT, INFO, NeedSudo, PRELUDE, RemoteError, SUDO_PW, _sudo_pre, danger_check, dk, drun,
    get_c, guard, need_docker_root, probe, q, run, srun, ssh_argv, text)
from .docker import out_of


# ---------------- file browser / download ----------------
def _clean_path(p):
    p = (p or "").strip() or "~"
    if "\0" in p or "\n" in p or len(p) > 1024:
        raise RemoteError("bad path")
    return p


def _rpath(p):
    """shell expression for a remote path; ~ expands to the login user's home"""
    if p == "~" or p.startswith("~/"):
        return '"$HOME"' + (q(p[1:]) if len(p) > 1 else "")
    return q(p)


def r_ls(d):
    s, p = d["server"], _clean_path(d.get("path"))
    P = _rpath(p)
    script = (f'P={P}; if [ ! -e "$P" ] && ! $S test -e "$P" 2>/dev/null; then echo "@@ERR no such file or folder"; exit 0; fi; '
              'if [ -d "$P" ] || $S test -d "$P" 2>/dev/null; then K=dir; else K=file; fi; '
              'cd / ; R=$(readlink -f "$P" 2>/dev/null || $S readlink -f "$P"); echo "@@PATH $R"; echo "@@KIND $K"; '
              'if [ "$K" = dir ]; then if [ -r "$P" ] && [ -x "$P" ]; then F=; else F=$S; echo @@SUDO; fi; '
              '$F find "$P" -mindepth 1 -maxdepth 1 -printf "%y\\t%s\\t%T@\\t%u\\t%g\\t%m\\t%f\\n" 2>/dev/null | head -2000; '
              'else if [ -r "$P" ]; then :; else echo @@SUDO; fi; $S stat --printf "f\\t%s\\t%Y\\t%U\\t%G\\t%a\\t%n\\n" "$P" 2>/dev/null || stat --printf "f\\t%s\\t%Y\\t%U\\t%G\\t%a\\t%n\\n" "$P"; fi')
    rc, out, err = srun(s, script, timeout=40, lazy=True)       # try without sudo first
    if b"@@SUDO" in out and _sudo_locked(s):
        raise NeedSudo(s)                                          # this folder/file needs sudo: ask, then the UI retries
    res = {"path": p, "kind": "dir", "items": [], "sudo": False}
    for line in out.decode("utf-8", "replace").splitlines():
        if line.startswith("@@ERR "):
            raise RemoteError(f"{p}: {line[6:]}")
        if line.startswith("@@PATH "):
            res["path"] = line[7:] or p
        elif line.startswith("@@KIND "):
            res["kind"] = line[7:]
        elif line == "@@SUDO":
            res["sudo"] = True
        else:
            f = line.split("\t", 6)
            if len(f) == 7:
                try:
                    res["items"].append({"type": {"d": "dir", "l": "link"}.get(f[0], "file"), "size": int(f[1]),
                                         "mtime": int(float(f[2])), "owner": f[3], "group": f[4], "mode": f[5],
                                         "name": f[6].split("/")[-1]})
                except ValueError:
                    pass
    res["items"].sort(key=lambda x: (x["type"] != "dir", x["name"].lower()))
    return res

# ---- edit a text file on the server ----
EDIT_MAX = 5 * 1024 * 1024


def r_fread(d):
    s, p = d["server"], _clean_path(d.get("path"))
    script = ('P=' + _rpath(p) + '; '
              'if [ ! -e "$P" ] && ! $S test -e "$P" 2>/dev/null; then echo "@@ERR no such file"; exit 0; fi; '
              'if [ -d "$P" ] || $S test -d "$P" 2>/dev/null; then echo "@@ERR this is a folder"; exit 0; fi; '
              'if [ -r "$P" ]; then F=; elif [ -n "$S" ] && $S test -r "$P"; then F=$S; echo @@SUDO; '
              'else echo "@@ERR you have no permission to read this file"; exit 0; fi; '
              'echo "@@PATH $(readlink -f "$P" 2>/dev/null || echo "$P")"; '
              'echo "@@SIZE $($F stat -c %s "$P")"; '
              'if [ -w "$P" ]; then echo @@W; elif [ -n "$S" ]; then echo @@WSUDO; else echo "@@W?"; fi; '
              f'[ "$($F stat -c %s "$P")" -le {EDIT_MAX} ] || exit 0; '
              'echo @@DATA; $F base64 -w0 "$P"; echo')
    rc, out, err = srun(s, script, timeout=60, lazy=True)       # try without sudo first
    if b"@@ERR you have no permission" in out and _sudo_locked(s):
        raise NeedSudo(s)                                          # ask for the password, then the UI retries
    res, data = {"path": p, "sudo": False, "writable": "no", "size": 0}, None
    for line in out.decode("utf-8", "replace").splitlines():
        if data is not None:
            data += line
        elif line.startswith("@@ERR "):
            raise RemoteError(f"{p}: {line[6:]}")
        elif line.startswith("@@PATH "):
            res["path"] = line[7:]
        elif line.startswith("@@SIZE "):
            res["size"] = int(line[7:] or 0)
        elif line == "@@SUDO":
            res["sudo"] = True
        elif line == "@@W":
            res["writable"] = "yes"
        elif line == "@@WSUDO":
            res["writable"] = "sudo"
        elif line == "@@W?" and _sudo_locked(s):
            res["writable"] = "sudo"                               # sudo not unlocked yet; saving will ask for it
        elif line == "@@DATA":
            data = ""
    if res["size"] > EDIT_MAX:
        raise RemoteError(f"this file is {res['size'] / 1048576:.1f} MB; editing works up to {EDIT_MAX // 1048576} MB. Download it instead.")
    if data is None:
        raise RemoteError((err.strip() or "could not read the file")[-300:])
    raw = base64.b64decode(data)
    if b"\0" in raw[:65536]:
        raise RemoteError("this looks like a binary file, so it can't be edited here. Download it instead.")
    try:
        res["content"] = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise RemoteError("this file is not UTF-8 text, so it can't be edited here. Download it instead.")
    res["sha"] = hashlib.sha256(raw).hexdigest()
    return res


def _sudo_locked(server):
    """sudo needs a password here and it hasn't been entered yet."""
    return INFO.get(server, {}).get("sudo") == "pass" and server not in SUDO_PW


def r_fdiff(d):
    a, b, name = d.get("orig", ""), d.get("content", ""), d.get("name", "file")
    return {"diff": "".join(difflib.unified_diff(a.splitlines(True), b.splitlines(True), f"{name} (on server)", f"{name} (edited)"))}


def r_fwrite(d):
    s, p, sha = d["server"], _clean_path(d.get("path")), d.get("sha") or ""
    data = (d.get("content") or "").encode("utf-8")
    if len(data) > EDIT_MAX:
        raise RemoteError("too large to save from the editor")
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise RemoteError("missing file version - reopen the file")
    guard(d, s, f"save {p}")
    script = ('P=' + _rpath(p) + '; B=' + ("1" if d.get("backup", True) else "0") + '; '
              'T=$(mktemp "${TMPDIR:-/tmp}/kubeock.XXXXXX") || exit 70; cat > "$T"; '
              'D=$(dirname "$P"); '
              'if [ -w "$P" ] && { [ "$B" = 0 ] || [ -w "$D" ]; }; then F=; elif [ -n "$S" ]; then F=$S; else rm -f "$T"; exit 77; fi; '
              'cur=$($F sha256sum "$P" | cut -d" " -f1); [ "$cur" = ' + q(sha) + ' ] || { rm -f "$T"; exit 75; }; '
              'if [ "$B" = 1 ]; then BK="$P.bak.$(date +%Y%m%d-%H%M%S)"; $F cp -p "$P" "$BK" || { rm -f "$T"; exit 74; }; echo "@@BAK $BK"; fi; '
              '$F tee "$P" < "$T" > /dev/null; rc=$?; rm -f "$T"; [ $rc = 0 ] || exit 73; '
              '[ -n "$F" ] && echo @@SUDO; echo "@@SHA $($F sha256sum "$P" | cut -d" " -f1)"')
    rc, out, err = srun(s, script, timeout=120, data=data, lazy=True)
    if rc == 77 and _sudo_locked(s):
        raise NeedSudo(s)
    msg = {75: "the file was changed on the server after you opened it. Reload it (copy your edits first) and try again.",
           77: "you have no permission to write this file, and no sudo on this server.",
           74: "could not create the backup copy, so nothing was saved.",
           73: "writing the file failed.", 70: "could not create a temporary file on the server."}
    if rc != 0:
        raise RemoteError(msg.get(rc, "") + (" " + err.strip()[-300:] if err.strip() else "") or f"save failed (exit {rc})")
    res = {"backup": None, "sha": None, "sudo": False}
    for line in out.decode("utf-8", "replace").splitlines():
        if line.startswith("@@BAK "):
            res["backup"] = line[6:]
        elif line.startswith("@@SHA "):
            res["sha"] = line[6:]
        elif line == "@@SUDO":
            res["sudo"] = True
    if res["sha"] != hashlib.sha256(data).hexdigest():
        raise RemoteError("saved, but the file on the server doesn't match what was sent - please reload and check it.")
    return res


def _compose_target(s, path):
    """The compose project a file belongs to: the running/stopped project that was started with it
    (same project name and all its -f files), else a new project in the file's folder."""
    rc, out, err = run(s, "readlink -f " + _rpath(path) + " 2>/dev/null || echo " + _rpath(path), timeout=20)
    ap = out.decode("utf-8", "replace").strip() or path
    rc, out, err = drun(s, f"$D ps -a --format {q(FORMAT)}", timeout=60)
    if rc == 0:
        names = {}
        for line in out.decode("utf-8", "replace").splitlines():
            f = line.split("\t")
            if len(f) >= 7 and f[3] and ap in f[6].split(","):
                names.setdefault((f[3], f[5], f[6]), []).append(f[0])
        if names:
            (proj, wd, files), cs = next(iter(names.items()))
            return {"path": ap, "project": proj, "workdir": wd or os.path.dirname(ap), "files": files.split(","), "containers": sorted(cs)}
    return {"path": ap, "project": None, "workdir": os.path.dirname(ap) or "/", "files": [ap], "containers": []}


def r_fcompose(d):
    s, op = d["server"], d.get("op")
    t = _compose_target(s, _clean_path(d.get("path")))
    pre = (f"cd {q(t['workdir'])} 2>/dev/null; $C --project-directory {q(t['workdir'])} " + (f"-p {q(t['project'])} " if t["project"] else "")
           + " ".join("-f " + q(f) for f in t["files"]))
    shown = pre.replace("$C", "docker compose")
    if op == "info":
        return {**t, "cmd": shown}
    if op == "check" and d.get("content") is not None:          # the editor's unsaved text, checked with the project's other files
        c = str(d["content"])
        if len(c) > 300000:
            raise RemoteError("the file is too big to check (300 KB)")
        files = ["-" if x == t["path"] else x for x in t["files"]]
        if "-" not in files:
            files = ["-"]
        pre2 = (f"$C --project-directory {q(t['workdir'])} " + (f"-p {q(t['project'])} " if t["project"] else "") + " ".join("-f " + q(x) for x in files))
        b64 = base64.b64encode(c.encode()).decode()
        rc, out, err = drun(s, f"cd {q(t['workdir'])} 2>/dev/null; printf %s {b64} | base64 -d | {pre2} config -q 2>&1", timeout=120)
        return {**t, "cmd": shown, "valid": rc == 0, "output": (text(out) + err).strip()}
    if op == "check":
        rc, out, err = drun(s, pre + " config -q 2>&1", timeout=120)
        return {**t, "cmd": shown, "valid": rc == 0, "output": (text(out) + err).strip()}
    if op not in ("up", "pull"):
        raise RemoteError("bad compose command")
    guard(d, s, f"docker compose {'pull + ' if op == 'pull' else ''}up -d ({t['project'] or t['workdir']})")
    cmd = f"{pre} config -q 2>&1 && " + (f"{pre} pull 2>&1 && " if op == "pull" else "") + f"{pre} up -d 2>&1; r=$?; {pre} ps 2>&1; exit $r"
    return {**t, "cmd": shown, **out_of(*drun(s, cmd, timeout=900))}


# ---- upload files from this computer into a folder on the server ----
UPLOADS = {}      # ticket -> {"server", "dir", "exp"}: issued by /api/upcheck after the permission + protection checks


def _upname(n):
    n = str(n or "")
    if n in ("", ".", "..") or "/" in n or "\0" in n or "\n" in n or len(n.encode()) > 255:
        raise RemoteError(f"bad file name: {n[:60]!r}")
    return n


def _relpath(r):
    parts = str(r or "").split("/")
    return "/".join(_upname(x) for x in parts)


def r_upcheck(d):
    s, p = d["server"], _clean_path(d.get("dir"))
    names = [_upname(n) for n in (d.get("names") or [])][:500]
    mk = [_relpath(x) for x in (d.get("mkdirs") or [])][:5000]
    if not names and not mk:
        raise RemoteError("no files")
    guard(d, s, f"upload {len(names)} file{'s' if len(names) > 1 else ''} to {p}" if not mk else f"upload a folder to {p}")
    if mk:                         # folder upload: make the sub-folders first (owned like the target folder when sudo is used)
        script = (f'D={_rpath(p)}; [ -d "$D" ] || $S test -d "$D" 2>/dev/null || {{ echo "@@ERR not a folder"; exit 0; }}; '
                  'if [ -w "$D" ] && [ -x "$D" ]; then F=; elif [ -n "$S" ]; then F=$S; else echo @@WNO; exit 0; fi; '
                  'O=$($F stat -c %U:%G "$D"); while IFS= read -r N; do $F mkdir -p -- "$D/$N" || echo "@@BAD $N"; '
                  '[ -n "$F" ] && $F chown "$O" -- "$D/$N"; done; echo @@OK')
        rc, out, err = srun(s, script, timeout=120, lazy=True, data=("\n".join(mk) + "\n").encode())
        t = out.decode("utf-8", "replace")
        if "@@WNO" in t:
            if _sudo_locked(s):
                raise NeedSudo(s)
            raise RemoteError(f"you have no permission to write in {p}, and no sudo on this server")
        if "@@ERR" in t:
            raise RemoteError(f"{p}: not a folder")
        bad = [l[6:] for l in t.splitlines() if l.startswith("@@BAD ")]
        if bad or "@@OK" not in t:
            raise RemoteError("could not create: " + ", ".join(bad[:5]) if bad else (err.strip()[-300:] or "could not create the folders"))
        if not names:
            return {"made": len(mk)}
    script = (f'D={_rpath(p)}; if [ -d "$D" ] || $S test -d "$D" 2>/dev/null; then :; else echo "@@ERR not a folder"; exit 0; fi; '
              'cd / ; echo "@@PATH $(readlink -f "$D" 2>/dev/null || $S readlink -f "$D")"; '
              'if [ -w "$D" ] && [ -x "$D" ]; then echo @@W; elif [ -n "$S" ]; then echo @@WSUDO; else echo @@WNO; fi; '
              'while IFS= read -r N; do if [ -e "$D/$N" ] || $S test -e "$D/$N" 2>/dev/null; then '
              'if [ -d "$D/$N" ] || $S test -d "$D/$N" 2>/dev/null; then echo "@@DIR $N"; else echo "@@EX $N"; fi; fi; done')
    rc, out, err = srun(s, script, timeout=40, lazy=True, data=("\n".join(names) + "\n").encode())
    res = {"path": p, "exists": [], "dirs": [], "sudo": False}
    w = None
    for line in out.decode("utf-8", "replace").splitlines():
        if line.startswith("@@ERR "):
            raise RemoteError(f"{p}: {line[6:]}")
        if line.startswith("@@PATH "):
            res["path"] = line[7:] or p
        elif line in ("@@W", "@@WSUDO", "@@WNO"):
            w = line
        elif line.startswith("@@EX "):
            res["exists"].append(line[5:])
        elif line.startswith("@@DIR "):
            res["dirs"].append(line[6:])
    if w is None:
        raise RemoteError(err.strip()[-300:] or f"could not check {p}")
    if w == "@@WNO":
        if _sudo_locked(s):
            raise NeedSudo(s)
        raise RemoteError(f"you have no permission to write in {res['path']}, and no sudo on this server")
    res["sudo"] = w == "@@WSUDO"
    now = time.time()
    for k in [k for k, v in UPLOADS.items() if v["exp"] < now]:
        del UPLOADS[k]
    res["ticket"] = secrets.token_urlsafe(18)
    UPLOADS[res["ticket"]] = {"server": s, "dir": res["path"], "exp": now + 3600}
    return res


def r_chmod(d):
    """Permissions / owner of a file or folder (optionally recursive). Uses sudo only when the plain command is refused."""
    s, p = d["server"], _clean_path(d.get("path"))
    mode, owner, group = str(d.get("mode") or ""), str(d.get("owner") or "").strip(), str(d.get("group") or "").strip()
    rec, web = bool(d.get("recursive")), bool(d.get("web"))
    if mode and not re.fullmatch(r"[0-7]{3,4}", mode):
        raise RemoteError("mode: 3 or 4 octal digits, e.g. 644 or 0755")
    for v in (owner, group):
        if v and not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.@ -]{0,63}\$?", v):      # also AD / domain names (user@domain, "domain users")
            raise RemoteError(f"bad user / group name: {v[:40]}")
    if not (mode or owner or group or web):
        raise RemoteError("nothing to change")
    R = "-R " if rec else ""
    desc = " ".join(x for x in [f"chmod {R}{mode}" if mode else "", f"chown {R}{owner}:{group}" if owner or group else "",
                               "folders 755 / files 644" if web else ""] if x) + f" {p}"
    danger_check(d, f"chmod {R}{mode or 755} {p}" if (mode or web) else f"chown {R}{owner} {p}")
    if rec and p.rstrip("/") in ("", "/bin", "/boot", "/etc", "/lib", "/lib64", "/proc", "/sbin", "/sys", "/usr", "/var", "/dev", "/run"):
        raise RemoteError(f"refusing a recursive change on {p}")
    guard(d, s, desc)
    P = _rpath(p)
    cmds = []
    if web:
        cmds.append(f'@ find {P} -type d -exec chmod 755 {{}} + && @ find {P} -type f -exec chmod 644 {{}} +')
    if mode:
        cmds.append(f"@ chmod {R}{mode} -- {P}")
    if owner or group:
        cmds.append(f"@ chown {R}{q(owner + (':' + group if group else ''))} -- {P}")
    plain, sudo = (" && ".join(cmds).replace("@ ", x) for x in ("", "$S "))
    script = (f'if E=$( {{ {plain}; }} 2>&1 ); then echo @@OK; elif [ -n "$S" ]; then {{ {sudo}; }} && echo @@OK; '
              'else printf "%s\\n" "$E" >&2; fi')
    rc, out, err = srun(s, script, timeout=300, lazy=True)
    if b"@@OK" not in out:
        if _sudo_locked(s) and ("not permitted" in err or "Permission denied" in err or not err.strip()):
            raise NeedSudo(s)
        raise RemoteError((err.strip()[-400:] or "change failed"))
    return {"done": desc}


def upload(handler, tk, name, overwrite, length):
    """Stream the request body into DIR/.NAME.kubeock-up.PID on the server (sudo only if the folder needs it),
    check size + sha256, then move it into place keeping the owner and mode of a replaced file."""
    s, D = tk["server"], tk["dir"]
    pre, stdin = _sudo_pre(s, lazy=True)
    script = (f'D={q(D)}; N={q(name)}; L={int(length)}; O={1 if overwrite else 0}; P="$D/$N"; T="$D/.$N.kubeock-up.$$"; '
              'if [ -w "$D" ] && [ -x "$D" ]; then F=; elif [ -n "$S" ]; then F=$S; else exit 77; fi; '
              'if [ -e "$P" ] || $F test -e "$P" 2>/dev/null; then [ "$O" = 1 ] || exit 76; '
              '{ [ -d "$P" ] || $F test -d "$P"; } && exit 78; fi; '
              '$F tee "$T" > /dev/null || { $F rm -f "$T"; exit 73; }; '
              '[ "$($F stat -c %s "$T")" = "$L" ] || { $F rm -f "$T"; exit 72; }; '
              'echo "@@SHA $($F sha256sum "$T" | cut -d" " -f1)"; [ -n "$F" ] && echo @@SUDO; echo "@@TMP $T"')
    proc = subprocess.Popen(ssh_argv(s) + ["sh -c " + q(PRELUDE + pre + script)], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    h, left, broken = hashlib.sha256(), length, False
    try:
        if stdin:
            proc.stdin.write(stdin)
        while left > 0:
            chunk = handler.rfile.read(min(262144, left))
            if not chunk:
                break
            left -= len(chunk)
            h.update(chunk)
            if not broken:
                try:
                    proc.stdin.write(chunk)
                except (BrokenPipeError, OSError):
                    broken = True          # remote stopped early (keep reading the body so the browser gets our answer)
    except (BrokenPipeError, OSError):
        pass
    try:
        proc.stdin.close()
    except (BrokenPipeError, OSError):
        pass
    out, err = proc.stdout.read(), proc.stderr.read()
    proc.wait()
    out, err = out.decode("utf-8", "replace"), err.decode("utf-8", "replace").strip()
    info = dict(l[2:].split(" ", 1) for l in out.splitlines() if l.startswith("@@") and " " in l)
    tmp = info.get("TMP", "")
    if "@@SUDOFAIL" in out:
        SUDO_PW.pop(s, None)
    msg = {77: "you have no permission to write in this folder.", 76: "a file with this name already exists.",
           78: "a folder with this name already exists.", 73: "writing the file on the server failed (disk full?).",
           72: "the upload was incomplete."}
    if left > 0:
        raise RemoteError("the upload was interrupted")
    if proc.returncode != 0 or not tmp:
        raise RemoteError(msg.get(proc.returncode, "") + (" " + err[-300:] if err else "") or f"upload failed (exit {proc.returncode})")
    sudo = "@@SUDO" in out
    finish = (f'T={q(tmp)}; P={q(D + "/" + name)}; F={"$S" if sudo else ""}; '
              'if [ -e "$P" ] || $F test -e "$P" 2>/dev/null; then $F chown --reference="$P" "$T" 2>/dev/null; $F chmod --reference="$P" "$T" 2>/dev/null; '
              'elif [ -n "$F" ]; then $F chown --reference="$(dirname "$P")" "$T" 2>/dev/null; $F chmod 644 "$T"; fi; '
              '$F mv -f "$T" "$P" || { $F rm -f "$T"; exit 71; }')
    abort = f'F={"$S" if sudo else ""}; $F rm -f {q(tmp)}'
    if info.get("SHA") != h.hexdigest():
        srun(s, abort, timeout=30, lazy=True)
        raise RemoteError("the file on the server did not match what was sent, so it was not saved. Try again.")
    try:
        rc, _, err = srun(s, finish, timeout=60, lazy=True)
    except Exception:
        rc, err = -1, ""
    if rc != 0:
        try:
            srun(s, abort, timeout=30, lazy=True)
        except Exception:
            pass
        raise RemoteError("could not move the file into place. " + err.strip()[-300:])
    return {"path": D.rstrip("/") + "/" + name, "size": length, "sudo": sudo}


# ---- files inside a container (docker exec for listing, docker cp for download) ----
CLS_SH = r"""P="$1"
if [ -d "$P" ]; then cd "$P" || exit 3; echo "@@PATH $(pwd)"; echo "@@KIND dir"
  if command -v stat >/dev/null 2>&1; then stat -c '%F/%s/%Y/%n' -- .* * 2>/dev/null | head -3000
  else ls -1Ap | head -3000 | sed 's|^|?/0/0/|'; fi
elif [ -e "$P" ]; then echo "@@PATH $P"; echo "@@KIND file"; stat -c '%F/%s/%Y/%n' -- "$P" 2>/dev/null || echo "regular file/0/0/$P"
else echo "@@ERR no such file or folder"; fi"""


def _cpath(p):
    p = _clean_path(p or "/")
    if p.startswith("~"):
        p = "/" + p[1:].lstrip("/")
    if not p.startswith("/"):
        p = "/" + p
    return p


def r_cls(d):
    c = get_c(d)
    p = _cpath(d.get("path"))
    res = {"path": p, "kind": "dir", "items": [], "stopped": not c["running"]}
    if not c["running"]:
        return res
    rc, out, err = dk(c["server"], f"$DK exec {q(c['name'])} sh -c {q(CLS_SH)} sh {q(p)} 2>&1", timeout=40)
    o = text(out)
    if rc != 0 and "@@KIND" not in o:
        raise RemoteError((o.strip() or err.strip() or f"exit {rc}")[-400:] +
                          ("" if "executable file not found" not in o else "  (this image has no shell - type a file path and use Download)"))
    return parse_cls(o, res)


def parse_cls(o, res):
    """Parse the output of CLS_SH into res {path, kind, items}."""
    p = res["path"]
    for line in o.splitlines():
        if line.startswith("@@ERR "):
            raise RemoteError(f"{p}: {line[6:]}")
        if line.startswith("@@PATH "):
            res["path"] = line[7:] or p
        elif line.startswith("@@KIND "):
            res["kind"] = line[7:]
        else:
            f = line.split("/", 3)
            if len(f) == 4:
                name = f[3].rstrip("/").split("/")[-1] if res["kind"] == "file" else f[3]
                typ = "dir" if f[0] == "directory" or name.endswith("/") else "link" if f[0] == "symbolic link" else "file"
                name = name.rstrip("/")
                if name in (".", "..", "", "*", ".*"):
                    continue
                try:
                    res["items"].append({"type": typ, "size": int(f[1]), "mtime": int(f[2]), "owner": "", "name": name})
                except ValueError:
                    pass
    res["items"].sort(key=lambda x: (x["type"] != "dir", x["name"].lower()))
    return res


def download_c(handler, server, cname, path, kind, inline=False):
    """Stream a file (or a folder as .tar) out of a container with docker cp - works for stopped containers too."""
    if (server, cname) not in CONTAINERS:
        return handler._send(404, "container not found - rescan", "text/plain")
    path = _cpath(path)
    root = need_docker_root(server)
    mode, stdin, pre = INFO.get(server, {}).get("sudo"), None, ""
    if root:
        if mode == "nopass":
            pre = 'S="sudo -n"; '
        elif mode == "pass" and server in SUDO_PW:
            pre = 'IFS= read -r PW; printf "%s\\n" "$PW" | sudo -S -p "" -v 2>/dev/null; unset PW; S="sudo -n"; '
            stdin = (SUDO_PW[server] + "\n").encode()
        else:
            return handler._send(403, "unlock sudo for this server first", "text/plain")
    cp = f'$S docker cp {q(cname + ":" + path)} -'
    body = pre + (f"exec {cp}" if kind == "dir" else f"{cp} | tar -xOf -")
    proc = subprocess.Popen(ssh_argv(server) + ["sh -c " + q(body)],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if stdin:
        proc.stdin.write(stdin)
    proc.stdin.close()
    first = proc.stdout.read(65536)
    if not first:
        err = proc.stderr.read().decode("utf-8", "replace").strip()
        proc.wait()
        if proc.returncode != 0:
            err = "\n".join(l for l in err.splitlines() if not l.startswith("tar:"))
            return handler._send(404, f"could not read {path}: {err or 'not found'}", "text/plain; charset=utf-8")
    name = (os.path.basename(path.rstrip("/")) or "root") + (".tar" if kind == "dir" else "")
    handler.send_response(200)
    handler.send_header("Content-Type", "text/plain; charset=utf-8" if inline else "application/octet-stream")
    handler.send_header("Content-Disposition", ("inline" if inline else "attachment") + "; filename*=UTF-8''" + urllib.parse.quote(name))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    try:
        while first:
            handler.wfile.write(first)
            first = proc.stdout.read(65536)
    except (BrokenPipeError, ConnectionError):
        proc.kill()
    proc.wait()


def download(handler, server, path, inline=False):
    """Stream a remote file to the browser (sudo used automatically if the file isn't readable)."""
    if INFO.get(server, {}).get("sudo") is None:
        probe(server)
    mode, stdin = INFO.get(server, {}).get("sudo"), None
    if mode == "nopass":
        pre = 'S="sudo -n"; '
    elif mode == "pass" and server in SUDO_PW:
        pre = ('IFS= read -r PW; S="sudo -n"; ')
        stdin = (SUDO_PW[server] + "\n").encode()
    else:
        pre = 'S=; '
    P = _rpath(path)
    cat = (f'P={P}; if [ -r "$P" ]; then exec cat -- "$P"; fi; '
           + ('printf "%s\\n" "$PW" | sudo -S -p "" -v 2>/dev/null; unset PW; ' if stdin else '')
           + 'exec $S cat -- "$P"')
    proc = subprocess.Popen(ssh_argv(server) + ["sh -c " + q(pre + cat)], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if stdin:
        proc.stdin.write(stdin)
    proc.stdin.close()
    first = proc.stdout.read(65536)
    if not first:
        err = proc.stderr.read().decode("utf-8", "replace").strip()
        proc.wait()
        if proc.returncode != 0:
            return handler._send(404, f"could not read {path}: {err or 'error'}", "text/plain; charset=utf-8")
    name = os.path.basename(path.rstrip("/")) or "file"
    handler.send_response(200)
    handler.send_header("Content-Type", "text/plain; charset=utf-8" if inline else "application/octet-stream")
    handler.send_header("Content-Disposition", ("inline" if inline else "attachment") + "; filename*=UTF-8''" + urllib.parse.quote(name))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    try:
        while first:
            handler.wfile.write(first)
            first = proc.stdout.read(65536)
    except (BrokenPipeError, ConnectionError):
        proc.kill()
    proc.wait()


# ---- new file / folder, rename, delete (plain command first, sudo only if refused) ----
NO_TOUCH = {"", "/", "/bin", "/boot", "/dev", "/etc", "/home", "/lib", "/lib32", "/lib64", "/libx32", "/opt", "/proc", "/root", "/run",
            "/sbin", "/srv", "/sys", "/tmp", "/usr", "/var", "/var/lib", "/var/log", "/var/lib/docker", "/var/lib/mysql",
            "/var/lib/postgresql", "/var/lib/containerd", "/mnt", "/media", "/snap"}


def _fname(n):
    n = str(n or "").strip()
    if not n or n in (".", "..") or "/" in n or "\0" in n or "\n" in n or len(n) > 255:
        raise RemoteError("bad name (no / allowed)")
    return n


def r_fop(d):
    if d.get("name"):
        return _c_fop(d)
    s, op = d["server"], d.get("op")
    p = _clean_path(d.get("path")).rstrip("/") or "/"
    if p in ("~",) and op in ("rename", "delete"):
        raise RemoteError("refusing to change the home folder itself")
    P = _rpath(p)
    if op in ("mkdir", "touch"):
        n = _fname(d.get("new"))
        T = P + "/" + q(n)
        desc = f"{'new folder' if op == 'mkdir' else 'new file'} {p}/{n}"
        cmd = f'@ mkdir -- {T}' if op == "mkdir" else f'@ touch -- {T}'
        pre = f'if [ -e {T} ] || $S test -e {T} 2>/dev/null; then echo "@@ERR {n} is already there" >&2; exit 3; fi; '
    elif op == "rename":
        n = _fname(d.get("new"))
        T = '"$(dirname ' + P + ')"/' + q(n)
        desc = f"rename {p} to {n}"
        cmd = f'@ mv -n -- {P} {T}'
        pre = f'if [ -e {T} ] || $S test -e {T} 2>/dev/null; then echo "@@ERR {n} is already there" >&2; exit 3; fi; '
    elif op == "delete":
        desc = f"delete {p}"
        danger_check(d, f"rm -rf {p}")
        cmd = f'@ rm -rf -- {P}'
        # resolve on the server: never a system folder or the login home, whatever path / link points there
        pre = ('R=$(readlink -f ' + P + ' 2>/dev/null || $S readlink -f ' + P + '); '
               'case "$R" in ' + "|".join(q(x) for x in sorted(NO_TOUCH) if x) + '|"$HOME"|"") '
               'echo "@@ERR refusing to delete $R (system or home folder)" >&2; exit 3;; esac; ')
    else:
        raise RemoteError("unknown file operation")
    if op in ("rename", "delete") and p in NO_TOUCH:
        raise RemoteError(f"refusing to {op} {p} (system folder)")
    guard(d, s, desc)
    plain, sudo = cmd.replace("@ ", ""), cmd.replace("@ ", "$S ")
    script = (pre + f'if E=$( {{ {plain}; }} 2>&1 ); then echo @@OK; elif [ -n "$S" ]; then {{ {sudo}; }} && echo @@OK; '
              'else printf "%s\\n" "$E" >&2; fi')
    rc, out, err = srun(s, script, timeout=600 if op == "delete" else 60, lazy=True)
    m = re.search(r"@@ERR (.*)", err)
    if m:
        raise RemoteError(m[1])
    if b"@@OK" not in out:
        if _sudo_locked(s) and ("not permitted" in err or "Permission denied" in err or not err.strip()):
            raise NeedSudo(s)
        raise RemoteError(err.strip()[-400:] or f"{op} failed")
    return {"done": desc}


# ---- find files by name anywhere below a folder ----
def _name_pat(d):
    pat = str(d.get("q") or "").strip()
    if not pat or len(pat) > 100 or "\0" in pat or "\n" in pat:
        raise RemoteError("type a name to search for")
    return pat if any(c in pat for c in "*?[") else f"*{pat}*"


def r_fsearch(d):
    if d.get("name"):
        return _c_run(d, "find")
    s, p = d["server"], _clean_path(d.get("path"))
    pat = _name_pat(d)
    P = _rpath(p)
    script = (f'P={P}; if [ -r "$P" ] && [ -x "$P" ]; then F=; else F=$S; echo @@SUDO; fi; cd /; '
              f'{{ $F timeout 50 find "$P" -mindepth 1 -maxdepth 12 \\( -path /proc -o -path /sys -o -path /dev \\) -prune -o '
              f'-iname {q(pat)} -printf "%y\\t%s\\t%T@\\t%u\\t%g\\t%m\\t%p\\n" 2>/dev/null; echo "@@RC $?"; }} | head -502')
    rc, out, err = srun(s, script, timeout=70, lazy=True)
    if b"@@SUDO" in out and _sudo_locked(s):
        raise NeedSudo(s)
    items, slow = [], b"@@RC 124" in out
    for line in out.decode("utf-8", "replace").splitlines():
        f = line.split("\t", 6)
        if len(f) == 7:
            try:
                items.append({"type": {"d": "dir", "l": "link"}.get(f[0], "file"), "size": int(f[1]), "mtime": int(float(f[2])),
                              "owner": f[3], "group": f[4], "mode": f[5], "path": f[6], "name": f[6].rsplit("/", 1)[-1]})
            except ValueError:
                pass
    more = len(items) > 500
    return {"items": items[:500], "more": more, "slow": slow, "sudo": b"@@SUDO" in out}


# ---- follow a growing file (log): bytes after an offset ----
TAIL_MAX = 256 * 1024


def r_ftail(d):
    if d.get("name"):
        return _c_run(d, "tail")
    s, p = d["server"], _clean_path(d.get("path"))
    off = d.get("offset")
    P = _rpath(p)
    if off is None:     # first call: the last 64 KB
        body = f'Z=$($F stat -c %s "$P") || exit 3; echo "@@SIZE $Z"; echo @@DATA; $F tail -c 65536 "$P"'
    else:
        off = max(0, int(off))
        body = (f'Z=$($F stat -c %s "$P") || exit 3; echo "@@SIZE $Z"; echo @@DATA; '
                f'if [ "$Z" -lt {off} ]; then echo @@TRUNC; $F tail -c 65536 "$P"; '
                f'else $F tail -c +{off + 1} "$P" | head -c {TAIL_MAX}; fi')
    script = (f'P={P}; if [ -r "$P" ]; then F=; elif [ -n "$S" ]; then F=$S; else echo "@@ERR no permission to read this file"; exit 0; fi; '
              f'if [ -d "$P" ] || $F test -d "$P"; then echo "@@ERR this is a folder"; exit 0; fi; ' + body)
    rc, out, err = srun(s, script, timeout=40, lazy=True)
    if b"@@SIZE" not in out and b"@@ERR" not in out and _sudo_locked(s):
        raise NeedSudo(s)
    return tail_parse(out, off, err)


def tail_parse(out, off, err=""):
    head, _, data = out.partition(b"@@DATA\n")
    if data.endswith(b"@@END\n"):
        data = data[:-6]
    h = head.decode("utf-8", "replace")
    m = re.search(r"@@ERR (.*)", h)
    if m:
        raise RemoteError(m[1])
    z = re.search(r"@@SIZE (\d+)", h)
    if not z:
        raise RemoteError(str(err).strip()[-300:] or "could not read the file")
    reset = data.startswith(b"@@TRUNC\n")
    if reset:
        data = data[8:]
    size = int(z[1])
    first = off is None or reset
    start = size - len(data) if first else off
    return {"size": size, "next": start + len(data), "text": data.decode("utf-8", "replace"), "reset": reset, "first": first}


# ---- find text inside files below a folder (grep) ----
def _grep_pat(d):
    pat = str(d.get("q") or "")
    if not pat.strip() or len(pat) > 200 or "\0" in pat or "\n" in pat:
        raise RemoteError("type the text to search for")
    return pat


def r_fgrep(d):
    if d.get("name"):
        return _c_run(d, "grep")
    s, p = d["server"], _clean_path(d.get("path"))
    pat = _grep_pat(d)
    flags = "-rnIH -m 20 -Z " + ("-E " if d.get("regex") else "-F ") + ("" if d.get("case") else "-i ")
    skip = " ".join(f"--exclude-dir={x}" for x in (".git", "node_modules", "vendor", ".cache", "proc", "sys", "dev")) if not d.get("all") else ""
    P = _rpath(p)
    chk = f'echo x | grep -E -e {q(pat)} >/dev/null 2>&1; [ $? = 2 ] && {{ echo @@BADRE; exit 0; }}; ' if d.get("regex") else ""
    script = (chk + f'P={P}; if [ -r "$P" ] && [ -x "$P" ] || [ -f "$P" ] && [ -r "$P" ]; then F=; else F=$S; echo @@SUDO; fi; cd /; '
              f'{{ $F timeout 50 grep {flags}{skip} -e {q(pat)} -- "$P" 2>/dev/null | cut -c1-600; echo "@@RC $?"; }} | head -1002')
    rc, out, err = srun(s, script, timeout=70, lazy=True)
    if b"@@SUDO" in out and _sudo_locked(s):
        raise NeedSudo(s)
    if b"@@BADRE" in out:
        raise RemoteError("the pattern is not a valid regular expression")
    hits, files = [], set()
    for line in out.split(b"\n"):
        if b"\0" not in line:
            continue
        f, rest = line.split(b"\0", 1)
        n, _, t = rest.partition(b":")
        if not n.isdigit():
            continue
        f = f.decode("utf-8", "replace")
        files.add(f)
        hits.append({"path": f, "line": int(n), "text": t.decode("utf-8", "replace")[:500]})
    more = len(hits) > 1000
    return {"hits": hits[:1000], "files": len(files), "more": more, "slow": b"@@RC 124" in out, "sudo": b"@@SUDO" in out}



# ---- the same inside containers and pods: plain sh, works with busybox (no sudo, no GNU-only options) ----
FIND_SH = r"""P="$1"; Q="$2"; T=; timeout 5 true 2>/dev/null && T="timeout 50"
$T find "$P" -mindepth 1 -maxdepth 12 \( -path /proc -o -path /sys -o -path /dev \) -prune -o -iname "$Q" -print 2>/dev/null | head -501 |
while IFS= read -r f; do if [ -d "$f" ]; then printf 'd\t%s\n' "$f"; else printf 'f\t%s\n' "$f"; fi; done; echo @@END"""
GREP_SH = r"""P="$1"; Q="$2"; M="-$3"; I="$4"; T=; timeout 5 true 2>/dev/null && T="timeout 50"
if [ "$M" = -E ]; then echo x | grep -E -e "$Q" >/dev/null 2>&1; [ $? = 2 ] && { echo @@BADRE; exit 0; }; fi
X=; if [ "$5" != 1 ] && echo x | grep --exclude-dir=a x >/dev/null 2>&1; then
  X="--exclude-dir=.git --exclude-dir=node_modules --exclude-dir=vendor --exclude-dir=.cache --exclude-dir=proc --exclude-dir=sys --exclude-dir=dev"; fi
O=; echo x | grep -m 1 x >/dev/null 2>&1 && O="-m 20"; echo x | grep -I x >/dev/null 2>&1 && O="$O -I"
$T grep -rnH $M $I $O $X -e "$Q" -- "$P" 2>/dev/null | cut -c1-600 | head -1001; echo @@END"""
TAIL_SH = r"""P="$1"; O="$2"; [ -d "$P" ] && { echo "@@ERR this is a folder"; exit 0; }; [ -r "$P" ] || { echo "@@ERR cannot read this file"; exit 0; }
Z=$(wc -c < "$P" | tr -d ' '); echo "@@SIZE $Z"; echo @@DATA
if [ "$O" -lt 0 ]; then tail -c 65536 "$P"; elif [ "$Z" -lt "$O" ]; then echo @@TRUNC; tail -c 65536 "$P"; else tail -c +$((O+1)) "$P" | head -c 262144; fi; echo @@END"""
FOP_SH = r"""op="$1"; P="$2"; N="$3"
case "$op" in
 mkdir|touch) t="${P%/}/$N";;
 rename) t="${P%/*}/$N"; [ -n "${P%/*}" ] || t="/$N";;
esac
if [ "$op" != delete ] && [ -e "$t" ]; then echo "@@ERR $N is already there"; exit 0; fi
case "$op" in
 mkdir) E=$(mkdir -- "$t" 2>&1);; touch) E=$(touch -- "$t" 2>&1);; rename) E=$(mv -- "$P" "$t" 2>&1);; delete) E=$(rm -rf -- "$P" 2>&1);;
esac && echo @@OK || echo "@@ERR ${E:-failed}" """


def sh_args(kind, d):
    """(script, args) for one of find / grep / tail."""
    p = _cpath(d.get("path"))
    if kind == "find":
        return FIND_SH, [p, _name_pat(d)]
    if kind == "grep":
        return GREP_SH, [p, _grep_pat(d), "E" if d.get("regex") else "F", "" if d.get("case") else "-i", "1" if d.get("all") else "0"]
    off = d.get("offset")
    return TAIL_SH, [p, str(-1 if off is None else max(0, int(off)))]


def sh_parse(kind, out, d, err=""):
    if kind == "tail":
        off = d.get("offset")
        return tail_parse(out, None if off is None else max(0, int(off)), err)
    o = out.decode("utf-8", "replace")
    if "@@END" not in o and "@@BADRE" not in o:
        raise RemoteError((str(err).strip() or o.strip())[-400:] or "search failed")
    if "@@BADRE" in o:
        raise RemoteError("the pattern is not a valid regular expression")
    lines = [l for l in o.splitlines() if l and l != "@@END"]
    if kind == "find":
        items = []
        for l in lines:
            t, _, f = l.partition("\t")
            if f:
                items.append({"type": "dir" if t == "d" else "file", "path": f, "name": f.rsplit("/", 1)[-1], "size": None, "mtime": 0})
        return {"items": items[:500], "more": len(items) > 500, "slow": False, "sudo": False}
    hits, files = [], set()
    for l in lines:
        m = re.match(r"(.+?):(\d+):(.*)", l)
        if m:
            files.add(m[1])
            hits.append({"path": m[1], "line": int(m[2]), "text": m[3][:500]})
    return {"hits": hits[:1000], "files": len(files), "more": len(hits) > 1000, "slow": False, "sudo": False}


def _c_exec(c, script, args, timeout):
    if not c["running"]:
        raise RemoteError("this container is stopped")
    rc, out, err = dk(c["server"], f"$DK exec {q(c['name'])} sh -c {q(script)} sh " + " ".join(q(a) for a in args), timeout=timeout)
    if rc != 0 and b"@@" not in out:
        e = text(err).strip() or text(out).strip()
        raise RemoteError(("this container has no shell (sh)" if "executable file not found" in e else e[-400:]) or f"exit {rc}")
    return out, text(err)


def _c_run(d, kind):
    c = get_c(d)
    script, args = sh_args(kind, d)
    out, err = _c_exec(c, script, args, 70)
    return sh_parse(kind, out, d, err)


def _c_fop(d):
    c, op = get_c(d), d.get("op")
    p = _cpath(d.get("path")).rstrip("/") or "/"
    if op not in ("mkdir", "touch", "rename", "delete"):
        raise RemoteError("unknown file operation")
    n = _fname(d.get("new")) if op != "delete" else ""
    if op in ("rename", "delete") and p in NO_TOUCH:
        raise RemoteError(f"refusing to {op} {p} (system folder)")
    desc = {"mkdir": f"new folder {p}/{n}", "touch": f"new file {p}/{n}", "rename": f"rename {p} to {n}", "delete": f"delete {p}"}[op]
    guard(d, c["server"], f"{desc} in container {c['name']}")
    out, err = _c_exec(c, FOP_SH, [op, p, n], 600 if op == "delete" else 60)
    o = text(out)
    m = re.search(r"@@ERR (.*)", o)
    if m or "@@OK" not in o:
        raise RemoteError((m[1] if m else o.strip()[-300:]) or f"{op} failed")
    return {"done": desc}


# ---- git in the code editor (read-only: branch, changed files, diff of one file) ----
def r_fgit(d):
    s, p = d["server"], _clean_path(d.get("path"))
    P = _rpath(p)
    pre = (f'P={P}; command -v git >/dev/null || {{ echo @@NOGIT; exit 0; }}; cd "$P" 2>/dev/null || {{ echo @@NODIR; exit 0; }}; '
           'R=$(git rev-parse --show-toplevel 2>/dev/null) || { echo @@NOREPO; exit 0; }; echo "@@ROOT $R"; ')
    if d.get("op") == "diff":
        f = str(d.get("file") or "")
        if not f or "\0" in f or "\n" in f:
            raise RemoteError("which file?")
        script = pre + f'cd "$R" && {{ git diff HEAD --no-color -- {q(f)} 2>/dev/null; git ls-files --others --exclude-standard -- {q(f)} | head -1 | grep -q . && git diff --no-color --no-index /dev/null {q(f)}; }} | head -c 2000000'
    else:
        script = pre + 'cd "$R" && echo "@@BRANCH $(git rev-parse --abbrev-ref HEAD 2>/dev/null)" && git status --porcelain=v1 -uall 2>/dev/null | head -2000'
    rc, out, err = srun(s, script, timeout=60, lazy=True)
    o = out.decode("utf-8", "replace")
    for k, msg in (("@@NOGIT", "git is not installed on the server"), ("@@NODIR", f"{p}: no such folder"), ("@@NOREPO", "")):
        if o.startswith(k) or ("\n" + k) in o:
            if k == "@@NOREPO":
                return {"repo": False}
            raise RemoteError(msg)
    root = next((l[7:] for l in o.splitlines() if l.startswith("@@ROOT ")), p)
    if d.get("op") == "diff":
        return {"repo": True, "root": root, "diff": "\n".join(l for l in o.splitlines() if not l.startswith("@@ROOT "))}
    branch, files = "", []
    for l in o.splitlines():
        if l.startswith("@@BRANCH "):
            branch = l[9:]
        elif len(l) > 3 and not l.startswith("@@"):
            st, name = l[:2], l[3:]
            if " -> " in name:
                name = name.split(" -> ", 1)[1]
            files.append({"st": st.strip() or st, "path": name.strip('"')})
    return {"repo": True, "root": root, "branch": branch, "files": files}
