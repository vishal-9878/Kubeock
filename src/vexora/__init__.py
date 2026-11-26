"""Vexora (formerly DynaKube / Adheera, before that dctl) - agentless Docker, PM2 and Kubernetes dashboard for many
servers, over SSH."""
import os as _os

__version__ = "1.0.13"

OLD_NAMES = ("dynakube", "adheera", "dctl")      # newest first


def _migrate():
    """Carry over settings from the old names: DYNAKUBE_* / ADHEERA_* / DCTL_* variables, and ~/.config/dynakube,
    ~/.config/adheera or ~/.config/dctl (moved to ~/.config/vexora, the old paths are left as links)."""
    for old in OLD_NAMES:
        p = old.upper() + "_"
        for k, v in list(_os.environ.items()):
            if k.startswith(p) and "VEXORA_" + k[len(p):] not in _os.environ:
                _os.environ["VEXORA_" + k[len(p):]] = v
    if _os.environ.get("VEXORA_CONF"):
        return
    base = _os.path.join(_os.path.expanduser("~"), ".config")
    new = _os.path.join(base, "vexora")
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
