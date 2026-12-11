#!/bin/bash
# Installation de Flow 2.0 en une ligne :
#   curl -fsSL https://raw.githubusercontent.com/necom23/flow-2/main/install.sh | bash
set -e
TMP="$(mktemp -d)"
echo "→ Téléchargement de Flow 2.0…"
curl -fsSL -o "$TMP/Flow-2.0.zip" https://github.com/necom23/flow-2/releases/latest/download/Flow-2.0.zip
ditto -x -k "$TMP/Flow-2.0.zip" "$TMP"
bash "$TMP/Flow 2.0/Installer Flow 2.0.command" </dev/tty
