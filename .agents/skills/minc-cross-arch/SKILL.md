---
name: minc-cross-arch
description: >-
  Create and run cross-architecture Linux container environments using MINCS
  (`marten pull --arch`, `samples/scripts/build-debian-rootfs.sh --arch`,
  `minc --arch/--cross` with `qemu-user-binfmt`/`qemu-user-static` (`binfmt_misc`), and full-kernel
  cross-arch micro-VMs via `ermine-breeder --arch` + `minc --qemu --arch`).
  Use when building, testing, or running foreign-architecture binaries, toolchains,
  or server containers (including listening ports and Unix domain sockets) on
  `arm64`/`aarch64`, `arm`/`armhf`/`armel`, `riscv64`, `ppc64le`, `s390x`,
  `loongarch64`, `i386`, or `x86_64`.
---

# MINCS Cross-Architecture Container Skill

Create, manage, and execute container environments for foreign CPU
architectures using MINCS in either **user-mode emulation** (`minc --arch`,
fast, supports full Linux namespaces, `-p` ports, and `-b` Unix domain sockets)
or **full-kernel micro-VM emulation** (`minc --qemu --arch`, separate guest
kernel via Ermine).

## Supported Architectures & Naming Map

MINCS normalizes architecture aliases across commands:

| `minc --arch` / `polecat --arch` | `uname -m` (guest) | Debian (`build-debian-rootfs.sh`) | OCI (`marten pull --arch`) | Ermine (`ermine-breeder --arch`) |
| :--- | :--- | :--- | :--- | :--- |
| `x86_64` / `amd64` | `x86_64` | `amd64` | `amd64` | `x86_64` |
| `arm64` / `aarch64` | `aarch64` | `arm64` | `arm64` | `arm64` |
| `arm` / `armhf` / `armel` / `armv7l` | `armv7l` | `armhf` / `armel` | `arm` (`v7`/`v5`) | `arm` |
| `riscv64` / `riscv` | `riscv64` | `riscv64` | `riscv64` | `riscv` |
| `ppc64le` / `ppc64el` | `ppc64le` | `ppc64el` | `ppc64le` | `powerpc` |
| `s390x` / `s390` | `s390x` | `s390x` | `s390x` | `s390` |
| `loongarch64` | `loongarch64` | `loong64` | `loongarch64` | `loongarch` |
| `i386` / `i686` | `i686` | `i386` | `386` | `i386` |

## Choosing Execution Mode

| Mode | Command | Host Prerequisite | Best For | Ports (`-p`) & Unix Sockets (`-b`) |
| :--- | :--- | :--- | :--- | :--- |
| **User-mode** | `minc -r <rootfs> --arch <ARCH>` | `qemu-user-static` or `qemu-user-binfmt` (`/proc/sys/fs/binfmt_misc/qemu-<arch>`) | Fast cross-arch builds, tests, CLI tools, and **server containers** | Both `-p` TCP/UDP and `-b` Unix domain sockets work identically to native containers |
| **Micro-VM** | `minc -r <rootfs> --qemu --arch <ARCH>` | `qemu-system-<arch>` + Ermine image (`libexec/ermine/{vmlinuz,initramfs}.<arch>`) | Testing target-arch kernel behavior, syscalls/eBPF/drivers, or hosts without `binfmt_misc` | `-p` TCP/UDP works (rootless QEMU SLIRP `hostfwd` / root TAP+DNAT); `-b` Unix sockets do **not** cross VM boundaries |

## Step 1: Prepare a Cross-Architecture Rootfs or Image

### Option A: Pull a Foreign-Arch OCI Image with `marten` (Rootless, Fastest)

`marten pull --arch` downloads the matching Linux platform manifest directly
from Docker Hub and automatically tags foreign-arch images as `<repo>-<oci_arch>`
(or `--name <custom>`):

```sh
# Pull arm64 Alpine or Debian without sudo
marten pull --arch arm64 alpine
marten pull --arch riscv64 --name deb-riscv64 debian:bookworm-slim

# Verify imported images
marten li
```

### Option B: Build a Cross-Arch Debian Rootfs (`build-debian-rootfs.sh`)

Requires `debootstrap` and host `qemu-user-binfmt` (or `qemu-user-static`) registered in `binfmt_misc`:

```sh
mkdir -p ./rootfs/arm64
sudo ./samples/scripts/build-debian-rootfs.sh ./rootfs/arm64 \
  --arch arm64 --deb bookworm --include ca-certificates,curl,python3

# Optional: import into marten for layered container workflows
marten import ./rootfs/arm64
marten tag <UUID> debian-arm64
```

### Option C: Import a Foreign-Arch `docker save` Tarball

```sh
# If an image tarball was saved elsewhere (e.g. docker pull --platform linux/arm64)
marten import ./app-arm64.tar.gz
```

## Step 2A: Run Cross-Arch Containers via User-Mode Emulation (`--arch`)

### Check `binfmt_misc` Registration First

```sh
ls -la /proc/sys/fs/binfmt_misc/qemu-*
cat /proc/sys/fs/binfmt_misc/qemu-aarch64
```

- If `flags:` includes **`F`** (fix-binary, common with `qemu-user-binfmt`), the
  kernel opens the host interpreter at registration time — `minc --arch` detects
  this automatically and needs no bind mount inside the container.
- If `flags:` does not include `F`, the interpreter must be statically linked
  (`qemu-*-static`), and `minc --arch` bind-mounts it into the container
  automatically.
- If `/proc/sys/fs/binfmt_misc/qemu-<arch>` is missing, ask the user to install
  `qemu-user-binfmt` (or `qemu-user-static` on older Debian/Ubuntu), or switch to
  `--qemu` mode below.

### Run One-Shot Cross-Arch Commands or Builds

```sh
# Verify target CPU architecture inside the container
minc -r alpine-arm64 --arch arm64 uname -m
# -> aarch64

# Cross-compile or test a workspace mounted read-only (with writable output dir)
mkdir -p ./out-arm64
minc --user 0 -r debian-arm64 --arch arm64 \
  --bind "$PWD:/src:ro" --bind "$PWD/out-arm64:/out" -w /src \
  sh -c 'uname -m && make && cp ./myapp /out/'
```

### Run Cross-Arch Server Containers (Listening Ports & Unix Domain Sockets)

User-mode `--arch` preserves full Linux namespaces, so background server
containers (`-B`), port forwarding (`-p`), and Unix domain socket bind mounts
(`-b`) work the same way as native containers (see `minc-service` for full
lifecycle commands):

```sh
mkdir -p ./arm64-sock

# Background arm64 server exposing TCP 18080->8080 and a Unix domain socket
minc -B -r debian-arm64 --arch arm64 --name api-arm64 --user 0 \
  -p 18080:8080 -b "$PWD/arm64-sock:/run/app" \
  /usr/local/bin/api-server --listen 0.0.0.0:8080 --unix /run/app/api.sock

# Inspect and manage with marten
marten lc
marten logs api-arm64
marten exec api-arm64 uname -m
marten stop api-arm64
```

### Package a Cross-Arch Self-Executable App (`polecat --arch`)

```sh
polecat --arch arm64 -o ./api-arm64.sh -s ./api.polecat debian-arm64
./api-arm64.sh --info
./api-arm64.sh -B -p 18080:8080 -b "$PWD/arm64-sock:/run/app"
```

## Step 2B: Run Cross-Arch Micro-VM Containers (`--qemu --arch`)

When host `binfmt_misc` is unavailable or you need a genuine target-architecture
Linux kernel, build an Ermine kernel + initramfs pair for the target arch and
launch `minc --qemu --arch`:

```sh
# 1. Build Ermine vmlinuz.<arch> + initramfs.<arch> (requires cross-compiler toolchain)
./ermine-breeder --arch arm64

# 2. Run a command inside a full arm64 QEMU micro-VM (no binfmt_misc required)
minc --qemu --arch arm64 -r debian-arm64 uname -a

# 3. Run a cross-arch server in QEMU with TCP/UDP port forwarding (-p)
#    (rootless uses QEMU SLIRP hostfwd; root uses TAP + mincbr0 DNAT)
minc --qemu --arch arm64 -r debian-arm64 -p 18080:8080 \
  /usr/local/bin/api-server --listen 0.0.0.0:8080
```

> **Micro-VM caveats**:
> - `minc --qemu` shares the rootfs over `virtiofs` (if `virtiofsd` is present)
>   or VirtIO 9p. Host bind mounts (`-b`) expose regular files/directories inside
>   the guest, **not** host Unix domain sockets — use TCP `-p` port forwarding
>   for host-to-guest service communication.
> - Set `MINC_QEMU_FS=9p` if `virtiofsd` encounters permission issues in a
>   restricted environment.

## Verification Steps

1. Verify guest architecture: `minc -r <image> --arch <ARCH> uname -m` (or
   `minc --qemu --arch <ARCH> -r <image> uname -m`).
2. Confirm binary architecture on host if needed: `file <rootfs>/bin/sh` or
   `readelf -h <rootfs>/bin/sh | grep Machine`.
3. For cross-arch servers, confirm `marten lc` shows `RUNNING` and probe the
   forwarded TCP/UDP port or bind-mounted Unix domain socket from the host.

## Agent Best Practices & Caveats

1. **Always pass `--user 0` for Alpine/minimal images in rootless mode**:
   Minimal foreign images often lack `util-linux` `setpriv --ambient-caps` (or
   BusyBox `setpriv`), which default rootless `keep-id` mode requires. Pass
   `--user 0` when running `alpine-*` or minimal Debian images rootlessly.
2. **Do not confuse user-mode `--arch` with `--qemu --arch`**: `--arch` alone
   requires host `/proc/sys/fs/binfmt_misc/qemu-<arch>`; `--qemu --arch` does
   not use `binfmt_misc`, but requires `qemu-system-<arch>` and
   `libexec/ermine/{vmlinuz,initramfs}.<arch>`.
3. **Never attempt to register `binfmt_misc` without user permission**:
   Registering kernel `binfmt_misc` handlers requires root privileges; if
   missing, report the required package (`qemu-user-static` / `qemu-user-binfmt`)
   or offer the `--qemu` alternative.
