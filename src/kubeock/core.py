"""Shared core: configuration and settings, SSH connections, sudo, server info, errors and small helpers."""

import base64, time, difflib, hashlib, hmac, json, os, re, secrets, select, shlex, signal, struct, subprocess, threading, webbrowser
IS_WIN = os.name == "nt"
if not IS_WIN:                     # web terminal needs a Unix pseudo-terminal
    import fcntl, pty, termios
import socket
import urllib.parse
from urllib.parse import urlparse, parse_qs
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

PORT = int(os.environ.get("KUBEOCK_PORT", 8765))
HOME = os.path.expanduser("~")
CONF = os.environ.get("KUBEOCK_CONF", f"{HOME}/.config/kubeock")
CACHE_DIR = os.path.join(os.environ.get("XDG_CACHE_HOME", f"{HOME}/.cache"), "kubeock")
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
ACCENTS = ("brand", "violet", "blue", "green", "orange", "pink", "teal", "theme")
SETTINGS_DEF = {"theme": "dark", "accent": "brand", "idle": 20, "homecheck": True, "ondemand": True, "v": 1}


def load_settings():
    st = dict(SETTINGS_DEF)
    try:
        v = json.load(open(SETTINGS_JSON))
        if v.get("theme") in THEMES:
            st["theme"] = v["theme"]
        if v.get("accent") in ACCENTS:
            st["accent"] = v["accent"]
        if not v.get("v") and st["accent"] == "violet":   # violet was the default before Kubeock 1.0: move to the brand colours once
            st["accent"] = "brand"
        if isinstance(v.get("idle"), int) and 5 <= v["idle"] <= 3600:
            st["idle"] = v["idle"]
        if isinstance(v.get("homecheck"), bool):
            st["homecheck"] = v["homecheck"]
        if isinstance(v.get("ondemand"), bool):
            st["ondemand"] = v["ondemand"]
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return st


SETTINGS = load_settings()
IDLE_CLOSE = SETTINGS["idle"]


def ondemand():
    """Connect only to the server / cluster the user opens: no status checks, no monitoring, no kept connections."""
    return SETTINGS.get("ondemand", True)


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
        for k in ("homecheck", "ondemand"):
            if k in new:
                new[k] = bool(new[k])
        SETTINGS.update({k: new[k] for k in ("theme", "accent", "idle", "homecheck", "ondemand") if k in new})
        IDLE_CLOSE = SETTINGS["idle"]
        _write_json(SETTINGS_JSON, SETTINGS)
    return {"settings": SETTINGS, "keep": sorted(KEEP), "conf": CONF,
            "version": getattr(__import__("kubeock"), "__version__", ""), "user": _me(), "host": socket.gethostname()}


def _me():
    """The name to greet: the full name of this computer's user account if it has one, else the login."""
    try:
        import getpass
        login = getpass.getuser()
    except Exception:
        login = ""
    try:
        import pwd
        full = (pwd.getpwnam(login).pw_gecos or "").split(",")[0].strip()
    except Exception:
        full = ""
    return full or login.split("@")[0].split(".")[0].capitalize()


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
    return SSH + ["-o", "ControlPersist=" + ("yes" if server in KEEP and not ondemand() else str(IDLE_CLOSE))] + target(server)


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
        for s in ([] if ondemand() else list(KEEP)):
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
    env = os.environ.get("KUBEOCK_SERVERS")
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
    """ssh options to reach a server through a jump host (bastion). `jump` is a server added in Kubeock,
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
