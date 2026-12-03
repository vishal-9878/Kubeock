"""Security center: a read-only check of each server over SSH - failed SSH logins, listening ports, firewall,
pending (security) updates, reboot needed, SSH login settings, extra root accounts, risky Docker containers.
Nothing is changed on the server; each finding says how to fix it."""
import re
import time
from concurrent.futures import ThreadPoolExecutor

from kubeock.core import INFO, NeedSudo, RemoteError, SUDO_PW, servers, srun, text

SCRIPT = r"""
PATH="$PATH:/usr/sbin:/sbin"; export PATH
echo @@OS; . /etc/os-release 2>/dev/null; echo "${PRETTY_NAME:-$(uname -s)}"; uname -r; uptime -p 2>/dev/null || uptime
echo @@FAILED
{ $S journalctl -u ssh -u sshd --since "24 hours ago" --no-pager -q -o cat 2>/dev/null || $S tail -n 20000 /var/log/auth.log /var/log/secure 2>/dev/null; } \
  | grep -E "Failed password|Invalid user|authentication failure|Failed publickey" | grep -oE "from [0-9a-fA-F:.]+" | awk '{print $2}' | sort | uniq -c | sort -rn | head -10
echo @@FAILTOTAL
{ $S journalctl -u ssh -u sshd --since "24 hours ago" --no-pager -q -o cat 2>/dev/null || $S tail -n 20000 /var/log/auth.log /var/log/secure 2>/dev/null; } | grep -cE "Failed password|Invalid user|Failed publickey"
echo @@ACCEPTED
{ $S journalctl -u ssh -u sshd --since "24 hours ago" --no-pager -q -o cat 2>/dev/null || $S tail -n 20000 /var/log/auth.log /var/log/secure 2>/dev/null; } | grep -cE "Accepted (password|publickey)"
echo @@PORTS; $S ss -H -tulpn 2>/dev/null || ss -H -tuln 2>/dev/null
echo @@FW
if command -v ufw >/dev/null 2>&1; then echo "ufw $($S ufw status 2>/dev/null | head -1)"; fi
if command -v firewall-cmd >/dev/null 2>&1; then echo "firewalld $($S firewall-cmd --state 2>&1 | head -1)"; fi
if command -v iptables >/dev/null 2>&1; then echo "iptables $($S iptables -S INPUT 2>/dev/null | head -1 | awk '{print $3}') $($S iptables -S INPUT 2>/dev/null | grep -c -E -- '-j (DROP|REJECT)')"; fi
echo @@UPD
if command -v apt >/dev/null 2>&1; then L=$(apt list --upgradable 2>/dev/null | grep -v '^Listing'); echo "apt $(printf '%s' "$L" | grep -c . ) $(printf '%s' "$L" | grep -ci -- '-security')";
elif command -v dnf >/dev/null 2>&1; then echo "dnf $(dnf -q check-update 2>/dev/null | grep -c -E '^[a-zA-Z0-9]') $(dnf -q updateinfo list --security 2>/dev/null | grep -c .)";
elif command -v yum >/dev/null 2>&1; then echo "yum $(yum -q check-update 2>/dev/null | grep -c -E '^[a-zA-Z0-9]') 0"; fi
echo @@REBOOT; [ -f /var/run/reboot-required ] && echo yes; command -v needs-restarting >/dev/null 2>&1 && { needs-restarting -r >/dev/null 2>&1 || echo yes; }
echo @@SSHD; { $S sshd -T 2>/dev/null || grep -hiE '^\s*(permitrootlogin|passwordauthentication|port)\s' /etc/ssh/sshd_config /etc/ssh/sshd_config.d/*.conf 2>/dev/null; } | grep -iE '^\s*(permitrootlogin|passwordauthentication|port) ' | awk '{print tolower($1)" "$2}' | awk '!s[$1]++'
echo @@ROOT; awk -F: '$3==0{print $1}' /etc/passwd
echo @@DOCKER
if $DK info >/dev/null 2>&1; then $DK ps -q 2>/dev/null | head -100 | xargs -r $DK inspect --format '{{.Name}}|{{.HostConfig.Privileged}}|{{.HostConfig.NetworkMode}}|{{range .Mounts}}{{.Source}},{{end}}' 2>/dev/null; fi
echo @@END
"""


def _sections(t):
    out, cur = {}, None
    for line in t.splitlines():
        if re.fullmatch(r"@@[A-Z]+", line):
            cur = line[2:]
            out[cur] = []
        elif cur:
            out[cur].append(line)
    return {k: "\n".join(v).strip("\n") for k, v in out.items()}


def scan(sv):
    try:
        rc, out, err = srun(sv, SCRIPT, timeout=90, lazy=True)
    except NeedSudo:
        return {"server": sv, "error": "sudo password needed", "need_sudo": True}
    except Exception as e:                                   # noqa: BLE001
        return {"server": sv, "error": str(e)[:300]}
    t = text(out)
    if "@@END" not in t:
        return {"server": sv, "error": (err if isinstance(err, str) else "").strip()[:300] or "the check did not finish"}
    S = _sections(t)
    _sec = lambda _t, n: S.get(n, "")
    m = INFO.get(sv, {}).get("sudo")
    elevated = m == "nopass" or (m == "pass" and SUDO_PW.get(sv) is not None)
    osl = _sec(t, "OS").splitlines() + ["", "", ""]
    failed = [{"n": int(a), "ip": b} for a, b in (l.split() for l in _sec(t, "FAILED").splitlines() if len(l.split()) == 2 and l.split()[0].isdigit())]
    ftot = int((_sec(t, "FAILTOTAL") or "0").split()[0] or 0) if _sec(t, "FAILTOTAL").split() else 0
    acc = int((_sec(t, "ACCEPTED") or "0").split()[0] or 0) if _sec(t, "ACCEPTED").split() else 0
    ports = []
    for l in _sec(t, "PORTS").splitlines():
        p = l.split()
        if len(p) < 5:
            continue
        local = p[4]
        addr, _, port = local.rpartition(":")
        addr = addr.strip("[]").split("%")[0]
        proc = re.search(r'users:\(\("([^"]+)"', l)
        public = addr not in ("127.0.0.1", "::1", "localhost") and not addr.startswith("127.") and not addr.startswith("[::1")
        if port.isdigit():
            ports.append({"proto": p[0], "addr": addr or "*", "port": int(port), "proc": proc[1] if proc else "", "public": public})
    seen, uports = set(), []
    for p in sorted(ports, key=lambda x: (not x["public"], x["port"])):
        k = (p["proto"][:3], p["port"], p["public"])
        if k not in seen:
            seen.add(k)
            uports.append(p)
    fw = {}
    for l in _sec(t, "FW").splitlines():
        k, _, v = l.partition(" ")
        fw[k] = v.strip()
    ipt = (fw.get("iptables", "").split() + ["", "0"])[:2]          # INPUT policy, DROP/REJECT rules in INPUT (Docker's own chains ignored)
    fw_on = ("active" in fw.get("ufw", "").lower() and "inactive" not in fw.get("ufw", "").lower()) or fw.get("firewalld", "") == "running" \
        or ipt[0] == "DROP" or (ipt[1].isdigit() and int(ipt[1]) > 0)
    fw_name = next((k for k in ("ufw", "firewalld", "iptables") if k in fw), "")
    upd = (_sec(t, "UPD").split() + ["", "0", "0"])[:3]
    updates = {"tool": upd[0], "all": int(upd[1]) if upd[1].isdigit() else 0, "security": int(upd[2]) if upd[2].isdigit() else 0}
    reboot = "yes" in _sec(t, "REBOOT")
    sshd = dict(l.split(" ", 1) for l in _sec(t, "SSHD").splitlines() if " " in l)
    roots = [x for x in _sec(t, "ROOT").splitlines() if x and x != "root"]
    risky = []
    for l in _sec(t, "DOCKER").splitlines():
        p = l.split("|")
        if len(p) < 4:
            continue
        name, priv, net, mounts = p[0].lstrip("/"), p[1] == "true", p[2], p[3]
        if name.startswith("k8s_"):
            continue
        why = []
        if priv:
            why.append("privileged")
        if "/var/run/docker.sock" in mounts or "/run/docker.sock" in mounts:
            why.append("has the Docker socket (root on the host)")
        if net == "host":
            why.append("host network")
        if re.search(r"(^|,)/(,|$)", mounts):
            why.append("mounts the whole disk /")
        if why:
            risky.append({"name": name, "why": why})

    F = []

    def add(sev, title, why, fix):
        F.append({"sev": sev, "title": title, "why": why, "fix": fix})
    if sshd.get("permitrootlogin") == "yes":
        add("bad" if sshd.get("passwordauthentication") == "yes" else "warn", "Root can log in over SSH",
            "PermitRootLogin is yes" + (" and passwords are allowed - brute-force target." if sshd.get("passwordauthentication") == "yes" else "."),
            "Set PermitRootLogin no (or prohibit-password) in /etc/ssh/sshd_config and reload sshd; log in as a normal user with sudo.")
    if sshd.get("passwordauthentication") == "yes":
        add("warn", "SSH accepts passwords", "Password logins can be guessed; keys cannot.",
            "Set PasswordAuthentication no after your key login works (Vault › SSH keys can install a key).")
    pub = [p for p in uports if p["public"]]
    if not fw_on and pub:
        add("bad" if any(p["port"] not in (22, 80, 443) for p in pub) else "warn", "No firewall active",
            f"{len(pub)} port{'s' if len(pub) != 1 else ''} listen on public addresses and nothing filters them.",
            "Enable ufw (ufw allow OpenSSH; ufw allow 80,443/tcp; ufw enable) or firewalld, or use the cloud provider's security group.")
    risky_ports = {3306: "MySQL", 5432: "PostgreSQL", 6379: "Redis", 27017: "MongoDB", 9200: "Elasticsearch", 11211: "Memcached",
                   2375: "Docker API (no TLS)", 5984: "CouchDB", 9000: "admin panel", 8080: "app / admin", 15672: "RabbitMQ admin"}
    exp = [p for p in pub if p["port"] in risky_ports]
    if exp:
        add("bad" if any(p["port"] in (2375, 6379, 27017, 9200, 11211) for p in exp) else "warn", "Databases / admin ports open to the network",
            ", ".join(f"{risky_ports[p['port']]} :{p['port']}" for p in exp) + " listen on a public address.",
            "Bind them to 127.0.0.1 (or a private network), or allow only your app servers in the firewall.")
    if ftot >= 20:
        add("bad" if ftot >= 500 else "warn", f"{ftot} failed SSH logins in 24 h",
            "Someone is trying passwords" + (f" - most from {failed[0]['ip']} ({failed[0]['n']}×)." if failed else "."),
            "Use key-only SSH, install fail2ban, or allow SSH only from known IPs.")
    if updates["security"]:
        add("bad" if updates["security"] >= 10 else "warn", f"{updates['security']} security update{'s' if updates['security'] != 1 else ''} pending",
            f"{updates['all']} packages can be upgraded in total.", "Run the upgrades (apt upgrade / dnf upgrade) in a quiet moment; consider unattended-upgrades.")
    elif updates["all"] >= 30:
        add("warn", f"{updates['all']} package updates pending", "The system has not been upgraded for a while.", "Run apt upgrade / dnf upgrade.")
    if reboot:
        add("warn", "Reboot required", "Updates (often the kernel) are installed but only take effect after a reboot.", "Reboot in a maintenance window.")
    if roots:
        add("bad", "Extra accounts with root rights (uid 0)", ", ".join(roots), "Remove them or give them a normal uid; use sudo instead.")
    for r in risky:
        add("warn", f"Container {r['name']} is risky", ", ".join(r["why"]), "Drop --privileged / the docker.sock mount / host network unless it really needs them.")
    score = max(0, 100 - sum(25 if f["sev"] == "bad" else 8 for f in F))
    return {"server": sv, "t": time.time(), "elevated": elevated, "os": osl[0], "kernel": osl[1], "uptime": osl[2],
            "failed": failed, "failed_total": ftot, "accepted": acc, "ports": uports[:80], "firewall": {"on": fw_on, "name": fw_name, "raw": fw},
            "updates": updates, "reboot": reboot, "sshd": sshd, "roots": roots, "docker": risky, "findings": F, "score": score}


def r_security(d):
    known = servers()
    srvs = [x for x in (d.get("servers") or known) if x in known][:60]
    if not srvs:
        raise RemoteError("no servers")
    with ThreadPoolExecutor(8) as ex:
        return {"results": list(ex.map(scan, srvs))}


ROUTES = {"/api/security": r_security}
