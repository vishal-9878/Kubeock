"""Adheera (formerly dctl) - agentless Docker, PM2 and Kubernetes dashboard for many servers, over SSH."""
import os as _os

__version__ = "0.1.0"


def _migrate():
    """Carry over settings from the old name: DCTL_* variables and ~/.config/dctl (moved, old path left as a link)."""
    for k, v in list(_os.environ.items()):
        if k.startswith("DCTL_") and "ADHEERA_" + k[5:] not in _os.environ:
            _os.environ["ADHEERA_" + k[5:]] = v
    if _os.environ.get("ADHEERA_CONF"):
        return
    base = _os.path.join(_os.path.expanduser("~"), ".config")
    old, new = _os.path.join(base, "dctl"), _os.path.join(base, "adheera")
    try:
        if _os.path.isdir(old) and not _os.path.islink(old) and not _os.path.lexists(new):
            _os.rename(old, new)
            try:
                _os.symlink(new, old)
            except OSError:
                pass
    except OSError:
        pass


_migrate()
