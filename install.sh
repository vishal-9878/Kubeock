#!/bin/sh
# DynaKube (formerly Adheera) installer for Linux and macOS. No sudo needed.
#
#   curl -fsSL https://raw.githubusercontent.com/vishal-9878/dynakube/main/install.sh | sh
#
# Installs with pipx if you have it, otherwise into its own virtualenv in
# ~/.local/share/dynakube and links `dynakube` and `dynakube-ui` into ~/.local/bin.
# Uninstall:  pipx uninstall dynakube   or   rm -rf ~/.local/share/dynakube ~/.local/bin/dynakube ~/.local/bin/dynakube-ui ~/.local/bin/adheera ~/.local/bin/adheera-ui ~/.local/bin/dctl ~/.local/bin/dctl-ui
set -eu

REPO="https://github.com/vishal-9878/dynakube"
SRC="${DYNAKUBE_SRC:-$REPO/archive/refs/heads/main.tar.gz}"   # DYNAKUBE_SRC can be a local folder or another URL

say()  { printf '\033[1;35m»\033[0m %s\n' "$*"; }
fail() { printf '\033[1;31mdynakube install: %s\033[0m\n' "$*" >&2; exit 1; }

PY=""
for c in python3 python; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 8))' 2>/dev/null; then PY=$c; break; fi
done
[ -n "$PY" ] || fail "Python 3.8 or newer is needed. Ubuntu: sudo apt install python3   macOS: brew install python"
command -v ssh >/dev/null 2>&1 || fail "the OpenSSH client (ssh) is needed"

# renamed (dctl -> Adheera -> DynaKube): remove an old install of this script (settings in ~/.config are kept and moved over)
for o in adheera dctl; do
  OLD="${XDG_DATA_HOME:-$HOME/.local/share}/$o"
  if [ -d "$OLD/venv" ]; then
    say "removing the old $o install in $OLD (your settings are kept)"
    for n in "$o" "$o-ui"; do [ -L "$HOME/.local/bin/$n" ] && rm -f "$HOME/.local/bin/$n"; done
    rm -rf "$OLD"
  fi
done
if command -v pipx >/dev/null 2>&1; then
  for o in adheera dctl; do pipx uninstall "$o" >/dev/null 2>&1 && say "removed the old $o (pipx)"; done
  say "installing with pipx"
  pipx install --force --system-site-packages "$SRC"   # system GTK/WebKit for the app window on Linux
else
  DATA="${XDG_DATA_HOME:-$HOME/.local/share}/dynakube"
  BIN="$HOME/.local/bin"
  say "installing into $DATA"
  rm -rf "$DATA/venv"
  "$PY" -m venv --system-site-packages "$DATA/venv" 2>/dev/null || fail "could not create a virtualenv. Ubuntu/Debian: sudo apt install python3-venv  (or install pipx)"
  "$DATA/venv/bin/python" -m pip install --quiet --upgrade pip >/dev/null 2>&1 || true
  "$DATA/venv/bin/python" -m pip install --quiet "$SRC"
  mkdir -p "$BIN"
  ln -sf "$DATA/venv/bin/dynakube" "$BIN/dynakube"
  ln -sf "$DATA/venv/bin/dynakube-ui" "$BIN/dynakube-ui"
  for o in adheera dctl; do ln -sf "$DATA/venv/bin/dynakube" "$BIN/$o"; ln -sf "$DATA/venv/bin/dynakube-ui" "$BIN/$o-ui"; done   # old names
  case ":$PATH:" in
    *":$BIN:"*) ;;
    *) say "add this line to your ~/.bashrc or ~/.zshrc, then open a new terminal:"
       printf '\n    export PATH="$HOME/.local/bin:$PATH"\n\n' ;;
  esac
fi

say "done. Start the dashboard with:  dynakube-ui"
