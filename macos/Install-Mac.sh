#!/usr/bin/env bash
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
app="$here/Rufus.app"
resources="$app/Contents/Resources"
if [[ ! -f "$resources/requirements-macos.txt" ]]; then
  echo "Entpacke Rufus.app und Install-Mac.sh in denselben Ordner." >&2
  exit 1
fi

if ! command -v python3 >/dev/null || ! python3 -c 'import sys; assert sys.version_info >= (3, 10)'; then
  echo "Installiere zuerst Python 3.10 oder neuer." >&2
  exit 1
fi
support="$HOME/Library/Application Support/Rufus"
mkdir -p "$support"
python3 -m venv "$support/venv"
"$support/venv/bin/python" -m pip install -r "$resources/requirements-macos.txt"
open "$app"
