#!/bin/sh
# description: Test nopriv option
# requires: root

ROOTFS=$SHARED_DIR/rootfs

if [ ! -d "$ROOTFS" ]; then
  echo "No rootfs found"
  test_unresolved
fi

run_root rm -f "$ROOTFS"/testfile.*
KEY=$(run_root mktemp "$ROOTFS/testfile.XXXXX")
KEYFILE=$(basename "$KEY")
run_root sh -c "echo '$KEYFILE' > '$KEY' && chmod a+r '$KEY'"

if [ "$(id -u)" -eq 0 ] && [ -n "${SUDO_USER:-}" ]; then
  OUT=$(sudo -u "$SUDO_USER" ./minc --nopriv "$ROOTFS" cat "/$KEYFILE")
else
  OUT=$(./minc --nopriv "$ROOTFS" cat "/$KEYFILE")
fi
[ "$OUT" = "$KEYFILE" ]

run_root rm -f "$KEY"


