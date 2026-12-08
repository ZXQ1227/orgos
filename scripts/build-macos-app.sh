#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ARCH="${ARCH:-arm64}"
VERSION="${VERSION:-0.1.0}"
VERSION="${VERSION#v}"
if [[ ! "$VERSION" =~ ^[0-9]+(\.[0-9]+){0,2}$ ]]; then VERSION="0.1.0"; fi
APP="$ROOT/dist/OrgOS.app"
RESOURCES="$APP/Contents/Resources"
RUNTIME="$RESOURCES/OrgOSRuntime"

cd "$ROOT/desktop/macos"
swift build -c release --arch "$ARCH"

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$RUNTIME"
cp ".build/${ARCH}-apple-macosx/release/OrgOSLauncher" "$APP/Contents/MacOS/OrgOSLauncher"
cp ".build/${ARCH}-apple-macosx/release/orgos-runtime-supervisor" "$RESOURCES/orgos-runtime-supervisor"
chmod 700 "$RESOURCES/orgos-runtime-supervisor"
if [[ -f "$ROOT/desktop/macos/Resources/AppIcon.icns" ]]; then
  cp "$ROOT/desktop/macos/Resources/AppIcon.icns" "$RESOURCES/AppIcon.icns"
fi
if [[ -f "$ROOT/desktop/macos/Resources/orgos-logo-full.png" ]]; then
  cp "$ROOT/desktop/macos/Resources/orgos-logo-full.png" "$RESOURCES/orgos-logo-full.png"
fi

cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>OrgOSLauncher</string>
<key>CFBundleIdentifier</key><string>com.orgos.desktop</string>
<key>CFBundleName</key><string>OrgOS</string>
<key>CFBundleDisplayName</key><string>OrgOS</string>
<key>CFBundleIconFile</key><string>AppIcon</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>$VERSION</string>
<key>CFBundleVersion</key><string>$VERSION</string>
<key>LSMinimumSystemVersion</key><string>13.0</string>
<key>NSHighResolutionCapable</key><true/>
<key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
<key>NSPrincipalClass</key><string>NSApplication</string>
</dict></plist>
PLIST

cd "$ROOT"
cp docker-compose.yml .env.example pyproject.toml README.md alembic.ini "$RUNTIME/"
cp -R services packages apps "$RUNTIME/"
rm -rf "$RUNTIME/apps/web/node_modules" "$RUNTIME/apps/web/.next"
GIT_SHA="$(git rev-parse --short HEAD 2>/dev/null || echo local)"
BUILD_STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
printf '%s-%s-%s\n' "$VERSION" "$GIT_SHA" "$BUILD_STAMP" > "$RUNTIME/.orgos-runtime-version"
find "$RUNTIME" -name .DS_Store -delete
touch "$APP"

codesign --force --deep --sign - "$APP"
mkdir -p "$ROOT/dist/dmg-staging"
rm -rf "$ROOT/dist/dmg-staging/OrgOS.app" "$ROOT/dist/dmg-staging/Applications"
cp -R "$APP" "$ROOT/dist/dmg-staging/OrgOS.app"
ln -s /Applications "$ROOT/dist/dmg-staging/Applications"
hdiutil create -volname OrgOS -srcfolder "$ROOT/dist/dmg-staging" -ov -format UDZO "$ROOT/dist/OrgOS-macos-$ARCH.dmg"
rm -rf "$ROOT/dist/dmg-staging"
echo "Created $ROOT/dist/OrgOS-macos-$ARCH.dmg"
