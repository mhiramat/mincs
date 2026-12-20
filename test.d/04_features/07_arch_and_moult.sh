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
test "$QEMU_TTY" = "tty1"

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

# Verify x86_64 fast-boot machine options (no unused SATA/SMBus/i8042/VGA)
QEMU_OPT=
prepare_arch x86_64
printf "%s\n" "$QEMU_OPT" | grep -q "q35,sata=off,smbus=off,i8042=off,graphics=off"

# End-to-end QEMU micro-VM checks when host QEMU and Ermine x86_64 image exist
if [ "$(uname -m)" = "x86_64" ] && command -v qemu-system-x86_64 > /dev/null 2>&1 && \
   [ -f ./libexec/ermine/vmlinuz.x86_64 ] && [ -f ./libexec/ermine/initramfs.x86_64 ]; then
  # 1. Clean stdout (no CR, no SeaBIOS/iPXE/ANSI banner when qboot is present)
  QOUT=$(./minc --qemu echo hello)
  if find_qboot > /dev/null 2>&1; then
    [ "$QOUT" = "hello" ]
  else
    printf "%s\n" "$QOUT" | grep -qx "hello"
  fi

  # 2. No spurious virtio-fs tag error in guest dmesg
  QDMESG=$(./minc --qemu dmesg)
  ! printf "%s\n" "$QDMESG" | grep -q "virtio-fs: tag <minc> not found"

  # 3. Exit status propagation from guest command
  _rc=0
  ./minc --qemu sh -c 'exit 42' || _rc=$?
  [ "$_rc" -eq 42 ]

  # 4. Option forwarding (-e, -w, --name, --dns, --no-new-privs, --readonly)
  QOPTS=$(./minc --qemu -e FOO=bar -w /tmp --name qemutest --dns 1.1.1.1 --no-new-privs \
    sh -c 'printf "%s|%s|%s|%s|%s\n" "$FOO" "$(pwd)" "$(hostname)" "$(awk "/^nameserver/{print \$2; exit}" /etc/resolv.conf)" "$(awk "/^NoNewPrivs:/{print \$2}" /proc/self/status)"')
  printf "%s\n" "$QOPTS" | grep -q "bar|/tmp|qemutest|1.1.1.1|1"

  QRO=$(./minc --qemu --readonly sh -c 'touch /should_fail 2>/dev/null && echo WRITABLE || echo READONLY_OK')
  printf "%s\n" "$QRO" | grep -q "READONLY_OK"
fi
