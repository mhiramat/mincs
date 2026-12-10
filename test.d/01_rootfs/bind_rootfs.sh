#!/bin/sh
# description: Test bind option on another rootfs
# requires: root

ROOTFS=$SHARED_DIR/rootfs

if [ ! -d "$ROOTFS" ]; then
  echo "No rootfs found"
  test_unresolved
fi

run_root rm -rf "$ROOTFS"/testdir*
KEY=$(run_root mktemp -d "$ROOTFS/testdirXXXXX")
KEYDIR=$(basename "$KEY")

run_root ./minc -r "$ROOTFS" --bind "./:/$KEYDIR" ls "/$KEYDIR/minc"

run_root rmdir "$KEY"

