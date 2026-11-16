#!/usr/bin/env bash
set -Eeuo pipefail

CI_SOURCE=${CI_SOURCE:?Set CI_SOURCE to the read-only source checkout}
CI_WORK=${CI_WORK:?Set CI_WORK to a separate build directory}
export PYTHONDONTWRITEBYTECODE=1
export ZEPHYR_TOOLCHAIN_VARIANT=zephyr
export ZEPHYR_SDK_INSTALL_DIR=${ZEPHYR_SDK_INSTALL_DIR:-/opt/toolchains/zephyr-sdk-1.0.1}
SDK_ROOT="$CI_WORK/sdk"
OUT="$CI_WORK/artifacts"
export ZEPHYR_BASE="$SDK_ROOT/zephyr"

stage() {
  local label=$1
  local result=0
  # A new shell keeps errexit enabled inside a stage even though the parent
  # records its failure and continues with the other independent stages.
  bash -Eeuo pipefail "$CI_SOURCE/.github/ci/run.sh" --stage "$label" 2>&1 |
    tee "$OUT/logs/$label.log" || result=$?
  if (( result == 0 )); then
    printf '| %s | Passed |\n' "$label" >> "$OUT/summary.md"
  else
    printf '| %s | Failed (%s) |\n' "$label" "$result" >> "$OUT/summary.md"
  fi
  return "$result"
}

bootstrap() {
  test -d "$ZEPHYR_SDK_INSTALL_DIR"
  python3 -m pip install --disable-pip-version-check 'west==1.4.0'
  cp "$CI_SOURCE/.github/ci/west.yml" "$SDK_ROOT/manifest/west.yml"
  cd "$SDK_ROOT"
  west init -l manifest
  west update --narrow -o=--depth=1
  west zephyr-export
  west config build.sysbuild false
  python3 -m pip install --disable-pip-version-check \
    -r nrf/scripts/requirements.txt \
    -r zephyr/scripts/requirements-base.txt \
    -r zephyr/scripts/requirements-build-test.txt \
    -r zephyr/scripts/requirements-run-test.txt
  west blobs fetch nrf_wifi
  export ZEPHYR_BASE="$SDK_ROOT/zephyr"
  west manifest --freeze > "$OUT/west-frozen.yml"
  {
    python3 --version
    west --version
    cmake --version
    ninja --version
    cat "$ZEPHYR_SDK_INSTALL_DIR/sdk_version"
    python3 -m pip freeze
  } > "$OUT/logs/tool-versions.log"
}

build_radar() {
  cd "$SDK_ROOT"
  west build --no-sysbuild -b xiao_ble/nrf52840/sense \
    -s "$CI_SOURCE/firmware/radar_node" -d "$CI_WORK/build/radar_node"
  test -s "$CI_WORK/build/radar_node/zephyr/zephyr.hex"
  python3 "$CI_SOURCE/.github/ci/results.py" collect \
    "$CI_WORK/build/radar_node" "$OUT/firmware/radar_node"
}

build_light() {
  cd "$SDK_ROOT"
  west build --no-sysbuild -b xiao_ble/nrf52840 \
    -s "$CI_SOURCE/firmware/light_node" -d "$CI_WORK/build/light_node"
  test -s "$CI_WORK/build/light_node/zephyr/zephyr.hex"
  python3 "$CI_SOURCE/.github/ci/results.py" collect \
    "$CI_WORK/build/light_node" "$OUT/firmware/light_node"
}

build_gateway() {
  cd "$SDK_ROOT"
  local private_dir="$CI_WORK/private"
  mkdir -p "$private_dir"
  chmod 700 "$private_dir"
  python3 bootloader/mcuboot/scripts/imgtool.py keygen \
    -k "$private_dir/ci-ecdsa-p256.pem" -t ecdsa-p256
  printf 'SB_CONFIG_BOOT_SIGNATURE_KEY_FILE="%s"\n' \
    "$private_dir/ci-ecdsa-p256.pem" > "$private_dir/signing.conf"
  west build --sysbuild -b nrf7002dk/nrf5340/cpuapp \
    -s "$CI_SOURCE/firmware/gateway" -d "$CI_WORK/build/gateway" -- \
    "-DSB_EXTRA_CONF_FILE=$CI_SOURCE/firmware/gateway/sysbuild-g2.conf;$private_dir/signing.conf" \
    "-DEXTRA_CONF_FILE=$CI_SOURCE/firmware/gateway/g2.conf;$CI_SOURCE/firmware/gateway/ble.conf" \
    "-Dgateway_S2I_COMMON_DIR=$CI_SOURCE/firmware/common"
  test -s "$CI_WORK/build/gateway/gateway/zephyr/zephyr.signed.hex"
  test -s "$CI_WORK/build/gateway/mcuboot/zephyr/zephyr.hex"
  test -s "$CI_WORK/build/gateway/hci_ipc/zephyr/zephyr.hex"
  python3 bootloader/mcuboot/scripts/imgtool.py verify \
    -k "$private_dir/ci-ecdsa-p256.pem" \
    "$CI_WORK/build/gateway/gateway/zephyr/zephyr.signed.bin"
  python3 "$CI_SOURCE/.github/ci/results.py" collect \
    "$CI_WORK/build/gateway" "$OUT/firmware/gateway"
}

run_ztests() {
  cd "$SDK_ROOT"
  local roots=(-T "$CI_SOURCE/firmware")
  if [[ -d "$CI_SOURCE/tests" ]]; then
    roots+=(-T "$CI_SOURCE/tests")
  fi
  local result=0
  python3 zephyr/scripts/twister "${roots[@]}" --integration --inline-logs \
    --outdir "$CI_WORK/twister" || result=$?
  python3 "$CI_SOURCE/.github/ci/results.py" tests \
    "$CI_WORK/twister" "$OUT/tests/zephyr" || result=1
  return "$result"
}

run_python_tests() {
  # Independent from the TCP monitor process; this opens no port or connection.
  python3 -m unittest discover -s "$CI_SOURCE/software/monitor/tests" -v
}

# Child stages are invoked unconditionally, with their own errexit handling.
if [[ ${1:-} == --stage ]]; then
  case ${2:-} in
    setup) bootstrap ;;
    radar_node) build_radar ;;
    light_node) build_light ;;
    gateway) build_gateway ;;
    zephyr-unit-tests) run_ztests ;;
    python-unit-tests) run_python_tests ;;
    *) printf 'Unknown CI stage\n' >&2; exit 2 ;;
  esac
  exit 0
fi

mkdir -p "$OUT/logs" "$OUT/firmware" "$OUT/tests" "$SDK_ROOT/manifest"
printf '# Firmware CI\n\nCommit: `%s`\n\n' "${CI_COMMIT:-local}" > "$OUT/summary.md"
printf 'Gateway images use a disposable CI signing key. Do not install them on the project boards.\n\n' >> "$OUT/summary.md"
printf '| Stage | Result |\n|---|---|\n' >> "$OUT/summary.md"
stage setup || exit 1
overall=0
stage radar_node || overall=1
stage light_node || overall=1
stage gateway || overall=1
stage zephyr-unit-tests || overall=1
stage python-unit-tests || overall=1
python3 "$CI_SOURCE/.github/ci/results.py" manifest "$OUT"
exit "$overall"
