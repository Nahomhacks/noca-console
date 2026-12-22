#!/bin/zsh
# Build NOCA.app and install it to ~/Applications.
set -euo pipefail
cd "${0:A:h}"
OUT=build/NOCA.app
MIN_MACOS=13.0
rm -rf build && mkdir -p "$OUT/Contents/MacOS" "$OUT/Contents/Resources"

swiftc -O -swift-version 5 -target "$(uname -m)-apple-macos$MIN_MACOS" -o "$OUT/Contents/MacOS/NOCA" NOCA.swift \
  -framework Cocoa -framework WebKit -framework Speech -framework AVFoundation -framework Carbon

# Icon
swiftc -swift-version 5 -o build/icon icon.swift -framework Cocoa
build/icon build/icon.png
mkdir -p build/AppIcon.iconset
for s in 16 32 128 256 512; do
  sips -z $s $s build/icon.png --out build/AppIcon.iconset/icon_${s}x${s}.png >/dev/null
  sips -z $((s*2)) $((s*2)) build/icon.png --out build/AppIcon.iconset/icon_${s}x${s}@2x.png >/dev/null
done
iconutil -c icns build/AppIcon.iconset -o "$OUT/Contents/Resources/AppIcon.icns"

cat > "$OUT/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleIdentifier</key><string>com.noca.app</string>
  <key>CFBundleName</key><string>NOCA</string>
  <key>CFBundleDisplayName</key><string>NOCA</string>
  <key>CFBundleExecutable</key><string>NOCA</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.1.0</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSMicrophoneUsageDescription</key><string>NOCA listens for your requests: all the time in hands-free mode, or only when you click the orb or press Option-Space.</string>
  <key>NSSpeechRecognitionUsageDescription</key><string>NOCA turns what you say into text. The text goes to OpenAI to answer you and, in hands-free mode, to judge whether you were talking to NOCA.</string>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict></plist>
PLIST

codesign --force --sign - "$OUT"
if [[ -n "${NO_INSTALL:-}" ]]; then echo "Built $PWD/$OUT"; exit 0; fi
mkdir -p ~/Applications
rm -rf ~/Applications/NOCA.app
cp -R "$OUT" ~/Applications/NOCA.app
echo "Installed ~/Applications/NOCA.app"
