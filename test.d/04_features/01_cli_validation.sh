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
! ./marten import
! ./marten commit
! ./marten rm
! ./marten rmi
! ./marten rename onlyonearg

# polecat without rootdir after option should fail cleanly
! ./polecat -f tgz
! ./polecat -o
