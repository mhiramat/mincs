#!/bin/sh
# description: Testing polecat script
# requires: root

ROOTFS=$SHARED_DIR/rootfs

if [ ! -d "$ROOTFS" ]; then
  echo "No rootfs found"
  test_unresolved
fi

# Create temp output file as the same user that runs polecat so Linux
# fs.protected_regular >= 1 does not reject root's O_CREAT redirect in /tmp.
OUTSH=$(run_root mktemp /tmp/polecat-XXXXX.sh)

run_root ./polecat -o "$OUTSH" "$ROOTFS" ps

run_root "$OUTSH" | grep '^[ \t]*1.*ps$'

run_root rm -f "$OUTSH"
