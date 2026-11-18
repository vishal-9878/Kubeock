#!/usr/bin/env bash
# Build dist/dynakube-<version>-macos-<arch>.pkg on macOS.
# Needs: python3 with pyinstaller + pywebview, Xcode command line tools.
#   packaging/macos/build-pkg.sh [version]
set -euo pipefail
cd "$(dirname "$0")/../.."
VER="${1:-$(python3 -c 'import re;print(re.search(r"__version__ = \"(.+?)\"",open("src/dynakube/__init__.py").read())[1])')}"
VER="${VER#v}"; ARCH=$(uname -m)
B=build/mac; ROOT=$B/root; rm -rf "$B"; mkdir -p "$B" dist

# 1) app icon (.icns) from the 1024 px PNG
ICONSET="$B/dynakube.iconset"; mkdir -p "$ICONSET"
for s in 16 32 128 256 512; do
  sips -z $s $s packaging/icon.png --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
  sips -z $((s * 2)) $((s * 2)) packaging/icon.png --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$B/dynakube.icns"

# 2) dynakube.app: a real windowed app (Python + pywebview bundled inside)
python3 -m PyInstaller --noconfirm --windowed --name dynakube --icon "$B/dynakube.icns" --exclude-module pkg_resources \
  --osx-bundle-identifier io.github.vishal-9878.dynakube --paths src --add-data "src/dynakube/icon.png:dynakube" --add-data "src/dynakube/web:dynakube/web" \
  --distpath "$B/dist" --workpath "$B/work" packaging/launcher.py
APPB="$B/dist/dynakube.app"
PL="$APPB/Contents/Info.plist"
pb() { /usr/libexec/PlistBuddy -c "$1" "$PL" 2>/dev/null || true; }
pb "Set :CFBundleShortVersionString $VER"; pb "Add :CFBundleShortVersionString string $VER"
pb "Set :CFBundleVersion $VER"; pb "Add :CFBundleVersion string $VER"
pb "Add :LSApplicationCategoryType string public.app-category.developer-tools"
pb "Add :NSHighResolutionCapable bool true"
pb "Add :NSAppTransportSecurity dict"; pb "Add :NSAppTransportSecurity:NSAllowsLocalNetworking bool true"
codesign --force --deep --sign - "$APPB"          # ad-hoc signature (needed on Apple Silicon after editing the plist)

# 3) payload: /Applications/dynakube.app, /usr/local/bin/{dynakube-ui,dynakube}, /usr/local/lib/dynakube/dynakube.sh
install -d "$ROOT/Applications" "$ROOT/usr/local/lib/dynakube" "$ROOT/usr/local/bin"
cp -R "$APPB" "$ROOT/Applications/"
install -m755 src/dynakube/dynakube.sh "$ROOT/usr/local/lib/dynakube/dynakube.sh"
ln -s /Applications/dynakube.app/Contents/MacOS/dynakube "$ROOT/usr/local/bin/dynakube-ui"
printf '#!/bin/sh\nexec bash /usr/local/lib/dynakube/dynakube.sh "$@"\n' > "$ROOT/usr/local/bin/dynakube"; chmod 755 "$ROOT/usr/local/bin/dynakube"
for o in adheera dctl; do ln -s dynakube "$ROOT/usr/local/bin/$o"; ln -s dynakube-ui "$ROOT/usr/local/bin/$o-ui"; done   # old names
# after installing: remove the apps from before the renames (adheera.app, dctl.app) and their old helper folders
mkdir -p "$B/scripts"
printf '#!/bin/sh\nrm -rf /Applications/adheera.app /Applications/dctl.app /usr/local/lib/adheera /usr/local/lib/dctl\nfor o in adheera dctl; do pkgutil --forget io.github.vishal-9878.$o >/dev/null 2>&1; done\nexit 0\n' > "$B/scripts/postinstall"; chmod 755 "$B/scripts/postinstall"

# 4) installer package (don't relocate the app onto another copy the user may have elsewhere)
pkgbuild --analyze --root "$ROOT" "$B/component.plist" >/dev/null
/usr/libexec/PlistBuddy -c "Set :0:BundleIsRelocatable false" "$B/component.plist"
OUT="dist/dynakube-${VER}-macos-${ARCH}.pkg"
pkgbuild --root "$ROOT" --component-plist "$B/component.plist" --scripts "$B/scripts" --identifier io.github.vishal-9878.dynakube \
  --version "$VER" --install-location / "$OUT" >/dev/null
echo "$OUT"
