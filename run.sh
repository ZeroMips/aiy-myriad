#!/bin/bash
# run.sh NAME [runs] : copy, run on the kit, fetch and decode (early GPIO-recording experiments)
# KIT=user@host of the Pi (default pi@raspberrypi.local), KIT_SSH = extra ssh options
H=${KIT:-pi@raspberrypi.local}; N=$1; R=${2:-1}
cd "$(dirname "$0")"
O="-q -o BatchMode=yes -o ConnectTimeout=10 ${KIT_SSH:-}"
ssh $O $H "mkdir -p myr" && scp $O build/probe_$N.mvcmd kit/*.py kit/rx.c $H:myr/ && ssh $O $H "cd myr && { [ rx -nt rx.c ] || gcc -O2 -o rx rx.c; } && sudo timeout 200 python3 dump.py $N $R" || exit 1
mkdir -p build/runs; scp $O "$H:myr/$N.*.edges" build/runs/ && for i in $(seq 0 $((R-1))); do echo "== $N run $i"; python3 host/dec.py build/runs/$N.$i.edges; done
