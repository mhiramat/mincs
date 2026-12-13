#!/bin/sh
# description: Run pulled image

export MINCS_DIR="$SHARED_DIR/marten-$(id -u)"

./marten li | grep "alpine"

./minc --debug -r alpine ls

