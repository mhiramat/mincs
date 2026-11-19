#!/bin/sh
# description: Test raw netns

LN=$(./minc --net raw ip link | grep -c '^[0-9]*:')

test "$LN" -eq 1
