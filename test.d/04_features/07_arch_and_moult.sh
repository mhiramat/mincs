#!/bin/sh
# description: Test minc-moult architecture normalization and minc sshfs parser

. ./libexec/minc-moult

prepare_arch x86_64
test "$ARCH" = "x86_64"
test "$QEMU_ARCH" = "x86_64"

prepare_arch aarch64
test "$ARCH" = "arm64"
test "$QEMU_ARCH" = "aarch64"

prepare_arch armv7l
test "$ARCH" = "arm"
test "$QEMU_ARCH" = "arm"

prepare_arch ppc64le
test "$ARCH" = "powerpc"
test "$QEMU_ARCH" = "ppc64le"

prepare_arch riscv64
test "$ARCH" = "riscv"
test "$QEMU_ARCH" = "riscv64"

prepare_arch loongarch64
test "$ARCH" = "loongarch"
test "$QEMU_ARCH" = "loongarch64"

prepare_arch s390x
test "$ARCH" = "s390"
test "$QEMU_ARCH" = "s390x"

prepare_arch uml
test "$ARCH" = "um"

# Verify VM memory sizing helper
[ "$(resolve_vm_mem "")" = "2G" ]
[ "$(resolve_vm_mem "512M")" = "512M" ]
[ "$(resolve_vm_mem "536870912")" = "512M" ]
[ "$(resolve_vm_mem "1024")" = "128M" ]

# Verify rootless QEMU user-mode networking + hostfwd translation
UNET=$(build_qemu_usernet_opts "8080:80 5353:53:udp 9000")
printf "%s\n" "$UNET" | grep -q "user,id=net0"
printf "%s\n" "$UNET" | grep -q "hostfwd=tcp::8080-:80"
printf "%s\n" "$UNET" | grep -q "hostfwd=udp::5353-:53"
printf "%s\n" "$UNET" | grep -q "hostfwd=tcp::9000-:9000"
