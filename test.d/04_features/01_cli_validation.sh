#!/bin/sh
# description: Test CLI option parsing and set -u safety

# Help flags
./minc --help | grep -q "Usage:"
./marten --help | grep -q "Usage:"
./polecat --help | grep -q "Usage:"
./install.sh --help | grep -q "Usage:"

# Missing option arguments should fail cleanly with usage message instead of unbound var error
! ./minc --tempdir
! ./minc --rootdir
! ./minc --bind
! ./minc --name
! ./minc --user
! ./minc --cross
! ./minc --env
! ./minc --workdir
! ./minc --dns
! DISPLAY="" ./minc -X

# marten subcommands without required args should fail cleanly
! ./marten pull
! ./marten pull --arch
! ./marten pull --arch arm64
! ./marten pull --arch invalidarch alpine
! ./marten import
! ./marten commit
! ./marten rm
! ./marten rmi
! ./marten rename onlyonearg

# polecat without rootdir after option should fail cleanly
! ./polecat -f tgz
! ./polecat -o
! ./polecat --arch
! ./polecat --arch invalidarch / /bin/true
! ./polecat --comp
! ./polecat --comp invalidalgo / /bin/true
! ./polecat --exclude
! ./polecat -e

# install.sh default user install ($HOME/.local) and --skill / --uninstall test
INST_HOME=$(mktemp -d "$SHARED_DIR/inst-home-XXXXXX")
HOME="$INST_HOME" ./install.sh --skill
[ -x "$INST_HOME/.local/bin/minc" ]
[ -x "$INST_HOME/.local/bin/marten" ]
[ -x "$INST_HOME/.local/bin/polecat" ]
[ -x "$INST_HOME/.local/libexec/minc-exec" ]
for _sk in minc-sandbox minc-polecat minc-service minc-cross-arch; do
  [ -f "$INST_HOME/.gemini/config/skills/$_sk/SKILL.md" ]
done
grep -q "^LIBEXEC=$INST_HOME/.local/libexec\$" "$INST_HOME/.local/bin/minc"
HOME="$INST_HOME" ./install.sh --uninstall --skill
[ ! -e "$INST_HOME/.local/bin/minc" ]
for _sk in minc-sandbox minc-polecat minc-service minc-cross-arch; do
  [ ! -e "$INST_HOME/.gemini/config/skills/$_sk" ]
done
rm -rf "$INST_HOME"
