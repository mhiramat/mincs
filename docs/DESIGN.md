# MINCS Design Philosophy & Architecture

> **Documentation Index**
> - **Architecture Overview**: `docs/DESIGN.md` (this document)
> - **Frontend CLIs (`minc`, `marten`, `polecat`, `ermine-breeder`)**: [frontends.md](./frontends.md)
> - **Backend Modules (`libexec/minc-*`, `libexec/ermine-ifup`)**: [backends.md](./backends.md)
> - **Migration & SSH Setup Guide (CRIU)**: [migration.md](./migration.md)
> - **Rootless UML C/R Guide (`--um`)**: [rootless-um-snapshot.md](./rootless-um-snapshot.md)
> - **Rootless QEMU C/R & Live Migration Guide (`--qemu`)**: [rootless-qemu-snapshot.md](./rootless-qemu-snapshot.md)
> - **日本語版**: [ja/DESIGN.md](./ja/DESIGN.md)

## 1. Overview & Core Philosophy

**MINCS (Minimum Container Shellscripts)** is a lightweight container runtime, image manager, application bundler, and micro-VM builder written purely in **POSIX-compliant shell script (`#!/bin/sh`)**.

Unlike monolithic container engines written in Go or C++ that depend on long-running daemons, complex build toolchains, and large runtime dependencies, MINCS follows the UNIX philosophy:

1. **Pure POSIX Shell (`#!/bin/sh`)**:
   Every script in MINCS targets a strict POSIX-compliant shell (`dash`, BusyBox `ash`, etc.). It avoids Bash-specific extensions (arrays, `[[ ... ]]`, process substitution, `echo -n`) so that MINCS can run inside minimal embedded Linux systems, initramfs environments, and BusyBox-based micro-VMs (such as **Ermine**).
2. **Daemonless & Transparent**:
   Containers are ordinary Linux processes created by composing standard kernel primitives via command-line utilities (`unshare`, `mount`, `ip`, `nft`/`iptables`, `setpriv`, `nsenter`, `pivot_root`, `chroot`). Every step of container creation is human-readable and debuggable with `--debug` (`set -x`).
3. **Minimal Dependency Footprint**:
   Core container execution (`minc --minimum`) requires only a POSIX shell and `util-linux` (or BusyBox >= 1.25 with `setpriv`). No external `libcap` (`capsh`) dependency is required.
4. **Composable Modular Architecture**:
   Frontend CLI tools (`minc`, `marten`, `polecat`, `ermine-breeder`) delegate specialized responsibilities to single-purpose helper scripts under `libexec/`.

---

## 2. Architecture & Component Breakdown

```
+-----------------------------------------------------------------------+
|                         Frontend CLI Commands                         |
|                                                                       |
|   minc                 marten               polecat    ermine-breeder |
|   (Container Runner)   (Image/Container     (Self-Exec (Micro-Linux   |
|                         Archive Manager)     Bundler)   VM Builder)   |
+----+--------------------+--------------------+----------+-------------+
     |                    |                    |          |
     v                    v                    v          v
+-----------------------------------------------------------------------+
|                      Core Libexec Modules (libexec/)                  |
|                                                                       |
|  minc-exec     : Host-side setup (netns, cgroups, ftrace, unshare)    |
|  minc-core     : Namespace-internal setup (mounts, /dev, /proc, /sys) |
|  minc-coat     : OverlayFS / bind-mount rootfs lifecycle manager      |
|  minc-leash    : pivot_root/chroot and setpriv(1) capability/UID drop |
|  minc-cage     : Resource limits via Cgroups (v1, v2, and rootless)   |
|  minc-dens     : Bridge networking, veth, flocked IP leases, nft/NAT  |
|  minc-farm      : Layered image & container storage (/var/lib/mincs)  |
|  minc-appraiser : Container metadata & live state inspector (--json)  |
|  minc-porter    : CRIU / UML / QEMU checkpoint, restore & migration   |
|  minc-smuggler : Docker Registry v2 / OCI manifest & blob downloader  |
|  minc-trapper  : Dynamic file & shared library tracer via strace      |
|  minc-hunt     : ftrace / tracefs per-container PID event tracker     |
|  minc-moult    : QEMU / User-Mode Linux micro-VM container launcher   |
|  minc-qmp      : Pure-POSIX QEMU Machine Protocol & guest agent CLI   |
|  minc-mconsole : Pure-POSIX UML mconsole control & checkpoint client  |
+-----------------------------------------------------------------------+
```

### 2.1. `minc` and the Container Execution Pipeline

Running a container with `minc` progresses through four distinct stages across namespace boundaries:

1. **`minc` (CLI & Workspace Preparation)**:
   - Parses user options and exports configuration via `MINC_*` environment variables.
   - Allocates an ephemeral working directory (`$MINC_TMPDIR`, defaulting to `$XDG_RUNTIME_DIR` or `/var/run`) or resolves a persistent image/container stack via `minc-farm`.
   - Registers cleanup traps (or delegates cleanup to background execution when `-B` is used).

2. **`libexec/minc-exec` (Host-Side Resource & Namespace Entry)**:
   - Configures host-side network namespaces (`ip netns`), virtual Ethernet pairs (`veth`), bridge attachment, and DNAT port mappings via `minc-dens` (or rootless `pasta` / `slirp4netns`).
   - Configures CPU affinity (`taskset`) and Cgroup resource limits via `minc-cage` (including rootless Cgroup v2 delegation).
   - Enters new Linux namespaces (`UTS`, `IPC`, `USER`, `MOUNT`, `PID`, and `CGROUP` via `unshare -iumpf -C`, plus `--map-current-user --keep-caps` by default in rootless mode or `--map-root-user --map-auto` for `--user 0` / alternate UIDs) and invokes `minc-core`.

3. **`libexec/minc-core` (Container World Assembly)**:
   - Records the container's host-namespace PID from `/proc/self/stat` before remounting `/proc`.
   - Sets the container UTS hostname and makes the mount namespace private (`mount --make-rprivate /`).
   - Invokes `minc-coat` to mount an OverlayFS (using `userxattr` or `fuse-overlayfs` in rootless mode, or direct bind mount) over `$MINC_BASEDIR` using `$MINC_TMPDIR/storage` (upperdir) and `$MINC_TMPDIR/work` (workdir).
   - Populates `/dev` (synthetic `tmpfs` with fundamental devices, `/dev/shm`, `/dev/fd` symlinks, and a private `devpts` instance, or `devtmpfs`), mounts a fresh `/proc` with read-only kernel control paths and masked diagnostic files, binds `/sys` and user-specified `--bind` (supporting `:ro`) paths, mounts a container-private `/tmp`, and optionally remounts rootfs read-only (`--readonly`).
   - If `--qemu` or `--um` is active, hands off execution to `minc-moult` to boot an Ermine micro-VM sharing the container rootfs over VirtIO-FS (`virtiofsd`), VirtIO-blk (`MINC_QEMU_FS=blk`: cached SquashFS lowers + sparse `ext4`-in-`qcow2` upper), VirtIO 9p, or UML `hostfs`.

4. **`libexec/minc-leash` (Privilege Reduction & Process Execution)**:
   - Configures host-side ftrace PID filters (`minc-hunt`) before switching root.
   - Switches root via `pivot_root` + lazy unmount of `/.orig` (falling back to `chroot` on initramfs or under host-side `strace`).
   - Drops capabilities (always dropping `sys_chroot`, plus user-specified `--nocaps`), switches UID/GID (`--user`), and optionally enables `no_new_privs` (`--no-new-privs`) using `setpriv(1)`.
   - Scrubs internal `MINC_*` environment variables (`wash "^MINC_"`), applies `-e/--env` overrides, and `exec`s the target command inside the container rootfs.

---

### 2.2. `marten`, `minc-farm`, and `minc-smuggler` (Image & Layer Management)

MINCS implements a lightweight, filesystem-transparent layered image store under `$MINCS_DIR` (default `/var/lib/mincs`):

- **Images (`$MINCS_DIR/images/<UUID>/`)**:
  - `root/`: Read-only directory contents of the image layer.
  - `baseid`: Optional UUID of the parent layer on which this layer depends.
  - `name`: Optional human-readable tag/name.
- **Containers (`$MINCS_DIR/containers/<UUID>/`)**:
  - `baseid`: UUID of the base image.
  - `storage/`: Read-write OverlayFS upper directory capturing container modifications.
  - `work/`: OverlayFS work directory.
  - `root/`: OverlayFS merged mount point.
  - `utsname`, `pid`, `settings`, `log`: Runtime metadata and console log.
  - `checkpoints/<NAME>/`: Checkpoint images managed by `minc-porter` (`criu/`, `uml/vmstate.img`, or `qemu/vmstate.{bin,zst}` + `qemu/disk.qcow2`), `meta`, optional `ext-mounts`, and point-in-time `storage/` / `log` snapshots.

When launching a container from a multi-layer image, `minc-farm imagestack <ID>` recursively traverses `baseid` links to construct a colon-separated `lowerdir` stack (`layerN:layerN-1:...:layer0`) for Linux OverlayFS. Committing a container (`marten commit`) simply imports the container's `storage/` directory as a new image layer referencing the container's `baseid`.

`minc-smuggler` interacts directly with the Docker Hub Registry HTTP API v2 using `curl` and `jq`, resolving both single-arch v2 manifests and multi-arch OCI Image Indexes / Docker Manifest Lists to the host's Linux architecture.

---

### 2.3. `polecat` and `minc-trapper` (Self-Executable Application Bundler)

`polecat` packages an application and its minimal runtime dependencies into a single self-extracting shell + SquashFS executable (`polecat-out.sh`):

1. `minc-trapper` runs the target command inside a container under `strace -f -q -e trace=file` to record every file opened during execution.
2. Accessed files, their symlink targets, required ELF shared libraries (`NEEDED` entries via `objdump -p` resolved through `ldconfig -p`), and the ELF program interpreter (`PT_INTERP`) are copied into the container's `storage/` upper layer.
3. `polecat` embeds `libexec/minc-*` into `/opt/libexec`, packs the minimal rootfs with `mksquashfs`, and prepends a POSIX shell stub that loop-mounts the SquashFS payload at runtime (`mount -t squashfs -o ro,loop,offset=$OFFS`) and launches `minc-exec`.

---

### 2.4. `ermine` and `ermine-breeder` (Micro-VM Hypervisor Containers)

When stronger isolation, cross-kernel testing, or **rootless CRIU-less checkpoint/restore and live migration** is required (`minc --qemu` or `minc --um`), `minc-moult` boots **Ermine**: a minimal upstream Linux kernel + BusyBox (`setpriv`, `switch_root`) initramfs image built by `ermine-breeder`.

- In default host-shared modes (`virtiofs` / `9p` / UML `hostfs`), the host prepares the OverlayFS root directory and `$MINC_TMPDIR/run.sh`, and shares `$MINC_TMPDIR` into the guest VM (`virtiofsd --migration-mode=find-paths` for QEMU `virtiofs`, VirtIO 9p fallback, or `hostfs` for UML).
- In `MINC_QEMU_FS=blk` mode, `minc-moult` packs read-only image layers into cached rootless SquashFS disks (`/dev/vdb..`) and prepares a sparse `ext4`-in-`qcow2` upper disk (`/dev/vda`), which Ermine's `mincshell.sh` (`mount_blk()`) composes via in-guest OverlayFS — enabling unlinked open FDs, instant `blockdev-snapshot-sync` CoW snapshots, and rootless Live Pre-Copy Migration (`marten migrate --live`).
- Inside the guest VM, `/init` transfers initramfs into `tmpfs` via `switch_root(8)` so `pivot_root(2)` works cleanly, `mincinit` launches `/usr/libexec/ermine-agent` over `virtio-serial` (`minc.agent`) for pre-checkpoint `sync` and post-restore `hwclock -s`, and `mincshell.sh` runs `minc -r /mnt/root -D`.

---

## 3. Modernization Direction & Coding Standards

To keep MINCS maintainable, portable, and reliable across modern and embedded Linux systems, contributors should adhere to the following guidelines:

1. **Strict POSIX Shell Compliance & Style Standards**:
   - All scripts must pass `shellcheck -s sh` and `sh -n` (`dash`), enforced by `test.d/04_features/00_posix_syntax.sh`.
   - Enable `set -eu` in every executable script and guard optional variables with `${VAR:-}`.
   - Use 2-space indentation consistently and prefer `[ ... ]` over legacy `test ...` syntax.
   - Use `$(...)` instead of legacy backticks `` `...` ``.
   - Use `[ p ] && [ q ]` and `[ p ] || [ q ]` instead of non-POSIX `[ p -a q ]` / `[ p -o q ]`.
   - Use `printf` instead of `echo -n` or `echo -e`.
   - Use `command -v` instead of `which`.
   - Quote all variable expansions (`"$VAR"`) and argument lists (`"$@"`) to prevent word-splitting and unintended globbing.
   - **Educational Comments**: MINCS serves as a readable reference for learning how Linux containers work under the hood. Keep clear `#` comments explaining kernel primitives and preserve `:;: 'Step description' ;:` trace markers so `--debug` (`set -x`) output reads like a step-by-step walkthrough.

2. **Modern Linux Kernel & Userspace Compatibility**:
   - **Cgroups v1 & v2 (Root & Rootless)**: `minc-cage` detects `/sys/fs/cgroup/cgroup.controllers` at runtime for unified Cgroup v2 (`memory.max`, `cpu.weight`, `cpu.max`, `pids.max`), supports rootless delegated hierarchies via `/proc/self/cgroup`, and retains Cgroup v1 compatibility.
   - **Networking via `iproute2` & `nftables`**: `minc-dens` prefers `nft` (`table ip mincs`) and `ip link ... type bridge` with `flock`-protected IP leases, retaining `iptables` and `brctl` fallbacks. Rootless mode uses `pasta` or `slirp4netns`.
   - **Rootless Containers**: Non-root invocations automatically preserve the host UID/GID by default (`unshare --map-current-user --keep-caps` + `setpriv --ambient-caps=-all`, with `--user 0` switching to virtual-root `--map-root-user --map-auto`), use Linux 5.11+ `userxattr` OverlayFS (with `fuse-overlayfs` fallback), XDG storage (`~/.local/share/mincs`), and `squashfuse`/`unsquashfs` for `polecat`.
   - **Unified `setpriv(1)` Privilege Control**: `minc-leash` uses `setpriv` (available in both `util-linux` and BusyBox) for capability dropping, UID/GID switching, and `--no-new-privs`, eliminating the external `libcap`/`capsh` dependency.
   - **Micro-VM Modernization & Rootless C/R**: `minc-moult` and `ermine-breeder` build from upstream Linux (including UML), use BusyBox `setpriv`, support `virtiofs` (`--migration-mode=find-paths`), `MINC_QEMU_FS=blk` (rootless SquashFS + `ext4`-in-`qcow2`), `ermine-agent` (`virtio-serial`), and rootless checkpoint/restore & live Pre-Copy migration via `minc-qmp` / `minc-mconsole`.
