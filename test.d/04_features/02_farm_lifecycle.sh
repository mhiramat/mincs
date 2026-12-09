#!/bin/sh
# description: Test marten and minc-farm image/container lifecycle

export MINCS_DIR="$SHARED_DIR/farm_test"
rm -rf "$MINCS_DIR"
mkdir -p "$MINCS_DIR"

SRC=$(mktemp -d "$SHARED_DIR/src-XXXXXX")
echo "base-layer" > "$SRC/file1"

# Import directory as base image
IMG1=$(./marten import "$SRC")
test -n "$IMG1"

# List and tag image
./marten li | grep -q "$(printf "%s" "$IMG1" | cut -b 1-12)"
./marten tag "$IMG1" baseimg
./marten li --long | grep -q "baseimg"

# Fork a container from tagged image
CID=$(./libexec/minc-farm fork baseimg)
test -n "$CID"
CDIR=$(./libexec/minc-farm dir "$CID")
test -d "$CDIR"

# Rename container
./marten rename "$CID" mycontainer
./marten lc | grep -q "mycontainer"

# Add a file to container storage and commit as a new layered image
mkdir -p "$CDIR/storage"
echo "upper-layer" > "$CDIR/storage/file2"
IMG2=$(./marten commit mycontainer)
test -n "$IMG2"

# Verify imagestack returns colon-separated multi-layer path
STACK=$(./libexec/minc-farm imagestack "$IMG2")
case "$STACK" in
  *"$IMG2/root:"*"$IMG1/root") ;;
  *) false ;;
esac

# Dependency check: cannot remove baseimg while IMG2 and mycontainer depend on it
! ./marten rmi baseimg

# Verify lc status reporting (STOPPED by default, RUNNING with live pid), logs, and stop
./marten lc | grep "mycontainer" | grep -q "STOPPED"
echo "hello-container-log" > "$CDIR/log"
[ "$(./marten logs mycontainer)" = "hello-container-log" ]

sleep 30 &
DUMMY_PID=$!
echo "$DUMMY_PID" > "$CDIR/pid"
./marten lc | grep "mycontainer" | grep -q "RUNNING"
./marten stop mycontainer
! kill -0 "$DUMMY_PID" 2>/dev/null
rm -f "$CDIR/pid"

# Force-remove baseimg and all dependent images/containers via rmi -f
./marten rmi -f baseimg
[ ! -d "$MINCS_DIR/images/$IMG1" ]
[ ! -d "$MINCS_DIR/images/$IMG2" ]
[ ! -d "$CDIR" ]

rm -rf "$SRC" "$MINCS_DIR"
