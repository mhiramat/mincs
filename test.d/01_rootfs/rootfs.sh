#!/bin/sh
# description: Test root option to change root
# requires: root

ROOTFS=$SHARED_DIR/rootfs

if [ ! -d "$ROOTFS" ]; then
  echo "No rootfs found"
  test_unresolved
fi

run_root rm -f "$ROOTFS"/testfile.*
KEY=$(run_root mktemp "$ROOTFS/testfile.XXXXX")
KEYFILE=$(basename "$KEY")
run_root sh -c "echo '$KEYFILE' > '$KEY'"

test "$(run_root ./minc -r "$ROOTFS" cat "/$KEYFILE")" = "$KEYFILE"

run_root rm -f "$KEY"


