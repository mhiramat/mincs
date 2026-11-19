#!/bin/sh
# description: Test minc-cage cgroup v1 and v2 resource configuration

# 1. Test Cgroup v2 unified hierarchy
CG2=$(mktemp -d "$SHARED_DIR/cgv2-XXXXXX")
echo "cpu memory pids" > "$CG2/cgroup.controllers"

export MINC_CGROOT="$CG2"
export MINC_TMPDIR="/tmp/minc-cgtest2"
export MINC_MEM_LIMIT=67108864
export MINC_MEM_SWAP=134217728
export MINC_CPU_SHARES=1024
export MINC_CPU_QUOTA=50000
export MINC_PID_MAX=64

CLEANUP2=$(./libexec/minc-cage --prepare $$)
test -d "$CG2/mincs/minc-cgtest2"
touch "$CG2/mincs/minc-cgtest2/memory.swap.max"

. ./libexec/minc-cage
test "$(cat "$CG2/mincs/minc-cgtest2/memory.max")" = "67108864"
test "$(cat "$CG2/mincs/minc-cgtest2/memory.swap.max")" = "134217728"
test "$(cat "$CG2/mincs/minc-cgtest2/cpu.weight")" = "100"
test "$(cat "$CG2/mincs/minc-cgtest2/cpu.max")" = "50000 100000"
test "$(cat "$CG2/mincs/minc-cgtest2/pids.max")" = "64"
test "$(cat "$CG2/mincs/minc-cgtest2/cgroup.procs")" = "$$"

rm -f "$CG2/mincs/minc-cgtest2"/*
eval "$CLEANUP2"
test ! -d "$CG2/mincs/minc-cgtest2"
rm -rf "$CG2"

# 2. Test Cgroup v1 hierarchy
CG1=$(mktemp -d "$SHARED_DIR/cgv1-XXXXXX")
mkdir -p "$CG1/memory" "$CG1/cpu" "$CG1/pids"
export MINC_CGROOT="$CG1"
export MINC_TMPDIR="/tmp/minc-cgtest1"
export MINC_MEM_KMEM=33554432

CLEANUP1=$(./libexec/minc-cage --prepare $$)
test -d "$CG1/memory/mincs/minc-cgtest1"
test -d "$CG1/cpu/mincs/minc-cgtest1"
test -d "$CG1/pids/mincs/minc-cgtest1"

. ./libexec/minc-cage
test "$(cat "$CG1/memory/mincs/minc-cgtest1/memory.limit_in_bytes")" = "67108864"
test "$(cat "$CG1/memory/mincs/minc-cgtest1/memory.memsw.limit_in_bytes")" = "134217728"
test "$(cat "$CG1/memory/mincs/minc-cgtest1/memory.kmem.limit_in_bytes")" = "33554432"
test "$(cat "$CG1/cpu/mincs/minc-cgtest1/cpu.shares")" = "1024"
test "$(cat "$CG1/cpu/mincs/minc-cgtest1/cpu.cfs_quota_us")" = "50000"
test "$(cat "$CG1/pids/mincs/minc-cgtest1/pids.max")" = "64"

rm -f "$CG1/memory/mincs/minc-cgtest1"/* "$CG1/cpu/mincs/minc-cgtest1"/* "$CG1/pids/mincs/minc-cgtest1"/*
eval "$CLEANUP1"
rm -rf "$CG1"
