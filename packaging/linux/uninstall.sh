#!/bin/sh
# Removes what install.sh installed. Settings and the sample index stay.
set -eu
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
APP="$HOME/.local/opt/HelSpin"
[ -x "$APP/HelSpin" ] && rm -rf "$APP"
[ -L "$HOME/.local/bin/helspin" ] && rm -f "$HOME/.local/bin/helspin"
rm -f "$DATA/applications/helspin.desktop" "$DATA/icons/hicolor/512x512/apps/helspin.png"
echo "HelSpin is removed."
