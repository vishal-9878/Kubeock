#!/usr/bin/env bash
# Build dist/adheera_<version>_all.deb  (Ubuntu / Debian). Needs: dpkg-deb.
#   packaging/build-deb.sh [version]
set -euo pipefail
cd "$(dirname "$0")/.."
VER="${1:-$(python3 -c 'import re;print(re.search(r"__version__ = \"(.+?)\"",open("src/adheera/__init__.py").read())[1])')}"
VER="${VER#v}"
ROOT=$(mktemp -d); chmod 755 "$ROOT"; trap 'rm -rf "$ROOT"' EXIT

install -d "$ROOT/DEBIAN" "$ROOT/usr/bin" "$ROOT/usr/lib/adheera/adheera" "$ROOT/usr/share/applications" "$ROOT/usr/share/doc/adheera"
install -m644 src/adheera/*.py src/adheera/icon.png "$ROOT/usr/lib/adheera/adheera/"
# bundle pywebview (pure Python on Linux; it drives the system GTK / WebKitGTK through python3-gi)
python3 -m pip install --quiet --no-compile --no-deps --target "$ROOT/usr/lib/adheera/vendor" \
  "pywebview==6.1" "bottle==0.13.2" "proxy_tools==0.1.0" "typing_extensions==4.12.2"
rm -rf "$ROOT/usr/lib/adheera/vendor/bin" "$ROOT"/usr/lib/adheera/vendor/*.dist-info/RECORD
install -m755 src/adheera/adheera.sh "$ROOT/usr/lib/adheera/adheera/"
sed -i "s/^__version__ = .*/__version__ = \"$VER\"/" "$ROOT/usr/lib/adheera/adheera/__init__.py"

cat > "$ROOT/usr/bin/adheera-ui" <<'S'
#!/bin/sh
PYTHONPATH=/usr/lib/adheera:/usr/lib/adheera/vendor exec python3 -m adheera.ui "$@"
S
cat > "$ROOT/usr/bin/adheera" <<'S'
#!/bin/sh
PYTHONPATH=/usr/lib/adheera:/usr/lib/adheera/vendor exec python3 -m adheera.cli "$@"
S
chmod 755 "$ROOT/usr/bin/adheera-ui" "$ROOT/usr/bin/adheera"
ln -s adheera "$ROOT/usr/bin/dctl"; ln -s adheera-ui "$ROOT/usr/bin/dctl-ui"   # old names (renamed from dctl)

cat > "$ROOT/usr/share/applications/adheera.desktop" <<'S'
[Desktop Entry]
Type=Application
Name=Adheera
GenericName=Docker, PM2 & Kubernetes dashboard
Comment=Manage Docker, PM2 and Kubernetes on many servers over SSH
Exec=adheera-ui
Icon=adheera
Terminal=false
StartupWMClass=adheera
StartupNotify=true
Categories=System;Monitor;
Keywords=docker;pm2;kubernetes;ssh;servers;containers;dctl;
S
for s in 16 24 32 48 64 128 256 512; do
  install -Dm644 "packaging/icons/$s.png" "$ROOT/usr/share/icons/hicolor/${s}x${s}/apps/adheera.png"
done
install -m644 README.md "$ROOT/usr/share/doc/adheera/README.md"
install -m644 LICENSE "$ROOT/usr/share/doc/adheera/copyright"

SIZE=$(du -sk --exclude=DEBIAN "$ROOT" | cut -f1)
cat > "$ROOT/DEBIAN/control" <<S
Package: adheera
Version: $VER
Section: admin
Priority: optional
Architecture: all
Depends: python3 (>= 3.8), openssh-client, python3-gi, gir1.2-gtk-3.0, gir1.2-webkit2-4.1 | gir1.2-webkit2-4.0
Recommends: fzf
Replaces: dctl (<< $VER)
Breaks: dctl (<< $VER)
Installed-Size: $SIZE
Maintainer: Vishal Singh <vishal-9878@users.noreply.github.com>
Homepage: https://github.com/vishal-9878/adheera
Description: Agentless Docker, PM2 & Kubernetes dashboard for many servers over SSH
 Adheera (formerly dctl) runs on your machine and manages Docker containers, compose files,
 PM2 processes, files, disk space and systemd services on many servers.
 The servers need nothing new: only SSH and the Docker / PM2 they already have.
 Open "Adheera" from the applications menu (or run "adheera-ui"), or use the
 "adheera" command line tool.
S

mkdir -p dist
OUT="dist/adheera_${VER}_all.deb"
dpkg-deb --build --root-owner-group "$ROOT" "$OUT" >/dev/null
echo "$OUT"

# transitional "dctl" package: machines that have the old dctl package move to adheera on the next apt upgrade
T=$(mktemp -d); chmod 755 "$T"; trap 'rm -rf "$ROOT" "$T"' EXIT
install -d "$T/DEBIAN" "$T/usr/share/doc/dctl"
install -m644 LICENSE "$T/usr/share/doc/dctl/copyright"
cat > "$T/DEBIAN/control" <<S
Package: dctl
Version: $VER
Section: oldlibs
Priority: optional
Architecture: all
Depends: adheera (>= $VER)
Maintainer: Vishal Singh <vishal-9878@users.noreply.github.com>
Homepage: https://github.com/vishal-9878/adheera
Description: transitional package - dctl is now Adheera
 dctl was renamed to Adheera. This package installs adheera and can be removed.
S
dpkg-deb --build --root-owner-group "$T" "dist/dctl_${VER}_all.deb" >/dev/null
echo "dist/dctl_${VER}_all.deb"
