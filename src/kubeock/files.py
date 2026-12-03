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
