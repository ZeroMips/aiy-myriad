#!/bin/bash
# tools/get-firmware.sh : copy Google's Vision Bonnet firmware from your kit (KIT=user@host, default pi@raspberrypi.local).
# Our boot image reuses its DDR start-up code (host/withddr.py). It is Google's file and stays in private/ (git-ignored).
set -eu; cd "$(dirname "$0")/.."; mkdir -p private
scp -q ${KIT_SSH:-} "${KIT:-pi@raspberrypi.local}:/lib/firmware/myriad_fw.mvcmd" private/
sha256sum -c tools/firmware.sha256 || echo "warning: different firmware version; DDR start-up offsets in host/withddr.py may not match"
python3 host/mkseg.py
