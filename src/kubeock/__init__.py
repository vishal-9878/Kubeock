"""Kubeock - agentless Docker, PM2 and Kubernetes dashboard for many servers, over SSH."""
import os as _os

__version__ = "1.0.18"

OLD_NAMES = ("vexora",)


def _migrate():
    """Carry over settings from the old name: VEXORA_* variables, and ~/.config/vexora and ~/.cache/vexora (moved to
    ~/.config/kubeock and ~/.cache/kubeock; the old paths are left as links)."""
    for old in OLD_NAMES:
        p = old.upper() + "_"
        for k, v in list(_os.environ.items()):
            if k.startswith(p) and "KUBEOCK_" + k[len(p):] not in _os.environ:
                _os.environ["KUBEOCK_" + k[len(p):]] = v
    home = _os.path.expanduser("~")
    dirs = [_os.environ.get("XDG_CACHE_HOME") or _os.path.join(home, ".cache")]
    if not _os.environ.get("KUBEOCK_CONF"):
        dirs.insert(0, _os.path.join(home, ".config"))
    for base in dirs:
        new = _os.path.join(base, "kubeock")
        if _os.path.lexists(new):
            continue
        for old in OLD_NAMES:
            o = _os.path.join(base, old)
            try:
                if _os.path.isdir(o) and not _os.path.islink(o):
                    _os.rename(o, new)
                    _os.symlink(new, o)          # the old path keeps working (other links to it too)
                    break
            except OSError:
                pass


_migrate()
