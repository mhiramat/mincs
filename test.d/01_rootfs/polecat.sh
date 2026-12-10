#!/bin/sh
# description: Testing polecat script
# requires: root

ROOTFS=$SHARED_DIR/rootfs

if [ ! -d "$ROOTFS" ]; then
  echo "No rootfs found"
  test_unresolved
fi

OUTSH=$(mktemp /tmp/polecat-XXXXX.sh)

run_root ./polecat -o "$OUTSH" "$ROOTFS" ps

run_root "$OUTSH" | grep '^[ \t]*1.*ps$'

run_root rm -f "$OUTSH"
