#!/usr/bin/env bash
# Build dist/kubeock_<version>_all.deb  (Ubuntu / Debian). Needs: dpkg-deb.
#   packaging/build-deb.sh [version]
set -euo pipefail
cd "$(dirname "$0")/.."
VER="${1:-$(python3 -c 'import re;print(re.search(r"__version__ = \"(.+?)\"",open("src/kubeock/__init__.py").read())[1])')}"
VER="${VER#v}"
ROOT=$(mktemp -d); chmod 755 "$ROOT"; trap 'rm -rf "$ROOT"' EXIT

install -d "$ROOT/DEBIAN" "$ROOT/usr/bin" "$ROOT/usr/lib/kubeock/kubeock" "$ROOT/usr/share/applications" "$ROOT/usr/share/doc/kubeock"
install -m644 src/kubeock/*.py src/kubeock/icon.png "$ROOT/usr/lib/kubeock/kubeock/"
cp -r src/kubeock/web "$ROOT/usr/lib/kubeock/kubeock/web"; chmod -R u=rwX,go=rX "$ROOT/usr/lib/kubeock/kubeock/web"
# bundle pywebview (pure Python on Linux; it drives the system GTK / WebKitGTK through python3-gi)
python3 -m pip install --quiet --no-compile --no-deps --target "$ROOT/usr/lib/kubeock/vendor" \
  "pywebview==6.1" "bottle==0.13.2" "proxy_tools==0.1.0" "typing_extensions==4.12.2"
rm -rf "$ROOT/usr/lib/kubeock/vendor/bin" "$ROOT"/usr/lib/kubeock/vendor/*.dist-info/RECORD
install -m755 src/kubeock/kubeock.sh "$ROOT/usr/lib/kubeock/kubeock/"
sed -i "s/^__version__ = .*/__version__ = \"$VER\"/" "$ROOT/usr/lib/kubeock/kubeock/__init__.py"

cat > "$ROOT/usr/bin/kubeock-ui" <<'S'
#!/bin/sh
PYTHONPATH=/usr/lib/kubeock:/usr/lib/kubeock/vendor exec python3 -m kubeock.ui "$@"
S
cat > "$ROOT/usr/bin/kubeock" <<'S'
#!/bin/sh
PYTHONPATH=/usr/lib/kubeock:/usr/lib/kubeock/vendor exec python3 -m kubeock.cli "$@"
S
chmod 755 "$ROOT/usr/bin/kubeock-ui" "$ROOT/usr/bin/kubeock"

cat > "$ROOT/usr/share/applications/kubeock.desktop" <<'S'
[Desktop Entry]
Type=Application
Name=Kubeock
GenericName=Docker, PM2 & Kubernetes dashboard
Comment=Manage Docker, PM2 and Kubernetes on many servers over SSH
Exec=kubeock-ui
Icon=kubeock
Terminal=false
StartupWMClass=kubeock
StartupNotify=true
Categories=System;Monitor;
Keywords=docker;pm2;kubernetes;k8s;helm;ssh;servers;containers;
S
for s in 16 24 32 48 64 128 256 512; do
  install -Dm644 "packaging/icons/$s.png" "$ROOT/usr/share/icons/hicolor/${s}x${s}/apps/kubeock.png"
done
install -m644 README.md "$ROOT/usr/share/doc/kubeock/README.md"
install -m644 LICENSE "$ROOT/usr/share/doc/kubeock/copyright"

SIZE=$(du -sk --exclude=DEBIAN "$ROOT" | cut -f1)
cat > "$ROOT/DEBIAN/control" <<S
Package: kubeock
Version: $VER
Section: admin
Priority: optional
Architecture: all
Depends: python3 (>= 3.8), openssh-client, python3-gi, gir1.2-gtk-3.0, gir1.2-webkit2-4.1 | gir1.2-webkit2-4.0
Recommends: fzf
Installed-Size: $SIZE
Maintainer: Vishal Singh <vishal-9878@users.noreply.github.com>
Homepage: https://github.com/vishal-9878/Kubeock
Description: Agentless Docker, PM2 & Kubernetes dashboard for many servers over SSH
 Kubeock runs on your machine and manages Docker containers, compose files,
 PM2 processes, files, disk space and systemd services on many servers.
 The servers need nothing new: only SSH and the Docker / PM2 they already have.
 Open "Kubeock" from the applications menu (or run "kubeock-ui"), or use the
 "kubeock" command line tool.
S

mkdir -p dist
OUT="dist/kubeock_${VER}_all.deb"
dpkg-deb --build --root-owner-group "$ROOT" "$OUT" >/dev/null
echo "$OUT"
