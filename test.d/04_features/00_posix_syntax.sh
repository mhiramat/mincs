#!/bin/sh
# description: Verify POSIX shell syntax and shellcheck compliance across all scripts

CORE_SCRIPTS="minc marten polecat ermine-breeder install.sh runtests.sh"

for f in $CORE_SCRIPTS libexec/* sigpack/*.sh samples/scripts/*.sh test.d/*/*.sh; do
  [ -f "$f" ] || continue
  sh -n "$f"
done

if command -v shellcheck > /dev/null 2>&1; then
  for f in $CORE_SCRIPTS libexec/* sigpack/*.sh samples/scripts/*.sh; do
    [ -f "$f" ] || continue
    shellcheck -s sh "$f"
  done
fi
