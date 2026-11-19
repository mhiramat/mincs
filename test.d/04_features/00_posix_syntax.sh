#!/bin/sh
# description: Verify POSIX shell syntax across all scripts

for f in minc marten polecat ermine-breeder install.sh runtests.sh \
         libexec/* sigpack/*.sh samples/scripts/*.sh test.d/*/*.sh; do
  [ -f "$f" ] || continue
  sh -n "$f"
done
