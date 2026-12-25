# MINCS Frontend CLIs: Design & Implementation

> Back to [Architecture Overview](./DESIGN.md) | See also [Backend Modules (`libexec/`)](./backends.md) | [日本語版](./ja/frontends.md)

MINCS exposes four top-level POSIX shell (`#!/bin/sh`) user-facing commands.
Each frontend parses CLI flags, resolves user-level paths and defaults, and
delegates kernel-level operations to single-purpose helper scripts under
`libexec/`.

---

## 1. Frontend-to-Backend Interface Design

Instead of a background daemon or RPC socket, MINCS frontends communicate with
`libexec/` backends using two standard UNIX mechanisms:

1. **Environment Variable Contract (`MINC_*`)**:
   Frontends export configuration variables (`MINC_BASEDIR`, `MINC_TMPDIR`,
   `MINC_ROOTLESS`, `MINC_NETNS`, `MINC_MEM_LIMIT`, `MINC_DROPCAPS`, etc.).
   Because `exec` and `unshare` preserve the process environment across
   namespace boundaries, settings flow cleanly from `minc` → `minc-exec` →
   `minc-core` → `minc-leash`, where `wash "^MINC_"` scrubs them immediately
   before `exec`ing the user's workload.
2. **Per-Container Working Directory (`$MINC_TMPDIR`)**:
   Runtime state is stored as plain text files inside `$MINC_TMPDIR`
   (`settings`, `pid`, `utsname`, `ipv4`, `portmap`, `cgroup`, `resolv.conf`,
   `hosts`, `log`, `debug`, `run.sh`), making every container inspectable with
   `cat` and `ls`.

### Shared Frontend Invariants
- **`PATH` augmentation**: Every frontend appends `/usr/sbin` and `/sbin` to
  `PATH` if missing, ensuring non-root users on Debian-based systems can locate
  `pivot_root`, `chroot`, `ip`, and `nft`.
- **Exit-status preservation**: `EXIT` trap handlers save `_rc=$?` before
  running cleanup commands and return `$_rc` so container exit codes are never
  masked.
- **Rootless subuid cleanup (`rm_rf_safe`)**: When removing directories that may
  contain files owned by subordinate UIDs (created inside `unshare --map-auto`),
  frontends fall back to `unshare --user --map-root-user --map-auto rm -rf`.

---

## 2. `minc` — Container Execution Frontend

**File**: `minc`  
**Role**: Primary CLI for launching ephemeral or persistent containers,
cross-architecture containers, and micro-VM containers.

### Key Capabilities
- **Automatic rootless mode**: When `[ "$(id -u)" -ne 0 ]`, `minc`
  automatically sets `MINC_ROOTLESS=1` and `MINC_NOPRIV=1`, and defaults
  `TMPDIR` to `${XDG_RUNTIME_DIR:-/tmp/mincs-$(id -u)}` (mode `0700`). The
  legacy `--nopriv DIR` option is preserved as a backward-compatible alias.
- **Flexible rootfs sources (`-r`)**:
  - Host directory path (default `/`)
  - Image UUID or tag managed by `minc-farm` (automatically forks a new
    persistent container directory under `$MINCS_DIR/containers/<UUID>`)
  - Remote `sshfs://[USER@]HOST[:PORT]/[PATH]` mount (mounted into
    `$MINC_TMPDIR/sshfs` and unmounted on exit)
- **Container reuse (`-t`, `-k`)**: Reuses either an existing temporary
  directory (`-k` keeps it on exit) or an existing `minc-farm` container
  UUID/name.
- **Isolation & runtime controls**:
  - Mounts & FS: `-D/--direct`, `-b/--bind HOST[:CONT[:ro]]`, `--readonly`,
    `--usedev`, `--debugfs`, `-X/--X11`
  - Environment & execution: `-e/--env KEY[=VAL]`, `-w/--workdir DIR`,
    `--name UTSNAME`, `--user UID[:GID]`, `--nocaps CAPS`, `--no-new-privs`,
    `--pivot`, `-B/--background`
  - Networking: `-n/--net [raw[,IF]|dens|pasta|slirp4netns]`,
    `-p/--port HOST:CONT[:proto]`, `--dns IP`
  - Resources & tracing: `-c/--cpu MASK`, `--mem-limit`, `--mem-swap`,
    `--mem-kmem`, `--cpu-shares`, `--cpu-quota`, `--pid-max`, `--ftrace SCRIPT`
  - Cross-arch & micro-VM: `--cross/--arch ARCH` (resolves `qemu-*` from
    `/proc/sys/fs/binfmt_misc/`), `--qemu` (with `MINC_QEMU_FS=auto|virtiofs|blk|9p`),
    `--um`, `--cpus N` (guest vCPUs for `--qemu`/`--um`)

### Execution Flow
1. Parse options into exported `MINC_*` variables.
2. Prepare `$MINC_TMPDIR` (ephemeral `mktemp -d`, `minc-farm fork` for images,
   or `minc-farm dir` for existing containers) and register `TRAPCMD`.
3. Hand off to `libexec/minc-exec`:
   - **Foreground**: ignore `INT`/`QUIT` in the wrapper (so `minc-exec` forwards
     them to the container PID) and run `"$MINCEXEC" "$@"`.
   - **Background (`-B`)**: detach with `setsid "$MINCEXEC" "$@"`, redirecting
     stdout to `$MINC_TMPDIR/log` and stderr to `$MINC_TMPDIR/debug`, delegating
     ephemeral cleanup to `minc-exec` via `MINC_BACKGROUND`.

---

## 3. `marten` — Image & Container Manager

**File**: `marten`  
**Role**: High-level CLI for managing layered images, persistent containers,
and running container lifecycles.

### Commands

| Command | Backend / Mechanism | Description |
| :--- | :--- | :--- |
| `lc [-l\|--long] [-v\|--wide]` / `list` | `minc-farm lc` | List containers (`RUNNING`/`CHECKPOINTED`/`STOPPED`; `-v`/`--wide` adds `IMAGE`, `IPV4`, `PORTS`, `CKPTS`) |
| `li` / `images` | `minc-farm li` | List images with ID, disk usage, and name/tag |
| `inspect [--json] UUID [UUID...]` | `minc-appraiser` | Show detailed container metadata and live runtime status (human-readable or `--json`) |
| `pull [--arch ARCH] [--name NAME] [USER/]NAME[:TAG]` | `minc-smuggler` + `minc-farm import` | Pull native or cross-arch OCI / Docker v2 image from Docker Hub and import each layer |
| `import DIR\|ARCHIVE` | `minc-farm import` | Import a directory or `docker save` archive (`manifest.json` or legacy `repositories`) |
| `commit UUID` | `minc-farm commit` | Commit a container's OverlayFS `storage/` upper layer as a new image layer |
| `rm UUID` | `minc-farm rm` | Remove a container (using `rm_rf_safe`) |
| `rmi [-f] UUID` | `minc-farm rmi` | Remove an image (`-f` recursively removes dependent containers and child images) |
| `rename` / `renamei` / `tag` | `minc-farm dir\|idir` | Assign a human-readable unique name to a container (`utsname`) or image (`name`) |
| `exec UUID [CMD...]` | `nsenter -t $PID -a` | Enter all namespaces of a running container (uses `--preserve-credentials` when rootless) |
| `stop UUID` | `kill -TERM` → `do_kill KILL` | Gracefully stop a container (waits up to 5s before falling back to SIGKILL) |
| `kill UUID [SIG]` | `cgroup.kill` or `kill` | Terminate a container (prefers Cgroup v2 `cgroup.kill` on SIGKILL for whole-tree kill) |
| `logs [-f] [--debug] UUID` | `cat` / `tail -f` | View or follow `$DIR/log` (or `$DIR/debug`) of a background container |
| `checkpoint [OPTS] UUID [NAME]` | `minc-porter checkpoint` | Checkpoint a running `-B` container via CRIU (root), UML (`--um`, rootless), or QEMU (`--qemu`, rootless QMP + `blk` CoW) (`--leave-running`, `--pre-dump`, `--export`, `--standalone`, `--list`, `--rm`) |
| `restore [OPTS] [UUID [NAME]]` | `minc-porter restore` | Restore a checkpointed container (CRIU, UML, or QEMU; supports `--import`, `--no-start`, `--name`, `--bind`, `--port`, `--net`) |
| `migrate [OPTS] UUID [USER@]HOST [NAME]` | `minc-porter migrate` | Migrate a running container over multiplexed SSH (`--live` default for CRIU and QEMU `blk` via NBD + KVM Pre-Copy; `--cold` for UML / QEMU `virtiofs`; see [migration.md](./migration.md), [rootless-qemu-snapshot.md](./rootless-qemu-snapshot.md), [rootless-um-snapshot.md](./rootless-um-snapshot.md)) |

### Implementation Highlights
- **Unprivileged layer extraction (`extract_layer_tar`)**: When invoked as
  non-root, `marten` extracts tar layers inside
  `unshare --user --map-root-user --map-auto tar -x` so file ownerships map
  into subordinate UIDs; if unprivileged user namespaces are restricted, it
  falls back to `tar --no-same-owner`.
- **Docker archive compatibility**: `import_docker()` detects modern
  `manifest.json` archives (including OCI `blobs/sha256/*` and `*/layer.tar`
  layouts) and falls back to the legacy `repositories` + `<id>/json` parent
  chain format.

---

## 4. `polecat` — Self-Executable Application Bundler

**File**: `polecat`  
**Role**: Packages a single application and only the files/shared libraries it
actually accesses into a portable SquashFS image or self-executing shell
script (`polecat-out.sh`).

### Build Pipeline
1. **Workspace & runtime embedding (root & rootless)**: Automatically enables
   rootless virtual-root mode when run as non-root. Copies `libexec/minc*`
   directly into `$MINC_TMPDIR/storage/opt/libexec/` without requiring a host
   OverlayFS mount, and optionally resolves `--arch`/`--cross` via
   `binfmt_misc`.
2. **Optional scripted installation (`-s SCRIPT`)**: Sources the build script,
   runs `install_command` inside the container via `minc-exec`, sanitizes host
   locale/proxy env vars (applying `TRAP_ENV` / `-e`, unless `--keep-env` is
   set), and traces the application with `minc-trapper`. If `test_command()` is
   defined, `polecat` runs it inside a fresh `sh -eu` process (preserving
   `set -e`), snapshots listening ports (`netstat`) and open fds
   (`/proc/<PID>/fd`), stops the container cleanly, and applies `RMDIRS` before
   `MKDIRS` (allowing test-data wipe + clean empty directory creation).
3. **Dependency trapping**: Invokes `minc-trapper` on the target command to
   capture successfully accessed files (skipping failed `-1` probes, avoiding
   double-copying upperdir files, honoring `EXCLUDE_PATHS` / `--exclude`, and
   resolving relative/absolute directory symlinks without `EEXIST`), `/proc/<PID>/fd`
   files/pipes, `netstat` listening ports/Unix sockets, transitive `#!` shebang
   interpreters (including `/usr/bin/env <cmd>`), architecture-independent ELF
   `NEEDED` libraries (`readelf -d`), and `PT_INTERP` loaders into
   `$MINC_TMPDIR/storage/`, cleaning OverlayFS whiteouts and transient sockets
   before packing.
4. **Packaging (`-f sh|squashfs|sfs|tgz`, `--comp <algo>`)**:
   - `tgz`: creates a gzipped tarball of the minimal rootfs.
   - `squashfs`/`sfs`: packs with `mksquashfs` (preferring `zstd` on `auto`
     when supported by both `mksquashfs` and `unsquashfs`, else `gzip`).
   - `sh` (default): prepends a self-extracting POSIX shell stub to the
     SquashFS payload and marks the combined file executable.

### Self-Executing Stub Implementation
At runtime, the generated `.sh` parses `minc`-compatible runtime flags
(`-b/--bind`, `-p/--port`, `-n/--net`, `-e/--env`, `-w/--workdir`,
`-B/--background`, `--name`, `--dns`, `--user`, `--readonly`, `--no-new-privs`,
`--nocaps`, `--arch`/`--cross`, `--info`, `-- <cmd-args>`), embeds the detected
ports/fds metadata, auto-enables `binfmt_misc` QEMU emulation when the host
architecture differs from `POLECAT_ARCH`, and calculates `OFFS=$((TOTAL - SIZE))`
to locate its appended SquashFS image:
- **Root mode**: loop-mounts the embedded SquashFS with
  `mount -t squashfs -o ro,loop,offset=$OFFS "$SELF" "$MINC_BASEDIR"`, overlays
  it via `minc-coat`, and launches `minc-exec`.
- **Rootless mode**: automatically sets `MINC_ROOTLESS=1` and mounts via
  `squashfuse -o offset=$OFFS` (cleaned up with `fusermount3 -u` /
  `fusermount -u`), or extracts via `tail -c +$((OFFS + 1))` + `unsquashfs`
  when `squashfuse` is unavailable (deferring cleanup to `MINC_BACKGROUND`
  when `-B` is active).

---

## 5. `ermine-breeder` — Micro-VM Image Builder

**File**: `ermine-breeder` (with defaults in `ermine/defaults.conf`)  
**Role**: Builds minimal bootable Linux kernel (`vmlinuz.<arch>`) and BusyBox
initramfs (`initramfs.<arch>`) pairs under `libexec/ermine/` for `minc --qemu`
and `minc --um`.

### Commands
- `build` (default): Build kernel, BusyBox, optional net tools (`BUILD_NET=yes`),
  optional kernel modules (`BUILD_MOD=yes`), install MINCS into the initramfs,
  and pack `initramfs.<arch>`.
- `clean` / `distclean`: Remove `work/` (and `download/` + `libexec/ermine/`).
- `selfbuild [DIR] [OPTS]`: Bootstrap a Debian build chroot with `debootstrap`
  (including `flex`, `bison`, `libelf-dev`, `libssl-dev`, `curl`, `jq`) and run
  `ermine-breeder build` inside `minc`.
- `testrun [--arch ARCH] [--work DIR] [--net] [--cmdline STR]`: Boot the built
  Ermine image directly via `minc-moult` for interactive testing.

### Implementation Highlights
- **Externalized defaults (`ermine/defaults.conf`)**: Loaded before user
  overrides (`ermine.config` or `--config FILE`). Leaving `LINUX_URL`,
  `BUSYBOX_URL`, or `IPROUTE2_URL` empty automatically resolves the latest
  upstream stable releases via `kernel.org/releases.json` (`jq` + HTML
  fallback), `busybox.net/downloads/`, and `kernel.org/pub/linux/utils/net/iproute2/`.
- **Cross-compilation & preflight checks**: `resolve_cross_compile()` selects
  native compilation when host and target match, prefers `arm-linux-gnueabihf-`
  (with `gnueabi` fallback) and distro `loongarch64-linux-gnu-` (with tarball
  fallback), and allows cross-building `x86_64` from non-x86 hosts.
  `check_toolchain()` verifies compiler availability before downloading sources.
- **Explicit BusyBox applet set**: `build_busybox()` builds static BusyBox and
  explicitly enables all applets required by MINCS (`PIVOT_ROOT`,
  `SWITCH_ROOT`, `CHROOT`, `UNSHARE`, `NSENTER`, `SETPRIV` + capabilities,
  `CHPST`, `MOUNT`/`UMOUNT` flags, `MOUNTPOINT`, `FLOCK`, `TASKSET`, `SETSID`,
  `CTTYHACK`, `RESIZE`, `POWEROFF`), eliminating any external `libcap` build.
- **`switch_root` initramfs bootstrap, `blk` mode & `ermine-agent`**:
  `setup_rootfs()` generates an `/init` script that copies the initial `rootfs`
  into a regular `tmpfs` and invokes `/sbin/switch_root /newroot /sbin/init`,
  allowing `pivot_root(2)` to work cleanly inside the guest VM. `mincinit`
  launches `/usr/libexec/ermine-agent` on `/dev/virtio-ports/minc.agent`
  (handling `ping`, pre-checkpoint `sync`, post-restore `hwclock -s`, and
  `poweroff`), and `mincshell.sh` mounts the configured root transport
  (`hostfs`, `virtiofs`, `9p`, or `blk` via `mount_blk()` composing SquashFS
  lower disks + `ext4` upper disk with in-guest OverlayFS) before running
  `/mnt/run.sh`. For QEMU kernels, `ermine-breeder` enables `EXT4_FS`,
  `SQUASHFS` (`ZSTD`/`XZ`/`LZ4`), `VIRTIO_BLK`, `VIRTIO_CONSOLE`, `VIRTIO_FS`,
  and `RTC_HCTOSYS`; for UML (`--arch um`), it enables `CONFIG_SMP`
  (`CONFIG_NR_CPUS=min(nproc, 8)`), `CONFIG_HIBERNATION`, and
  `CONFIG_UML_CHECKPOINT` when supported by the kernel tree.

---

## 6. Bash Completion

Self-contained bash-completion v2 scripts for all four frontend commands live
under `completions/` (`minc`, `marten`, `polecat`, `ermine-breeder`). They
complete options, subcommands, architectures, dynamic image/container names
(filtering `running` or `checkpointed` containers per subcommand), checkpoint
names, and SSH migration hosts from `~/.ssh/config` and `~/.ssh/known_hosts`.

- `install.sh` installs them into `$PREFIX/share/bash-completion/completions/`
  by default (skipped with `--minimum` or `--no-completion`; overridable via
  `COMPLETION_DIR`).
- When running directly from a checkout, source `samples/completion/mincs.bash`
  to load all four completion scripts at once.
