"""DynaKube (formerly Adheera, before that dctl) - agentless Docker, PM2 and Kubernetes dashboard for many
servers, over SSH."""
import os as _os

__version__ = "1.0.0"

OLD_NAMES = ("adheera", "dctl")      # newest first


def _migrate():
    """Carry over settings from the old names: ADHEERA_* / DCTL_* variables, and ~/.config/adheera or
    ~/.config/dctl (moved to ~/.config/dynakube, the old paths are left as links)."""
    for old in OLD_NAMES:
        p = old.upper() + "_"
        for k, v in list(_os.environ.items()):
            if k.startswith(p) and "DYNAKUBE_" + k[len(p):] not in _os.environ:
                _os.environ["DYNAKUBE_" + k[len(p):]] = v
    if _os.environ.get("DYNAKUBE_CONF"):
        return
    base = _os.path.join(_os.path.expanduser("~"), ".config")
    new = _os.path.join(base, "dynakube")
    if _os.path.lexists(new):
        return
    for old in OLD_NAMES:
        o = _os.path.join(base, old)
        try:
            if _os.path.isdir(o) and not _os.path.islink(o):
                _os.rename(o, new)
                for name in OLD_NAMES:           # every old path keeps working (a link to the new folder)
                    lp = _os.path.join(base, name)
                    if _os.path.islink(lp) or not _os.path.lexists(lp):
                        try:
                            if _os.path.islink(lp):
                                _os.remove(lp)
                            _os.symlink(new, lp)
                        except OSError:
                            pass
                return
        except OSError:
            pass


_migrate()
