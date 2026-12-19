#!/bin/sh
# install.sh : Install or uninstall MINCS commands, libexec helpers, and skills
#
# Copyright (C) 2015 Masami Hiramatsu <masami.hiramatsu@gmail.com>
# This program is released under the MIT License, see LICENSE.

set -eu

TOPDIR=$(cd "$(dirname "$0")" && pwd)
BINS="minc marten polecat"
LIBS="libexec/*"
COMPLETIONS="minc marten polecat ermine-breeder"
SKILLS_SRC_DIR="$TOPDIR/.agents/skills"
SKILLS="minc-sandbox minc-polecat minc-service minc-cross-arch"

# shellcheck disable=SC1091
. "$TOPDIR/libexec/minc-dens"

usage() {
  cat << EOF
Install script for MINCS
Usage: $0 [options]
 options:
  --user              Install for current user under \$HOME/.local (default)
  --system            Install system-wide under /usr/local (requires root)
  --skill             Also install/uninstall all MINCS Antigravity agent skills
                      (into \${GEMINI_CONFIG_DIR:-\$HOME/.gemini/config}/skills/)
  --install-skill     Alias of --skill
  --minimum           Install only core minc runtime scripts
  --no-completion     Skip installing bash-completion scripts
  --ermine            Build and install ermine micro-VM images
  -u, --uninstall     Uninstall MINCS (and skill if --skill is also given)
  --stop-mincbr       Stop and remove the host mincbr0 bridge and NAT rules
  -h, --help          Show this help message

Environment overrides:
  PREFIX              Override installation prefix (default: \$HOME/.local)
  LIBEXEC             Override libexec directory (default: \$PREFIX/libexec)
  COMPLETION_DIR      Override bash-completion dir (default: \$PREFIX/share/bash-completion/completions)
  GEMINI_CONFIG_DIR   Override Antigravity config dir (default: \$HOME/.gemini/config)
EOF
}

UNINSTALL=
INSTALL_SKILL=0
BUILD_ERMINE=0
SYSTEM_INSTALL=0

while [ $# -ne 0 ]; do
  case "$1" in
    --stop-mincbr)
      rmmincbr
      exit 0
      ;;
    -u|--uninstall)
      UNINSTALL=yes
      ;;
    --system)
      SYSTEM_INSTALL=1
      ;;
    --user)
      SYSTEM_INSTALL=0
      ;;
    --skill|--install-skill)
      INSTALL_SKILL=1
      ;;
    --ermine)
      BUILD_ERMINE=1
      ;;
    --minimum)
      BINS=minc
      LIBS="libexec/minc-exec libexec/minc-core libexec/minc-coat libexec/minc-leash libexec/minc-cage"
      COMPLETIONS=""
      ;;
    --no-completion)
      COMPLETIONS=""
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Error: Unknown option: $1" 1>&2
      usage 1>&2
      exit 1
      ;;
  esac
  shift 1
done

# Resolve installation prefix:
#   1. Explicit PREFIX environment variable takes precedence (e.g. ermine-breeder).
#   2. --system installs under /usr/local.
#   3. Default installs for the current user under $HOME/.local (no sudo needed).
PREFIX_GIVEN=0
[ -n "${PREFIX:-}" ] && PREFIX_GIVEN=1
if [ -z "${PREFIX:-}" ]; then
  if [ "$SYSTEM_INSTALL" -eq 1 ]; then
    PREFIX=/usr/local
  else
    PREFIX="${HOME}/.local"
  fi
fi
if [ -z "${LIBEXEC:-}" ]; then
  LIBEXEC="$PREFIX/libexec"
fi
BIN="$PREFIX/bin"
COMPLETION_DIR="${COMPLETION_DIR:-${PREFIX%/}/share/bash-completion/completions}"
SKILLS_DST_DIR="${GEMINI_CONFIG_DIR:-${HOME}/.gemini/config}/skills"

if [ -n "$UNINSTALL" ] && [ "$(id -u)" -eq 0 ]; then
  rmmincbr ||:
fi

if [ "$BUILD_ERMINE" -eq 1 ] && [ -z "$UNINSTALL" ]; then
  echo "Build ermine and install"
  "$TOPDIR/ermine-breeder"
fi

uninstall() { # name target
  echo "Uninstall $1 from $2"
  rm -rf "$2"
}

modify_install() { # src target
  echo "Install $1 into $2"
  mkdir -p "$(dirname "$2")"
  if [ -d "$1" ]; then
    cp -r "$1" "$(dirname "$2")"
    return
  fi
  sed -e "s%^LIBEXEC=.*$%LIBEXEC=$LIBEXEC%g" < "$1" > "$2"
  chmod 755 "$2"
}

cd "$TOPDIR"

for i in $BINS; do
  if [ -n "$UNINSTALL" ]; then
    uninstall "$i" "$BIN/$i"
  else
    modify_install "$i" "$BIN/$i"
  fi
done

for i in $LIBS; do
  if [ -n "$UNINSTALL" ]; then
    uninstall "$i" "$PREFIX/$i"
  else
    modify_install "$i" "$PREFIX/$i"
  fi
done

for _comp in $COMPLETIONS; do
  if [ -n "$UNINSTALL" ]; then
    uninstall "completion $_comp" "$COMPLETION_DIR/$_comp"
  elif [ -f "completions/$_comp" ]; then
    echo "Install completions/$_comp into $COMPLETION_DIR/$_comp"
    mkdir -p "$COMPLETION_DIR"
    cp "completions/$_comp" "$COMPLETION_DIR/$_comp"
    chmod 644 "$COMPLETION_DIR/$_comp"
  fi
done

if [ "$INSTALL_SKILL" -eq 1 ]; then
  for _skill in $SKILLS; do
    _src="$SKILLS_SRC_DIR/$_skill"
    _dst="$SKILLS_DST_DIR/$_skill"
    if [ -n "$UNINSTALL" ]; then
      uninstall "skill $_skill" "$_dst"
    elif [ -f "$_src/SKILL.md" ]; then
      echo "Install Antigravity skill $_skill into $_dst"
      mkdir -p "$_dst"
      cp "$_src/SKILL.md" "$_dst/SKILL.md"
    fi
  done
fi

# Only hint about PATH for interactive default/--system installs, not for
# staged installs with an explicit PREFIX (e.g. ermine-breeder rootfs).
if [ -z "$UNINSTALL" ] && [ "$PREFIX_GIVEN" -eq 0 ]; then
  case ":$PATH:" in
    *":$BIN:"*) ;;
    *)
      echo "Note: $BIN is not in your PATH. Add it with: export PATH=\"$BIN:\$PATH\""
      ;;
  esac
fi
