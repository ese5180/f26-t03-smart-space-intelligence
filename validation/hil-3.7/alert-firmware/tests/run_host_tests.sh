#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
test_dir=$(mktemp -d "${TMPDIR:-/tmp}/neopixel-tests.XXXXXX")
trap 'rm -rf "$test_dir"' EXIT HUP INT TERM
"${CC:-cc}" -std=c11 -Wall -Wextra -Werror -pedantic \
    -fsanitize="${NP_SANITIZERS:-undefined}" -fno-omit-frame-pointer -g \
    -I src tests/test_protocol.c src/protocol.c -o "$test_dir/test_protocol"
"$test_dir/test_protocol"
