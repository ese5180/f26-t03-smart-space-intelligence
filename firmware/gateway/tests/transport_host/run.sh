#!/bin/bash
# Builds the gateway's transport.c on the host with gcc and runs its tests: bash run.sh [-v]
set -e
here="$(cd "$(dirname "$0")" && pwd)"
out="${TMPDIR:-/tmp}/s2i_transport_host"
gcc -std=gnu11 -O1 -g -Wall -Wno-unused-function -Wno-unused-variable -include "$here/shim.h" -I "$here/inc"     -I "$here/../../src" -I "$here/../../../common" -o "$out" "$here/transport_test.c"
"$out" "$@"
