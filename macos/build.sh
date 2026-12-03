#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
out="${1:-$root/dist}"
version="${2:-0.1.0}"
app="$out/Rufus.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
arch="$(uname -m)"
swiftc -swift-version 5 -O -target "$arch-apple-macos13.0" \
  -framework AppKit -framework AVFoundation -framework Security \
  -framework ServiceManagement -framework Speech \
  "$root/macos/main.swift" -o "$app/Contents/MacOS/Rufus"
sed "s/@VERSION@/$version/g" "$root/macos/Info.plist" > "$app/Contents/Info.plist"
for file in gemini_live.py macos_tools.py requirements-live.txt requirements-macos.txt; do
  cp "$root/$file" "$app/Contents/Resources/$file"
done
cp "$root/macos/Install-Mac.sh" "$out/Install-Mac.sh"
chmod +x "$out/Install-Mac.sh"
codesign --force --sign - "$app"
codesign --verify --strict "$app"
plutil -lint "$app/Contents/Info.plist"
