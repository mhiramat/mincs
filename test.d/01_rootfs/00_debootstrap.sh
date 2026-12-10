#!/bin/sh
# description: Prepare rootfs by debootstrap (take a while)
# requires: root

ROOTFS=$SHARED_DIR/rootfs

if [ ! -d "$ROOTFS" ] ; then
  run_root mkdir -p "$ROOTFS"
  run_root "$TOP_DIR/samples/scripts/build-debian-rootfs.sh" "$ROOTFS" --deb stable
fi
