#!/bin/bash
# Build HelSpin-<version>-linux-x86_64.tar.gz: a folder with the app, every
# library it needs, and install.sh. No Python or conda on the user's machine.
#
# Run it INSIDE an Ubuntu 20.04 container, from the repository root:
#
#   docker run --rm -v "$PWD":/src -w /src ubuntu:20.04 packaging/build_linux.sh
#
# Why a container with an old system: a frozen app runs only where the C
# library (glibc) is at least as new as on the machine that built it. Built on
# a current Ubuntu it would not start on the older systems of NMR facilities.
# For the same reason Qt is held at PYSIDE below: PySide6 6.10 and later need
# glibc 2.34, which Ubuntu 20.04, Debian 11 and RHEL / Rocky / Alma 8 lack.
#
# An optional argument is the source tree to build, when it is not this one
# (an older tag that has no Linux script of its own).
set -euo pipefail

PYSIDE="6.9.3"
GLIBC_MAX="2.28"          # RHEL / Rocky / Alma 8; checked at the end

HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="$(cd "${1:-$HERE/..}" && pwd)"
ARCH="$(uname -m)"

[[ "$(id -u)" == 0 && -f /etc/debian_version ]] || {
    echo "error: run this inside the container (see the top of this file)" >&2
    exit 1
}

echo "==> Build system"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
    ca-certificates binutils python3-pip xvfb xauth \
    libegl1 libgl1 libfontconfig1 libfreetype6 libdbus-1-3 libglib2.0-0 \
    libxkbcommon0 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 \
    libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 \
    libxcb-shape0 libxcb-sync1 libxcb-xfixes0 libxcb-xinerama0 libxcb-xkb1 \
    libx11-xcb1 libwayland-client0 libwayland-cursor0 libwayland-egl1 \
    libgssapi-krb5-2 fonts-dejavu-core > /dev/null

echo "==> Python and dependencies"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
python3 -m pip install -q uv
export UV_PYTHON_INSTALL_DIR="$WORK/python" UV_LINK_MODE=copy
uv python install -q 3.12
uv venv -q -p 3.12 "$WORK/venv"
# Built from a copy, so no root-owned build files are left in the source tree.
mkdir "$WORK/src"
tar -C "$SRC" --exclude=./dist --exclude=./build --exclude=./.git -cf - . |
    tar -C "$WORK/src" -xf -
uv pip install -q -p "$WORK/venv" "$WORK/src" "PySide6==$PYSIDE" pyinstaller

cd "$WORK/src"
VERSION="$("$WORK/venv/bin/python" -c 'import sys; sys.path.insert(0, "packaging"); from spec_support import read_version; print(read_version("."))')"
NAME="HelSpin-${VERSION}-linux-${ARCH}"

echo "==> HelSpin ${VERSION} for Linux ${ARCH}"
"$WORK/venv/bin/pyinstaller" packaging/helspin.spec --noconfirm \
    --distpath "$WORK/dist" --workpath "$WORK/build" > "$WORK/pyinstaller.log" 2>&1 ||
    { tail -40 "$WORK/pyinstaller.log"; exit 1; }
APP="$WORK/$NAME"
mv "$WORK/dist/HelSpin" "$APP"

# Libraries every Linux desktop has are taken from there, not shipped. The
# graphics drivers, fonts and session need the system's own version, and the
# copies from the build system would need glibc 2.30.
for lib in libstdc++.so.6 libgcc_s.so.1 libglib-2.0.so.0 libgio-2.0.so.0 \
           libgobject-2.0.so.0 libgmodule-2.0.so.0 libgthread-2.0.so.0 \
           libdbus-1.so.3 libfontconfig.so.1 libfreetype.so.6 libpng16.so.16 \
           libexpat.so.1 libsystemd.so.0 libselinux.so.1 libmount.so.1 \
           libblkid.so.1 libgcrypt.so.20 libgpg-error.so.0 libpcre.so.3 \
           libpcre2-8.so.0 libffi.so.7; do
    rm -f "$APP/_internal/$lib"
done

cp "$HERE/linux/install.sh" "$HERE/linux/uninstall.sh" "$HERE/linux/README.txt" "$APP/"
cp packaging/helspin.desktop helspin/resources/icon.png "$APP/"
cp LICENSE NOTICE "$APP/"
chmod 755 "$APP"/*.sh "$APP/HelSpin"

echo "==> Checks"
NEEDS="$(find "$APP" -type f \( -name '*.so*' -o -name HelSpin \) -print0 |
    xargs -0 objdump -T 2>/dev/null | grep -o 'GLIBC_[0-9.]*' | sort -Vu | tail -1)"
echo "    needs $NEEDS"
[[ "$(printf '%s\n' "${NEEDS#GLIBC_}" "$GLIBC_MAX" | sort -V | tail -1)" == "$GLIBC_MAX" ]] || {
    echo "error: the app would need a newer glibc than $GLIBC_MAX" >&2; exit 1; }

REPORTED="$("$APP/HelSpin" --version)"
echo "    $REPORTED"
[[ "$REPORTED" == "HelSpin ${VERSION}" ]] || {
    echo "error: expected 'HelSpin ${VERSION}'" >&2; exit 1; }

# The window must open and stay open: timeout's own exit code is 124.
CODE=0
HOME="$WORK" timeout 20 xvfb-run -a "$APP/HelSpin" > "$WORK/run.log" 2>&1 || CODE=$?
[[ "$CODE" == 124 ]] || { cat "$WORK/run.log"; echo "error: the window did not stay open ($CODE)" >&2; exit 1; }
echo "    the window opens"

mkdir -p "$SRC/dist"
OUT="$SRC/dist/$NAME.tar.gz"
tar -C "$WORK" --owner=0 --group=0 -czf "$OUT" "$NAME"
chown "$(stat -c %u:%g "$SRC")" "$SRC/dist" "$OUT"
echo "==> $OUT ($(du -h "$OUT" | cut -f1))"
