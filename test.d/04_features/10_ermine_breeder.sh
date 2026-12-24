#!/bin/sh
# description: Test ermine-breeder defaults, CLI validation, kconfig, and cross-compile logic

# 1. Verify ermine/defaults.conf syntax and default definitions
sh -n ermine/defaults.conf
(
  . ./ermine/defaults.conf
  [ "$LINUX_BRANCH" = "stable" ]
  [ -z "$LINUX_URL" ]
  [ -z "$BUSYBOX_URL" ]
  [ -z "$IPROUTE2_URL" ]
  [ -n "$IPTABLES_URL" ]
  [ -n "$CROSS_COMPILE_arm64" ]
  [ -n "$CROSS_COMPILE_x86_64" ]
)

# 2. Verify CLI help and error handling
./ermine-breeder --help | grep -q "Usage:"
./ermine-breeder help | grep -q "Usage:"
! ./ermine-breeder --arch 2>/dev/null
! ./ermine-breeder --config 2>/dev/null
! ./ermine-breeder --unknown-opt 2>/dev/null

# 3. Unit test kconfig_set / kconfigs_y / kconfigs_n helpers
eval "$(awk '/^kconfig_set\(\)/,/^}/' ermine-breeder)"
eval "$(awk '/^kconfigs_y\(\)/,/^}/' ermine-breeder)"
eval "$(awk '/^kconfigs_n\(\)/,/^}/' ermine-breeder)"

OUTDIR=$(mktemp -d "$SHARED_DIR/kcfg-XXXXXX")
cat > "$OUTDIR/.config" << 'EOF'
# CONFIG_FOO is not set
CONFIG_BAR=y
EOF
kconfigs_y FOO BAZ
kconfigs_n BAR
grep -q '^CONFIG_FOO=y$' "$OUTDIR/.config"
grep -q '^CONFIG_BAZ=y$' "$OUTDIR/.config"
grep -q '^CONFIG_BAR=n$' "$OUTDIR/.config"
rm -rf "$OUTDIR"

# 4. Unit test resolve_cross_compile across native and cross architectures
eval "$(awk '/^resolve_cross_compile\(\)/,/^}/' ermine-breeder)"
(
  . ./ermine/defaults.conf

  # Native x86_64 build should have empty CROSS_COMPILE
  resolve_cross_compile x86_64 x86_64
  [ -z "$CROSS_COMPILE" ]

  # Cross x86_64 build from aarch64 host should use x86_64-linux-gnu-
  resolve_cross_compile x86_64 aarch64
  [ "$CROSS_COMPILE" = "x86_64-linux-gnu-" ]

  # Native arm64 build should have empty CROSS_COMPILE
  resolve_cross_compile arm64 aarch64
  [ -z "$CROSS_COMPILE" ]

  # Cross arm64 build from x86_64 host should use aarch64-linux-gnu-
  resolve_cross_compile arm64 x86_64
  [ "$CROSS_COMPILE" = "aarch64-linux-gnu-" ]

  # Cross riscv build from x86_64 host
  resolve_cross_compile riscv x86_64
  [ "$CROSS_COMPILE" = "riscv64-linux-gnu-" ]

  # UML always uses native host compiler
  resolve_cross_compile um x86_64
  [ -z "$CROSS_COMPILE" ]
)

# 5. Verify build_busybox explicitly enables essential minc applets
grep -q 'PIVOT_ROOT' ermine-breeder
grep -q 'SWITCH_ROOT' ermine-breeder
grep -q 'SETPRIV' ermine-breeder
grep -q 'UNSHARE' ermine-breeder
grep -q 'NSENTER' ermine-breeder
grep -q 'CHPST' ermine-breeder

# 6. Verify setup_rootfs generates fast-boot, virtiofs-safe mincshell.sh
grep -q 'get_cmdline_param minc.fs' ermine-breeder
grep -q 'has_virtiofs_dev' ermine-breeder
grep -q 'exec poweroff -f' ermine-breeder

# 7. Verify modern UML kconfig (vector net, virtio_uml, random, no obsolete UML_NET_TUNTAP)
grep -q 'UML_NET_VECTOR' ermine-breeder
grep -q 'VIRTIO_UML' ermine-breeder
grep -q 'UML_RANDOM' ermine-breeder
grep -q 'XTERM_CHAN' ermine-breeder
! grep -q 'UML_NET_TUNTAP' ermine-breeder

# 8. Verify git_source performs shallow single-branch clone without tags
eval "$(awk '/^git_source\(\)/,/^}/' ermine-breeder)"
_gdir=$(mktemp -d "$SHARED_DIR/git-XXXXXX")
(
  git init -q "$_gdir/src"
  cd "$_gdir/src"
  git config user.email "test@example.com"
  git config user.name "Test"
  echo "v1" > file
  git add file
  git commit -qm "c1"
  git tag v1
  echo "v2" > file
  git add file
  git commit -qm "c2"
  git checkout -qb topic
  echo "v3" > file
  git add file
  git commit -qm "c3"
)
# Empty target directory (e.g. left by interrupted clone) should still be cloned
mkdir -p "$_gdir/dst"
git_source "file://$_gdir/src" "$_gdir/dst" "topic"
[ "$(git -C "$_gdir/dst/src" rev-list --count HEAD)" -eq 1 ]
[ "$(git -C "$_gdir/dst/src" rev-parse --is-shallow-repository)" = "true" ]
[ -z "$(git -C "$_gdir/dst/src" tag)" ]
[ "$(cat "$_gdir/dst/src/file")" = "v3" ]
rm -rf "$_gdir"

# 9. Verify ermine/minimize_um_kconfig syntax and key kconfig toggles
sh -n ermine/minimize_um_kconfig
OUTDIR=$(mktemp -d "$SHARED_DIR/umkcfg-XXXXXX")
cat > "$OUTDIR/.config" << 'EOF'
CONFIG_DEBUG_INFO=y
CONFIG_MODULES=y
CONFIG_INPUT=y
CONFIG_IO_URING=y
CONFIG_RD_XZ=y
EOF
(
  BUILD_MOD=no
  . ./ermine/minimize_um_kconfig
)
grep -q '^CONFIG_EXPERT=y$' "$OUTDIR/.config"
grep -q '^CONFIG_DEBUG_INFO_NONE=y$' "$OUTDIR/.config"
grep -q '^CONFIG_DEBUG_INFO=n$' "$OUTDIR/.config"
grep -q '^CONFIG_MODULES=n$' "$OUTDIR/.config"
grep -q '^CONFIG_INPUT=n$' "$OUTDIR/.config"
grep -q '^CONFIG_IO_URING=n$' "$OUTDIR/.config"
grep -q '^CONFIG_RD_XZ=n$' "$OUTDIR/.config"
rm -rf "$OUTDIR"
