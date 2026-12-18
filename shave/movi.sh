#!/bin/bash
# runs host.exe in a container: no network, only this folder visible, tools read-only
B=$(cd "$(dirname "$0")" && pwd); mkdir -p "$B/work"
exec podman run --rm --network none --cap-drop all --security-opt no-new-privileges -e OUTF -e LDS -v "$B/mvc:/mvc:ro" -v "$B/work:/work" -w /work localhost/shave-wine timeout 120 wine /mvc/bin/host.exe "$@"
