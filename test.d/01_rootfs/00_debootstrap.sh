#!/bin/sh
# description: Prepare rootfs by debootstrap (take a while)
# requires: root

ROOTFS=$SHARED_DIR/rootfs

if [ ! -x "$ROOTFS/bin/sh" ] ; then
  run_root rm -rf "$ROOTFS" "${ROOTFS}.tmp"
  run_root mkdir -p "${ROOTFS}.tmp"
  if run_root "$TOP_DIR/samples/scripts/build-debian-rootfs.sh" "${ROOTFS}.tmp" --deb stable && \
     [ -x "${ROOTFS}.tmp/bin/sh" ]; then
    run_root mv "${ROOTFS}.tmp" "$ROOTFS"
  else
    run_root rm -rf "${ROOTFS}.tmp"
    exit 1
  fi
fi
