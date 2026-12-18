#!/bin/bash
# kit.sh SCRIPT [files..] : copy the Python side plus build files and run SCRIPT on the kit as root
# KIT=user@host of the Pi (default pi@raspberrypi.local), KIT_SSH = extra ssh options, LIMIT = timeout in seconds
cd "$(dirname "$0")"; H=${KIT:-pi@raspberrypi.local}; P=$1; shift
O="-q -o BatchMode=yes -o ConnectTimeout=10 ${KIT_SSH:-}"
ssh $O $H "mkdir -p myr" && scp $O build/probe_monitor.mvcmd kit/*.py "$@" $H:myr/ && ssh $O $H "cd myr && sudo timeout ${LIMIT:-240} python3 -u $P 2>&1"
