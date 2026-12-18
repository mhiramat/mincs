#!/bin/sh
# description: End-to-end CRIU checkpoint, restore, and migration test
# requires: root

CRIU_BIN=${MINC_CRIU_BIN:-}
if [ -z "$CRIU_BIN" ] && [ -x "../criu/criu/criu" ]; then
  CRIU_BIN=$(cd ../criu/criu && pwd)/criu
elif [ -z "$CRIU_BIN" ] && command -v criu > /dev/null 2>&1; then
  CRIU_BIN=$(command -v criu)
fi

if [ -z "$CRIU_BIN" ] || [ ! -x "$CRIU_BIN" ]; then
  echo "CRIU binary not found (set MINC_CRIU_BIN or build ../criu)"
  test_unsupported
fi

if ! run_root "$CRIU_BIN" check > /dev/null 2>&1; then
  echo "CRIU kernel feature check failed"
  test_unsupported
fi

if ! command -v busybox > /dev/null 2>&1; then
  echo "busybox not found for minimal CRIU test rootfs"
  test_unsupported
fi

TEST_BASE=$(mktemp -d "$SHARED_DIR/criu_e2e-XXXXXX")
SRC_MINCS="$TEST_BASE/src_mincs"
DST_MINCS="$TEST_BASE/dst_mincs"
IMG_SRC="$TEST_BASE/rootfs"
mkdir -p "$SRC_MINCS" "$DST_MINCS" "$IMG_SRC/bin" "$IMG_SRC/etc" "$IMG_SRC/dev" "$IMG_SRC/proc" "$IMG_SRC/tmp" "$IMG_SRC/var"

BB_BIN=$(command -v busybox)
cp "$BB_BIN" "$IMG_SRC/bin/busybox"
for _cmd in sh sleep echo cat touch mkdir rm umount; do
  ln -s busybox "$IMG_SRC/bin/$_cmd"
done
for _lib in $(ldd "$BB_BIN" 2>/dev/null | awk '/=> \//{print $3} /^\//{print $1}'); do
  [ -f "$_lib" ] || continue
  mkdir -p "$IMG_SRC$(dirname "$_lib")"
  cp -L "$_lib" "$IMG_SRC$_lib"
done

run_root env MINCS_DIR="$SRC_MINCS" ./marten import "$IMG_SRC" > "$TEST_BASE/img.id"
IMG_ID=$(cat "$TEST_BASE/img.id")
run_root env MINCS_DIR="$SRC_MINCS" ./marten tag "$IMG_ID" criutest

CONT_UUID=$(run_root env MINCS_DIR="$SRC_MINCS" ./minc -r criutest -B --name counter -n raw \
  sh -c 'n=0; while true; do n=$((n + 1)); echo "count=$n"; echo "$n" > /var/count; sleep 0.2 2>/dev/null || sleep 1; done' | head -n 1)

# Wait until utsname and at least count=2 are observed
_tries=0
while [ "$_tries" -lt 50 ]; do
  if run_root env MINCS_DIR="$SRC_MINCS" ./marten logs "$CONT_UUID" 2>/dev/null | grep -q "count=2" && \
     run_root env MINCS_DIR="$SRC_MINCS" ./marten lc 2>/dev/null | grep -q "counter"; then
    break
  fi
  sleep 0.1 2>/dev/null || sleep 1
  _tries=$((_tries + 1))
done
run_root env MINCS_DIR="$SRC_MINCS" ./marten logs counter | grep -q "count=2"

# Checkpoint container and verify it stopped
run_root env MINCS_DIR="$SRC_MINCS" MINC_CRIU_BIN="$CRIU_BIN" ./marten checkpoint counter
run_root env MINCS_DIR="$SRC_MINCS" ./marten lc | grep "counter" | grep -q "CHECKPOINTED"

# Restore container and verify counter advances monotonically
BEFORE_MAX=$(run_root env MINCS_DIR="$SRC_MINCS" ./marten logs counter | sed -n 's/^count=//p' | tail -n 1)
run_root env MINCS_DIR="$SRC_MINCS" MINC_CRIU_BIN="$CRIU_BIN" ./marten restore counter
run_root env MINCS_DIR="$SRC_MINCS" ./marten lc | grep "counter" | grep -q "RUNNING"

_tries=0
AFTER_MAX=$BEFORE_MAX
while [ "$_tries" -lt 50 ]; do
  AFTER_MAX=$(run_root env MINCS_DIR="$SRC_MINCS" ./marten logs counter | sed -n 's/^count=//p' | tail -n 1)
  if [ "${AFTER_MAX:-0}" -gt "${BEFORE_MAX:-0}" ]; then
    break
  fi
  sleep 0.1 2>/dev/null || sleep 1
  _tries=$((_tries + 1))
done
[ "${AFTER_MAX:-0}" -gt "${BEFORE_MAX:-0}" ]

# Checkpoint & cold-migrate to a fresh MINCS_DIR
run_root env MINCS_DIR="$SRC_MINCS" MINC_CRIU_BIN="$CRIU_BIN" \
  ./marten checkpoint --standalone --export "$TEST_BASE/counter.ckpt.tar.gz" counter
run_root env MINCS_DIR="$DST_MINCS" MINC_CRIU_BIN="$CRIU_BIN" \
  ./marten restore --import "$TEST_BASE/counter.ckpt.tar.gz" --name counter-migrated
run_root env MINCS_DIR="$DST_MINCS" ./marten lc | grep "counter-migrated" | grep -q "RUNNING"

MIG_BEFORE=$AFTER_MAX
_tries=0
MIG_AFTER=$MIG_BEFORE
while [ "$_tries" -lt 50 ]; do
  MIG_AFTER=$(run_root env MINCS_DIR="$DST_MINCS" ./marten logs counter-migrated | sed -n 's/^count=//p' | tail -n 1)
  if [ "${MIG_AFTER:-0}" -gt "${MIG_BEFORE:-0}" ]; then
    break
  fi
  sleep 0.1 2>/dev/null || sleep 1
  _tries=$((_tries + 1))
done
[ "${MIG_AFTER:-0}" -gt "${MIG_BEFORE:-0}" ]

# Optional Phase 2: iterative CRIU pre-dump -> final dump -> restore (when mem_dirty_track is enabled)
if run_root "$CRIU_BIN" check --feature mem_dirty_track > /dev/null 2>&1; then
  run_root env MINCS_DIR="$DST_MINCS" MINC_CRIU_BIN="$CRIU_BIN" \
    ./marten checkpoint --pre-dump counter-migrated
  run_root env MINCS_DIR="$DST_MINCS" MINC_CRIU_BIN="$CRIU_BIN" \
    ./marten checkpoint --pre-dump counter-migrated
  run_root env MINCS_DIR="$DST_MINCS" MINC_CRIU_BIN="$CRIU_BIN" \
    ./marten checkpoint counter-migrated
  run_root env MINCS_DIR="$DST_MINCS" ./marten lc | grep "counter-migrated" | grep -q "CHECKPOINTED"

  PRE_BEFORE=$MIG_AFTER
  run_root env MINCS_DIR="$DST_MINCS" MINC_CRIU_BIN="$CRIU_BIN" \
    ./marten restore counter-migrated
  run_root env MINCS_DIR="$DST_MINCS" ./marten lc | grep "counter-migrated" | grep -q "RUNNING"
  _tries=0
  PRE_AFTER=$PRE_BEFORE
  while [ "$_tries" -lt 50 ]; do
    PRE_AFTER=$(run_root env MINCS_DIR="$DST_MINCS" ./marten logs counter-migrated | sed -n 's/^count=//p' | tail -n 1)
    if [ "${PRE_AFTER:-0}" -gt "${PRE_BEFORE:-0}" ]; then
      break
    fi
    sleep 0.1 2>/dev/null || sleep 1
    _tries=$((_tries + 1))
  done
  [ "${PRE_AFTER:-0}" -gt "${PRE_BEFORE:-0}" ]
fi

run_root env MINCS_DIR="$DST_MINCS" ./marten stop counter-migrated
run_root rm -rf "$TEST_BASE"
