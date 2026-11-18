"""dynakube-ui - local web UI to manage Docker and PM2 on many servers over SSH.

Runs on YOUR machine only. Servers need nothing new (just ssh + docker).
Handles servers where docker / compose files need sudo (with or without password).
sudo passwords are kept only in this process's memory, never written to disk.

    dynakube-ui              -> opens DynaKube in its own window
    dynakube-ui --browser    -> use your web browser instead
    dynakube-ui --server     -> no window; open http://127.0.0.1:8765 yourself (or set DYNAKUBE_NO_BROWSER=1)
    DYNAKUBE_PORT=9000 dynakube-ui
Servers: ~/.config/dynakube/servers (one ssh host per line), else all Host entries of ~/.ssh/config.
"""
import base64, time, difflib, hashlib, hmac, json, os, re, secrets, select, shlex, signal, struct, subprocess, threading, webbrowser
IS_WIN = os.name == "nt"
if not IS_WIN:                     # web terminal needs a Unix pseudo-terminal
    import fcntl, pty, termios
import socket
import urllib.parse
from urllib.parse import urlparse, parse_qs
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

PORT = int(os.environ.get("DYNAKUBE_PORT", 8765))
HOME = os.path.expanduser("~")
CONF = os.environ.get("DYNAKUBE_CONF", f"{HOME}/.config/dynakube")
CACHE_DIR = os.path.join(os.environ.get("XDG_CACHE_HOME", f"{HOME}/.cache"), "dynakube")
os.makedirs(CACHE_DIR, exist_ok=True)
SSH = ["ssh", "-o", "ConnectTimeout=6", "-o", "ServerAliveInterval=15", "-o", "BatchMode=yes"]
if not IS_WIN:                     # Windows OpenSSH has no connection sharing
    SSH += ["-o", "ControlMaster=auto", "-o", f"ControlPath={CACHE_DIR}/cm-%C"]
PRELUDE = ('D=docker; if $D compose version >/dev/null 2>&1; then C="$D compose"; '
           'elif command -v docker-compose >/dev/null 2>&1; then C=docker-compose; else C="$D compose"; fi; ')
FORMAT = (r'{{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Label "com.docker.compose.project"}}\t'
          r'{{.Label "com.docker.compose.service"}}\t{{.Label "com.docker.compose.project.working_dir"}}\t'
          r'{{.Label "com.docker.compose.project.config_files"}}\t{{.Ports}}')
TOKEN = secrets.token_urlsafe(24)
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

SUDO_PW = {}      # server -> password (memory only)
INFO = {}         # server -> {"docker": bool, "sudo": nopass|pass|none, "state": str, "error": str}
CONTAINERS = {}   # (server, name) -> dict
LOCK = threading.Lock()


class NeedSudo(Exception): pass
class RemoteError(Exception): pass

class NoDocker(Exception):
    pass



def q(s): return shlex.quote(str(s))


SERVERS_JSON = os.path.join(CONF, "servers.json")   # servers added from the UI


def added_servers():
    try:
        return json.load(open(SERVERS_JSON))
    except (OSError, ValueError):
        return []


def save_added(lst):
    os.makedirs(CONF, exist_ok=True)
    tmp = SERVERS_JSON + ".tmp"
    with open(tmp, "w") as f:
        json.dump(lst, f, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, SERVERS_JSON)


PROTECT_JSON = os.path.join(CONF, "protected.json")   # servers that need the name typed before any change


def protected():
    try:
        return set(json.load(open(PROTECT_JSON)))
    except (OSError, ValueError, TypeError):
        return set()


def save_protected(names):
    os.makedirs(CONF, exist_ok=True)
    tmp = PROTECT_JSON + ".tmp"
    with open(tmp, "w") as f:
        json.dump(sorted(names), f, indent=2)
    os.replace(tmp, PROTECT_JSON)


WRITE_LOCK = threading.Lock()


def _write_json(path, data):
    """Atomic write; parallel requests (e.g. theme + accent clicked quickly) don't trip over one temp file."""
    with WRITE_LOCK:
        os.makedirs(CONF, exist_ok=True)
        tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
        with open(tmp, "w") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, path)


KEEP_JSON = os.path.join(CONF, "keep.json")   # servers whose SSH connection stays open all the time


def _load_keep():
    try:
        return {x for x in json.load(open(KEEP_JSON)) if isinstance(x, str)}
    except (OSError, ValueError, TypeError):
        return set()


KEEP = _load_keep()


def save_keep():
    _write_json(KEEP_JSON, sorted(KEEP))


SETTINGS_JSON = os.path.join(CONF, "settings.json")
THEMES = ("dark", "light", "system", "nord", "dracula", "tokyo", "catppuccin", "gruvbox", "solarized", "solarized-light")
ACCENTS = ("violet", "blue", "green", "orange", "pink", "teal", "theme")
SETTINGS_DEF = {"theme": "dark", "accent": "violet", "idle": 20, "homecheck": True}


def load_settings():
    st = dict(SETTINGS_DEF)
    try:
        v = json.load(open(SETTINGS_JSON))
        if v.get("theme") in THEMES:
            st["theme"] = v["theme"]
        if v.get("accent") in ACCENTS:
            st["accent"] = v["accent"]
        if isinstance(v.get("idle"), int) and 5 <= v["idle"] <= 3600:
            st["idle"] = v["idle"]
        if isinstance(v.get("homecheck"), bool):
            st["homecheck"] = v["homecheck"]
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return st


SETTINGS = load_settings()
IDLE_CLOSE = SETTINGS["idle"]


def r_settings(d):
    global IDLE_CLOSE
    new = d.get("set")
    if isinstance(new, dict):
        if "theme" in new and new["theme"] not in THEMES:
            raise RemoteError("unknown theme")
        if "accent" in new and new["accent"] not in ACCENTS:
            raise RemoteError("unknown accent colour")
        if "idle" in new:
            try:
                new["idle"] = int(new["idle"])
            except (TypeError, ValueError):
                raise RemoteError("idle time must be a number of seconds")
            if not 5 <= new["idle"] <= 3600:
                raise RemoteError("idle time must be 5 - 3600 seconds")
        if "homecheck" in new:
            new["homecheck"] = bool(new["homecheck"])
        SETTINGS.update({k: new[k] for k in ("theme", "accent", "idle", "homecheck") if k in new})
        IDLE_CLOSE = SETTINGS["idle"]
        _write_json(SETTINGS_JSON, SETTINGS)
    return {"settings": SETTINGS, "keep": sorted(KEEP), "conf": CONF,
            "version": getattr(__import__("dynakube"), "__version__", "")}


TAGS_JSON = os.path.join(CONF, "tags.json")       # server -> {"c": colour, "l": short label}
TAG_COLORS = ("red", "orange", "yellow", "green", "blue", "purple", "gray")


def _clean_tag(t):
    if not isinstance(t, dict):
        return None
    c = t.get("c") if t.get("c") in TAG_COLORS else ""
    l = re.sub(r"[^\w .:+#/-]", "", str(t.get("l") or ""), flags=re.UNICODE).strip()[:14]
    return {"c": c, "l": l} if c or l else None


def _load_tags():
    try:
        v = json.load(open(TAGS_JSON))
        return {k: t for k, t in ((k, _clean_tag(t)) for k, t in v.items()) if t and isinstance(k, str)}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


TAGS = _load_tags()


def save_tags():
    _write_json(TAGS_JSON, TAGS)


def r_tag(d):
    s = d.get("server")
    if s not in servers():
        raise RemoteError("unknown server")
    t = _clean_tag({"c": d.get("c"), "l": d.get("l")})
    if t:
        TAGS[s] = t
    else:
        TAGS.pop(s, None)
    save_tags()
    return {"tag": TAGS.get(s)}


def ssh_argv(server):
    """ssh + options + target. Kept servers hold one connection open all the time;
    the others connect when needed and close IDLE_CLOSE seconds after the last command."""
    if IS_WIN:
        return SSH + target(server)
    return SSH + ["-o", "ControlPersist=" + ("yes" if server in KEEP else str(IDLE_CLOSE))] + target(server)


def ssh_close(server):
    """Close the shared connection of a server now (running commands and terminals keep going)."""
    if IS_WIN:
        return
    try:
        subprocess.run(SSH + ["-O", "exit"] + target(server), capture_output=True, timeout=5)
    except Exception:
        pass


def _keeper():
    """Re-open the connection of kept servers when it drops (network change, server reboot...)."""
    retry = {}
    while True:
        now = time.time()
        for s in list(KEEP):
            if retry.get(s, 0) > now or s not in servers():
                continue
            try:
                ok = subprocess.run(SSH + ["-O", "check"] + target(s), capture_output=True, timeout=5).returncode == 0
                if not ok:
                    ok = subprocess.run(ssh_argv(s) + ["true"], capture_output=True, timeout=25).returncode == 0
            except Exception:
                ok = False
            retry[s] = now + (60 if ok else 300)
        time.sleep(30)


class Protected(Exception):
    def __init__(self, server, what):
        super().__init__(f"{server} is a protected server")
        self.server, self.what = server, what


class Danger(Exception):
    def __init__(self, reasons):
        super().__init__("dangerous command: " + "; ".join(reasons))
        self.reasons = reasons


# commands that can wipe a server, its data or its containers in one go: asked again with a typed confirmation
DANGER_SH = [
    (r"\brm\s+(-[a-zA-Z]*\s+)*-[a-zA-Z]*[rR][a-zA-Z]*\s+(-[a-zA-Z]+\s+)*(--no-preserve-root\s+)?(/|/\*|~|~/\*?|\$HOME/?\*?|\.\.?/?\*?|/(bin|boot|etc|home|lib\w*|opt|root|sbin|srv|usr|var)/?\*?)(\s|;|&|\||$)",
     "rm -r on /, home or a system folder"),
    (r"\b(mkfs(\.\w+)?|wipefs|fdisk|sfdisk|parted)\b", "formats or repartitions a disk"),
    (r"\bdd\b[^;|&]*\bof=/dev/(sd|nvme|xvd|vd|hd|mmcblk)", "dd onto a disk device"),
    (r">\s*/dev/(sd|nvme|xvd|vd|hd)[a-z0-9]*\b", "writes over a disk device"),
    (r"\bdocker\s+(system|volume|image|container|network|builder)\s+prune\b", "docker prune deletes containers / images / volumes"),
    (r"\bdocker\s+(rm|rmi)\b[^;|&]*\$\(\s*docker\b", "deletes all containers / images"),
    (r"\bdocker[\s-]+compose\b[^;|&]*\bdown\b[^;|&]*(-v\b|--volumes|--rmi)", "compose down with volumes / images"),
    (r"(?:^|[;&|(]|\bsudo|\bsystemctl)\s*(shutdown|poweroff|halt|reboot|init\s+[06])(?![\w./-])", "shuts down or reboots the server"),
    (r"\brm\s+(-[a-zA-Z]+\s+)*-[a-zA-Z]*[rR][a-zA-Z]*\s+(-[a-zA-Z]+\s+)*/var/lib/(docker|mysql|postgresql|mongodb|containerd)/?(\s|;|&|\||$)",
     "rm -r on a database / docker data folder"),
    (r"\bchmod\s+(-[a-zA-Z]*\s+)*-?[a-zA-Z]*R[a-zA-Z]*\s+\S+\s+/(\s|$)|\bchown\s+(-[a-zA-Z]*\s+)*-?[a-zA-Z]*R[a-zA-Z]*\s+\S+\s+/(\s|$)", "changes permissions of the whole disk"),
    (r":\(\)\s*\{\s*:\|:&\s*\};:", "fork bomb"),
    (r"\biptables\s+(-F|--flush)\b|\bufw\s+(disable|reset)\b", "removes firewall rules"),
    (r"\b(DROP|TRUNCATE)\s+(DATABASE|SCHEMA|TABLE)\b", "SQL: drops / empties a database or table"),
]
DANGER_SQL = [
    (r"^\s*(DROP)\s+(DATABASE|SCHEMA)\b", "drops a whole database"),
    (r"^\s*DROP\s+TABLE\b", "drops a table"),
    (r"^\s*TRUNCATE\b", "empties a table"),
    (r"^\s*(DELETE|UPDATE)\b(?![\s\S]*\bWHERE\b)", "DELETE / UPDATE without WHERE changes every row"),
    (r"^\s*ALTER\s+TABLE\b[\s\S]*\bDROP\b", "removes a column / index"),
    (r"^\s*(DROP\s+USER|REVOKE|GRANT)\b", "changes database users / permissions"),
]


DANGER_JSON = json.dumps({"sh": DANGER_SH, "sql": DANGER_SQL}).replace("</", "<\\/")


def danger_check(d, text, sql=False):
    """Raise Danger unless the user already confirmed (danger_ok) this exact text."""
    if d.get("danger_ok"):
        return
    found = []
    for pat, why in (DANGER_SQL if sql else DANGER_SH):
        if re.search(pat, text, re.I | re.M) and why not in found:
            found.append(why)
    if found:
        raise Danger(found)


def guard(d, server, what):
    """Protected servers: the UI must send the server name typed by the user (confirm_server) for any change."""
    if server in protected() and server not in (d.get("confirm_server") or "").split(","):
        raise Protected(server, what)


def servers():
    env = os.environ.get("DYNAKUBE_SERVERS")
    if env:
        return [s for s in re.split(r"[,\s]+", env) if s]
    out = []
    f = os.path.join(CONF, "servers")
    if os.path.exists(f) and os.path.getsize(f):
        out = [l.split()[0] for l in open(f) if l.strip() and not l.strip().startswith("#")]
    else:
        try:
            for l in open(f"{HOME}/.ssh/config"):
                p = l.split()
                if p and p[0].lower() == "host":
                    out += [h for h in p[1:] if not re.search(r"[*?!]", h) and h not in out]
        except OSError:
            pass
    for a in added_servers():
        if a["name"] not in out:
            out.append(a["name"])
    return out


JUMP_RE = re.compile(r"(?:([A-Za-z0-9._@\\-]+)@)?([A-Za-z0-9._-]+)(?::(\d{1,5}))?")


def _jump_opts(jump, depth=0):
    """ssh options to reach a server through a jump host (bastion). `jump` is a server added in DynaKube,
    a Host from ~/.ssh/config, or [user@]host[:port]. Always non-interactive (BatchMode), so a password
    typed for the target is never offered to the jump host."""
    if not jump:
        return []
    if depth > 3:
        raise RemoteError("jump host chain is too long (max 3)")
    a = next((x for x in added_servers() if x["name"] == jump), None)
    hop = target_for(a, depth + 1) if a else None
    if hop is None:
        m = JUMP_RE.fullmatch(jump)
        if not m:
            raise RemoteError(f"bad jump host: {jump}")
        hop = (["-l", m[1]] if m[1] else []) + (["-p", m[3]] if m[3] else []) + [m[2]]
    argv = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-W", "%h:%p"] + [x.replace("%", "%%") for x in hop]
    return ["-o", "ProxyCommand=" + (subprocess.list2cmdline(argv) if IS_WIN else shlex.join(argv))]


def target_for(a, depth=0):
    t = _jump_opts(a.get("jump"), depth) + ["-p", str(a.get("port") or 22), "-o", "StrictHostKeyChecking=accept-new"]
    if a.get("key"):
        t += ["-i", os.path.expanduser(a["key"]), "-o", "IdentitiesOnly=yes"]
    if a.get("user"):
        t += ["-l", a["user"]]
    return t + [a["host"]]


def target(server):
    for a in added_servers():
        if a["name"] == server:
            return target_for(a)
    return [server]


def host_of(server):
    for a in added_servers():
        if a["name"] == server:
            return (f'{a.get("user") or ""}@{a["host"]}' + ("" if int(a.get("port") or 22) == 22 else f':{a["port"]}')
                    + (f' via {a["jump"]}' if a.get("jump") else ""))
    try:
        kv = {}
        for l in subprocess.run(["ssh", "-G", server], capture_output=True, text=True, timeout=5).stdout.splitlines():
            k, _, v = l.partition(" ")
            kv.setdefault(k, v)
        port = kv.get("port", "22")
        return f'{kv.get("user", "")}@{kv.get("hostname", server)}' + ("" if port == "22" else f":{port}")
    except Exception:
        return server


def ssh(server, cmd, stdin=None, timeout=60):
    try:
        p = subprocess.run(ssh_argv(server) + [cmd], input=stdin, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RemoteError(f"{server}: timed out after {timeout}s")
    return p.returncode, p.stdout, p.stderr.decode("utf-8", "replace")


def _noshell(server, rc, err):
    if rc != 0 and re.search(r"not allowed to execute '\S*/(ba|da)?sh ", err):
        INFO.setdefault(server, {})["noshell"] = True
        raise RemoteError(f"{server}: sudo here does not allow running a shell (sudoers has !/bin/sh). "
                          "Put sudo inside the command instead, e.g.  sudo docker ps  /  sudo systemctl restart nginx")


def run(server, script, elevate=False, stdin=None, timeout=60):
    """Run a POSIX sh script on server; with elevate=True run it as root via sudo."""
    body = "sh -c " + q(PRELUDE + script)
    if not elevate:
        return ssh(server, body, stdin, timeout)
    mode = INFO.get(server, {}).get("sudo")
    if mode == "nopass":
        rc, out, err = ssh(server, "sudo -n " + body, stdin, timeout)
        _noshell(server, rc, err)
        return rc, out, err
    if mode == "pass":
        pw = SUDO_PW.get(server)
        if pw is None:
            raise NeedSudo(server)
        assert stdin is None, "stdin not supported with password sudo"
        rc, out, err = ssh(server, "sudo -k -S -p '' " + body, (pw + "\n").encode(), timeout)
        if rc != 0 and re.search(r"incorrect password|Sorry, try again|no password was provided", err):
            SUDO_PW.pop(server, None)
            raise NeedSudo(server)
        _noshell(server, rc, err)
        return rc, out, err
    raise RemoteError(f"{server}: permission denied, and your user has no sudo rights here. "
                      "Ask the admin to add you to the 'docker' group or give sudo access.")


def _sudo_pre(server, lazy=False):
    """Shell preamble that sets $S (a sudo prefix, or empty) plus the stdin bytes it needs (the password line)."""
    if INFO.get(server, {}).get("sudo") is None:
        probe(server)
    mode = INFO.get(server, {}).get("sudo")
    pw = SUDO_PW.get(server)
    if mode == "pass" and pw is None:
        if not lazy:
            raise NeedSudo(server)
        mode = None          # sudo not needed for this call; run without it
    if mode == "nopass":
        return 'S="sudo -n"; ', None
    if mode == "pass":
        return ('IFS= read -r P; printf "%s\\n" "$P" | sudo -S -p "" -v 2>/dev/null; unset P; '
                'if sudo -n true 2>/dev/null; then S="sudo -n"; else echo @@SUDOFAIL; S=; fi; '), (pw + "\n").encode()
    return 'S=; ', None


def srun(server, script, timeout=90, lazy=False, data=b""):
    """Run script as the normal user; inside it, $S is a sudo prefix for single commands and $DK is docker
    (with sudo if needed). Works on servers whose sudoers forbid shells (!/bin/sh) - only plain commands get sudo."""
    pre, stdin = _sudo_pre(server, lazy)
    pre += 'if docker info </dev/null >/dev/null 2>&1; then DK=docker; else DK="$S docker"; fi; '
    if data:
        stdin = (stdin or b"") + data
    rc, out, err = ssh(server, "sh -c " + q(PRELUDE + pre + script), stdin, timeout)
    if b"@@SUDOFAIL" in out:
        SUDO_PW.pop(server, None)
        raise NeedSudo(server)
    return rc, out, err


def need_docker_root(server):
    if server not in INFO or "docker" not in INFO[server]:
        probe(server)
    return not INFO[server]["docker"]


DK_PRE = ('D="$DK"; if $D compose version >/dev/null 2>&1; then C="$D compose"; '
          'elif command -v docker-compose >/dev/null 2>&1; then C="$S docker-compose"; else C="$D compose"; fi; ')


def drun(server, script, timeout=60):
    """Run a docker-related script, elevating only if this user can't use docker directly.
    On servers whose sudoers forbid shells, falls back to putting sudo on each docker command."""
    if not need_docker_root(server):
        return run(server, script, timeout=timeout)
    if not INFO.get(server, {}).get("noshell"):
        try:
            return run(server, script, elevate=True, timeout=timeout)
        except RemoteError:
            if not INFO.get(server, {}).get("noshell"):
                raise
    return srun(server, DK_PRE + script, timeout=timeout)


def dk(server, script, timeout=120):
    """srun for docker commands: $DK is docker (with sudo only when this user needs it)."""
    return srun(server, script, timeout=timeout, lazy=not need_docker_root(server))


def text(b): return ANSI.sub("", b.decode("utf-8", "replace"))


PROBE = r'''X=; if docker ps -q >/dev/null 2>&1; then echo DOCKER=1; X=docker; else echo DOCKER=0; sudo -n docker ps -q >/dev/null 2>&1 && X="sudo -n docker"; fi
e=$(sudo -n true 2>&1) && echo SUDO=nopass || { case "$e" in *assword*) echo SUDO=pass;; *) echo SUDO=none;; esac; }
if [ -n "$X" ]; then echo RUN=$($X ps -q | wc -l | tr -d ' ') ALL=$($X ps -aq | wc -l | tr -d ' ') VER=$($X version --format '{{.Server.Version}}' 2>/dev/null); fi
echo LOAD=$(cut -d' ' -f1 /proc/loadavg) NPROC=$(nproc 2>/dev/null || echo 1) UPTIME=$(cut -d. -f1 /proc/uptime)
echo MEM=$(awk '/^MemTotal/{t=$2}/^MemAvailable/{a=$2}END{if(t)printf "%d",(t-a)*100/t}' /proc/meminfo)
echo DISK=$(df -P / | awk 'NR==2{gsub("%","",$5);print $5}')
[ -r /etc/os-release ] && . /etc/os-release && echo OS=${ID}-${VERSION_ID}
command -v docker >/dev/null 2>&1 && echo HASD=1 || echo HASD=0
echo PM2=$(ps -eo args= 2>/dev/null | grep -c '^PM2 v.*God Daemon')
true'''


def _num(v, f=int):
    try:
        return f(v)
    except (TypeError, ValueError):
        return None


def probe(server):
    rc, out, err = ssh(server, "sh -c " + q(PROBE), timeout=20)
    if rc != 0:
        INFO[server] = {"state": "unreachable", "error": (err.strip().splitlines() or ["ssh failed"])[-1]}
        return False
    kv = dict(l.split("=", 1) for l in out.decode("utf-8", "replace").split() if "=" in l)
    dk, su = kv.get("DOCKER") == "1", kv.get("SUDO", "none")
    hasd = kv.get("HASD", "1") == "1"
    st = ("ok" if dk or not hasd else "sudo" if su == "nopass" or (su == "pass" and server in SUDO_PW)
          else "need_password" if su == "pass" else "no_access")
    m = {"load": _num(kv.get("LOAD"), float), "nproc": _num(kv.get("NPROC")), "uptime": _num(kv.get("UPTIME")),
         "mem": _num(kv.get("MEM")), "disk": _num(kv.get("DISK")), "run": _num(kv.get("RUN")),
         "all": _num(kv.get("ALL")), "ver": kv.get("VER") or None, "os": kv.get("OS") or None,
         "pm2": _num(kv.get("PM2")) or 0, "hasdocker": hasd}
    INFO[server] = {"docker": dk, "hasdocker": hasd, "sudo": su, "state": st, "error": "", "m": m}
    return True


def scan_one(server):
    found = []
    try:
        if probe(server):
            i = INFO[server]
            if not i.get("hasdocker", True):
                raise NoDocker()
            rc, out, err = drun(server, f"$D ps -a --format {q(FORMAT)}")
            if rc != 0:
                raise RemoteError(err.strip().splitlines()[-1] if err.strip() else "docker ps failed")
            for line in out.decode("utf-8", "replace").splitlines():
                f = line.split("\t")
                if len(f) < 8:
                    continue
                name, image, status, proj, svc, wd, cfg, ports = f[:8]
                files = [(x if x.startswith("/") else f"{wd}/{x}") for x in cfg.split(",") if x]
                found.append({"server": server, "name": name, "image": image, "status": status,
                              "running": status.startswith("Up"), "project": proj, "service": svc,
                              "workdir": wd, "files": files, "ports": ports})
            i["state"] = "ok" if i["docker"] else "sudo"
    except NoDocker:
        pass
    except NeedSudo:
        INFO[server]["state"] = "need_password"
    except RemoteError as e:
        INFO[server].update(state="no_access" if "sudo" in str(e) else "error", error=str(e))
    with LOCK:
        for k in [k for k in CONTAINERS if k[0] == server]:
            del CONTAINERS[k]
        for c in found:
            CONTAINERS[(server, c["name"])] = c


HOSTS = {}


def server_list():
    names = servers()
    added = {a["name"] for a in added_servers()}
    prot = protected()
    with LOCK:
        counts = {}
        for (s, _), c in CONTAINERS.items():
            counts[s] = counts.get(s, 0) + 1
    out = []
    for s in names:
        if s not in HOSTS:
            HOSTS[s] = host_of(s)
        out.append({"name": s, "host": HOSTS[s], "added": s in added, "count": counts.get(s),
                    "unlocked": s in SUDO_PW, "protected": s in prot, "keep": s in KEEP, "tag": TAGS.get(s), **INFO.get(s, {"state": "unknown"})})
    return out


def snapshot():
    order = servers()
    sv = server_list()
    with LOCK:
        cs = sorted(CONTAINERS.values(), key=lambda c: (order.index(c["server"]) if c["server"] in order else 99,
                                                         c["project"] or "~", c["name"]))
    return {"servers": sv, "containers": cs}


def get_c(d):
    c = CONTAINERS.get((d.get("server"), d.get("name")))
    if not c:
        raise RemoteError("container not found - rescan")
    return c


def compose_prefix(c, files=None, project_dir=False):
    # cd may fail when the project folder belongs to another user and sudo is only allowed per command
    # (sudo docker still reads it); --project-directory keeps relative paths and .env right either way
    return (f"cd {q(c['workdir'])} 2>/dev/null; $C --project-directory {q(c['workdir'])} -p {q(c['project'])} "
            + " ".join("-f " + q(f) for f in (files or c["files"])))


def check_file(c, path):
    if not c["files"]:
        raise RemoteError("this container was not started by docker compose")
    if path not in c["files"]:
        raise RemoteError("file is not a compose file of this container")


def file_run(server, script, per_cmd=None):
    """Try as normal user; exit 77 from the script means 'no permission' -> retry with sudo.
    Servers whose sudoers forbid shells (!/bin/sh) get `per_cmd` instead: the same steps with $S on each command."""
    rc, out, err = run(server, script)
    elevated = False
    if rc == 77:
        elevated = True
        if per_cmd and INFO.get(server, {}).get("noshell"):
            rc, out, err = srun(server, per_cmd)
        else:
            try:
                rc, out, err = run(server, script, elevate=True)
            except RemoteError:
                if not (per_cmd and INFO.get(server, {}).get("noshell")):
                    raise
                rc, out, err = srun(server, per_cmd)
        if isinstance(err, bytes):
            err = err.decode("utf-8", "replace")
    return rc, out, err, elevated


# ---------------- API ----------------
def r_scan(d):
    targets = [d["server"]] if d.get("server") else (d.get("servers") or servers())
    targets = [t for t in targets if t in servers()]
    with ThreadPoolExecutor(16) as ex:
        list(ex.map(scan_one, targets))
    return snapshot()


# ---------------- pages & groups (layout) ----------------
LAYOUT_JSON = os.path.join(CONF, "layout.json")
PAGES = ("docker", "pm2")
LAYOUT_LOCK = threading.Lock()


def load_layout():
    try:
        lay = json.load(open(LAYOUT_JSON))
    except (OSError, ValueError):
        return None
    for pg in PAGES:
        lay.setdefault(pg, {}).setdefault("ungrouped", [])
        lay[pg].setdefault("groups", [])
        P = lay[pg]
        by = {g["name"]: g for g in P["groups"]}
        for g in P["groups"]:      # a subgroup needs an existing parent, no loops, at most GROUP_DEPTH deep
            n, seen = g.get("parent"), [g["name"]]
            while n and n in by and n not in seen and len(seen) <= GROUP_DEPTH:
                seen.append(n); n = by[n].get("parent")
            if g.get("parent") and n:      # walk did not end at a top-level group
                g.pop("parent", None)
    dup = [x for x in page_servers(lay, "pm2") if x in page_servers(lay, "docker")]
    if dup:                       # one page per server: it was put on PM2 because PM2 runs there - keep it there
        for x in dup:
            _detach(lay["docker"], x)
        save_layout(lay)
    return lay


def save_layout(lay):
    os.makedirs(CONF, exist_ok=True)
    tmp = LAYOUT_JSON + ".tmp"
    with open(tmp, "w") as f:
        json.dump(lay, f, indent=2)
    os.replace(tmp, LAYOUT_JSON)


def page_servers(lay, pg):
    P = lay[pg]
    return P["ungrouped"] + [x for g in P["groups"] for x in g["servers"]]


def ensure_layout():
    """First run: put servers with docker on the Docker page and servers with PM2 on the PM2 page."""
    lay = load_layout()
    if lay is not None:
        return lay
    names = servers()
    with ThreadPoolExecutor(16) as ex:
        list(ex.map(probe, [n for n in names if n not in INFO]))
    lay = {pg: {"ungrouped": [], "groups": []} for pg in PAGES}
    for n in names:
        i = INFO.get(n, {}); m = i.get("m") or {}
        if m.get("pm2") and not m.get("hasdocker", True):
            lay["pm2"]["ungrouped"].append(n)
        else:
            lay["docker"]["ungrouped"].append(n)
    save_layout(lay)
    return lay


def _detach(P, server):
    if server in P["ungrouped"]:
        P["ungrouped"].remove(server)
    for g in P["groups"]:
        if server in g["servers"]:
            g["servers"].remove(server)


GROUP_DEPTH = 10


def _gpath(P, name):
    """[top, ..., name]: the chain of parents of a group (stops on a broken/looping parent)."""
    out, by = [], {g["name"]: g for g in P["groups"]}
    while name and name in by and name not in out:
        out.insert(0, name); name = by[name].get("parent")
    return out


def _group(P, name, create=False, parent=""):
    for g in P["groups"]:
        if g["name"] == name:
            return g
    if not create:
        raise RemoteError(f"group '{name}' not found")
    if not re.fullmatch(r"[^<>\n]{1,40}", name):
        raise RemoteError("group name: 1-40 characters")
    g = {"name": name, "servers": []}
    if parent:
        _group(P, parent, create=True)
        if len(_gpath(P, parent)) >= GROUP_DEPTH:
            raise RemoteError(f"groups can be nested at most {GROUP_DEPTH} levels deep")
        g["parent"] = parent
    P["groups"].append(g)
    return g


def place(lay, pg, server, group, parent=""):
    for other in PAGES:           # a server is on exactly one page
        _detach(lay[other], server)
    P = lay[pg]
    (_group(P, group, create=True, parent=parent)["servers"] if group else P["ungrouped"]).append(server)


def r_layout(d):
    pg, op = d.get("page"), d.get("op")
    if pg not in PAGES:
        raise RemoteError("bad page")
    with LAYOUT_LOCK:
        lay = ensure_layout(); P = lay[pg]
        srv, grp = d.get("server", ""), (d.get("group") or "").strip()
        if op in ("add", "move"):
            if srv not in servers():
                raise RemoteError("unknown server")
            place(lay, pg, srv, grp)
        elif op in ("move_many", "remove_many"):       # bulk select on the home page
            many = d.get("servers")
            if not isinstance(many, list) or not many or len(many) > 1000:
                raise RemoteError("no servers selected")
            known = set(servers())
            if grp:
                _group(P, grp, create=True)
            for x in many:
                if x not in known:
                    continue
                if op == "move_many":
                    place(lay, pg, x, grp)
                else:
                    _detach(P, x)
        elif op == "group_style":                      # colour + emoji shown on the group tile
            g = _group(P, grp)
            c, ico = d.get("color") or "", str(d.get("icon") or "").strip()
            if c and c not in TAG_COLORS:
                raise RemoteError("bad colour")
            if len(ico) > 8 or re.search(r"[<>&\"'\s\w]", ico):
                raise RemoteError("icon: one emoji")
            for k, v in (("color", c), ("icon", ico)):
                if v:
                    g[k] = v
                else:
                    g.pop(k, None)
        elif op == "group_move":                       # drag & drop: put a group before another one of the same level
            g = _group(P, grp); before = (d.get("before") or "").strip()
            P["groups"].remove(g)
            if before:
                b = _group(P, before)
                if b.get("parent") != g.get("parent"):
                    P["groups"].append(g)
                    raise RemoteError("groups can only be reordered within the same level")
                P["groups"].insert(P["groups"].index(b), g)
            else:
                P["groups"].append(g)
        elif op == "group_parent":                     # move a group (with its subgroups) into another group, or to the top level
            g = _group(P, grp); to = (d.get("parent") or "").strip()
            if to:
                _group(P, to)
                if to == grp or grp in _gpath(P, to):
                    raise RemoteError("a group can't go inside itself or one of its own subgroups")
                def height(n, seen=()):
                    return 1 + max([height(c["name"], seen + (n,)) for c in P["groups"] if c.get("parent") == n and c["name"] not in seen] or [0])
                if len(_gpath(P, to)) + height(grp) > GROUP_DEPTH:
                    raise RemoteError(f"groups can be nested at most {GROUP_DEPTH} levels deep")
                g["parent"] = to
            else:
                g.pop("parent", None)
            P["groups"].remove(g); P["groups"].append(g)      # last among its new siblings
        elif op == "remove":
            _detach(P, srv)
        elif op == "group_add":
            if any(g["name"] == grp for g in P["groups"]):
                raise RemoteError("a group with this name already exists")
            _group(P, grp, create=True, parent=(d.get("parent") or "").strip() and _group(P, d["parent"].strip())["name"])
        elif op == "group_rename":
            to = (d.get("to") or "").strip()
            if any(g["name"] == to for g in P["groups"]):
                raise RemoteError("a group with this name already exists")
            if not re.fullmatch(r"[^<>\n]{1,40}", to):
                raise RemoteError("group name: 1-40 characters")
            _group(P, grp)["name"] = to
            for g in P["groups"]:
                if g.get("parent") == grp:
                    g["parent"] = to
        elif op == "group_delete":
            g = _group(P, grp)        # servers go one level up: to the parent group, or to Ungrouped
            dest = _group(P, g["parent"])["servers"] if g.get("parent") else P["ungrouped"]
            dest += [x for x in g["servers"] if x not in dest]
            for c in P["groups"]:      # its subgroups move one level up too
                if c.get("parent") == grp:
                    if g.get("parent"):
                        c["parent"] = g["parent"]
                    else:
                        c.pop("parent")
            P["groups"].remove(g)
        elif op == "group_up":         # swap with the previous group at the same level
            g = _group(P, grp); i = P["groups"].index(g)
            prev = [j for j in range(i) if P["groups"][j].get("parent") == g.get("parent")]
            if prev:
                j = prev[-1]; P["groups"][j], P["groups"][i] = g, P["groups"][j]
        else:
            raise RemoteError("bad op")
        save_layout(lay)
    return page_payload(pg, probe_new=True)


def page_payload(pg, probe_new=False):
    lay = ensure_layout()
    known = servers()
    for x in [x for x in page_servers(lay, pg) if x not in known]:   # server deleted from ssh config
        _detach(lay[pg], x)
    names = page_servers(lay, pg)
    if probe_new:
        todo = [n for n in names if n not in INFO]
        with ThreadPoolExecutor(16) as ex:
            list(ex.map(probe, todo))
    for n in known:
        if n not in HOSTS:
            HOSTS[n] = host_of(n)
    sl = {x["name"]: x for x in server_list()}
    return {"layout": lay[pg], "servers": [sl[n] for n in names if n in sl],
            "known": [{"name": n, "host": HOSTS.get(n, ""), "pages": [pg2 for pg2 in PAGES if n in page_servers(lay, pg2)]}
                      for n in known]}


def r_servers(d):
    pg = d.get("page") if d.get("page") in PAGES else "docker"
    names = page_servers(ensure_layout(), pg)
    if d.get("only") in names:          # a server tab: no need to check the whole page
        names = [d["only"]]
    elif not SETTINGS["homecheck"] and not d.get("check"):
        names = [n for n in names if n in KEEP]     # status check off: only servers that are connected anyway
    with ThreadPoolExecutor(16) as ex:
        list(ex.map(probe, names))
    return {**page_payload(pg), "homecheck": SETTINGS["homecheck"]}


def _pct(v):
    try:
        return float(v.strip().rstrip("%"))
    except (ValueError, AttributeError):
        return 0.0


def r_stats(d):
    s = d["server"]
    rc, out, err = drun(s, "$D stats --no-stream --format "
                        + q(r"{{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.MemPerc}}\t{{.NetIO}}"), timeout=45)
    if rc != 0:
        raise RemoteError(err.strip() or "docker stats failed")
    st = {}
    for line in out.decode("utf-8", "replace").splitlines():
        f = line.split("\t")
        if len(f) >= 5:
            st[f[0]] = {"cpu": _pct(f[1]), "mem": f[2].strip(), "memp": _pct(f[3]), "net": f[4].strip()}
    return {"server": s, "stats": st}


HIST_SCRIPT = r"""for f in "$HOME/.bash_history" "$HOME/.zsh_history"; do [ -r "$f" ] && tail -n 3000 "$f"; done 2>/dev/null; true"""


def r_hist(d):
    """Shell history of the login user, used only to suggest commands in the web terminal (kept in memory)."""
    rc, out, err = run(d["server"], HIST_SCRIPT, timeout=20)
    seen, res = set(), []
    for line in reversed(out.decode("utf-8", "replace").splitlines()):
        if line.startswith(": ") and ";" in line[:24]:          # zsh extended history ": 1700000000:0;cmd"
            line = line.split(";", 1)[1]
        line = line.strip()
        if not line or line.startswith("#") or len(line) > 400 or line in seen:
            continue
        seen.add(line); res.append(line)
        if len(res) >= 3000:
            break
    return {"server": d["server"], "hist": res}          # newest first


def ensure_pubkey(key=None):
    if key:
        kp = os.path.expanduser(key)
        if os.path.exists(kp + ".pub"):
            return open(kp + ".pub").read().strip()
        return subprocess.run(["ssh-keygen", "-y", "-f", kp], capture_output=True, text=True, check=True).stdout.strip()
    for n in ("id_ed25519", "id_rsa", "id_ecdsa"):
        p = f"{HOME}/.ssh/{n}.pub"
        if os.path.exists(p) and os.path.exists(p[:-4]):
            return open(p).read().strip()
    kp = f"{HOME}/.ssh/id_ed25519"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "dynakube", "-f", kp], check=True)
    return open(kp + ".pub").read().strip()


def install_key(tgt, pw, pub):
    """Log in once with the password (via SSH_ASKPASS, no extra tools) and add our public key."""
    if IS_WIN:
        raise RemoteError("adding a server with a password is not supported on Windows yet. "
                          "Copy your SSH public key to the server's ~/.ssh/authorized_keys, then add it without a password.")
    askpass = os.path.join(CACHE_DIR, "askpass.sh")
    if not os.path.exists(askpass):
        with open(askpass, "w") as f:
            f.write('#!/bin/sh\nprintf "%s\\n" "$DYNAKUBE_SSHPASS"\n')
        os.chmod(askpass, 0o700)
    env = dict(os.environ, SSH_ASKPASS=askpass, SSH_ASKPASS_REQUIRE="force",
               DISPLAY=os.environ.get("DISPLAY", ":0"), DYNAKUBE_SSHPASS=pw)
    cmd = ('umask 077; mkdir -p ~/.ssh && touch ~/.ssh/authorized_keys && '
           f'{{ grep -qxF {q(pub)} ~/.ssh/authorized_keys || printf "%s\\n" {q(pub)} >> ~/.ssh/authorized_keys; }}')
    opts = ["-o", "ConnectTimeout=8", "-o", "ControlMaster=no", "-o", "ControlPath=none",
            "-o", "PubkeyAuthentication=no", "-o", "PreferredAuthentications=password,keyboard-interactive",
            "-o", "NumberOfPasswordPrompts=1"]
    try:
        p = subprocess.run(["ssh"] + opts + tgt + ["sh -c " + q(cmd)], env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=40, start_new_session=True)
    except subprocess.TimeoutExpired:
        raise RemoteError("password login timed out")
    if p.returncode != 0:
        last = (p.stderr.strip().splitlines() or ["login failed"])[-1]
        raise RemoteError("password login failed: " + ("wrong user or password" if "denied" in last else last))


def _server_entry(d, old=None):
    """Validate the Add/Edit server form. `old` is the current name when editing (it may keep that name)."""
    name, host = d.get("name", "").strip(), d.get("host", "").strip()
    user, key = d.get("user", "").strip(), d.get("key", "").strip()
    try:
        port = int(d.get("port") or 22)
    except ValueError:
        raise RemoteError("port must be a number")
    if not 0 < port < 65536:
        raise RemoteError("port must be 1-65535")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,62}", name):
        raise RemoteError("Name: use letters, numbers, . _ - (no spaces)")
    if name != old and name in servers():
        raise RemoteError(f"a server named '{name}' already exists")
    if not re.fullmatch(r"[A-Za-z0-9._:-]+", host):
        raise RemoteError("Host: enter an IP or hostname")
    if user and not re.fullmatch(r"[A-Za-z0-9._@\\-]+", user):
        raise RemoteError("invalid user name")
    if key and not os.path.isfile(os.path.expanduser(key)):
        raise RemoteError(f"key file not found on this computer: {key}")
    jump = d.get("jump", "").strip()
    if jump and not (any(a["name"] == jump for a in added_servers()) or JUMP_RE.fullmatch(jump)):
        raise RemoteError("Jump host: use a server name from dynakube or ~/.ssh/config, or user@host:port")
    if jump in (name, old):
        raise RemoteError("a server can't be its own jump host")
    if old and jump:                       # no loops: the jump host must not go through this server
        seen, j = set(), jump
        while j and j not in seen:
            seen.add(j)
            if j == old:
                raise RemoteError(f"{jump} is itself reached through {old} - pick another jump host")
            j = next((a.get("jump") for a in added_servers() if a["name"] == j), None)
    entry = {"name": name, "host": host, "user": user, "port": port, "key": key}
    if jump:
        entry["jump"] = jump
    return entry


def _test_connect(entry, pw):
    """Install our key with the password (if given), then check a password-less login works."""
    tgt = target_for(entry)
    jump = entry.get("jump")
    if pw:
        install_key(tgt, pw, ensure_pubkey(entry.get("key") or None))
    p = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "ControlMaster=no",
                        "-o", "ControlPath=none"] + tgt + ["true"], capture_output=True, text=True, timeout=30)
    if p.returncode != 0:
        lines = p.stderr.strip().splitlines() or ["ssh failed"]
        last = lines[-1]
        if jump and len(lines) > 1 and re.search(r"UNKNOWN port|kex_exchange_identification|closed by remote host", last):
            last = f"jump host {jump}: {lines[-2]}"          # the error came from the jump connection
        hint = "" if pw else " — if this server uses a password, choose 'Password' so DynaKube can install your SSH key"
        if jump:
            hint += f" (check that `ssh {jump}` works without a password)"
        raise RemoteError(f"could not connect: {last}{hint}")


def r_server_add(d):
    entry = _server_entry(d)
    name = entry["name"]
    _test_connect(entry, d.get("password", ""))
    lst = added_servers(); lst.append(entry); save_added(lst)
    probe(name)
    if d.get("page") in PAGES:
        with LAYOUT_LOCK:
            lay = ensure_layout(); place(lay, d["page"], name, (d.get("group") or "").strip()); save_layout(lay)
    return {"server": name}


DEFAULTS_JSON = os.path.join(CONF, "defaults.json")   # pre-filled SSH user / key / port for new servers


def load_defaults():
    try:
        d = json.load(open(DEFAULTS_JSON))
        return {k: str(d.get(k) or "") for k in ("user", "key", "port")}
    except (OSError, ValueError, AttributeError):
        return {"user": "", "key": "", "port": ""}


def r_defaults(d):
    if d.get("set"):
        new = {k: str(d.get(k) or "").strip() for k in ("user", "key", "port")}
        if new["user"] and not re.fullmatch(r"[A-Za-z0-9._@\\-]+", new["user"]):
            raise RemoteError("invalid user name")
        if new["port"] and not (new["port"].isdigit() and 0 < int(new["port"]) < 65536):
            raise RemoteError("port must be 1-65535")
        if new["key"] and not os.path.isfile(os.path.expanduser(new["key"])):
            raise RemoteError(f"key file not found on this computer: {new['key']}")
        os.makedirs(CONF, exist_ok=True)
        with open(DEFAULTS_JSON, "w") as f:
            json.dump(new, f, indent=2)
    return {"defaults": load_defaults()}


# ---- import / export of the server list (connection details + page/group; never passwords) ----
DEFAULT_KEYS = {"id_rsa", "id_ecdsa", "id_ecdsa_sk", "id_ed25519", "id_ed25519_sk", "id_dsa", "id_xmss"}


def _ssh_g(name):
    """Resolve a ~/.ssh/config Host with `ssh -G` so it can be exported as plain host/user/port/key."""
    try:
        out = subprocess.run(["ssh", "-G", name], capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return None
    c = {}
    for line in out.splitlines():
        k, _, v = line.partition(" ")
        if k == "identityfile":
            c.setdefault("keys", []).append(v)
        else:
            c.setdefault(k, v)
    home = os.path.expanduser("~")
    keys = [k.replace(home, "~", 1) if k.startswith(home) else k for k in c.get("keys", [])
            if os.path.basename(k) not in DEFAULT_KEYS and os.path.isfile(os.path.expanduser(k))]
    e = {"name": name, "host": c.get("hostname", name), "user": c.get("user", ""), "port": int(c.get("port", 22) or 22),
         "key": keys[0] if keys else ""}
    if c.get("proxyjump", "none") != "none":
        e["jump"] = c["proxyjump"].split(",")[0]
    return e


def export_servers():
    lay = load_layout() or {pg: {"ungrouped": [], "groups": []} for pg in PAGES}
    where = {}
    for pg in PAGES:
        P = lay[pg]
        for x in P["ungrouped"]:
            where[x] = (pg, "", [])
        for g in P["groups"]:
            for x in g["servers"]:
                where[x] = (pg, g["name"], _gpath(P, g["name"]))
    added = {a["name"]: a for a in added_servers()}
    prot = protected()
    names = list(where) + [n for n in added if n not in where]
    with ThreadPoolExecutor(8) as ex:
        resolved = dict(zip(names, ex.map(lambda n: dict(added[n]) if n in added else _ssh_g(n), names)))
    out = []
    for n in names:
        e = resolved.get(n)
        if not e:
            continue
        e = {k: e[k] for k in ("name", "host", "user", "port", "key", "jump") if e.get(k)}
        pg, grp, path = (where.get(n, ("docker", "")) + ([],))[:3]
        e["page"], e["group"] = pg, grp
        if len(path) > 1:
            e["parent"] = path[-2]        # older DynaKube versions read only this
        if len(path) > 2:
            e["path"] = path              # top group › … › group
        if n in prot:
            e["protected"] = True
        if n in TAGS:
            e["tag"] = TAGS[n]
        out.append(e)
    return {"dynakube": "servers", "version": 1, "exported": time.strftime("%Y-%m-%d %H:%M:%S"), "servers": out}


def _imp_key(key):
    """A key path from another computer: use it if it exists here, else the same file name in ~/.ssh."""
    if not key or os.path.isfile(os.path.expanduser(key)):
        return key, ""
    alt = "~/.ssh/" + os.path.basename(key.replace("\\", "/"))
    if os.path.isfile(os.path.expanduser(alt)):
        return alt, f"key found as {alt}"
    return None, f"key file not found on this computer: {key} (copy it to ~/.ssh/ and import again)"


def r_servers_import(d):
    """check=True: report what would happen per server. Otherwise add the ticked ones (no connection test;
    they show up offline if unreachable). Existing names are skipped, never overwritten."""
    items, pick = d.get("servers"), set(d.get("pick") or [])
    if not isinstance(items, list) or not items:
        raise RemoteError("no servers in this file")
    if len(items) > 1000:
        raise RemoteError("too many servers (max 1000)")
    have = set(servers())
    res, adds, itags = [], [], {}
    for raw in items:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip()
        r = {"name": name, "host": str(raw.get("host") or ""), "user": str(raw.get("user") or ""), "status": "new", "note": ""}
        res.append(r)
        if name in have:
            r["status"], r["note"] = "exists", "a server with this name already exists - skipped"
            continue
        key, note = _imp_key(str(raw.get("key") or "").strip())
        if key is None:
            r["status"], r["note"] = "error", note
            continue
        r["note"] = note
        try:
            e = _server_entry({"name": name, "host": r["host"], "user": r["user"], "port": raw.get("port") or 22,
                               "key": key, "jump": "" if raw.get("jump") in (None, "") else str(raw["jump"])})
        except RemoteError as ex:
            r["status"], r["note"] = "error", str(ex)
            continue
        pg = raw.get("page") if raw.get("page") in PAGES else (d.get("page") if d.get("page") in PAGES else "docker")
        grp = str(raw.get("group") or "").strip()
        if grp and not re.fullmatch(r"[^<>\n]{1,40}", grp):
            grp = ""
        par = str(raw.get("parent") or "").strip() if grp else ""
        if par == grp or not re.fullmatch(r"[^<>\n]{1,40}", par):
            par = ""
        path = [str(x).strip() for x in raw.get("path")] if grp and isinstance(raw.get("path"), list) else []
        if not (2 < len(path) <= GROUP_DEPTH and path[-1] == grp and len(set(path)) == len(path)
                and all(re.fullmatch(r"[^<>\n]{1,40}", x) for x in path)):
            path = [par, grp] if par else ([grp] if grp else [])
        par = path[-2] if len(path) > 1 else ""
        r["page"], r["group"], r["parent"], r["path"] = pg, grp, par, path
        have.add(name)
        if not d.get("check") and name in pick:
            adds.append((e, pg, grp, bool(raw.get("protected")), path))
            if _clean_tag(raw.get("tag")):
                itags[e["name"]] = _clean_tag(raw.get("tag"))
    if d.get("check"):
        return {"result": res}
    if adds:
        lst = added_servers(); lst += [e for e, *_ in adds]; save_added(lst)
        with LAYOUT_LOCK:
            lay = ensure_layout()
            for e, pg, grp, _, path in adds:
                try:                   # make the chain of groups top › … › group (existing ones stay where they are)
                    for i, n in enumerate(path[:-1]):
                        _group(lay[pg], n, create=True, parent=path[i - 1] if i else "")
                    place(lay, pg, e["name"], grp, path[-2] if len(path) > 1 else "")
                except RemoteError:    # too deep here: just use the group
                    place(lay, pg, e["name"], grp)
            save_layout(lay)
        p = protected()
        if any(a[3] for a in adds):
            save_protected(p | {a[0]["name"] for a in adds if a[3]})
        if itags:
            TAGS.update(itags); save_tags()
        names = [e["name"] for e, *_ in adds]
        for n in names:                    # in the background: the list shows each one as it answers
            threading.Thread(target=probe, args=(n,), daemon=True).start()
    return {"added": [e["name"] for e, *_ in adds]}


def r_server_get(d):
    a = next((x for x in added_servers() if x["name"] == d.get("name")), None)
    if not a:
        raise RemoteError("only servers added from dynakube can be edited here - for others edit ~/.ssh/config")
    return {k: a.get(k, "") for k in ("name", "host", "user", "port", "key", "jump")}


def r_server_edit(d):
    old = d.get("old")
    lst = added_servers()
    i = next((n for n, a in enumerate(lst) if a["name"] == old), None)
    if i is None:
        raise RemoteError("only servers added from dynakube can be edited here - for others edit ~/.ssh/config")
    guard(d, old, "edit the connection details")
    entry = _server_entry(d, old)
    name, prev = entry["name"], lst[i]
    conn = lambda a: tuple(a.get(k) or "" for k in ("host", "user", "port", "key", "jump"))
    changed = conn(prev) != conn(entry)
    if changed or d.get("password"):
        _test_connect(entry, d.get("password", ""))
    if changed and not IS_WIN:             # drop the shared connection that still uses the old details
        try:
            subprocess.run(SSH + ["-O", "exit"] + target_for(prev), capture_output=True, timeout=5)
        except Exception:
            pass
    lst = added_servers()
    for n, a in enumerate(lst):
        if a["name"] == old:
            lst[n] = entry
        elif a.get("jump") == old and name != old:
            a["jump"] = name               # servers reached through this one follow the rename
    save_added(lst)
    if name != old and old in KEEP:
        KEEP.discard(old); KEEP.add(name); save_keep()
    if name != old and old in TAGS:
        TAGS[name] = TAGS.pop(old); save_tags()
    if name != old:
        with LAYOUT_LOCK:
            lay = load_layout()
            if lay:
                for pg in PAGES:
                    P = lay[pg]
                    for arr in [P["ungrouped"]] + [g["servers"] for g in P["groups"]]:
                        arr[:] = [name if x == old else x for x in arr]
                save_layout(lay)
        p = protected()
        if old in p:
            p.discard(old); p.add(name); save_protected(p)
        if old in SUDO_PW and not changed:
            SUDO_PW[name] = SUDO_PW[old]
    if changed or name != old:
        for m in (INFO, SUDO_PW, HOSTS):
            m.pop(old, None)
        HOSTS.pop(name, None)
        with LOCK:
            for k in [k for k in CONTAINERS if k[0] == old]:
                del CONTAINERS[k]
        probe(name)
    return {"server": name, "renamed": name != old}


def r_server_remove(d):
    name = d.get("name")
    lst = added_servers()
    if not any(a["name"] == name for a in lst):
        raise RemoteError("only servers added from this UI can be removed here (others come from ~/.ssh/config)")
    users = [a["name"] for a in lst if a.get("jump") == name]
    if users:
        raise RemoteError(f"{name} is the jump host for {', '.join(users)} - forget those first")
    ssh_close(name)
    save_added([a for a in lst if a["name"] != name])
    if name in KEEP:
        KEEP.discard(name); save_keep()
    if name in TAGS:
        TAGS.pop(name); save_tags()
    with LAYOUT_LOCK:
        lay = load_layout()
        if lay:
            for pg in PAGES:
                _detach(lay[pg], name)
            save_layout(lay)
    p = protected()
    if name in p:
        p.discard(name); save_protected(p)
    INFO.pop(name, None); SUDO_PW.pop(name, None); HOSTS.pop(name, None)
    with LOCK:
        for k in [k for k in CONTAINERS if k[0] == name]:
            del CONTAINERS[k]
    return {}


def r_sudo(d):
    s, pw = d["server"], d.get("password", "")
    rc, _, err = ssh(s, "sudo -k -S -p '' true", (pw + "\n").encode(), timeout=20)
    if rc != 0:
        if "tty" in err:
            raise RemoteError("this server's sudo requires a TTY (requiretty); ask admin to disable it for your user")
        raise RemoteError("wrong password" if re.search(r"incorrect|Sorry", err) else (err.strip() or "sudo failed"))
    SUDO_PW[s] = pw
    INFO.setdefault(s, {})["sudo"] = "pass"
    return {}


def r_file(d):
    c = get_c(d); check_file(c, d["path"])
    rc, out, err, elev = file_run(c["server"], f'f={q(d["path"])}; [ -r "$f" ] || exit 77; cat "$f"',
                                  f'f={q(d["path"])}; $S cat -- "$f"')
    if rc != 0:
        raise RemoteError(err.strip() or "cannot read file")
    return {"content": out.decode("utf-8", "replace"), "sha": hashlib.sha256(out).hexdigest(), "elevated": elev}


def r_validate(d):
    c = get_c(d); path = d["path"]; check_file(c, path)
    content = d["content"]
    diff = "".join(difflib.unified_diff(d.get("orig", "").splitlines(True), content.splitlines(True),
                                        f"{c['server']}:{path} (current)", "edited"))
    if not diff:
        return {"diff": "", "valid": True, "output": "", "tmp": None}
    rc, out, err = ssh(c["server"], 'sh -c ' + q('t=$(mktemp /tmp/dynakube.XXXXXXXX) && cat > "$t" && echo "$t"'),
                       content.encode())
    if rc != 0:
        raise RemoteError("upload to /tmp failed: " + err)
    tmp = out.decode().strip()
    files = [tmp if f == path else f for f in c["files"]]
    rc, out, err = drun(c["server"], compose_prefix(c, files, project_dir=True) + " config -q 2>&1")
    return {"diff": diff, "valid": rc == 0, "output": text(out) + err, "tmp": tmp}


def r_save(d):
    c = get_c(d); path = d["path"]; check_file(c, path)
    tmp = d["tmp"]
    if not re.fullmatch(r"/tmp/dynakube\.[A-Za-z0-9]+", tmp or ""):
        raise RemoteError("bad temp file")
    guard(d, c["server"], f"save {path}")
    script = (f'f={q(path)}; t={q(tmp)}; '
              'if [ "$(id -u)" != 0 ] && { [ ! -w "$f" ] || [ ! -r "$f" ] || [ ! -w "$(dirname "$f")" ]; }; then exit 77; fi; '
              f'[ "$(sha256sum "$f" | cut -d" " -f1)" = {q(d["sha"])} ] || exit 75; '
              'b="$f.bak.$(date +%Y%m%d-%H%M%S)"; cp -p "$f" "$b" && cat "$t" > "$f" && rm -f "$t" && echo "$b" && sha256sum "$f" | cut -d" " -f1')
    per_cmd = (f'f={q(path)}; t={q(tmp)}; '
               f'[ "$($S sha256sum "$f" | cut -d" " -f1)" = {q(d["sha"])} ] || exit 75; '
               'b="$f.bak.$(date +%Y%m%d-%H%M%S)"; $S cp -p "$f" "$b" && $S tee "$f" < "$t" > /dev/null && rm -f "$t" '
               '&& echo "$b" && $S sha256sum "$f" | cut -d" " -f1')
    rc, out, err, elev = file_run(c["server"], script, per_cmd)
    if rc == 75:
        raise RemoteError("the file was changed on the server by someone else after you opened it. Reload and redo your edit.")
    if rc != 0:
        raise RemoteError(err.strip() or f"save failed (exit {rc})")
    backup, sha = (out.decode().split() + ["", ""])[:2]
    return {"backup": backup, "sha": sha, "elevated": elev}


def r_discard(d):
    tmp = d.get("tmp") or ""
    if re.fullmatch(r"/tmp/dynakube\.[A-Za-z0-9]+", tmp):
        ssh(d["server"], "rm -f " + q(tmp), timeout=15)
    return {}


def out_of(rc, out, err):
    return {"rc": rc, "output": (text(out) + ANSI.sub("", err)).strip()}


def r_action(d):
    c = get_c(d); a = d["action"]
    if a not in ("restart", "stop", "start"):
        raise RemoteError("bad action")
    guard(d, c["server"], f"{a} container {c['name']}")
    return out_of(*drun(c["server"], f"$D {a} {q(c['name'])}", timeout=180))


def r_remove(d):
    """docker rm a container. Must type the exact name; running containers need force=True."""
    c = get_c(d)
    if d.get("confirm") != c["name"]:
        raise RemoteError("confirmation name does not match")
    if c["running"] and not d.get("force"):
        raise RemoteError("container is running - stop it first or tick 'force'")
    guard(d, c["server"], f"remove container {c['name']}")
    flags = (" -f" if d.get("force") else "") + (" -v" if d.get("volumes") else "")
    rc, out, err = dk(c["server"], f"$DK rm{flags} {q(c['name'])} 2>&1")
    if rc == 0:
        CONTAINERS.pop((c["server"], c["name"]), None)
    return out_of(rc, out, err)


def r_bulk(d):
    """restart/stop/start/remove many containers; one ssh call per server, servers in parallel."""
    a = d.get("action")
    if a not in ("restart", "stop", "start", "remove"):
        raise RemoteError("bad action")
    items = [get_c(x) for x in (d.get("items") or [])[:300]]
    if not items:
        raise RemoteError("nothing selected")
    for sv in dict.fromkeys(c["server"] for c in items):
        guard(d, sv, f"{a} {sum(c['server'] == sv for c in items)} container(s)")
    if a == "remove":
        if d.get("confirm") != "delete":
            raise RemoteError("type delete to confirm")
        if any(c["running"] for c in items) and not d.get("force"):
            raise RemoteError("some selected containers are running - tick 'force'")
        cmd = "$D rm" + (" -f" if d.get("force") else "") + (" -v" if d.get("volumes") else "")
    else:
        cmd = "$D " + a
    by = {}
    for c in items:
        by.setdefault(c["server"], []).append(c["name"])
    results = []

    def one(sv, names):
        script = ("for n in " + " ".join(q(n) for n in names) + '; do printf "@@C %s\\n" "$n"; '
                  + cmd + ' "$n" 2>&1; echo "@@RC $?"; done')
        try:
            if a == "remove":
                rc, out, err = dk(sv, script.replace("$D ", "$DK "), timeout=300)
            else:
                rc, out, err = drun(sv, script, timeout=300)
        except NeedSudo:
            return [{"server": sv, "name": n, "rc": -1, "output": "sudo password needed - unlock this server first"} for n in names]
        except RemoteError as e:
            return [{"server": sv, "name": n, "rc": -1, "output": str(e)} for n in names]
        res, cur = [], None
        for line in text(out).splitlines():
            if line.startswith("@@C "):
                cur = {"server": sv, "name": line[4:], "rc": -1, "output": ""}
                res.append(cur)
            elif line.startswith("@@RC ") and cur:
                cur["rc"] = int(line[5:] or 1)
            elif cur:
                cur["output"] += line + "\n"
        if not res:
            res = [{"server": sv, "name": n, "rc": rc or 1, "output": err.strip() or "failed"} for n in names]
        return res

    ths, outs = [], {}
    for sv, names in by.items():
        t = threading.Thread(target=lambda sv=sv, names=names: outs.__setitem__(sv, one(sv, names)))
        t.start(); ths.append(t)
    for t in ths:
        t.join()
    for sv in by:
        results += outs.get(sv, [])
    if a == "remove":
        with LOCK:
            for r in results:
                if r["rc"] == 0:
                    CONTAINERS.pop((r["server"], r["name"]), None)
    return {"results": results}


# ---- images / volumes / networks ----
_USED = ('ids=$($DK ps -aq); if [ -n "$ids" ]; then $DK inspect --format '
         + q('{{.Image}}\t{{.Name}}\t{{.State.Running}}\t{{range .Mounts}}{{if eq .Type "volume"}}{{.Name}} {{end}}{{end}}')
         + ' $ids; fi')


def _parse_used(lines):
    used = []
    for l in lines:
        f = l.split("\t")
        if len(f) >= 3:
            used.append({"image": f[0], "name": f[1].lstrip("/"), "running": f[2] == "true",
                         "vols": (f[3] if len(f) > 3 else "").split()})
    return used


def _human(sz):
    m = re.match(r"([\d.]+)\s*([kKMGT]?B)", sz or "")
    if not m:
        return 0
    return int(float(m.group(1)) * {"B": 1, "kB": 1e3, "KB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12}.get(m.group(2), 1))


def r_dres(d):
    s, kind = d.get("server"), d.get("kind")
    if s not in servers():
        raise RemoteError("unknown server")
    if kind == "images":
        script = ("$DK images --no-trunc --format " + q("{{.ID}}\t{{.Repository}}\t{{.Tag}}\t{{.Size}}\t{{.CreatedSince}}")
                  + "; echo @@USED; " + _USED)
    elif kind == "volumes":
        script = "$DK volume ls --format " + q("{{.Name}}\t{{.Driver}}") + "; echo @@USED; " + _USED
        if d.get("sizes"):
            script += "; echo @@DF; $DK system df -v 2>/dev/null"
    elif kind == "networks":
        script = ('n=$($DK network ls -q); [ -n "$n" ] && $DK network inspect --format '
                  + q("{{.Name}}\t{{.Driver}}\t{{.Scope}}\t{{range .IPAM.Config}}{{.Subnet}} {{end}}\t{{range .Containers}}{{.Name}} {{end}}")
                  + ' $n')
    else:
        raise RemoteError("bad kind")
    rc, out, err = dk(s, script, timeout=240 if d.get("sizes") else 60)
    secs, cur = {"main": [], "used": [], "df": []}, "main"
    for l in text(out).splitlines():
        if l == "@@USED":
            cur = "used"
        elif l == "@@DF":
            cur = "df"
        else:
            secs[cur].append(l)
    if rc != 0 and not secs["main"]:
        raise RemoteError(err.strip() or f"docker failed (exit {rc})")
    used, items = _parse_used(secs["used"]), []
    if kind == "images":
        for l in secs["main"]:
            f = l.split("\t")
            if len(f) == 5:
                by = [u for u in used if u["image"] == f[0]]
                items.append({"id": f[0], "repo": f[1], "tag": f[2], "size": f[3], "bytes": _human(f[3]), "created": f[4],
                              "used": [u["name"] for u in by], "running": any(u["running"] for u in by)})
    elif kind == "volumes":
        sizes, on = {}, False
        for l in secs["df"]:
            if l.startswith("Local Volumes space usage"):
                on = True
            elif on and l.strip() and not l.startswith("VOLUME NAME"):
                f = l.split()
                if len(f) >= 3:
                    sizes[f[0]] = f[-1]
            elif on and not l.strip() and sizes:
                on = False
        for l in secs["main"]:
            f = l.split("\t")
            if len(f) == 2:
                by = [u for u in used if f[0] in u["vols"]]
                items.append({"name": f[0], "driver": f[1], "used": [u["name"] for u in by], "running": any(u["running"] for u in by),
                              "size": sizes.get(f[0]), "bytes": _human(sizes.get(f[0]))})
    else:
        for l in secs["main"]:
            f = l.split("\t")
            if len(f) == 5:
                items.append({"name": f[0], "driver": f[1], "scope": f[2], "subnet": f[3].strip(), "used": f[4].split(),
                              "builtin": f[0] in ("bridge", "host", "none")})
    return {"items": items}


def r_dres_rm(d):
    s, kind, ident = d.get("server"), d.get("kind"), d.get("id") or ""
    if s not in servers():
        raise RemoteError("unknown server")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/@<>-]{0,300}", ident) or "<none>" in ident:
        raise RemoteError("bad name")
    guard(d, s, f"delete {str(kind).rstrip('s')} {ident}")
    if kind == "images":
        cmd = "$DK rmi " + q(ident)
    elif kind == "volumes":
        if d.get("confirm") != ident:
            raise RemoteError("confirmation name does not match")
        cmd = "$DK volume rm " + q(ident)
    elif kind == "networks":
        if ident in ("bridge", "host", "none"):
            raise RemoteError("built-in network cannot be removed")
        cmd = "$DK network rm " + q(ident)
    else:
        raise RemoteError("bad kind")
    return out_of(*dk(s, cmd + " 2>&1", timeout=180))


def r_dres_bulk(d):
    """delete many images / volumes / networks on one server in one ssh call."""
    s, kind, ids = d.get("server"), d.get("kind"), [str(x) for x in (d.get("ids") or [])][:300]
    if s not in servers():
        raise RemoteError("unknown server")
    if not ids:
        raise RemoteError("nothing selected")
    guard(d, s, f"delete {len(ids)} {kind}")
    if d.get("confirm") != "delete":
        raise RemoteError("type delete to confirm")
    for i in ids:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/@-]{0,300}", i):
            raise RemoteError(f"bad name: {i}")
    if kind == "networks" and any(i in ("bridge", "host", "none") for i in ids):
        raise RemoteError("built-in networks cannot be removed")
    cmd = {"images": "$DK rmi", "volumes": "$DK volume rm", "networks": "$DK network rm"}.get(kind)
    if not cmd:
        raise RemoteError("bad kind")
    script = ("for n in " + " ".join(q(i) for i in ids) + '; do printf "@@C %s\\n" "$n"; '
              + cmd + ' "$n" 2>&1; echo "@@RC $?"; done')
    rc, out, err = dk(s, script, timeout=300)
    res, cur = [], None
    for line in text(out).splitlines():
        if line.startswith("@@C "):
            cur = {"id": line[4:], "rc": -1, "output": ""}
            res.append(cur)
        elif line.startswith("@@RC ") and cur:
            cur["rc"] = int(line[5:] or 1)
        elif cur:
            cur["output"] += line + "\n"
    if not res:
        raise RemoteError(err.strip() or f"failed (exit {rc})")
    return {"results": res}

def r_compose(d):
    c = get_c(d)
    if not c["files"]:
        raise RemoteError("not a docker compose container")
    p = compose_prefix(c)
    cmd = {"up": f"{p} up -d", "pull": f"{p} pull && $C -p {q(c['project'])} " + " ".join("-f " + q(f) for f in c["files"]) + " up -d",
           "ps": f"{p} ps", "restart-svc": f"{p} restart {q(c['service'])}"}.get(d["cmd"])
    if d["cmd"] == "rebuild":           # up -d with options, for this service or the whole project
        o = d.get("opts") or {}
        svc = f" {q(c['service'])}" if o.get("service", True) and c.get("service") else ""
        if svc and o.get("nodeps"):
            svc = " --no-deps" + svc
        flags = (" --build" if o.get("build", True) else "") + (" --force-recreate" if o.get("recreate", True) else "")
        cmd = (f"{p} build --no-cache{svc.replace(' --no-deps', '')} && " if o.get("nocache") else "") + f"{p} up -d{flags}{svc}"
        what = f"docker compose up -d{flags}{svc} ({c['project']})"
    else:
        what = f"docker compose {d['cmd']} ({c['project']})"
    if d["cmd"] != "ps":
        guard(d, c["server"], what)
    if not cmd:
        raise RemoteError("bad compose command")
    return out_of(*drun(c["server"], cmd + " 2>&1", timeout=3600 if d["cmd"] == "rebuild" else 900))


def r_logs(d):
    c = get_c(d); tail = max(10, min(int(d.get("tail", 300)), 20000))
    rc, out, err = drun(c["server"], f"$D logs --tail {tail} {q(c['name'])} 2>&1", timeout=60)
    return {"output": text(out) + err}


def r_inspect(d):
    c = get_c(d)
    rc, out, err = drun(c["server"], f"$D inspect {q(c['name'])}")
    if rc != 0:
        raise RemoteError(err)
    return {"output": json.dumps(json.loads(out), indent=2)}


def r_exec(d):
    c = get_c(d)
    danger_check(d, d.get("cmd") or "")
    guard(d, c["server"], f"run a command in container {c['name']}")
    return out_of(*drun(c["server"], f"$D exec {q(c['name'])} sh -c {q(d['cmd'])} 2>&1", timeout=120))


# ---------------- PM2 ----------------
PM2 = {}   # server -> {"me": user, "daemons": [ {user, home, pid, mine, locked, error, procs} ]}

# Finds node + pm2 for a running daemon (uses the daemon's own node, so nvm installs work) and runs
# pm2 as the daemon's owner. As root: sudo -u <owner>. Secrets never leave the server: jlist is
# filtered on the server with node, env vars are dropped.
PM2_SH = r"""
pm2res() { N=$(readlink /proc/$1/exe 2>/dev/null); [ -x "$N" ] || N=$(command -v node || command -v nodejs)
  [ -n "$N" ] || { echo "node not found on PATH"; return 70; }
  ND=$(dirname "$N"); B=
  for c in "$ND/pm2" "$ND/../lib/node_modules/pm2/bin/pm2" "$(command -v pm2)" /usr/local/bin/pm2 /usr/bin/pm2 \
           /usr/local/lib/node_modules/pm2/bin/pm2 /usr/lib/node_modules/pm2/bin/pm2; do
    [ -n "$c" ] && [ -e "$c" ] && { B=$c; break; }; done
  [ -n "$B" ] || { echo "pm2 binary not found"; return 70; }; }
pm2x() { u=$1 h=$2; shift 2
  if [ "$u" = "$(id -un)" ]; then HOME=$(dirname "$h") PM2_HOME=$h PATH="$ND:$PATH" "$N" "$B" "$@"
  else sudo -n -u "$u" env HOME="$(dirname "$h")" PM2_HOME="$h" PATH="$ND:$PATH" "$N" "$B" "$@"; fi; }
pm2list() { echo "@@PM2 $1 $3"; R=$(pm2res "$2") || { echo "{\"error\":\"$R\"}"; return; }
  pm2res "$2"; pm2x "$1" "$3" jlist 2>&1 | "$N" -e "$F"; }
"""
PM2_FILTER = r"""let s="";process.stdin.on("data",d=>s+=d).on("end",()=>{let a=null;
for(const l of s.split("\n")){if(/^\[(\{|\])/.test(l)){try{a=JSON.parse(l);break}catch(e){}}}
if(!a){console.log(JSON.stringify({error:s.replace(/\x1b\[[0-9;]*m/g,"").trim().slice(-400)||"no output from pm2"}));return}
console.log(JSON.stringify(a.map(p=>{const e=p.pm2_env||{},m=p.monit||{};return{name:p.name,id:p.pm_id,pid:p.pid,
status:e.status,cpu:m.cpu,mem:m.memory,uptime:e.pm_uptime,created:e.created_at,restarts:e.restart_time,unstable:e.unstable_restarts,
mode:e.exec_mode,instances:e.instances,version:e.version,script:e.pm_exec_path,cwd:e.pm_cwd,interp:e.exec_interpreter,
node:e.node_version,args:Array.isArray(e.args)?e.args.join(" "):(e.args||""),out:e.pm_out_log_path,err:e.pm_err_log_path,
watch:!!e.watch,autorestart:e.autorestart!==false,maxmem:e.max_memory_restart||null,cron:e.cron_restart||null}})))})"""
PM2_DISCOVER = r"""echo "@@ME $(id -un)"; ps -eo user:40=,pid=,args= 2>/dev/null | grep 'PM2 v.*God Daemon' | grep -v grep"""


def _pm2_script(body):
    return f"F={q(PM2_FILTER)}\n" + PM2_SH + body


def _pm2_parse(out):
    res, cur = {}, None
    for line in out.decode("utf-8", "replace").splitlines():
        if line.startswith("@@PM2 "):
            _, u, h = line.split(" ", 2)
            cur = (u, h)
        elif cur and line.strip():
            try:
                v = json.loads(line)
            except ValueError:
                continue
            res[cur] = v
            cur = None
    return res


def pm2_scan(server):
    rc, out, err = ssh(server, "sh -c " + q(PM2_DISCOVER), timeout=20)
    if rc not in (0, 1):
        raise RemoteError(err.strip() or "ssh failed")
    me, daemons = "", []
    for line in out.decode("utf-8", "replace").splitlines():
        if line.startswith("@@ME "):
            me = line[5:].strip()
            continue
        m = re.match(r"\s*(\S+)\s+(\d+)\s+PM2 v(\S+): God Daemon \((.+)\)\s*$", line)
        if m:
            daemons.append({"user": m[1], "pid": int(m[2]), "pm2ver": m[3], "home": m[4], "procs": [],
                            "locked": False, "error": ""})
    sel = ((load_layout() or {}).get("pm2users") or {}).get(server)   # None = automatic
    for dm in daemons:
        dm["mine"] = dm["user"] == me
        dm["skip"] = bool(sel) and dm["user"] not in sel   # not selected: don't even read it
    # own daemons without sudo, other users' daemons with sudo (one call each)
    for mine in (True, False):
        grp = [dm for dm in daemons if dm["mine"] == mine and not dm["skip"]]
        if not grp:
            continue
        body = "\n".join(f"pm2list {q(dm['user'])} {dm['pid']} {q(dm['home'])}" for dm in grp)
        try:
            if not mine and INFO.get(server, {}).get("sudo") is None:
                probe(server)
            rc, o, e = run(server, _pm2_script(body), elevate=not mine, timeout=90)
            got = _pm2_parse(o)
            for dm in grp:
                v = got.get((dm["user"], dm["home"]))
                if isinstance(v, list):
                    dm["procs"] = v
                else:
                    dm["error"] = (v or {}).get("error") or (e.strip() or "could not read pm2 list")
        except NeedSudo:
            for dm in grp:
                dm["locked"] = True
        except RemoteError as ex:
            for dm in grp:
                dm["error"] = str(ex)
    PM2[server] = {"me": me, "daemons": daemons, "users": sel or None}
    return PM2[server]


def r_pm2_users(d):
    s, users = d.get("server"), d.get("users")
    if s not in servers():
        raise RemoteError("unknown server")
    if users is not None and (not isinstance(users, list) or not all(isinstance(u, str) and re.fullmatch(r"[A-Za-z0-9._@-]{1,64}", u) for u in users)):
        raise RemoteError("bad user list")
    with LAYOUT_LOCK:
        lay = ensure_layout(); pu = lay.setdefault("pm2users", {})
        if users:
            pu[s] = users
        else:
            pu.pop(s, None)
        save_layout(lay)
    return {"pm2": pm2_scan(s)}


def get_pm2(d):
    s = d.get("server")
    for dm in PM2.get(s, {}).get("daemons", []):
        if dm["user"] == d.get("user") and dm["home"] == d.get("home"):
            for p in dm["procs"]:
                if p.get("id") == d.get("id"):
                    return s, dm, p
            raise RemoteError("process not found - refresh")
    raise RemoteError("pm2 daemon not found - refresh")


def pm2_run(s, dm, args, timeout=120):
    script = _pm2_script(f"R=$(pm2res {dm['pid']}) || {{ echo \"$R\"; exit 70; }}\npm2res {dm['pid']}\n"
                         f"pm2x {q(dm['user'])} {q(dm['home'])} {args} 2>&1")
    return run(s, script, elevate=not dm["mine"], timeout=timeout)


def r_pm2(d):
    return {"pm2": pm2_scan(d["server"]), "servers": server_list()}


def r_pm2_action(d):
    s, dm, p = get_pm2(d)
    a = d.get("action")
    if a not in ("restart", "reload", "stop", "start", "flush"):
        raise RemoteError("bad action")
    guard(d, s, f"pm2 {a} {p.get('name', '')}")
    rc, out, err = pm2_run(s, dm, f"{a} {int(p['id'])}")
    out = "\n".join(l for l in text(out).splitlines() if not re.search("[\u2500-\u257f]", l)).encode()
    if a in ("stop", "start", "restart", "reload"):
        try:
            pm2_scan(s)
        except Exception:
            pass
    return {**out_of(rc, out, err), "pm2": PM2.get(s)}


def r_pm2_save(d):
    s = d.get("server")
    dm = next((x for x in PM2.get(s, {}).get("daemons", []) if x["user"] == d.get("user") and x["home"] == d.get("home")), None)
    if not dm:
        raise RemoteError("pm2 daemon not found - refresh")
    return out_of(*pm2_run(s, dm, "save"))


def r_pm2_logs(d):
    s, dm, p = get_pm2(d)
    n = max(10, min(int(d.get("tail", 300)), 20000))
    parts = []
    for label, path in (("stdout", p.get("out")), ("stderr", p.get("err"))):
        if path and path != "/dev/null":
            parts.append(f"echo '@@LOG {label} '{q(path)}; tail -n {n} {q(path)} 2>&1")
    if not parts:
        return {"logs": []}
    rc, out, err = run(s, "\n".join(parts), elevate=not dm["mine"], timeout=60)
    logs, cur = [], None
    for line in text(out).splitlines(keepends=True):
        if line.startswith("@@LOG "):
            _, lab, path = line.rstrip("\n").split(" ", 2)
            cur = {"name": lab, "path": path, "text": ""}
            logs.append(cur)
        elif cur is not None:
            cur["text"] += line
    return {"logs": logs}


# ---------------- elevation helper ----------------
def can_elevate(server):
    if INFO.get(server, {}).get("sudo") is None:
        probe(server)
    m = INFO.get(server, {}).get("sudo")
    return m == "nopass" or (m == "pass")      # 'pass' raises NeedSudo until unlocked -> UI asks once


# ---------------- disk analysis & cleanup ----------------
DISK_SH = r"""
echo @@DF; df -PB1 / /var/lib/docker /home 2>/dev/null | awk 'NR>1{print $6"\t"$2"\t"$3"\t"$4}' | sort -u
if $DK info >/dev/null 2>&1; then
  echo @@DOCKER; $DK system df --format '{{.Type}}\t{{.TotalCount}}\t{{.Active}}\t{{.Size}}\t{{.Reclaimable}}' 2>/dev/null
  echo @@CNAMES; $DK ps -a --no-trunc --format '{{.ID}}\t{{.Names}}' 2>/dev/null
fi
echo @@CLOGS; $S find /var/lib/docker/containers -name '*-json.log' -printf '%b\t%p\n' 2>/dev/null | awk -F'\t' '{print $1*512"\t"$2}' | sort -rn | head -20
echo @@JOURNAL; $S journalctl --disk-usage 2>/dev/null | grep -o '[0-9.]*[KMGT]\?B\?' | head -1
echo @@VARLOG; $S du -s -B1 /var/log 2>/dev/null | cut -f1
echo @@ROTATED; $S find /var/log -type f \( -name '*.gz' -o -name '*.[0-9]' -o -name '*.old' \) -printf '%b\n' 2>/dev/null | awk '{s+=$1*512;n++}END{print s+0"\t"n+0}'
echo @@BIGLOGS; $S find /var/log -type f -size +50M -printf '%b\t%p\n' 2>/dev/null | awk -F'\t' '$1*512>50000000{print $1*512"\t"$2}' | sort -rn | head -10
echo @@PM2; $S du -s -B1 /root/.pm2/logs /home/*/.pm2/logs 2>/dev/null
echo @@TOPDIRS; $S timeout 45 du -x -B1 -d1 --exclude=/var/lib/docker --exclude=/var/lib/containerd /var /var/lib /home /opt /srv /root /tmp /usr/local 2>/dev/null | sort -rn | awk '!seen[$2]++' | head -20
true
"""


def _sz(v):
    m = re.match(r"([\d.]+)\s*([KMGT]?)B?", v or "")
    if not m:
        return 0
    return int(float(m[1]) * {"": 1, "K": 1e3, "M": 1e6, "G": 1e9, "T": 1e12}[m[2]])


def r_disk(d):
    s = d["server"]
    rc, out, err = srun(s, DISK_SH, timeout=150)
    el = INFO.get(s, {}).get("sudo") in ("nopass", "pass")
    sec, cur = {}, None
    for line in out.decode("utf-8", "replace").splitlines():
        if line.startswith("@@"):
            cur = line[2:].strip(); sec[cur] = []
        elif cur and line.strip():
            sec[cur].append(line.split("\t"))
    names = {r[0]: r[1] for r in sec.get("CNAMES", []) if len(r) > 1}
    res = {"elevated": el,
           "df": [{"mount": r[0], "size": int(r[1]), "used": int(r[2]), "free": int(r[3])} for r in sec.get("DF", []) if len(r) == 4],
           "docker": [{"type": r[0], "total": r[1], "active": r[2], "size": _sz(r[3]), "reclaim": _sz(r[4]),
                       "reclaim_txt": r[4]} for r in sec.get("DOCKER", []) if len(r) >= 5],
           "has_docker": "DOCKER" in sec,
           "clogs": [{"size": int(r[0]), "path": r[1], "name": names.get(r[1].split("/")[-2], r[1].split("/")[-2][:12])}
                     for r in sec.get("CLOGS", []) if len(r) == 2 and r[0].isdigit()],
           "journal": _sz((sec.get("JOURNAL") or [[""]])[0][0]),
           "varlog": int((sec.get("VARLOG") or [["0"]])[0][0] or 0),
           "rotated": dict(zip(("size", "count"), map(int, (sec.get("ROTATED") or [["0", "0"]])[0][:2]))) if sec.get("ROTATED") else {"size": 0, "count": 0},
           "biglogs": [{"size": int(r[0]), "path": r[1]} for r in sec.get("BIGLOGS", []) if len(r) == 2 and r[0].isdigit()],
           "pm2": [{"size": int(r[0] or 0), "path": r[1]} for r in sec.get("PM2", []) if len(r) == 2],
           "topdirs": [{"size": int(r[0]), "path": r[1]} for r in sec.get("TOPDIRS", []) if len(r) == 2 and r[0].isdigit()]}
    return res


CLEAN = {
    "docker_dangling": ("$DK image prune -f", ""),
    "docker_images": ("$DK image prune -a -f", ""),
    "docker_builder": ("$DK builder prune -f", ""),
    "docker_containers": ("$DK container prune -f", ""),
    "clogs_big": ("$S find /var/lib/docker/containers -name '*-json.log' -size +100M -exec truncate -s 0 {} + && echo done", ""),
    "journal": ("$S journalctl --vacuum-size=200M", ""),
    "rotated": ("$S find /var/log -type f \\( -name '*.gz' -o -name '*.[0-9]' -o -name '*.old' \\) -print -delete | wc -l | sed 's/$/ files deleted/'", ""),
}


def r_cleanup(d):
    s, a, arg = d["server"], d.get("action"), d.get("arg", "")
    guard(d, s, "disk cleanup")
    if a in CLEAN:
        cmd = CLEAN[a][0]
    elif a == "clog" and re.fullmatch(r"/var/lib/docker/containers/[0-9a-f]{64}/[0-9a-f]{64}-json\.log", arg):
        cmd = f"$S truncate -s 0 {q(arg)} && echo emptied {q(arg)}"
    elif a == "pm2logs" and re.fullmatch(r"(/root|/home/[A-Za-z0-9._-]+)/\.pm2/logs", arg):
        cmd = (f"$S find {q(arg)} -type f -name '*__*.log' -delete; "          # pm2-logrotate old files
               f"$S find {q(arg)} -type f -name '*.log' -exec truncate -s 0 {{}} + ; echo emptied PM2 logs in {q(arg)}")
    else:
        raise RemoteError("bad cleanup action")
    rc, out, err = srun(s, f"df -PB1 / | awk 'NR==2{{print \"@@FREE \"$4}}'; {cmd} 2>&1; df -PB1 / | awk 'NR==2{{print \"@@FREE \"$4}}'",
                        timeout=600)
    t = text(out)
    fr = re.findall(r"@@FREE (\d+)", t)
    freed = int(fr[-1]) - int(fr[0]) if len(fr) == 2 else None
    return {"rc": rc, "output": re.sub(r"@@FREE \d+\n?", "", t + err).strip(), "freed": freed}


# ---------------- run a command on many servers ----------------
def r_multirun(d):
    srvs, cmd, sudo = d.get("servers") or [], (d.get("cmd") or "").strip(), bool(d.get("sudo"))
    if not cmd:
        raise RemoteError("enter a command")
    known = servers()
    srvs = [x for x in srvs if x in known][:50]
    danger_check(d, cmd)
    for sv in srvs:
        guard(d, sv, "run a command")
    tmo = max(5, min(int(d.get("timeout") or 120), 900))

    def one(sv):
        t0 = time.time()
        try:
            rc, out, err = run(sv, cmd, elevate=sudo, timeout=tmo)
            return {"server": sv, "rc": rc, "output": (text(out) + ANSI.sub("", err)).rstrip()[-200000:], "ms": int((time.time() - t0) * 1000)}
        except NeedSudo:
            return {"server": sv, "rc": None, "need_sudo": True, "output": "sudo password needed - unlock this server first"}
        except Exception as e:
            return {"server": sv, "rc": None, "output": str(e)}
    with ThreadPoolExecutor(16) as ex:
        return {"results": list(ex.map(one, srvs))}


# ---------------- saved commands (runbooks) ----------------
CMDS_JSON = os.path.join(CONF, "commands.json")


def load_cmds():
    try:
        return json.load(open(CMDS_JSON))
    except (OSError, ValueError):
        return [{"id": "disk", "name": "Disk usage", "cmd": "df -h / && echo && du -xsh /var/log /var/lib/docker 2>/dev/null", "sudo": False},
                {"id": "docker-ps", "name": "Docker containers", "cmd": "docker ps --format 'table {{.Names}}\\t{{.Status}}\\t{{.Ports}}'", "sudo": False},
                {"id": "pm2", "name": "PM2 list", "cmd": "pm2 list", "sudo": False},
                {"id": "mem", "name": "Memory & load", "cmd": "uptime && free -h", "sudo": False},
                {"id": "top-cpu", "name": "Top CPU processes", "cmd": "ps -eo pid,user,%cpu,%mem,etime,cmd --sort=-%cpu | head -15", "sudo": False}]


def r_cmds(d):
    op = d.get("op", "list")
    lst = load_cmds()
    if op == "save":
        name, cmd = (d.get("name") or "").strip()[:60], (d.get("cmd") or "").strip()
        if not name or not cmd:
            raise RemoteError("name and command are required")
        cid = d.get("id") or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") + "-" + secrets.token_hex(2)
        lst = [c for c in lst if c["id"] != cid] + [{"id": cid, "name": name, "cmd": cmd, "sudo": bool(d.get("sudo"))}]
    elif op == "delete":
        lst = [c for c in lst if c["id"] != d.get("id")]
    if op in ("save", "delete"):
        os.makedirs(CONF, exist_ok=True)
        json.dump(lst, open(CMDS_JSON, "w"), indent=2)
    return {"cmds": lst}


# ---------------- global search index ----------------
INDEX = {"t": 0}


def r_index(d):
    if d.get("force") or time.time() - INDEX["t"] > 90:
        lay = ensure_layout()
        dk, pm = page_servers(lay, "docker"), page_servers(lay, "pm2")
        if not SETTINGS["homecheck"]:       # only what is connected anyway; others show what was seen last
            dk, pm = [x for x in dk if x in KEEP], [x for x in pm if x in KEEP]
        with ThreadPoolExecutor(16) as ex:
            list(ex.map(scan_one, dk))

            def ps(sv):
                try:
                    pm2_scan(sv)
                except Exception:
                    pass
            list(ex.map(ps, pm))
        INDEX["t"] = time.time()
    lay = ensure_layout()
    pm = page_servers(lay, "pm2")
    procs = []
    for sv in pm:
        dd = PM2.get(sv)
        if not dd:
            continue
        for dm in dd["daemons"]:
            procs += [{"server": sv, "user": dm["user"], "home": dm["home"], "id": p.get("id"), "name": p.get("name"),
                       "status": p.get("status"), "script": p.get("script") or "", "cwd": p.get("cwd") or ""} for p in dm["procs"]]
    with LOCK:
        cs = list(CONTAINERS.values())
    return {"containers": cs, "pm2": procs, "pages": {"docker": page_servers(lay, "docker"), "pm2": pm}, "servers": server_list()}


ROUTES = {"/api/servers": r_servers, "/api/server_add": r_server_add, "/api/server_remove": r_server_remove,
          "/api/server_get": r_server_get, "/api/defaults": r_defaults, "/api/servers_import": r_servers_import, "/api/server_edit": r_server_edit,
          "/api/scan": r_scan, "/api/stats": r_stats, "/api/hist": r_hist,"/api/sudo": r_sudo, "/api/file": r_file, "/api/validate": r_validate,
          "/api/save": r_save, "/api/discard": r_discard, "/api/action": r_action, "/api/remove": r_remove, "/api/bulk": r_bulk, "/api/dres": r_dres, "/api/dres_rm": r_dres_rm, "/api/dres_bulk": r_dres_bulk, "/api/compose": r_compose,
          "/api/logs": r_logs, "/api/inspect": r_inspect, "/api/exec": r_exec,
          "/api/pm2": r_pm2, "/api/disk": r_disk, "/api/cleanup": r_cleanup, "/api/multirun": r_multirun, "/api/cmds": r_cmds, "/api/index": r_index, "/api/pm2_users": r_pm2_users, "/api/layout": r_layout, "/api/layout_get": lambda d: {"layout": ensure_layout()[d.get("page") if d.get("page") in PAGES else "docker"]}, "/api/pm2_action": r_pm2_action, "/api/pm2_save": r_pm2_save, "/api/pm2_logs": r_pm2_logs}


# ---------------- web terminal (WebSocket <-> pty running `ssh -tt server`) ----------------
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class WS:
    def __init__(self, sock):
        self.sock, self.lock = sock, threading.Lock()

    def _read(self, n):
        b = b""
        while len(b) < n:
            c = self.sock.recv(n - len(b))
            if not c:
                raise EOFError
            b += c
        return b

    def recv(self):
        """Returns (opcode, payload) of a complete message."""
        data, op0 = b"", None
        while True:
            h = self._read(2)
            fin, op, masked, ln = h[0] & 0x80, h[0] & 0x0F, h[1] & 0x80, h[1] & 0x7F
            if ln == 126:
                ln = struct.unpack(">H", self._read(2))[0]
            elif ln == 127:
                ln = struct.unpack(">Q", self._read(8))[0]
            if ln > 1 << 22:
                raise EOFError
            mask = self._read(4) if masked else b"\0\0\0\0"
            pl = bytes(b ^ mask[i % 4] for i, b in enumerate(self._read(ln)))
            if op >= 8:                      # control frame
                if op == 9:
                    self.send(pl, 0xA)
                    continue
                if op == 0xA:
                    continue
                return op, pl
            if op0 is None:
                op0 = op
            data += pl
            if fin:
                return op0, data

    def send(self, data, op=2):
        n = len(data)
        h = bytes([0x80 | op]) + (bytes([n]) if n < 126 else bytes([126]) + struct.pack(">H", n) if n < 65536
                                  else bytes([127]) + struct.pack(">Q", n))
        with self.lock:
            self.sock.sendall(h + data)


def terminal(handler, server, container=None, remote_cmd=None, answer=None, argv=None):
    req = handler.headers
    key = req.get("Sec-WebSocket-Key", "")
    acc = base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()
    handler.wfile.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                         f"Sec-WebSocket-Accept: {acc}\r\n\r\n").encode())
    handler.wfile.flush()
    ws = WS(handler.connection)
    pid, fd = pty.fork()
    if pid == 0:                                         # child: the ssh session
        os.environ["TERM"] = "xterm-256color"
        if argv:                                         # e.g. kubectl exec -it … (Kubernetes page)
            try:
                os.execvp(argv[0], argv)
            finally:
                os._exit(127)
        cmd = ssh_argv(server)
        i = cmd.index("BatchMode=yes"); del cmd[i - 1:i + 1]   # allow interactive prompts (passwords, host keys)
        remote = []
        if container:   # interactive shell inside a container (sudo asks its password in the terminal if needed)
            dk = "docker" if INFO.get(server, {}).get("docker", True) else "sudo docker"
            remote = [f"{dk} exec -it {q(container)} sh -c " + q("command -v bash >/dev/null && exec bash || exec sh")]
        if remote_cmd:
            remote = [remote_cmd]
        try:
            os.execvp("ssh", cmd[:-len(target(server))] + ["-tt"] + target(server) + remote)
        finally:
            os._exit(127)
    alive = True
    ans = {"want": answer, "buf": b"", "until": time.time() + 120}   # answer one prompt (the mysql password) once

    def pump():                                          # pty -> browser
        nonlocal alive
        try:
            while alive:
                r, _, _ = select.select([fd], [], [], 0.5)
                if r:
                    try:
                        b = os.read(fd, 65536)
                    except OSError:
                        b = b""
                    if not b:
                        break
                    ws.send(b)
                    if ans["want"]:
                        ans["buf"] = (ans["buf"] + b)[-256:]
                        if ans["want"][0] in ans["buf"]:
                            os.write(fd, ans["want"][1] + b"\r")
                            ans["want"] = None
                        elif time.time() > ans["until"]:
                            ans["want"] = None
        except Exception:
            pass
        alive = False
        try:
            ws.send(b"\r\n\x1b[2m[session closed]\x1b[0m\r\n")
            ws.send(b"", 8)
        except Exception:
            pass

    t = threading.Thread(target=pump, daemon=True); t.start()
    try:
        while alive:
            op, pl = ws.recv()
            if op == 8:
                break
            if not pl:
                continue
            if pl[:1] == b"\x01":                         # resize: \x01{"c":cols,"r":rows}
                try:
                    j = json.loads(pl[1:]); fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", int(j["r"]), int(j["c"]), 0, 0))
                except (ValueError, KeyError, OSError):
                    pass
            else:                                        # keystrokes
                os.write(fd, pl[1:] if pl[:1] == b"\x00" else pl)
    except (EOFError, OSError, ConnectionError):
        pass
    finally:
        alive = False
        try:
            os.killpg(pid, signal.SIGHUP)        # the whole session (pty.fork made the child a group leader), e.g. kubectl under sh
        except OSError:
            try:
                os.kill(pid, signal.SIGHUP)
            except OSError:
                pass
        try:
            os.waitpid(pid, 0)
        except OSError:
            pass
        try:
            os.close(fd)
        except OSError:
            pass
        handler.close_connection = True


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


ROUTES["/api/ls"] = r_ls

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
              'T=$(mktemp "${TMPDIR:-/tmp}/dynakube.XXXXXX") || exit 70; cat > "$T"; '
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
    if op == "check":
        rc, out, err = drun(s, pre + " config -q 2>&1", timeout=120)
        return {**t, "cmd": shown, "valid": rc == 0, "output": (text(out) + err).strip()}
    if op not in ("up", "pull"):
        raise RemoteError("bad compose command")
    guard(d, s, f"docker compose {'pull + ' if op == 'pull' else ''}up -d ({t['project'] or t['workdir']})")
    cmd = f"{pre} config -q 2>&1 && " + (f"{pre} pull 2>&1 && " if op == "pull" else "") + f"{pre} up -d 2>&1; r=$?; {pre} ps 2>&1; exit $r"
    return {**t, "cmd": shown, **out_of(*drun(s, cmd, timeout=900))}


ROUTES.update({"/api/fread": r_fread, "/api/fdiff": r_fdiff, "/api/fwrite": r_fwrite, "/api/fcompose": r_fcompose})


def r_protect(d):
    s, on = d.get("server"), bool(d.get("on"))
    if s not in servers():
        raise RemoteError("unknown server")
    p = protected()
    if not on and s in p:
        guard(d, s, "turn off protection")
    (p.add if on else p.discard)(s)
    save_protected(p)
    return {"on": on}


def r_keep(d):
    s, on = d.get("server"), bool(d.get("on"))
    if s not in servers():
        raise RemoteError("unknown server")
    (KEEP.add if on else KEEP.discard)(s)
    save_keep()
    ssh_close(s)             # the open connection was made with the old setting
    if on:
        threading.Thread(target=probe, args=(s,), daemon=True).start()
    return {"on": on}


# ---- port forwarding: a remote port of a server on localhost (ssh -L), while DynaKube runs ----
TUNNELS = {}      # id -> {"server", "lport", "rhost", "rport", "proc", "err", "started"}
TUN_LOCK = threading.Lock()


def _port_free(p):
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", p))
        return s.getsockname()[1]
    except OSError:
        return 0
    finally:
        s.close()


def _tun_pub(i, t):
    alive = t["proc"].poll() is None
    return {"id": i, "server": t["server"], "lport": t["lport"], "rhost": t["rhost"], "rport": t["rport"],
            "alive": alive, "err": "" if alive else (t["err"].strip().splitlines() or ["stopped"])[-1], "started": t["started"]}


def _tun_start(server, lport, rhost, rport):
    # its own connection (not the shared one): it must not keep the shared connection open, nor die with it
    argv = (["ssh", "-o", "ControlMaster=no", "-o", "ControlPath=none"] + SSH[1:] +
            ["-N", "-o", "ExitOnForwardFailure=yes", "-L", f"127.0.0.1:{lport}:{'[' + rhost + ']' if ':' in rhost else rhost}:{rport}"] + target(server))
    pr = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    t = {"server": server, "lport": lport, "rhost": rhost, "rport": rport, "proc": pr, "err": "", "started": time.time()}

    def drain():
        for line in pr.stderr:
            t["err"] = (t["err"] + line.decode("utf-8", "replace"))[-2000:]
    threading.Thread(target=drain, daemon=True).start()
    for _ in range(40):            # up to ~8 s: wait until the local port answers or ssh gives up
        if pr.poll() is not None:
            time.sleep(.1)
            raise RemoteError(f"{server}: " + ((t["err"].strip().splitlines() or ["ssh exited"])[-1]))
        c = socket.socket(); c.settimeout(.2)
        try:
            c.connect(("127.0.0.1", lport)); c.close(); return t
        except OSError:
            c.close(); time.sleep(.2)
    pr.kill()
    raise RemoteError(f"{server}: the tunnel did not come up (timed out)")


def tunnels_close():
    for t in list(TUNNELS.values()):
        if t["proc"].poll() is None:
            t["proc"].terminate()


def r_tunnel(d):
    op = d.get("op", "list")
    if op == "list":
        with TUN_LOCK:
            return {"tunnels": [_tun_pub(i, t) for i, t in TUNNELS.items()]}
    if op in ("stop", "forget"):
        with TUN_LOCK:
            t = TUNNELS.get(d.get("id"))
            if not t:
                raise RemoteError("no such tunnel")
            if t["proc"].poll() is None:
                t["proc"].terminate()
                try:
                    t["proc"].wait(3)
                except subprocess.TimeoutExpired:
                    t["proc"].kill()
            if op == "forget":
                TUNNELS.pop(d["id"], None)
            return {"tunnels": [_tun_pub(i, t) for i, t in TUNNELS.items()]}
    server = d.get("server")
    if server not in servers():
        raise RemoteError("unknown server")
    if op == "ports":              # what listens on the server, to pick from
        rc, out, err = ssh(server, "ss -ltnH 2>/dev/null || netstat -ltn 2>/dev/null", timeout=20)
        ports = {}
        for line in out.decode("utf-8", "replace").splitlines():
            f = line.split()
            for i in range(len(f) - 1):        # local address = the field before the peer address (…:* )
                m = re.fullmatch(r"\[?(.*?)\]?:(\d{1,5})", f[i])
                if m and re.fullmatch(r".*:(\d+|\*)", f[i + 1]):
                    a, pnum = m.group(1).split("%")[0], int(m.group(2))
                    if pnum not in ports or a in ("127.0.0.1", "::1", "localhost"):
                        ports[pnum] = a
                    break
        return {"ports": [{"port": k, "addr": v} for k, v in sorted(ports.items()) if k < 32768]}   # not client-side ephemeral ports
    if op != "start":
        raise RemoteError("bad op")
    try:
        rport, lport = int(d.get("rport") or 0), int(d.get("lport") or 0)
    except (TypeError, ValueError):
        raise RemoteError("ports must be numbers")
    rhost = str(d.get("rhost") or "127.0.0.1").strip()
    if not 0 < rport < 65536 or not 0 <= lport < 65536:
        raise RemoteError("port must be 1-65535")
    if not re.fullmatch(r"[A-Za-z0-9._:-]{1,253}", rhost):
        raise RemoteError("remote host: an IP or hostname")
    with TUN_LOCK:
        for i, t in TUNNELS.items():
            if t["proc"].poll() is None and (t["server"], t["rhost"], t["rport"]) == (server, rhost, rport) and lport in (0, t["lport"]):
                return {"tunnel": _tun_pub(i, t), "existed": True}
    if lport:
        if lport < 1024:
            raise RemoteError("local port: use 1024 or higher")
        if not _port_free(lport):
            raise RemoteError(f"local port {lport} is already in use on this computer")
    else:                          # the same number if it is free here, else any free port
        lport = (rport >= 1024 and _port_free(rport)) or _port_free(0)
    t = _tun_start(server, lport, rhost, rport)
    with TUN_LOCK:
        i = secrets.token_hex(4)
        TUNNELS[i] = t
        return {"tunnel": _tun_pub(i, t)}


# ---- app lock: a PIN asked when DynaKube starts and after some idle minutes ----
LOCK_JSON = os.path.join(CONF, "lock.json")


def _load_lock():
    try:
        v = json.load(open(LOCK_JSON))
        return v if v.get("hash") and v.get("salt") else None
    except (OSError, ValueError, AttributeError):
        return None


APPLOCK = _load_lock()
LOCKED = APPLOCK is not None
LOCK_FAIL = {"n": 0, "until": 0.0}


def _pin_hash(pin, salt):
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), 200_000).hex()


def _pin_ok(pin):
    return bool(APPLOCK) and hmac.compare_digest(_pin_hash(str(pin or ""), APPLOCK["salt"]), APPLOCK["hash"])


def _pin_check(pin):
    """Wrong PINs: after 5 in a row, wait 30 s (doubling)."""
    now = time.time()
    if LOCK_FAIL["until"] > now:
        raise RemoteError(f"too many wrong PINs - try again in {int(LOCK_FAIL['until'] - now) + 1}s")
    if _pin_ok(pin):
        LOCK_FAIL["n"] = 0
        return
    LOCK_FAIL["n"] += 1
    if LOCK_FAIL["n"] >= 5:
        LOCK_FAIL["until"] = now + 30 * 2 ** min(6, LOCK_FAIL["n"] - 5)
    time.sleep(.6)
    raise RemoteError("wrong PIN")


def r_lock(d):
    global APPLOCK, LOCKED
    op = d.get("op", "status")
    if op == "unlock":
        if LOCKED:
            _pin_check(d.get("pin"))
            LOCKED = False
    elif op == "lock":
        if APPLOCK:
            LOCKED = True
    elif op in ("set", "off"):
        if LOCKED:
            raise RemoteError("locked")
        if APPLOCK:                   # changing or turning off needs the current PIN
            _pin_check(d.get("old"))
        if op == "off":
            APPLOCK = None
            try:
                os.remove(LOCK_JSON)
            except OSError:
                pass
        else:
            pin = str(d.get("pin") or "")
            if not re.fullmatch(r"\S{4,32}", pin):
                raise RemoteError("PIN: 4-32 characters, no spaces")
            try:
                idle = int(d.get("idle") if d.get("idle") is not None else (APPLOCK or {}).get("idle", 10))
            except (TypeError, ValueError):
                raise RemoteError("idle minutes must be a number")
            if not 0 <= idle <= 1440:
                raise RemoteError("idle minutes: 0-1440")
            salt = secrets.token_hex(16)
            APPLOCK = {"salt": salt, "hash": _pin_hash(pin, salt), "idle": idle}
            _write_json(LOCK_JSON, APPLOCK)
            os.chmod(LOCK_JSON, 0o600)
    elif op == "idle":
        if LOCKED or not APPLOCK:
            raise RemoteError("locked" if LOCKED else "app lock is off")
        idle = int(d.get("idle") or 0)
        if not 0 <= idle <= 1440:
            raise RemoteError("idle minutes: 0-1440")
        APPLOCK["idle"] = idle
        _write_json(LOCK_JSON, APPLOCK)
    return {"enabled": bool(APPLOCK), "locked": LOCKED, "idle": (APPLOCK or {}).get("idle", 10), "file": LOCK_JSON}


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
    """Stream the request body into DIR/.NAME.dynakube-up.PID on the server (sudo only if the folder needs it),
    check size + sha256, then move it into place keeping the owner and mode of a replaced file."""
    s, D = tk["server"], tk["dir"]
    pre, stdin = _sudo_pre(s, lazy=True)
    script = (f'D={q(D)}; N={q(name)}; L={int(length)}; O={1 if overwrite else 0}; P="$D/$N"; T="$D/.$N.dynakube-up.$$"; '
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


ROUTES.update({"/api/chmod": r_chmod, "/api/lock": r_lock, "/api/tunnel": r_tunnel, "/api/settings": r_settings, "/api/tag": r_tag, "/api/keep": r_keep, "/api/protect": r_protect, "/api/upcheck": r_upcheck})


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


ROUTES.update({"/api/xcheck": r_xcheck, "/api/xfer": r_xfer, "/api/xfer_status": r_xfer_status})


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


# ---- systemd services ----
UNIT_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9@._:\\-]{0,200}\.service")


def r_svc(d):
    s = d.get("server")
    if s not in servers():
        raise RemoteError("unknown server")
    rc, out, err = srun(s, "systemctl list-units --type=service --all --no-legend --no-pager --plain 2>&1; echo @@FILES; "
                           "systemctl list-unit-files --type=service --no-legend --no-pager 2>/dev/null", timeout=40, lazy=True)
    o = text(out)
    if "@@FILES" not in o or (rc != 0 and not o.split("@@FILES")[0].strip()):
        raise RemoteError("systemctl not available on this server: " + (o + err).strip()[:300])
    units, files = o.split("@@FILES", 1)
    en = {}
    for l in files.splitlines():
        f = l.split()
        if len(f) >= 2:
            en[f[0]] = f[1]
    items, seen = [], set()
    for l in units.splitlines():
        f = l.split(None, 4)
        if len(f) >= 4 and f[0].endswith(".service"):
            if f[1] == "not-found" and f[2] != "failed":
                continue
            seen.add(f[0])
            items.append({"unit": f[0], "load": f[1], "active": f[2], "sub": f[3], "desc": f[4] if len(f) > 4 else "",
                          "enabled": en.get(f[0], "")})
    for u, e in en.items():   # enabled units that are not loaded (never started)
        if u not in seen and "@" not in u and e == "enabled":
            items.append({"unit": u, "load": "loaded", "active": "inactive", "sub": "dead", "desc": "", "enabled": e})
    return {"items": items, "sudo": INFO.get(s, {}).get("sudo")}


def r_svc_action(d):
    s, u, a = d.get("server"), d.get("unit") or "", d.get("action")
    if s not in servers():
        raise RemoteError("unknown server")
    if not UNIT_RE.fullmatch(u):
        raise RemoteError("bad service name")
    if a in ("start", "stop", "restart", "reload"):
        guard(d, s, f"{a} service {u}")
        cmd = f"$S systemctl {a} {q(u)} 2>&1; r=$?; echo \"now: $(systemctl is-active {q(u)})\"; exit $r"
        lazy = False
    elif a == "status":
        cmd = f"SYSTEMD_COLORS=0 systemctl status {q(u)} --no-pager -l -n 0 2>&1; true"
        lazy = True
    elif a == "logs":
        n = max(20, min(int(d.get("tail", 300)), 10000))
        cmd = f"$S journalctl -u {q(u)} -n {n} --no-pager 2>&1"
        lazy = False     # full journal needs sudo; asks for the password if not unlocked yet
    else:
        raise RemoteError("bad action")
    return out_of(*srun(s, cmd, timeout=120, lazy=lazy))


ROUTES.update({"/api/cls": r_cls, "/api/svc": r_svc, "/api/svc_action": r_svc_action})


# ---- MySQL / MariaDB: list databases, export to a .sql.gz on the server, import a .sql / .sql.gz ----
# Database passwords stay in memory only and reach mysql through stdin + MYSQL_PWD, never on a command line.
DB_CREDS = {}     # (server, inst) -> {"user", "pw", "host", "port", "sudo"}
DB_JOBS = {}      # export job id -> (server, partial file path) for progress
DB_DIR = "dynakube-db-backups"            # in the ssh user's home on the server
# backups made before the renames (~/adheera-db-backups, ~/dctl-db-backups) move to the new folder the first time a server is opened
DB_MIG = "".join(f'[ -d "$HOME/{o}-db-backups" ] && [ ! -L "$HOME/{o}-db-backups" ] && [ ! -e "$HOME/{DB_DIR}" ] && mv "$HOME/{o}-db-backups" "$HOME/{DB_DIR}" 2>/dev/null; '
                 for o in ("adheera", "dctl"))
DB_IMG_RE = re.compile(r"(mysql|mariadb|percona)(-server)?(:|@|$)")
DB_CNAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
DB_NAME_RE = re.compile(r"[^`\x00-\x1f/\\-][^`\x00-\x1f/\\]{0,63}")
DB_SYSTEM = {"mysql", "information_schema", "performance_schema", "sys"}
# inside the container, with no login saved: use the root password the image was started with
DB_AUTO = ('if [ -z "$U" ]; then U=root; P="${MYSQL_ROOT_PASSWORD:-$MARIADB_ROOT_PASSWORD}"; '
           'for f in "$MYSQL_ROOT_PASSWORD_FILE" "$MARIADB_ROOT_PASSWORD_FILE"; do '
           'if [ -z "$P" ] && [ -n "$f" ] && [ -r "$f" ]; then P=$(cat "$f"); fi; done; '
           'if [ -z "$P" ] && [ -z "$MYSQL_ALLOW_EMPTY_PASSWORD$MARIADB_ALLOW_EMPTY_ROOT_PASSWORD" ] && [ -n "$MYSQL_USER$MARIADB_USER" ]; then '
           'U="${MYSQL_USER:-$MARIADB_USER}"; P="${MYSQL_PASSWORD:-$MARIADB_PASSWORD}"; fi; fi; ')
DB_CLIENT = ('if [ -n "$P" ]; then MYSQL_PWD="$P"; export MYSQL_PWD; fi; unset P; '
             'M=$(command -v mysql || command -v mariadb); MD=$(command -v mysqldump || command -v mariadb-dump); '
             'if [ -z "$M" ]; then echo "no mysql client (mysql or mariadb) found" >&2; exit 69; fi; '
             'set -- ${U:+"-u$U"} ${H:+"-h$H"} ${PT:+"-P$PT"}; ')
DB_LIST_OP = ('$X "$M" "$@" -N -B -e "SELECT \'@@V\', VERSION(), CURRENT_USER(); '
              'SELECT s.schema_name, COALESCE(SUM(t.data_length + t.index_length), 0), COUNT(t.table_name) '
              'FROM information_schema.schemata s LEFT JOIN information_schema.tables t ON t.table_schema = s.schema_name '
              'GROUP BY s.schema_name ORDER BY s.schema_name"')


def _db_inst(d):
    s, inst = d.get("server"), str(d.get("inst") or "")
    if s not in servers():
        raise RemoteError("unknown server")
    if inst != "host" and not (inst.startswith("c:") and DB_CNAME_RE.fullmatch(inst[2:])):
        raise RemoteError("unknown database")
    return s, inst


def _db_name(n, what="database"):
    n = str(n or "")
    if not DB_NAME_RE.fullmatch(n) or n != n.strip():
        raise RemoteError(f"bad {what} name: {n[:70]!r}")
    return n


def _db_run(s, inst, op, feed="", outer="", timeout=120, extra=b""):
    """Run `op` where mysql lives (in the container, or on the server) with the login set up.
    The password goes as the first stdin line, then whatever `feed` prints (the .sql to import)."""
    c = DB_CREDS.get((s, inst))
    inner = (f"IFS= read -r P; U={q((c or {}).get('user', ''))}; H={q((c or {}).get('host', ''))}; "
             f"PT={q((c or {}).get('port', ''))}; " + ("" if c or inst == "host" else DB_AUTO) + DB_CLIENT + op)
    src = '{ printf "%s\\n" "$DBPW"; ' + (feed + "; " if feed else "") + "}"
    if inst == "host":
        run = ('X="$S" ' if c and c.get("sudo") else "X= ") + "sh -c " + q(inner)
        lazy = not (c and c.get("sudo"))
    else:
        run = f"$DK exec -i {q(inst[2:])} env X= sh -c {q(inner)}"
        lazy = not need_docker_root(s)
    script = f'IFS= read -r DBPW; {DB_MIG}B="$HOME"/{DB_DIR}; ' + (outer or "@@PIPE").replace("@@PIPE", f"{src} | {run}")
    return srun(s, script, timeout=timeout, lazy=lazy, data=(((c or {}).get("pw") or "") + "\n").encode() + extra)


def _db_err(err, out=b""):
    t = (err.decode("utf-8", "replace") if isinstance(err, bytes) else err).strip()
    lines = [l for l in t.splitlines() if l.strip() and "Using a password on the command line" not in l
             and "Deprecated program name" not in l and not l.startswith("@@")]
    return "\n".join(lines[-12:])


def _db_list(s, inst):
    rc, out, err = _db_run(s, inst, DB_LIST_OP, timeout=60)
    res = {"inst": inst, "ok": False, "dbs": [], "version": "", "user": ""}
    if rc != 0:
        e = _db_err(err)
        res["error"] = e or f"mysql exited with {rc}"
        res["need_login"] = rc != 69 and ("ERROR 1045" in e or "ERROR 1698" in e or "Access denied" in e
                                         or "ERROR 2002" in e or "ERROR 2003" in e or "ERROR 1044" in e)
        return res
    for line in out.decode("utf-8", "replace").splitlines():
        f = line.split("\t")
        if f[0] == "@@V" and len(f) >= 3:
            res["version"], res["user"] = f[1], f[2]
        elif len(f) == 3:
            try:
                res["dbs"].append({"name": f[0], "size": int(f[1]), "tables": int(f[2]), "system": f[0].lower() in DB_SYSTEM})
            except ValueError:
                pass
    res["ok"] = True
    return res


def r_db_list(d):
    s = d.get("server")
    if s not in servers():
        raise RemoteError("unknown server")
    rc, out, err = srun(s, DB_MIG + 'C=$(command -v mysql || command -v mariadb); echo "@@CLI $C"; '
                           'if [ -S /var/run/mysqld/mysqld.sock ] || [ -S /run/mysqld/mysqld.sock ] || [ -S /var/lib/mysql/mysql.sock ] '
                           '|| systemctl is-active --quiet mysql mysqld mariadb 2>/dev/null; then echo @@SRV; fi; '
                           f'echo "@@DIR $HOME/{DB_DIR}"; '
                           'command -v docker >/dev/null 2>&1 && $DK ps --format "{{.Names}}\t{{.Image}}" 2>/dev/null',
                        timeout=40, lazy=not need_docker_root(s) if INFO.get(s, {}).get("hasdocker", True) else True)
    txt = out.decode("utf-8", "replace")
    cli, srv, bdir, found = "", False, "", []
    for line in txt.splitlines():
        if line.startswith("@@CLI"):
            cli = line[6:].strip()
        elif line == "@@SRV":
            srv = True
        elif line.startswith("@@DIR "):
            bdir = line[6:]
        elif "\t" in line:
            name, img = line.split("\t", 1)
            if DB_IMG_RE.match(img.rsplit("/", 1)[-1]) and DB_CNAME_RE.fullmatch(name):
                found.append({"inst": "c:" + name, "label": name, "image": img, "kind": "container"})
    if cli and (srv or (s, "host") in DB_CREDS):
        found.append({"inst": "host", "label": "MySQL on this server", "image": cli, "kind": "host"})
    with ThreadPoolExecutor(4) as ex:
        lists = list(ex.map(lambda i: _db_list(s, i["inst"]), found))
    for i, l in zip(found, lists):
        i.update(l)
        c = DB_CREDS.get((s, i["inst"]))
        i["login"] = ({"user": c.get("user", ""), "host": c.get("host", ""), "port": c.get("port", ""), "sudo": bool(c.get("sudo"))}
                      if c else None)
    return {"instances": found, "hostcli": bool(cli), "dir": bdir}


def r_db_login(d):
    s, inst = _db_inst(d)
    if d.get("forget"):
        DB_CREDS.pop((s, inst), None)
        return {}
    c = {k: str(d.get(k) or "").strip() for k in ("user", "host", "port")}
    c["pw"], c["sudo"] = str(d.get("pw") or ""), bool(d.get("sudo")) and inst == "host"
    if any("\n" in v or "\0" in v for v in c.values() if isinstance(v, str)):
        raise RemoteError("line breaks are not allowed in the login")
    if c["port"] and not c["port"].isdigit():
        raise RemoteError("the port must be a number")
    if c["host"] and not re.fullmatch(r"[A-Za-z0-9._:-]{1,253}", c["host"]):
        raise RemoteError("bad database host")
    old = DB_CREDS.get((s, inst))
    DB_CREDS[(s, inst)] = c
    r = _db_list(s, inst)
    if not r["ok"]:
        if old:
            DB_CREDS[(s, inst)] = old
        else:
            DB_CREDS.pop((s, inst), None)
        raise RemoteError(r.get("error") or "login failed")
    return {}


def db_shell_cmd(s, inst, dbn=""):
    """Interactive mysql client for the web terminal, with the same login as the Databases dialog.
    A saved password is typed into mysql's own "Enter password:" prompt (never on a command line or in the env of ssh)."""
    s, inst = _db_inst({"server": s, "inst": inst})
    c = DB_CREDS.get((s, inst))
    db = (" " + q(_db_name(dbn))) if dbn else ""
    pw = (c or {}).get("pw") or ""
    inner = (f"X=; P=; U={q((c or {}).get('user', ''))}; H={q((c or {}).get('host', ''))}; PT={q((c or {}).get('port', ''))}; "
             + ("" if c or inst == "host" else DB_AUTO) + DB_CLIENT
             + 'exec $X "$M" "$@"' + (" -p" if pw else "") + db)
    if inst == "host":
        cmd = "sh -c " + q(inner.replace("X=; ", "X=sudo; ", 1) if c and c.get("sudo") else inner)
    else:   # sudo asks its own password in the terminal when docker needs root
        dk = "docker" if INFO.get(s, {}).get("docker", True) else "sudo docker"
        cmd = f"{dk} exec -it {q(inst[2:])} sh -c {q(inner)}"
    return cmd, ((b"Enter password:", pw.encode()) if pw else None)


def _db_fname(label, db):
    safe = lambda x: re.sub(r"[^A-Za-z0-9_.-]+", "_", x).strip("._") or "db"
    return f"{safe(db) if db else 'all-databases'}-{safe(label)}-{time.strftime('%Y%m%d-%H%M%S')}.sql.gz"


def _db_dump(s, inst, db, label, job=None):
    name = _db_fname(label, db)
    # "all" = every database except the system ones (mysql holds users/passwords: restoring it elsewhere would replace them)
    what = q(db) if db else ('--events --databases $($X "$M" "$@" -N -B -e "SELECT schema_name FROM information_schema.schemata '
                             'WHERE schema_name NOT IN (\'mysql\',\'information_schema\',\'performance_schema\',\'sys\')")')
    # --no-tablespaces: MySQL 8 needs the PROCESS privilege otherwise; GTID lines would break importing elsewhere
    op = ('G=; "$MD" --help 2>/dev/null | grep -q -- --set-gtid-purged && G=--set-gtid-purged=OFF; '
          '$X "$MD" "$@" $G --single-transaction --quick --routines --triggers --hex-blob --no-tablespaces '
          f'--default-character-set=utf8mb4 {what}; echo "@@RC $?" >&2')
    outer = (f'mkdir -p "$B" && chmod 700 "$B" || exit 75; F="$B"/{q(name)}; T="$B"/.{q(name)}.part; '
             f'echo "@@PATH $F"; (@@PIPE) 2>"$T.err" | gzip -c > "$T"; '
             'if grep -q "^@@RC 0$" "$T.err" && [ -s "$T" ]; then mv -f "$T" "$F"; chmod 600 "$F"; echo "@@SIZE $(stat -c %s "$F")"; '
             'grep -v "^@@RC" "$T.err" >&2; rm -f "$T.err"; else grep -v "^@@RC" "$T.err" >&2; rm -f "$T" "$T.err"; exit 1; fi')
    if job:
        DB_JOBS[str(job)[:64]] = (s, name)
    try:
        rc, out, err = _db_run(s, inst, op, outer=outer, timeout=6 * 3600)
    finally:
        if job:
            DB_JOBS.pop(str(job)[:64], None)
    info = dict(l[2:].split(" ", 1) for l in out.decode("utf-8", "replace").splitlines() if l.startswith("@@") and " " in l)
    if rc == 75:
        raise RemoteError(f"could not create ~/{DB_DIR} on the server")
    if rc != 0 or "SIZE" not in info:
        raise RemoteError("export failed: " + (_db_err(err) or f"exit {rc}"))
    return {"path": info.get("PATH", ""), "name": name, "size": int(info["SIZE"]), "warn": _db_err(err)}


def r_db_export(d):
    s, inst = _db_inst(d)
    db = _db_name(d["db"]) if d.get("db") else ""
    return _db_dump(s, inst, db, inst[2:] if inst != "host" else s, d.get("job"))


def r_db_progress(d):
    j = DB_JOBS.get(str(d.get("job") or "")[:64])
    if not j:
        return {"size": None}
    rc, out, err = srun(j[0], f'stat -c %s "$HOME"/{DB_DIR}/.{q(j[1])}.part 2>/dev/null', timeout=20, lazy=True)
    t = out.decode().strip()
    return {"size": int(t) if t.isdigit() else 0}


def r_db_files(d):
    s = d.get("server")
    if s not in servers():
        raise RemoteError("unknown server")
    rc, out, err = srun(s, f'B="$HOME"/{DB_DIR}; if [ "{1 if d.get("mk") else 0}" = 1 ]; then mkdir -p "$B" && chmod 700 "$B"; fi; '
                           'echo "@@DIR $B"; [ -d "$B" ] && cd "$B" && for f in *.sql *.sql.gz; do [ -f "$f" ] && '
                           'printf "%s\\t%s\\t%s\\n" "$(stat -c %s "$f")" "$(stat -c %Y "$f")" "$f"; done; true', timeout=30, lazy=True)
    res = {"dir": "", "files": []}
    for line in out.decode("utf-8", "replace").splitlines():
        if line.startswith("@@DIR "):
            res["dir"] = line[6:]
        else:
            f = line.split("\t", 2)
            if len(f) == 3 and f[0].isdigit():
                res["files"].append({"size": int(f[0]), "mtime": int(f[1]), "name": f[2]})
    res["files"].sort(key=lambda x: -x["mtime"])
    return res


def r_db_rmfile(d):
    s = d.get("server")
    if s not in servers():
        raise RemoteError("unknown server")
    n = _upname(d.get("name"))
    if not (n.endswith(".sql") or n.endswith(".sql.gz")):
        raise RemoteError("only .sql / .sql.gz files can be deleted here")
    guard(d, s, f"delete the backup file {n}")
    rc, out, err = srun(s, f'rm -f -- "$HOME"/{DB_DIR}/{q(n)}', timeout=30, lazy=True)
    if rc != 0:
        raise RemoteError(err.decode("utf-8", "replace").strip()[-300:] or "delete failed")
    return {}


def r_db_import(d):
    s, inst = _db_inst(d)
    db, n = _db_name(d.get("db")), _upname(d.get("file"))
    if not (n.endswith(".sql") or n.endswith(".sql.gz")):
        raise RemoteError("choose a .sql or .sql.gz file")
    F = f'"$HOME"/{DB_DIR}/{q(n)}'
    unz = "gzip -dc" if n.endswith(".gz") else "cat"
    if d.get("check"):
        rc, out, err = srun(s, f'F={F}; [ -f "$F" ] || {{ echo "@@ERR not found"; exit 0; }}; echo "@@SIZE $(stat -c %s "$F")"; '
                               f'{unz} < "$F" 2>/dev/null | head -c 4000000 | grep -m3 -aiE "^(USE |CREATE DATABASE)" | cut -c1-200', timeout=60, lazy=True)
        t = out.decode("utf-8", "replace").splitlines()
        if any(l.startswith("@@ERR") for l in t):
            raise RemoteError(f"{n} is not in ~/{DB_DIR} on the server")
        size = next((int(l[7:]) for l in t if l.startswith("@@SIZE ")), 0)
        return {"size": size, "switches": [l for l in t if not l.startswith("@@")]}
    guard(d, s, f"import {n} into the database {db}")
    backup = None
    if d.get("backup") and not d.get("create"):
        backup = _db_dump(s, inst, db, (inst[2:] if inst != "host" else s) + "-before-import")
    pre = (f'$X "$M" "$@" -e {q("CREATE DATABASE IF NOT EXISTS `" + db + "`")} || exit $?; ' if d.get("create") else "")
    op = pre + f'exec $X "$M" "$@" --default-character-set=utf8mb4 --database={q(db)}'
    t0 = time.time()
    rc, out, err = _db_run(s, inst, op, feed=f'{unz} < {F}', timeout=6 * 3600)
    if rc != 0:
        raise RemoteError("the import stopped at this error (statements before it were applied, nothing after it):\n" + (_db_err(err) or f"exit {rc}")
                          + (f"\n\nA backup from before the import is on the server: {backup['path']}" if backup else ""))
    return {"secs": round(time.time() - t0, 1), "backup": backup, "warn": _db_err(err)}



# ---- SQL query runner: read-only by default (only SELECT/SHOW/... and inside a READ ONLY transaction) ----
SQL_RO = {"select", "show", "desc", "describe", "explain", "with", "help"}
SQL_WRITE_COUNT = {"insert", "update", "delete", "replace"}
XML_BAD = re.compile("[^\u0009\u000a\u000d\u0020-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def sql_split(sql):
    """Split on ; outside quotes and comments. Returns the statements without comments-only parts."""
    out, cur, i, n = [], [], 0, len(sql)
    while i < n:
        c = sql[i]
        if c in "'\"`":
            j = i + 1
            while j < n and sql[j] != c:
                j += 2 if sql[j] == "\\" and c != "`" else 1
            cur.append(sql[i:j + 1]); i = j + 1; continue
        if c == "#" or (c == "-" and sql[i:i + 2] == "--" and (i + 2 >= n or sql[i + 2] in " \t\r\n")):
            j = sql.find("\n", i); j = n if j < 0 else j
            cur.append(" "); i = j; continue
        if c == "/" and sql[i:i + 2] == "/*":
            j = sql.find("*/", i + 2); j = n if j < 0 else j + 2
            cur.append(" "); i = j; continue
        if c == ";":
            out.append("".join(cur)); cur = []; i += 1; continue
        cur.append(c); i += 1
    out.append("".join(cur))
    return [x.strip() for x in out if x.strip()]


def _sql_kw(st):
    m = re.match(r"[\s(]*([A-Za-z]+)", st)
    return m.group(1).lower() if m else ""


def _sql_parse(xml_text, maxrows):
    import xml.etree.ElementTree as ET
    body = re.sub(r"<\?xml[^>]*\?>", "", XML_BAD.sub("�", xml_text))
    p = ET.XMLPullParser(events=("start", "end"))
    res, cur, row, truncated = [], None, None, False
    try:
        p.feed("<all>" + body + "</all>")
        p.close()
    except ET.ParseError:
        truncated = True

    def events():                  # stops quietly where the XML breaks (output cut off)
        nonlocal truncated
        try:
            yield from p.read_events()
        except ET.ParseError:
            truncated = True
    for ev, el in events():
        tag = el.tag.split("}")[-1]
        if ev == "start" and tag == "resultset":
            cur = {"statement": (el.get("statement") or "")[:500], "cols": [], "rows": [], "more": 0}
            res.append(cur)
        elif ev == "start" and tag == "row" and cur is not None:
            row = []
        elif ev == "end" and tag == "field" and row is not None:
            name = el.get("name") or ""
            if len(cur["rows"]) == 0 and name not in cur["cols"]:
                cur["cols"].append(name)
            nil = any(k.endswith("nil") and v == "true" for k, v in el.attrib.items())
            row.append(None if nil else (el.text or ""))
            el.clear()
        elif ev == "end" and tag == "row" and cur is not None and row is not None:
            if len(cur["rows"]) < maxrows:
                cur["rows"].append([v if v is None or len(v) <= 4000 else v[:4000] + "…" for v in row])
            else:
                cur["more"] += 1
            row = None
    return res, truncated


def r_db_query(d):
    s, inst = _db_inst(d)
    db = _db_name(d["db"]) if d.get("db") else ""
    sql = str(d.get("sql") or "")
    if len(sql) > 500_000:
        raise RemoteError("the SQL is too long (max 500 KB here; import a .sql file instead)")
    stmts = sql_split(sql)
    if not stmts:
        raise RemoteError("nothing to run")
    if len(stmts) > 200:
        raise RemoteError("too many statements (max 200 here; import a .sql file instead)")
    write = bool(d.get("write"))
    maxrows = max(1, min(int(d.get("limit") or 1000), 10000))
    if not write:
        for st in stmts:
            k = _sql_kw(st)
            if (k not in SQL_RO or re.search(r"\binto\s+(outfile|dumpfile)\b", st, re.I)
                    or (k == "with" and re.search(r"\b(update|delete|insert|replace)\b", st, re.I))):
                raise RemoteError(f"Read-only mode runs only SELECT, SHOW, DESCRIBE and EXPLAIN. "
                                  f"Turn on “Allow changes” to run: {st[:120]}")
        body = "SET SESSION TRANSACTION READ ONLY;\nSTART TRANSACTION READ ONLY;\n" + ";\n".join(stmts) + ";\nROLLBACK;\n"
    else:
        for st in stmts:
            danger_check(d, st, sql=True)
        guard(d, s, "run SQL that can change data" + (f" in {db}" if db else ""))
        body = "".join(st + ";\n" + (f"SELECT ROW_COUNT() AS `rows affected`;\n" if _sql_kw(st) in SQL_WRITE_COUNT else "")
                       for st in stmts)
    cap = 40_000_000
    op = (f'{{ $X "$M" "$@" --xml --quick --default-character-set=utf8mb4 {("--database=" + q(db)) if db else ""}; '
          f'echo "@@RC $?" >&2; }} | head -c {cap}')
    tmo = max(5, min(int(d.get("timeout") or 120), 3600))
    t0 = time.time()
    rc, out, err = _db_run(s, inst, op, feed="cat", timeout=tmo, extra=body.encode())
    ms = int((time.time() - t0) * 1000)
    errt = err.decode("utf-8", "replace") if isinstance(err, bytes) else err
    m = re.search(r"^@@RC (\d+)$", errt, re.M)
    mrc = int(m.group(1)) if m else rc
    results, broken = _sql_parse(out.decode("utf-8", "replace"), maxrows)
    error = re.sub(r" at line \d+", "", _db_err(errt)) if mrc != 0 else ""   # line numbers count our own wrapper lines
    if mrc == 141 or len(out) >= cap:
        error = (error + "\n" if error else "") + "output too big - stopped after 40 MB; add a LIMIT"
    return {"results": results, "error": error, "ms": ms, "write": write, "statements": len(stmts),
            "truncated": broken and not error}


def r_db_restore(d):
    """A whole dump with its own CREATE DATABASE / USE lines (e.g. an "all databases" export): run it as it is."""
    s, inst = _db_inst(d)
    n = _upname(d.get("file"))
    if not (n.endswith(".sql") or n.endswith(".sql.gz")):
        raise RemoteError("choose a .sql or .sql.gz file")
    guard(d, s, f"restore {n} (every database in the file)")
    if not d.get("danger_ok"):
        raise Danger([f"restores every database that is in {n}: tables in it replace the ones with the same name"])
    backup = _db_dump(s, inst, "", (inst[2:] if inst != "host" else s) + "-before-restore") if d.get("backup") else None
    unz = "gzip -dc" if n.endswith(".gz") else "cat"
    t0 = time.time()
    rc, out, err = _db_run(s, inst, 'exec $X "$M" "$@" --default-character-set=utf8mb4',
                           feed=f'{unz} < "$HOME"/{DB_DIR}/{q(n)}', timeout=6 * 3600)
    if rc != 0:
        raise RemoteError("the restore stopped at this error (statements before it were applied, nothing after it):\n" + (_db_err(err) or f"exit {rc}")
                          + (f"\n\nA backup from before the restore is on the server: {backup['path']}" if backup else ""))
    return {"secs": round(time.time() - t0, 1), "backup": backup, "warn": _db_err(err)}


ROUTES.update({"/api/db_query": r_db_query, "/api/db_restore": r_db_restore, "/api/db_list": r_db_list, "/api/db_login": r_db_login, "/api/db_export": r_db_export, "/api/db_progress": r_db_progress,
               "/api/db_files": r_db_files, "/api/db_rmfile": r_db_rmfile, "/api/db_import": r_db_import})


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


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _host_ok(self):
        return self.headers.get("Host", "") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def _send(self, code, body, ctype):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, "forbidden", "text/plain")
        if urlparse(self.path).path in ("/", "/index.html"):        # "/?embed=1&server=…" = a server tab
            return self._send(200, HTML.replace("__TOKEN__", TOKEN).replace("__THEME__", SETTINGS["theme"]).replace("__ACCENT__", SETTINGS["accent"]).replace("__HC__", "1" if SETTINGS["homecheck"] else "0").replace("__NOPTY__", "true" if IS_WIN else "false").replace("__DANGER__", DANGER_JSON), "text/html; charset=utf-8")
        u = urlparse(self.path)
        if u.path in ("/icon.png", "/favicon.ico"):
            try:
                data = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.png"), "rb").read()
            except OSError:
                return self._send(404, "no icon", "text/plain")
            self.send_response(200); self.send_header("Content-Type", "image/png")
            self.send_header("Cache-Control", "max-age=86400"); self.send_header("Content-Length", str(len(data)))
            self.end_headers(); self.wfile.write(data); return
        if LOCKED and u.path in ("/export_servers", "/dl", "/ws/term"):
            return self._send(423, "DynaKube is locked - unlock it first", "text/plain")
        if u.path == "/export_servers":
            if parse_qs(u.query).get("t", [""])[0] != TOKEN:
                return self._send(403, "forbidden", "text/plain")
            body = json.dumps(export_servers(), indent=2).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Disposition", f'attachment; filename="dynakube-servers-{time.strftime("%Y%m%d")}.json"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if u.path == "/dl":
            qs = parse_qs(u.query)
            if qs.get("t", [""])[0] != TOKEN:
                return self._send(403, "forbidden", "text/plain")
            sv = qs.get("server", [""])[0]
            if sv not in servers():
                return self._send(404, "unknown server", "text/plain")
            try:
                if qs.get("c"):
                    return download_c(self, sv, qs["c"][0], qs.get("path", ["/"])[0], qs.get("k", ["file"])[0],
                                      inline=qs.get("inline", ["0"])[0] == "1")
                return download(self, sv, _clean_path(qs.get("path", [""])[0]), inline=qs.get("inline", ["0"])[0] == "1")
            except RemoteError as e:
                return self._send(400, str(e), "text/plain")
        if u.path == "/k8s_dl":
            qs = parse_qs(u.query)
            if qs.get("t", [""])[0] != TOKEN:
                return self._send(403, "forbidden", "text/plain")
            return K8S.fs_download(self, qs)
        if u.path == "/ws/term":
            if IS_WIN:
                return self._send(501, "the web terminal needs Linux, macOS or WSL", "text/plain")
            qs = parse_qs(u.query)
            origin = self.headers.get("Origin", "")
            if (qs.get("t", [""])[0] != TOKEN or origin not in (f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}")
                    or self.headers.get("Upgrade", "").lower() != "websocket"):
                return self._send(403, "forbidden", "text/plain")
            if qs.get("k8s"):
                try:
                    if qs.get("node"):
                        argv = K8S.node_shell_argv(qs["k8s"][0], qs["node"][0], qs.get("confirm", [""])[0])
                    else:
                        argv = K8S.exec_argv(qs["k8s"][0], qs.get("ns", [""])[0], qs.get("pod", [""])[0], qs.get("c", [""])[0])
                except Exception as e:
                    return self._send(400, str(e), "text/plain")
                return terminal(self, None, argv=argv)
            server = qs.get("server", [""])[0]
            if server not in servers():
                return self._send(404, "unknown server", "text/plain")
            if qs.get("db"):
                try:
                    cmd, ans = db_shell_cmd(server, qs["db"][0], qs.get("dbn", [""])[0])
                except RemoteError as e:
                    return self._send(400, str(e), "text/plain")
                return terminal(self, server, None, cmd, ans)
            ctr = qs.get("container", [""])[0] or None
            if ctr and (server, ctr) not in CONTAINERS:
                return self._send(404, "unknown container", "text/plain")
            return terminal(self, server, ctr)
        self._send(404, "not found", "text/plain")

    def do_POST(self):
        if not self._host_ok() or self.headers.get("X-DynaKube") != TOKEN:
            return self._send(403, "forbidden", "text/plain")
        u = urlparse(self.path)
        if LOCKED and u.path != "/api/lock":
            return self._send(200, json.dumps({"ok": False, "locked": True}), "application/json")
        if u.path == "/upload":
            qs = parse_qs(u.query)
            try:
                tk = UPLOADS.get(qs.get("ticket", [""])[0])
                if not tk or tk["exp"] < time.time():
                    raise RemoteError("upload expired - please try again")
                n = int(self.headers.get("Content-Length", -1))
                if n < 0:
                    raise RemoteError("missing file size")
                res = {"ok": True, **upload(self, tk, _upname(qs.get("name", [""])[0]), qs.get("overwrite", ["0"])[0] == "1", n)}
            except NeedSudo as e:
                res = {"ok": False, "need_sudo": str(e)}
            except Exception as e:
                res = {"ok": False, "error": str(e)}
            self.close_connection = True
            return self._send(200, json.dumps(res), "application/json")
        if u.path == "/k8s_up":
            n = int(self.headers.get("Content-Length", -1))
            res = K8S.fs_upload(self, parse_qs(u.query), max(n, 0)) if n >= 0 else {"ok": False, "error": "missing file size"}
            self.close_connection = True
            return self._send(200, json.dumps(res), "application/json")
        fn = ROUTES.get(self.path)
        if not fn:
            return self._send(404, "not found", "text/plain")
        try:
            n = int(self.headers.get("Content-Length", 0))
            d = json.loads(self.rfile.read(n) or b"{}")
            res = {"ok": True, **fn(d)}
        except NeedSudo as e:
            res = {"ok": False, "need_sudo": str(e)}
        except Protected as e:
            res = {"ok": False, "protected": e.server, "what": e.what}
        except Danger as e:
            res = {"ok": False, "danger": e.reasons}
        except Exception as e:
            res = {"ok": False, "error": str(e)}
        self._send(200, json.dumps(res), "application/json")


# ---- the web page: src/dynakube/web/ (index.html + css/*.css + js/*.js, joined in file-name order) ----
WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")


def build_page():
    """index.html with every stylesheet and script inlined: one request, works offline (apart from the CDN editor)."""
    rd = lambda *p: open(os.path.join(WEB, *p), encoding="utf-8").read()
    css = "".join(rd("css", f) for f in sorted(os.listdir(os.path.join(WEB, "css"))) if f.endswith(".css"))
    js = "".join(rd("js", f) for f in sorted(os.listdir(os.path.join(WEB, "js"))) if f.endswith(".js"))
    return rd("index.html").replace("/*@CSS@*/", css).replace("/*@JS@*/", js)


HTML = build_page()

import sys as _sys
from dynakube import k8s as K8S          # Kubernetes page (Lens-like)
K8S.init(_sys.modules[__name__])
ROUTES.update(K8S.ROUTES)


def _icon_path():
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.png")
    return p if os.path.exists(p) else None


def _find_chromium():
    """A Chrome / Edge / Chromium / Brave binary, for its chromeless --app window."""
    import shutil, sys
    for n in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge",
              "microsoft-edge-stable", "brave-browser", "msedge", "chrome"):
        p = shutil.which(n)
        if p:
            return p
    cands = []
    if IS_WIN:
        for base in (os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", ""), os.environ.get("LOCALAPPDATA", "")):
            cands += [os.path.join(base, r"Microsoft\Edge\Application\msedge.exe"),
                      os.path.join(base, r"Google\Chrome\Application\chrome.exe")]
    elif sys.platform == "darwin":
        cands = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                 "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                 "/Applications/Chromium.app/Contents/MacOS/Chromium",
                 "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"]
    return next((c for c in cands if c and os.path.exists(c)), None)


def open_window(url):
    """Show the dashboard in its own application window and block until it is closed.
    Returns False if no window could be shown (caller falls back to the normal browser)."""
    import sys
    try:
        import webview                       # pywebview: native window (WebKitGTK / WebKit / Edge WebView2)
    except Exception:
        webview = None
    if webview is not None:
        try:
            if sys.platform.startswith("linux"):
                try:                         # so the taskbar matches dynakube.desktop (StartupWMClass=dynakube)
                    import gi
                    from gi.repository import GLib
                    GLib.set_prgname("dynakube"); GLib.set_application_name("DynaKube")
                except Exception:
                    pass
            for k, v in (("ALLOW_DOWNLOADS", True), ("OPEN_EXTERNAL_LINKS_IN_BROWSER", True)):
                try:
                    webview.settings[k] = v
                except Exception:
                    pass
            webview.create_window("DynaKube", url, width=1440, height=920, min_size=(960, 620), text_select=True,
                                  background_color="#0b0d18")
            kw = {"private_mode": False, "storage_path": os.path.join(CONF, "webview")}
            if _icon_path():
                kw["icon"] = _icon_path()
            if IS_WIN:
                kw["gui"] = "edgechromium"
            try:
                webview.start(**kw)
            except TypeError:                # older pywebview without some options
                webview.start()
            return True
        except Exception as e:
            print(f"dynakube-ui: native window not available ({e}); trying a browser app window", flush=True)
    exe = _find_chromium()
    if exe:
        prof = os.path.join(CONF, "appwindow")   # own profile, so the process lives exactly as long as the window
        t0 = time.time()
        try:
            subprocess.run([exe, f"--app={url}", f"--user-data-dir={prof}", "--class=dynakube", "--window-size=1440,920",
                            "--no-first-run", "--no-default-browser-check"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            return False
        if time.time() - t0 < 3:                 # browser handed the window to another process: keep serving
            print("dynakube-ui: the app window runs in your browser; press Ctrl+C here to stop DynaKube", flush=True)
            try:
                threading.Event().wait()
            except KeyboardInterrupt:
                pass
        return True
    return False


def main():
    import sys
    args = sys.argv[1:]
    if args[:1] in (["-V"], ["--version"]):
        print("dynakube-ui", __import__("dynakube").__version__); return
    if args[:1] in (["-h"], ["--help"]):
        print(__doc__.strip()); return
    mode = "window"
    if "--browser" in args or os.environ.get("DYNAKUBE_BROWSER"):
        mode = "browser"
    if "--server" in args or os.environ.get("DYNAKUBE_NO_BROWSER"):
        mode = "server"
    url = f"http://127.0.0.1:{PORT}/"
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    except OSError as e:
        try:                       # already running (e.g. opened again from the app menu)? just show it
            import urllib.request
            if re.search(rb"dynakube|adheera|dctl", urllib.request.urlopen(url, timeout=3).read(4096), re.I):
                print(f"DynaKube is already running at {url}", flush=True)
                if mode == "window" and not open_window(url):
                    webbrowser.open(url)
                elif mode == "browser":
                    webbrowser.open(url)
                return
        except Exception:
            pass
        raise SystemExit(f"dynakube-ui: cannot listen on 127.0.0.1:{PORT} ({e.strerror}). "
                         f"Another program uses this port. Start on another one with DYNAKUBE_PORT=9000 dynakube-ui")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    if not IS_WIN:
        threading.Thread(target=_keeper, daemon=True).start()

        def _term(*_):             # `kill` / logout: clean up like Ctrl+C (close tunnels and kept connections)
            raise KeyboardInterrupt
        signal.signal(signal.SIGTERM, _term)
    print(f"DynaKube running at {url}", flush=True)
    try:
        if mode == "window":
            if open_window(url):
                return             # window closed -> quit
            print("dynakube-ui: no app window available, opening your browser", flush=True)
            mode = "browser"
        if mode == "browser":
            threading.Timer(0.4, lambda: webbrowser.open(url)).start()
        print("Press Ctrl+C to stop.", flush=True)
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        srv.shutdown()
        for k in list(KEEP):         # kept connections live only while DynaKube runs
            ssh_close(k)
        tunnels_close()


if __name__ == "__main__":
    main()
