#!/usr/bin/env bash
# Build dist/vexora_<version>_all.deb  (Ubuntu / Debian). Needs: dpkg-deb.
#   packaging/build-deb.sh [version]
set -euo pipefail
cd "$(dirname "$0")/.."
VER="${1:-$(python3 -c 'import re;print(re.search(r"__version__ = \"(.+?)\"",open("src/vexora/__init__.py").read())[1])')}"
VER="${VER#v}"
ROOT=$(mktemp -d); chmod 755 "$ROOT"; trap 'rm -rf "$ROOT"' EXIT

install -d "$ROOT/DEBIAN" "$ROOT/usr/bin" "$ROOT/usr/lib/vexora/vexora" "$ROOT/usr/share/applications" "$ROOT/usr/share/doc/vexora"
install -m644 src/vexora/*.py src/vexora/icon.png "$ROOT/usr/lib/vexora/vexora/"
cp -r src/vexora/web "$ROOT/usr/lib/vexora/vexora/web"; chmod -R u=rwX,go=rX "$ROOT/usr/lib/vexora/vexora/web"
# bundle pywebview (pure Python on Linux; it drives the system GTK / WebKitGTK through python3-gi)
python3 -m pip install --quiet --no-compile --no-deps --target "$ROOT/usr/lib/vexora/vendor" \
  "pywebview==6.1" "bottle==0.13.2" "proxy_tools==0.1.0" "typing_extensions==4.12.2"
rm -rf "$ROOT/usr/lib/vexora/vendor/bin" "$ROOT"/usr/lib/vexora/vendor/*.dist-info/RECORD
install -m755 src/vexora/vexora.sh "$ROOT/usr/lib/vexora/vexora/"
sed -i "s/^__version__ = .*/__version__ = \"$VER\"/" "$ROOT/usr/lib/vexora/vexora/__init__.py"

cat > "$ROOT/usr/bin/vexora-ui" <<'S'
#!/bin/sh
PYTHONPATH=/usr/lib/vexora:/usr/lib/vexora/vendor exec python3 -m vexora.ui "$@"
S
cat > "$ROOT/usr/bin/vexora" <<'S'
#!/bin/sh
PYTHONPATH=/usr/lib/vexora:/usr/lib/vexora/vendor exec python3 -m vexora.cli "$@"
S
chmod 755 "$ROOT/usr/bin/vexora-ui" "$ROOT/usr/bin/vexora"
for o in dynakube adheera dctl; do ln -s vexora "$ROOT/usr/bin/$o"; ln -s vexora-ui "$ROOT/usr/bin/$o-ui"; done   # old names (dctl -> Adheera -> Vexora)

cat > "$ROOT/usr/share/applications/vexora.desktop" <<'S'
[Desktop Entry]
Type=Application
Name=Vexora
GenericName=Docker, PM2 & Kubernetes dashboard
Comment=Manage Docker, PM2 and Kubernetes on many servers over SSH
Exec=vexora-ui
Icon=vexora
Terminal=false
StartupWMClass=vexora
StartupNotify=true
Categories=System;Monitor;
Keywords=docker;pm2;kubernetes;k8s;helm;ssh;servers;containers;adheera;
S
for s in 16 24 32 48 64 128 256 512; do
  install -Dm644 "packaging/icons/$s.png" "$ROOT/usr/share/icons/hicolor/${s}x${s}/apps/vexora.png"
done
install -m644 README.md "$ROOT/usr/share/doc/vexora/README.md"
install -m644 LICENSE "$ROOT/usr/share/doc/vexora/copyright"

SIZE=$(du -sk --exclude=DEBIAN "$ROOT" | cut -f1)
cat > "$ROOT/DEBIAN/control" <<S
Package: vexora
Version: $VER
Section: admin
Priority: optional
Architecture: all
Depends: python3 (>= 3.8), openssh-client, python3-gi, gir1.2-gtk-3.0, gir1.2-webkit2-4.1 | gir1.2-webkit2-4.0
Recommends: fzf
Replaces: dynakube (<< $VER), adheera (<< $VER), dctl (<< $VER)
Breaks: dynakube (<< $VER), adheera (<< $VER), dctl (<< $VER)
Installed-Size: $SIZE
Maintainer: Vishal Singh <vishal-9878@users.noreply.github.com>
Homepage: https://github.com/vishal-9878/vexora
Description: Agentless Docker, PM2 & Kubernetes dashboard for many servers over SSH
 Vexora (formerly Adheera) runs on your machine and manages Docker containers, compose files,
 PM2 processes, files, disk space and systemd services on many servers.
 The servers need nothing new: only SSH and the Docker / PM2 they already have.
 Open "Vexora" from the applications menu (or run "vexora-ui"), or use the
 "vexora" command line tool.
S

mkdir -p dist
OUT="dist/vexora_${VER}_all.deb"
dpkg-deb --build --root-owner-group "$ROOT" "$OUT" >/dev/null
echo "$OUT"

# transitional packages: machines that have the old adheera / dctl package move to vexora on the next apt upgrade
T=$(mktemp -d); chmod 755 "$T"; trap 'rm -rf "$ROOT" "$T"' EXIT
for OLD in dynakube adheera dctl; do
  rm -rf "$T"/*; install -d "$T/DEBIAN" "$T/usr/share/doc/$OLD"
  install -m644 LICENSE "$T/usr/share/doc/$OLD/copyright"
  cat > "$T/DEBIAN/control" <<S
Package: $OLD
Version: $VER
Section: oldlibs
Priority: optional
Architecture: all
Depends: vexora (>= $VER)
Maintainer: Vishal Singh <vishal-9878@users.noreply.github.com>
Homepage: https://github.com/vishal-9878/vexora
Description: transitional package - $OLD is now Vexora
 $OLD was renamed to Vexora. This package installs vexora and can be removed.
S
  dpkg-deb --build --root-owner-group "$T" "dist/${OLD}_${VER}_all.deb" >/dev/null
  echo "dist/${OLD}_${VER}_all.deb"
done
