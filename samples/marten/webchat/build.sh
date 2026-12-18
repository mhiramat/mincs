#!/bin/sh
# build.sh : Build the sample webchat marten image from python:alpine
#
# Copyright (C) 2026 Masami Hiramatsu <masami.hiramatsu@gmail.com>
# This program is released under the MIT License, see LICENSE.

set -eu
[ -n "${MINC_DEBUG:-}" ] && set -x

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
REPO_ROOT=$(cd "$SCRIPT_DIR/../../.." && pwd)

IMAGE_NAME=webchat
BASE_TAG=python:alpine
BASE_NAME=
FORCE=0
MINC_BIN=
MARTEN_BIN=

usage() {
  cat << EOF
Build the MINCS sample 'webchat' image via marten + minc + marten commit.
Usage: $0 [options]
  --image NAME       Target image tag name (default: webchat)
  --base TAG         Docker Hub base image tag (default: python:alpine)
  --base-name NAME   Local marten tag for the pulled base image
  --force            Remove existing target image before rebuilding
  --minc PATH        Path to minc command
  --marten PATH      Path to marten command
  -h, --help         Show this help
EOF
  exit "${1:-0}"
}

while [ $# -ne 0 ]; do
  case "$1" in
    --image)
      [ $# -ge 2 ] || usage 1
      IMAGE_NAME=$2
      shift 2
      ;;
    --base)
      [ $# -ge 2 ] || usage 1
      BASE_TAG=$2
      shift 2
      ;;
    --base-name)
      [ $# -ge 2 ] || usage 1
      BASE_NAME=$2
      shift 2
      ;;
    --force)
      FORCE=1
      shift 1
      ;;
    --minc)
      [ $# -ge 2 ] || usage 1
      MINC_BIN=$2
      shift 2
      ;;
    --marten)
      [ $# -ge 2 ] || usage 1
      MARTEN_BIN=$2
      shift 2
      ;;
    -h|--help)
      usage 0
      ;;
    *)
      echo "Error: unknown option: $1" 1>&2
      usage 1
      ;;
  esac
done

# Prefer repo-local minc/marten when run from a source checkout, else use PATH.
if [ -z "$MINC_BIN" ]; then
  if [ -x "$REPO_ROOT/minc" ]; then
    MINC_BIN="$REPO_ROOT/minc"
  else
    MINC_BIN=$(command -v minc 2>/dev/null ||:)
  fi
fi
if [ -z "$MARTEN_BIN" ]; then
  if [ -x "$REPO_ROOT/marten" ]; then
    MARTEN_BIN="$REPO_ROOT/marten"
  else
    MARTEN_BIN=$(command -v marten 2>/dev/null ||:)
  fi
fi

[ -x "$MINC_BIN" ] || { echo "Error: minc executable not found." 1>&2; exit 1; }
[ -x "$MARTEN_BIN" ] || { echo "Error: marten executable not found." 1>&2; exit 1; }
[ -f "$SCRIPT_DIR/chat-server.py" ] || { echo "Error: $SCRIPT_DIR/chat-server.py not found." 1>&2; exit 1; }

if [ -z "$BASE_NAME" ]; then
  BASE_NAME=$(printf "%s" "${BASE_TAG##*/}" | tr ':' '-')
fi

image_exists() { # name
  "$MARTEN_BIN" li | awk -v target="$1" 'NR > 1 && $NF == target { found=1 } END { exit !found }'
}

TMP_OUT=$(mktemp "${XDG_RUNTIME_DIR:-/tmp}/webchat-build-XXXXXX")
CID=
cleanup() {
  _rc=$?
  rm -f "$TMP_OUT"
  if [ -n "$CID" ]; then
    "$MARTEN_BIN" rm "$CID" > /dev/null 2>&1 ||:
  fi
  return "$_rc"
}
trap cleanup EXIT

:;: 'Check whether target image already exists';:
if image_exists "$IMAGE_NAME"; then
  if [ "$FORCE" -eq 1 ]; then
    echo "Removing existing image '$IMAGE_NAME'..."
    "$MARTEN_BIN" rmi "$IMAGE_NAME"
  else
    echo "Error: image '$IMAGE_NAME' already exists (pass --force to rebuild)." 1>&2
    exit 1
  fi
fi

:;: 'Pull base image if not yet present in marten store';:
if ! image_exists "$BASE_NAME"; then
  echo "Pulling base image '$BASE_TAG' as '$BASE_NAME'..."
  "$MARTEN_BIN" pull --name "$BASE_NAME" "$BASE_TAG"
fi

:;: 'Install chat-server.py into a temporary container layer';:
set -- -r "$BASE_NAME" -b "$SCRIPT_DIR/chat-server.py:/tmp/chat-server.py:ro"
if [ "$(id -u)" -ne 0 ]; then
  # Virtual-root (--user 0) avoids requiring setpriv --ambient-caps in minimal
  # Alpine images when building rootlessly.
  set -- --user 0 "$@"
fi
"$MINC_BIN" "$@" sh -c \
  'mkdir -p /usr/local/bin && cp /tmp/chat-server.py /usr/local/bin/chat-server && chmod 755 /usr/local/bin/chat-server' \
  > "$TMP_OUT"

CID=$(head -n 1 "$TMP_OUT")
[ -n "$CID" ] || { echo "Error: failed to obtain temporary container UUID." 1>&2; exit 1; }

:;: 'Commit container upper layer into tagged marten image';:
IMG_UUID=$("$MARTEN_BIN" commit "$CID")
"$MARTEN_BIN" tag "$IMG_UUID" "$IMAGE_NAME"
"$MARTEN_BIN" rm "$CID" > /dev/null
CID=

echo "Built marten image '$IMAGE_NAME' ($IMG_UUID)"
echo ""
echo "Run as root (recommended for CRIU checkpoint/restore and migration):"
echo "  sudo $MINC_BIN -r $IMAGE_NAME -B --name chat1 -n dens -p 8080:8080 python3 -u /usr/local/bin/chat-server"
echo "Run rootlessly (requires pasta for -p):"
echo "  $MINC_BIN -r $IMAGE_NAME -B --user 0 --name chat1 -n pasta -p 8080:8080 python3 -u /usr/local/bin/chat-server"
