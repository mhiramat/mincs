#!/bin/sh
# description: Check --net option parser
# requires: root

run_root env SHELL=ps ./minc --net

run_root env SHELL=ps ./minc --net raw

run_root env SHELL=ps ./minc --net dens

! run_root env SHELL=ps ./minc --net nonexist
