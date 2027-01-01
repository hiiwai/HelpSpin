#!/bin/sh
# Installs HelSpin for the current user. No administrator rights, no Python.
#
#   ~/.local/opt/HelSpin                          the app
#   ~/.local/bin/helspin                          the command
#   ~/.local/share/applications/helspin.desktop   the menu entry
set -eu

HERE="$(cd "$(dirname "$0")" && pwd)"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
APP="$HOME/.local/opt/HelSpin"
BIN="$HOME/.local/bin"
ICONS="$DATA/icons/hicolor/512x512/apps"

[ "$HERE" != "$APP" ] || { echo "This is the installed copy already."; exit 1; }
if [ -e "$APP" ] && [ ! -x "$APP/HelSpin" ]; then
    echo "error: $APP exists and is not HelSpin; nothing was changed." >&2
    exit 1
fi
if [ -e "$BIN/helspin" ] && [ ! -L "$BIN/helspin" ]; then
    echo "error: $BIN/helspin exists and is not a link made by this installer;" >&2
    echo "       nothing was changed." >&2
    exit 1
fi

mkdir -p "$HOME/.local/opt" "$BIN" "$DATA/applications" "$ICONS"
# Copy first, then swap, so a full disk cannot leave half an app behind.
rm -rf "$APP.new"
cp -R "$HERE" "$APP.new"
rm -rf "$APP"
mv "$APP.new" "$APP"

ln -sf "$APP/HelSpin" "$BIN/helspin"
cp "$APP/icon.png" "$ICONS/helspin.png"
sed "s|^Exec=.*|Exec=\"$APP/HelSpin\" %f|" "$APP/helspin.desktop" \
    > "$DATA/applications/helspin.desktop"
update-desktop-database "$DATA/applications" 2>/dev/null || true

echo "Installed $("$APP/HelSpin" --version)."
echo "Start it from the applications menu, or with: $BIN/helspin"
