#!/bin/bash
# Builds dist/StoreExtract.app and dist/StoreExtract-<version>-mac.zip.
# Needs Xcode's Command Line Tools (swiftc, lipo, codesign, iconutil).
# Usage: macos/build.sh
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' storeextract/__init__.py)
DIST="$ROOT/dist"
APP="$DIST/StoreExtract.app"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

echo "Building StoreExtract $VERSION"
rm -rf "$APP" "$DIST/StoreExtract-$VERSION-mac.zip"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/app"

# Native launcher, for Apple silicon and Intel Macs
for arch in arm64 x86_64; do
  swiftc -O -target "$arch-apple-macos11" -o "$WORK/launcher-$arch" macos/Launcher.swift
done
lipo -create -output "$APP/Contents/MacOS/StoreExtract" "$WORK/launcher-arm64" "$WORK/launcher-x86_64"

# Icon (made from docs/logo.svg once, then kept in macos/)
if [ ! -f macos/StoreExtract.icns ]; then
  SET="$WORK/StoreExtract.iconset"; mkdir -p "$SET"
  for s in 16 32 128 256 512; do
    for scale in 1 2; do
      px=$((s * scale)); name="icon_${s}x${s}"; [ $scale = 2 ] && name="${name}@2x"
      if command -v inkscape >/dev/null; then
        inkscape docs/logo.svg -w $px -h $px -o "$SET/$name.png" >/dev/null 2>&1
      else
        magick -background none -density 600 docs/logo.svg -resize ${px}x${px} "$SET/$name.png"
      fi
    done
  done
  iconutil -c icns -o macos/StoreExtract.icns "$SET"
fi
cp macos/StoreExtract.icns "$APP/Contents/Resources/"

# The Python app itself
cp macos/run.sh macos/bootstrap.py "$APP/Contents/Resources/"
chmod +x "$APP/Contents/Resources/run.sh"
rsync -a --exclude __pycache__ --exclude '*.pyc' --exclude '.DS_Store' \
  romextractor storeextract README.md "$APP/Contents/Resources/app/"
[ -f LICENSE ] && cp LICENSE "$APP/Contents/Resources/app/"

# Today's No-Intro and Redump DATs, so matching works on first open and offline
/usr/bin/python3 -B - "$DIST/dats" "$APP/Contents/Resources/app/bundled-dats" <<'EOF'
import sys
from romextractor.dats import Dats
d = Dats(sys.argv[1])
d.update(log=lambda m: print(m) if m else None)
d.export(sys.argv[2])
print("Packed DATs:", ", ".join("%s %s" % (k, v["tag"]) for k, v in d.installed().items()))
EOF

cat > "$APP/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>StoreExtract</string>
  <key>CFBundleDisplayName</key><string>StoreExtract</string>
  <key>CFBundleIdentifier</key><string>io.github.drretromod.storeextract</string>
  <key>CFBundleExecutable</key><string>StoreExtract</string>
  <key>CFBundleIconFile</key><string>StoreExtract</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSHumanReadableCopyright</key><string>StoreExtract $VERSION (alpha)</string>
</dict>
</plist>
EOF

# Ad-hoc signature (not notarised: first open needs System Settings > Open Anyway)
codesign --force --deep --sign - "$APP"
codesign --verify --deep --strict "$APP"

(cd "$DIST" && ditto -c -k --keepParent StoreExtract.app "StoreExtract-$VERSION-mac.zip")
echo "Built $APP"
echo "Built $DIST/StoreExtract-$VERSION-mac.zip"
