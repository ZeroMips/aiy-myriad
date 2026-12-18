#!/bin/bash
# tools/get-tools.sh [driver.exe] : set up the SHAVE compiler from Lenovo's public driver package.
# Needs: curl, innoextract, podman, python3 with the ziglang package (pip install -r requirements.txt).
# The extracted files are Intel's and are not part of this repository: they stay in shave/mvc and private/ (both git-ignored).
set -eu; cd "$(dirname "$0")/.."
URL=https://download.lenovo.com/pccbbs/mobiles/r2gvp04w_v2.exe
mkdir -p private shave/mvc/bin shave/mvc/lib
if [ -n "${1:-}" ]; then cp "$1" private/r2gvp04w_v2.exe
elif [ ! -f private/r2gvp04w_v2.exe ]; then curl -fL -o private/r2gvp04w_v2.exe "$URL"; fi
grep r2gvp04w tools/tools.sha256 | sha256sum -c -
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
innoextract -s -I MVC_DEPEND -d "$T" private/r2gvp04w_v2.exe
M=$(find "$T" -type d -name MVC_DEPEND | head -1)
cp "$M"/bin/movi{Asm,Compile,LLD}64.dll shave/mvc/bin/
cp "$M"/lib/mlib*.a shave/mvc/lib/
grep shave/mvc tools/tools.sha256 | sha256sum -c --quiet - && echo "compiler files OK"
python3 -m ziglang cc -target x86_64-windows-gnu -O1 -w -o shave/mvc/bin/host.exe shave/host.c
podman build -t shave-wine shave/ctx
echo "done. Next: tools/get-firmware.sh (copies Google's firmware from your kit)"
