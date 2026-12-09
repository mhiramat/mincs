#!/bin/sh
# Public-key Signed(and encrypted) Package Maker
#
# Copyright (C) 2016 Masami Hiramatsu <masami.hiramatsu@gmail.com>
# This program is released under the MIT License, see LICENSE.

# Usage: ./package <target-file> [client pubkey]

set -eu

HOST_PRIKEY=host_private.pem
CLIENT_PUBKEY=${2:-}
TARGET=${1:-}

die() {
  echo "$*"
  exit 1
}

[ -f "$TARGET" ] || die "target file must be given!!"

gen_pass() {
  tr -dc 'a-zA-Z0-9' < /dev/urandom | fold -w "$1" | head -n 1
}

echo "Make the signature from $HOST_PRIKEY"
openssl dgst -sha256 -sign "$HOST_PRIKEY" "$TARGET" > signature
tar cf "$TARGET.tar" "$TARGET" signature
echo "$TARGET.tar"

if [ -n "$CLIENT_PUBKEY" ] && [ -f "$CLIENT_PUBKEY" ]; then
  echo "Encrypt the $TARGET for $CLIENT_PUBKEY"
  gen_pass 32 > password
  # Encrypt symmetric key with RSA public key (pkeyutl replaces deprecated rsautl)
  openssl pkeyutl -encrypt -pubin -inkey "$CLIENT_PUBKEY" -in password -out password.enc
  # Encrypt archive with AES-256-CBC using PBKDF2 key derivation
  openssl enc -e -aes-256-cbc -pbkdf2 -kfile password -in "$TARGET.tar" -out "$TARGET.enc"
  tar cf "$TARGET.enc.tar" "$TARGET.enc" password.enc
  echo "$TARGET.enc.tar"
fi

