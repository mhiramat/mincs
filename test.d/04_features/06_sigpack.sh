#!/bin/sh
# description: Test sigpack key generation, signing, encryption, and verification

if ! command -v openssl >/dev/null 2>&1; then
  test_unresolved
fi

SIGDIR=$(mktemp -d "$SHARED_DIR/sigpack-XXXXXX")
(
  cd "$SIGDIR" || exit 1
  "$TOP_DIR/sigpack/genkeys.sh" host
  "$TOP_DIR/sigpack/genkeys.sh" client
  echo "secret-container-payload" > payload.txt

  "$TOP_DIR/sigpack/package.sh" payload.txt client_public.pem
  test -f payload.txt.tar
  test -f payload.txt.enc.tar

  rm -f payload.txt signature password password.enc payload.txt.enc
  "$TOP_DIR/sigpack/unpackage.sh" payload.txt.enc.tar host_public.pem
  test "$(cat payload.txt)" = "secret-container-payload"
)
rm -rf "$SIGDIR"
