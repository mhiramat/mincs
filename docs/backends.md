# MINCS Backend Modules (`libexec/`): Roles, Features & Implementation

> Back to [Architecture Overview](./DESIGN.md) | See also [Frontend CLIs](./frontends.md) | [日本語版](./ja/backends.md)

All container mechanics in MINCS live in small, focused POSIX shell scripts
under `libexec/`. Separating each responsibility into its own module makes
MINCS easy to audit, debug (`--debug` / `set -x`), and study as a reference
for how Linux containers work under the hood.

## Module Summary

| Module | Invocation | Primary Responsibility |
| :--- | :--- | :--- |
| `libexec/minc-exec` | Executed by `minc` / `polecat` / `minc-trapper` | Host-side setup (netns, DNS, cgroups, CPU affinity, signals) and `unshare` entry |
| `libexec/minc-core` | Executed inside new namespaces by `minc-exec` | Container world assembly (hostname, rootfs mount, `/dev`, `/proc`, `/sys`, `/tmp`, binds, QEMU handoff) |
| `libexec/minc-coat` | Executed by `minc-core`, `minc-farm`, `polecat` | OverlayFS (kernel, `userxattr`, `fuse-overlayfs`) and direct bind-mount lifecycle |
| `libexec/minc-leash` | `exec`'d by `minc-core` | `pivot_root`/`chroot` root switch, `setpriv(1)` privilege drop, env scrubbing, final `exec` |
| `libexec/minc-cage` | Run (`--prepare`) and sourced by `minc-exec` | Resource limits via Cgroups v1, unified Cgroup v2, and rootless delegated Cgroup v2 |
| `libexec/minc-dens` | Sourced by `minc-exec`, `ermine-ifup`, `install.sh` | Host bridge (`mincbr0`), veth pairs, `flock`-locked IP leases, `nftables`/`iptables` NAT & DNAT |
| `libexec/minc-farm` | Executed by `minc`, `marten`, `polecat`, `minc-trapper`, `minc-porter`, `minc-appraiser` | Layered image & container directory store, `lowerdir` fabrication, live status, `lc -v/--wide`, recursive `rmi -f` |
| `libexec/minc-appraiser` | Executed by `marten inspect` | Container metadata & live `/proc` state inspector (human-readable or pure POSIX `--json`) |
| `libexec/minc-porter` | Executed by `marten` and `minc-exec` | Checkpoint/restore & SSH migration across CRIU (root), UML (`--um`), and QEMU (`--qemu`, including `blk` CoW snapshots & live Pre-Copy migration) |
| `libexec/minc-smuggler` | Executed by `marten pull` | Docker Registry HTTP API v2 / OCI Image Index manifest and layer blob downloader |
| `libexec/minc-trapper` | Executed by `polecat` | Dynamic file & ELF shared library tracer (`strace`, `objdump`, `readelf`, `ldconfig`) |
| `libexec/minc-hunt` | Executed by `minc-leash` | Host `tracefs`/`debugfs` ftrace PID filter configuration |
| `libexec/minc-moult` | Sourced by `minc-core` and `ermine-breeder` | QEMU/KVM and User-Mode Linux micro-VM launcher (`virtiofs`/`blk`/`9p`/`hostfs`, QMP, `ermine-agent`, SLIRP user-net) |
| `libexec/minc-qmp` | Executed by `minc-moult` and `minc-porter` | Pure-POSIX non-blocking QMP (`socat` 2-FIFO / `python3`) and `ermine-agent` control client |
| `libexec/minc-mconsole` | Executed by `minc-moult` and `minc-porter` | Pure-POSIX UML `mconsole` control & hibernation checkpoint client |
| `libexec/ermine-ifup` | Invoked by QEMU TAP `-netdev` script hook | Attaches a QEMU TAP interface to `mincbr0` in privileged VM mode |

---

## 1. `libexec/minc-exec` — Host-Side Setup & Namespace Entry

### Role & Features
Prepares all host-side resources required before crossing Linux namespace
boundaries, enters the container namespaces via `unshare(1)`, and cleans up
host resources on exit while preserving the container's exit status.

### Implementation Details
- **Parameter persistence**: Saves persistent `MINC_*` variables in safely single-quoted POSIX form (`save_minc_settings`) to `$MINC_TMPDIR/settings` for inspection and CRIU restore.
- **CRIU restore handoff (`MINC_CRIU_RESTORE`)**: When `MINC_CRIU_RESTORE` is set, reuses host-side netns/`minc-dens`/cgroups/cleanup setup and enters `unshare -m "$MINCPORTER" _restore-exec` instead of `minc-core`.
- **Networking setup**:
  - **Root (`dens` / `raw`)**: Creates a named network namespace via
    `ip netns add "$MINC_NETNS"` and runs `unshare` under `ip netns exec`.
    In `dens` mode, sources `minc-dens` to create `mincbr0`, allocates a `veth`
    pair, leases an IPv4 address, writes `$MINC_TMPDIR/ipv4`, and configures
    `-p` DNAT port mappings. In `raw,<IF>` mode, moves an existing interface
    into the namespace (`ip link set "$IF" netns`).
  - **Rootless (`pasta` / `slirp4netns` / `raw`)**: Passes `-n` to `unshare`
    and attaches `pasta --config-net -q -P "$MINC_TMPDIR/pasta.pid" $_pports "$_cpid"`
    (or `slirp4netns`) from outside once `minc-core` writes `$MINC_TMPDIR/pid`.
    Attaching by PID avoids nested user namespaces (keeping `--map-auto`
    multi-UID mappings intact) and avoids requiring a separate AppArmor
    `userns` profile for `pasta`.
  - **QEMU mode (`--qemu`)**: Skips `ip netns`; in privileged mode allocates a
    TAP IP via `minc-dens` and exports `MINC_KERNEL_OPT="ip=..."` for kernel
    auto-configuration.
- **DNS & hosts generation**:
  - Builds `$MINC_TMPDIR/resolv.conf` from `--dns` flags, or inherits
    non-loopback `nameserver` entries from `/run/systemd/resolve/resolv.conf`
    (checking upstream systemd-resolved first because `127.0.0.53` is
    unreachable inside an isolated netns) or `/etc/resolv.conf`, falling back
    to `8.8.8.8`.
  - Generates `$MINC_TMPDIR/hosts` mapping `127.0.0.1 localhost` and local IPs
    to `$MINC_UTSNAME`.
- **CPU affinity & Cgroups**: Applies `--cpu` via `taskset -ap`, then calls
  `minc-cage --prepare $$` and sources `minc-cage` to join the cgroup.
- **Signal forwarding**: Traps `INT` and `QUIT` and forwards them to the PID
  recorded in `$MINC_TMPDIR/pid`.
- **Namespace entry (`unshare`)**:
  - Builds `UNSHARE_OPT="-iumpf"` (IPC, UTS, Mount, PID + fork), adding `-C`
    (Cgroup namespace) when supported.
  - In rootless mode, `is_rootless_keep_id()` selects keep-id mode by default
    (and when `--user` matches the invoking user's UID[:GID]), where
    `build_rootless_unshare_opts(1)` emits `--map-current-user --keep-caps`
    (failing explicitly if unsupported rather than escalating to UID 0). When
    `--user 0` (virtual root), an alternate UID/GID, or `--qemu`/`--um` is
    requested, `build_rootless_unshare_opts(0)` selects
    `--map-root-user --map-auto` when `newuidmap`/`newgidmap` and
    `/etc/subuid`/`/etc/subgid` are available, `--map-root-user` otherwise, or
    `-r` on BusyBox `unshare`.

---

## 2. `libexec/minc-core` — Container World Assembly

### Role & Features
Runs as PID 1 inside the newly created namespaces to assemble the container's
filesystem tree, devices, virtual filesystems, and bind mounts before handing
off to `minc-leash` (or `minc-moult` for micro-VMs).

### Implementation Details
- **Host PID recording**: Reads field 4 of `/proc/self/stat` *before*
  remounting `/proc` so `$MINC_TMPDIR/pid` records the container's host-visible
  PID (used by `minc-exec` signal forwarding, `pasta`/`slirp4netns` attachment,
  `minc-hunt` ftrace, and `marten exec`/`stop`/`lc`).
- **UTS & private mount propagation**: Sets container hostname via
  `hostname "$MINC_UTSNAME"` and executes `mount --make-rprivate /` so mounts
  inside the container never propagate back to the host.
- **Rootfs mounting**: Invokes `minc-coat bind "$MINC_TMPDIR" "$MINC_BASEDIR"`
  to assemble `$MINC_TMPDIR/root` (`$RD`).
- **Cross-arch & QEMU handoff**:
  - If `--cross`/`--arch` is set, bind-mounts the host's static `qemu-*`
    interpreter into `$RD`.
  - If `--qemu`/`--um` is set, generates `$MINC_TMPDIR/run.sh` (individually
    single-quote escaping each command argument) and invokes `minc_moult`.
- **Synthetic `/dev`**:
  - With `--usedev`, mounts `devtmpfs`.
  - Otherwise mounts `tmpfs` with **`-o mode=0755,nosuid`** (never default
    `1777` sticky mode, which causes `O_CREAT` redirects like `> /dev/null` to
    fail with `EACCES` under `fs.protected_regular >= 1` in rootless mode).
  - Binds `/dev/null`, `/dev/zero`, `/dev/full`, `/dev/random`, `/dev/urandom`,
    `/dev/tty`, creates `/dev/fd` and `/dev/std{in,out,err}` symlinks, mounts a
    private `/dev/shm` (`tmpfs`, `nosuid,nodev,noexec`), binds `/dev/mqueue` if
    present, binds host TTY to `/dev/console`, and mounts a fresh `devpts`
    instance (`newinstance,ptmxmode=0666`, retrying without `gid=5` in
    single-UID rootless namespaces).
- **`/proc` & `/sys` hardening**:
  - Mounts a fresh `proc` at `$RD/proc` (hiding host PIDs).
  - Read-only bind-remounts (`bindmount_ro`: `mount --bind` + `mount -o remount,ro,bind`)
    `/proc/sys`, `/proc/sysrq-trigger`, `/proc/irq`, and `/proc/bus`.
  - Masks `/proc/kcore`, `/proc/keys`, `/proc/timer_list`, and
    `/proc/sched_debug` by bind-mounting `/dev/null` over them.
  - Binds `/sys` (and `debugfs` if `--debugfs` is set) in privileged mode.
- **Container `/tmp` & user binds**: Mounts a private `tmpfs` at `$RD/tmp`,
  then processes `--bind HOST:CONT[:ro]` specs (remounting `:ro` entries
  read-only). Finally `exec`s `minc-leash "$RD" "$@"`.

---

## 3. `libexec/minc-coat` — OverlayFS & Bind-Mount Manager

### Role & Features
Manages mounting (`bind`) and unmounting (`unbind`) of `$TMPDIR/root` from
`$BASEDIR` (which may be a single directory or a colon-separated multi-layer
stack from `minc-farm imagestack`).

### Implementation Details
Creates `$TMPDIR/root` (merged), `$TMPDIR/storage` (upperdir), and
`$TMPDIR/work` (workdir), then selects the mount strategy:
1. **Direct mode (`MINC_DIRECT=1`)**: `mount -o bind "$BASEDIR" "$RD"` (no
   copy-on-write layer).
2. **Rootless mode (`MINC_ROOTLESS=1` / `MINC_NOPRIV=1`)**:
   - First tries Linux 5.11+ kernel-native unprivileged OverlayFS:
     `mount -t overlay -o "userxattr,upperdir=$UD,lowerdir=$BASEDIR,workdir=$WD" overlayfs "$RD"`.
   - If that fails (e.g., kernel < 5.11 or overlapping `/` lowerdir), falls back
     to `fuse-overlayfs`: in keep-id mode (`MINC_KEEP_ID=1`), passes
     `squash_to_uid=$UID,squash_to_gid=$GID,nosuid` so copy-up writes under
     unmapped host-root directories (such as `/home`) succeed without `EINVAL`;
     in virtual-root mode, passes `squash_to_root,nosuid` to map unmapped
     host-root files to container UID 0 and prevent setuid-to-nobody failures.
3. **Privileged mode**: Standard kernel `mount -t overlay` (with legacy
   out-of-tree `overlayfs` fallback).

---

## 4. `libexec/minc-leash` — Root Switch, Privilege Reduction & `exec`

### Role & Features
Final stage of container startup: configures ftrace, switches root to `$RD`,
drops capabilities and UID/GID via `setpriv(1)`, scrubs internal environment
variables, and `exec`s the container workload.

### Implementation Details
- **Pre-pivot ftrace**: Runs `minc-hunt` while host `tracefs` and
  `$MINC_FTRACE` are still reachable.
- **Root switch (`pivot_root` vs `chroot`)**:
  - Determines the active root filesystem type from the **topmost** `/` entry
    in `/proc/mounts` (`awk '$2 == "/" { fs = $3 } END { print fs }'`). This
    accurately distinguishes true `rootfs` (initramfs) from `tmpfs` after
    `switch_root(8)`.
  - **Normal path (`USE_PIVOT=1`)**: `cd "$RD"`, `mkdir -p .orig`,
    `pivot_root . .orig`, resets `PATH=/bin:/sbin:/usr/bin:/usr/sbin`, runs
    `mount --make-rprivate /.orig 2>/dev/null ||:`, detaches host mounts with
    `umount -n -l /.orig` (`-n` avoids `/etc/mtab`/`utab` update errors),
    removes `/.orig`, applies `--readonly` (`mount -n -o remount,ro /`) if
    requested, and `cd`s into `${WORKDIR:-/}`.
  - **Fallback path (`USE_PIVOT=0`)**: Used when running on initramfs or under
    host-side `MINC_DEBUG_PREFIX` (e.g., `strace` from `minc-trapper`). Uses
    `chroot` (with host `setpriv` dropping all requested caps except
    `sys_chroot`).
- **Privilege reduction (`setpriv` + BusyBox `chpst` fallback)**:
  - `format_setpriv_caps()` normalizes both legacy `cap_sys_admin` and bare
    `sys_admin` names into `-sys_admin,-sys_chroot`.
  - `build_setpriv_opts()` inspects `setpriv --help` at runtime to support both
    `util-linux` and BusyBox `setpriv` (`--bounding-set`, `--ambient-caps`,
    `--inh-caps`, `--no-new-privs`, `--reuid`, `--regid`, `--clear-groups`,
    skipping `--clear-groups` when `/proc/self/setgroups` is `deny`).
  - In rootless keep-id mode (`MINC_KEEP_ID=1`), `setpriv` drops all setup
    capabilities via `--ambient-caps=-all --inh-caps=-all --bounding-set=...`
    while keeping the invoking user's UID/GID intact (failing explicitly if
    `setpriv --ambient-caps` is unavailable).
  - When `--user` is set on BusyBox `setpriv` (which lacks `--reuid`), chains
    BusyBox `chpst -u "$USERSPEC"` after `setpriv ... --`.
- **Environment hygiene**: `wash "^MINC_"` unsets all internal `MINC_*`
  variables and unsets `DISPLAY`/`XAUTHORITY` unless `-X`/`--X11` was passed
  (preventing X11 abstract-socket errors in isolated netns). `apply_env_list()`
  then exports any explicit `-e KEY=VAL` overrides before `exec`.

---

## 5. `libexec/minc-cage` — Cgroup Resource Limits

### Role & Features
Enforces `--mem-limit`, `--mem-swap`, `--mem-kmem`, `--cpu-shares`,
`--cpu-quota`, and `--pid-max` across Cgroup v1, unified Cgroup v2, and
rootless delegated Cgroup v2 hierarchies.

### Implementation Details
- **Version & rootless delegation detection**:
  - Checks `[ -f "$CGROOT/cgroup.controllers" ]` to detect unified Cgroup v2.
  - When non-root against real `/sys/fs/cgroup`, parses `/proc/self/cgroup`
    (`0::<path>`) to locate the caller's delegated subtree (`$CGV2BASE`). If
    not writable, prints a clear hint to use
    `systemd-run --user --scope -p Delegate=yes`.
- **Two-phase protocol**:
  - `--prepare`: Creates `$CGV2DIR` (or v1 controller subdirs), enables v2
    controllers in `cgroup.subtree_control`, records `$CGV2DIR` in
    `$MINC_TMPDIR/cgroup` (enabling `marten kill` to use `cgroup.kill`), and
    prints the `cleanup_cages ...` command for `minc-exec`'s `TRAPCMD`.
  - Sourced execution: Writes limits (`memory.max`, `memory.swap.max`,
    `cpu.weight` converted from 1024-based shares via
    `(shares * 100 + 512) / 1024`, `cpu.max`, `pids.max`) and moves `$$` into
    `cgroup.procs`.

---

## 6. `libexec/minc-dens` — Bridge Networking, NAT & Port Mapping

### Role & Features
Provides Docker-like bridged networking (`mincbr0`, default subnet
`192.168.139.0/24`) with IPv4 masquerading, `-p HOST:CONT[:proto]` DNAT port
forwarding, and concurrent-safe IP address leasing.

### Implementation Details
- **Bridge management**: Uses `ip link ... type bridge` / `ip link set ... master`
  natively, retaining `brctl` compatibility when present.
- **Firewall backend (`MINC_FW`)**:
  - Prefers **`nftables` (`nft`)** when available; falls back to **`iptables`**
    (with `-m conntrack --ctstate` and `-m state` fallback).
  - Creates a dedicated `table ip mincs` with `forward`, `prerouting`,
    `output`, and `postrouting` chains.
  - Each `map_port()` rule is tagged with `comment "minc-port-$ip-$h-$c-$proto"`;
    `unmap_port()` looks up matching rule handles via `nft -a list chain` and
    deletes them cleanly. `discard_nat()` tears down all rules in one atomic
    `nft delete table ip mincs`.
- **Concurrent IP lease locking (`_with_lease_lock`)**:
  - Wraps `_get_unused_ipaddr` and `delmincip` operations on `/var/run/minc.lease`
    with `flock -x` on `${MINC_LEASE}.lock` (falling back to an atomic `mkdir`
    spinlock on minimal environments without `flock`), preventing IP collisions
    during parallel container launches.

---

## 7. `libexec/minc-farm` — Layered Image & Container Storage

### Role & Features
Implements MINCS's filesystem-transparent layered store under `$MINCS_DIR`
(defaults to `/var/lib/mincs` for root, or
`${XDG_DATA_HOME:-$HOME/.local/share}/mincs` for non-root; configurable via
`/etc/mincs.conf` and `~/.config/mincs.conf`).

### Implementation Details
- **Directory layout**:
  - `images/<SHA256>/`: `root/` (read-only layer files), `storage` (symlink to
    `root`), optional `baseid` (parent UUID), optional `name` (tag).
  - `containers/<SHA256>/`: `baseid`, `storage/` (upperdir), `work/`, `root/`
    (mountpoint), plus runtime metadata (`utsname`, `pid`, `log`, `cgroup`, etc.).
- **Layer stacking (`imagestack` / `_fabricate`)**: Recursively walks `baseid`
  files to emit a colon-separated `lowerdir` string (`top:...:base`) for
  OverlayFS.
- **ID resolution (`c2uuid` / `i2uuid`)**: Resolves exact `utsname`/`name`
  matches first, then unique UUID prefix matches.
- **Lifecycle & safety**:
  - `lc` verifies process liveness with `kill -0 "$PID"` to report accurate
    `RUNNING`, `CHECKPOINTED`, or `STOPPED` status (`MINC_WIDE=1` adds `IMAGE`,
    live `IPV4`, `PORTS`, and `CKPTS`).
  - `rmi -f` recursively removes dependent containers and child images in
    subshells (protecting POSIX function-scoped variables during recursion).
  - `rm_rf_safe()` removes subuid-owned layers cleanly in rootless mode.

---

## 8. `libexec/minc-smuggler` — Registry v2 / OCI Image Downloader

### Role & Features
Downloads image manifests, config JSON, and layer tarballs directly from Docker
Hub Registry HTTP API v2 using only `curl` and `jq`.

### Implementation Details
- Maps `MINC_PULL_ARCH` (or host `uname -m`) to OCI platform architectures
  (`amd64`, `arm64`, `arm` with `v7`/`v5` variant matching, `386`, `ppc64le`,
  `riscv64`, `s390x`, `loongarch64`).
- Obtains an anonymous Bearer pull token from `auth.docker.io`.
- Requests manifests with `Accept` headers covering OCI Image Indexes, Docker
  Manifest Lists, OCI Image Manifests, and Docker v2 Manifests.
- If a multi-arch index (`.manifests != null`) is returned, selects the first
  matching `linux/<arch>` sub-manifest digest, fetches it, downloads
  `config.json`, and downloads every blob listed in `.layers[].digest`.

---

## 9. `libexec/minc-trapper` — Dynamic Dependency Tracer

### Role & Features
Automatically discovers the minimal set of files, shared libraries, and dynamic
linkers required to run a command inside an isolated `polecat` bundle.

### Implementation Details
1. Snapshots host caller FDs to ignore inherited descriptors, starts a
   background runtime sampler, and runs the target command inside `minc-exec`
   with `MINC_DEBUG_PREFIX="strace -f -q -e trace=file -o $TRACEOUT"`.
2. While the container process tree is alive (and on explicit `--inspect`
   calls), inspects listening TCP/UDP ports and Unix domain sockets via
   `netstat -lntup`/`-lnxp` (with `ss` and `/proc/<PID>/net/*` fallbacks) into
   `$MINC_TMPDIR/trapped.ports`, and inspects `/proc/<PID>/fd/*` to record open
   files, named FIFOs, anonymous pipes, and sockets into
   `$MINC_TMPDIR/trapped.fds`.
3. Mounts the source rootfs via `minc-coat` (entering `unshare -m --map-root-user [--map-auto]`
   automatically in rootless mode), copies successfully accessed traced and
   FD-discovered files (skipping failed `-1` probes, upperdir regular-file
   duplicates, and `MINC_EXCLUDE_PATHS` globs while preserving both relative
   and absolute directory symlinks via canonical path resolution) into
   `$MINC_TMPDIR/trapped`, resolves transitive `#!` shebang interpreters
   (including `/usr/bin/env <cmd>`), scans ELF `NEEDED` libraries with
   architecture-independent `readelf -d` (fallback `objdump -p`) and `PT_INTERP`
   with `readelf -l`, resolves transitive libraries via
   `chroot "$MINC_TMPDIR/root" ldconfig -p`, and merges into `$MINC_TMPDIR/storage`.

---

## 10. `libexec/minc-hunt` — ftrace / tracefs PID Tracer

### Role & Features
Attaches Linux kernel ftrace event and function filters to a specific container
PID (and its forked descendants) when `minc --ftrace SCRIPT` is used.

### Implementation Details
- Locates the kernel tracing directory by checking `/proc/mounts` for `tracefs`
  first, falling back to `<debugfs>/tracing`.
- Writes `$MINC_PID` to `set_event_pid` and `set_ftrace_pid`, enables
  `options/event-fork` so child processes inside the container are also traced,
  and sources the user-supplied `$MINC_FTRACE` setup script.

---

## 11. `libexec/minc-moult` & `libexec/ermine-ifup` — Micro-VM Launchers

### Role & Features
Boots Ermine micro-VMs (`vmlinuz.<arch>` + `initramfs.<arch>`) using
`qemu-system-<arch>` or User-Mode Linux (`--um`) across 9 architectures
(`x86_64`, `i386`, `arm`, `arm64`, `powerpc`, `riscv`, `loongarch`, `s390`,
`um`).

### Implementation Details
- **Architecture & KVM tuning (`prepare_arch`, `find_qboot`)**: Normalizes
  architecture names and selects minimal, fast-boot machine/CPU flags
  (`-M q35,sata=off,smbus=off,i8042=off,graphics=off -enable-kvm -cpu host`
  with `-bios qboot.rom` when available on `x86_64`, `-M virt,gic-version=3
  -enable-kvm -cpu host` on native KVM `arm64`, and appropriate emulation
  targets for cross-arch). Disables the `virtio-net-pci` iPXE option ROM
  (`romfile=`), drops unused default devices on x86 (`-display none
  -nodefaults`), and passes `-no-reboot`.
- **Resource sizing (`resolve_vm_mem`)**: Translates `MINC_MEM_LIMIT` (suffix
  or raw bytes, minimum `128M`, default `2G`) into QEMU `-m` / UML `mem=`.
- **Host directory & block storage (`virtiofs` / `blk` / `9p` / `hostfs`)**:
  - **Runtime control plane & metadata (`vm.sockdir`, `vm.meta`)**: Creates a
    short runtime socket directory (`${XDG_RUNTIME_DIR:-/tmp}/mincs-vm-XXXXXX`,
    mode `0700`, recorded in `$CDIR/vm.sockdir`) to stay well under `SUN_LEN`
    (108 bytes). Launches QEMU with `-qmp unix:$sockdir/qmp.sock,server=on,wait=off`,
    `-rtc base=utc,clock=host`, `virtio-serial-pci` + `virtserialport,name=minc.agent`
    (for `ermine-agent`), and `-chardev file,id=ser0,path=$CDIR/log,append=on` in
    `-B` mode. Records `vm.meta` with the resolved QMP machine alias (e.g.
    `pc-q35-10.2`), CPU model (`MINC_QEMU_CPU`), memory, vCPUs, storage mode,
    and `vmlinuz`/`initramfs` SHA-256 hashes.
  - **`virtiofs` mode (default when `virtiofsd` is present)**: Probes
    `virtiofsd --help` for `--migration-mode` and launches
    `virtiofsd --sandbox=none [--migration-mode=find-paths]` on `$sockdir/vfs.sock`
    with `memory-backend-memfd,share=on` + `vhost-user-fs-pci` (`tag=minc`).
  - **`blk` mode (`MINC_QEMU_FS=blk`)**: `prepare_qemu_blk_lowers()` packs each
    read-only image layer rootlessly via `mksquashfs` into cached `<layer>/layer.sfs`
    disks attached read-only (`/dev/vdb..`), while `prepare_qemu_blk_rw()` creates
    a sparse `ext4` image (`mke2fs -t ext4 -d`, default `MINC_QEMU_DISK_SIZE=1G`)
    converted to `qcow2` (`$CDIR/storage.qcow2`, attached as
    `id=rw0,node-name=rw0-node`). Guest `mincshell.sh` (`mount_blk()`) mounts
    them via in-guest OverlayFS, supporting unlinked open FDs, live CoW
    snapshots, and live migration.
  - **QEMU restore & live incoming (`MINC_QEMU_RESTORE`, `MINC_QEMU_INCOMING`)**:
    Boots QEMU with the pinned `vm_machine` and `-incoming defer` (for cold
    restore, issuing `migrate-incoming`, `cont`, and `ermine-agent hwclock`, then
    writing `$CDIR/qemu-restore.ok`) or `-incoming unix:$sockdir/mig.sock` (for
    live migration destination, signaling `$CDIR/qemu-incoming.ready`).
  - Falls back to VirtIO 9p (`-virtfs ...,mount_tag=minc`) when `virtiofsd` is
    absent, or `hostfs=$2` for User-Mode Linux, passing
    `minc.fs=virtiofs|blk|9p|hostfs` explicitly on the guest kernel cmdline and
    propagating host `TERM`/`COLORTERM` into the guest.
- **VM networking**:
  - **Privileged (`MINC_IP` set)**:
    - QEMU uses `-netdev type=tap,script=$LIBEXEC/ermine-ifup` + `virtio-net-pci`. `libexec/ermine-ifup` brings the TAP interface up in promiscuous mode, ensures `mincbr0` exists, and attaches the TAP interface to the bridge.
    - UML uses modern Linux vector I/O networking (`CONFIG_UML_NET_VECTOR`) via `vec0:transport=tap,ifname=$MINC_NETNSIF,ifup=$LIBEXEC/ermine-ifup,gro=1` and kernel `ip=...::vec0::8.8.8.8:`.
  - **Rootless (`MINC_ROOTLESS=1`)**:
    - QEMU runs directly in the host netns (bypassing outer `unshare -n`/`pasta` in `minc-exec` to avoid double NAT), using user-mode SLIRP networking (`-netdev user,id=net0[,hostfwd=...]`) with `build_qemu_usernet_opts()` and static guest `ip=10.0.2.15::10.0.2.2:255.255.255.0::eth0:off:10.0.2.3:`.
    - UML (`-n` / `-n pasta` / `-n slirp4netns`) attaches `pasta` (`-I umlnet0 -a 10.0.2.100 -n 24 -g 10.0.2.2`) or `slirp4netns` to the container's unprivileged netns, bridges that peer interface (`umlbr0`) to a `veth` pair (`umlv0`↔`umlv1`), and binds UML's high-throughput `vec0:transport=raw,ifname=umlv1,gro=1` with static `ip=10.0.2.100::10.0.2.2:255.255.255.0::vec0:off:10.0.2.3:` (zero DHCP wait, no `/dev/net/tun` required). `-n raw` keeps an isolated loopback-only network.
- **User-Mode Linux (`--um`) console & runtime isolation**:
  - Splits `tty0` (`con0=null` in quiet mode, `con0=null,fd:2` in debug/`testrun`) for kernel console messages from `tty1` (`con1=fd:0,fd:1` on interactive TTYs with `nosetsid` so host `SIGWINCH` reaches the guest, `con1=null,fd:1` on non-interactive stdin to prevent UML `chan_kern.c` from hanging up `fd:1` on pipe/heredoc EOF) for clean container stdout, disables xterm/extra consoles (`con=null ssl=null`), passes `noreboot`, keeps `uml_dir` inside `vm.sockdir` (within `UNIX_PATH_MAX`), and supports `MINC_UML_RESTORE` hibernation resume.
  - Passes `--cpus` / `MINC_UM_NCPUS` and `MINC_UM_SECCOMP` overrides (default remains single-CPU `ptrace` for full isolation; `--cpus N >= 2` enables `seccomp=auto` when built with `CONFIG_SMP`).
  - Works seamlessly with rootless `fuse-overlayfs` on `/` because `minc-coat` pre-creates non-opaque `dev`, `proc`, `sys`, `tmp` directories in `upperdir` so UML `hostfs_iget()` does not alias lowerdir mountpoints sharing `ino=1`.

---

## 12. `libexec/minc-porter` — Multi-Backend Checkpoint, Restore & Migration (CRIU, UML, QEMU)

### Role & Features
Manages container checkpointing, named snapshots (`--leave-running`), restoration, portable archive export/import (`--export` / `--import` / `--standalone`), and multiplexed SSH cold/live migration (`migrate` / `_migrate`) across three backends:
- **Native CRIU (`backend=criu`, root)**: See [migration.md](./migration.md).
- **Rootless UML (`backend=uml`, `--um`)**: Host-file hibernation via `minc-mconsole` (see [rootless-um-snapshot.md](./rootless-um-snapshot.md)).
- **Rootless QEMU (`backend=qemu`, `--qemu`)**: QMP `mapped-ram`/`zstd` C/R, `blk` CoW snapshots, and NBD + KVM Pre-Copy live migration (see [rootless-qemu-snapshot.md](./rootless-qemu-snapshot.md)).

### Implementation Details
- **CRIU path (`backend=criu`)**:
  - **Session leader & `/dev/null` stdin compatibility**: Works with `minc-core` (`setsid` on PID 1 in `-B` mode) and `minc-leash` (`< /dev/null` inside `pivot_root`) so CRIU never sees an external session ID or unmounted host stdin descriptor.
  - **External mount discovery (`build_ext_mounts`) & NetNS inheritance**: Maps MINCS-managed external mounts into `ext-mounts` and inherits isolated NetNS via `--external "net[<ino>]:minc_net"` / `--inherit-fd`.
  - **Iterative pre-dump (`--pre-dump`, `--live`)**: Chains `criu pre-dump --track-mem` into `checkpoints/<NAME>/pre-<N>/` with early convergence termination, and acts as CRIU's `--action-script` for `post-dump` storage snapshots and `post-resume` `criu-restore.ok` handshakes.
- **Rootless QEMU path (`backend=qemu`)**:
  - **Checkpoint & CoW snapshot**: Calls `minc-qmp agent sync` → `stop` → `migrate-save` (`file:... --mapped-ram` default, or `exec:zstd` when `MINC_QEMU_CKPT_FORMAT=zstd`). In `blk` mode with `--leave-running`, pivots `rw0` to a fresh delta qcow2 via `blockdev-snapshot-sync`, immediately calls `cont`, and flattens the frozen backing disk into `checkpoints/<NAME>/qemu/disk.qcow2` via `qemu-img convert`.
  - **Non-destructive restore**: Creates a fresh CoW overlay (`qemu-img create -b <ckpt>/qemu/disk.qcow2`) in `blk` mode (or restores `storage/` in `virtiofs` mode) and boots `minc-exec` with `MINC_QEMU_RESTORE` waiting synchronously for `qemu-restore.ok`.
  - **Rootless Live Pre-Copy Migration (`marten migrate --live`, `blk` mode)**: Extends `marten _migrate` with `qemu-live-start` (launches destination QEMU with `-incoming unix:auto` + QMP `nbd-server-start` + `block-export-add` on `rw0-node`) and `qemu-live-finish` (`block-export-del` + `nbd-server-stop` + `cont` + `ermine-agent hwclock`). The source forwards both Unix sockets over a single `ssh -L` tunnel, mirrors live writes via QMP `drive-mirror` (`sync=full`), streams KVM dirty pages via `migrate-live` (`downtime-limit=50ms`), and leaves the source running uninterrupted if any step fails before final switchover.
- **Rootless UML path (`backend=uml`)**: Triggers kernel hibernation via `minc-mconsole checkpoint` (`checkpoints/<NAME>/uml/vmstate.img`), validates `vmlinuz.um` SHA-256, and resumes via `MINC_UML_RESTORE` waiting for `uml-restore.ok`.
- **Single-SSH migration (`migrate` / `_migrate`) & portable archives (`--export` / `--import`)**: Uses SSH `ControlMaster` multiplexing, transfers missing base image layers and `storage/` (`rsync` with `tar` fallback), supports `--check`, `--rollback`, `--remove-source`, and packages portable `.tar.gz` archives (`tar -S` sparse support for `mapped-ram` / `qcow2`) with optional `--standalone` base layers.

---

## 13. `libexec/minc-appraiser` — Container Inspector

### Role & Features
Implements `marten inspect [--json] UUID [UUID...]` as a dedicated, read-only POSIX module without requiring `jq`, keeping `minc-farm` focused on layered storage management.

### Implementation Details
- **Encapsulated storage lookup (`resolve_inspect_target`)**: Accepts standalone container directories containing a `settings` file directly, and delegates ID/name resolution, image layer lookup (`idir`), and `lowerdir` resolution (`imagestack`) to `minc-farm` so `$MINCS_DIR` and `/etc/mincs.conf` remain single-sourced.
- **Safe settings parsing (`load_settings_vars`)**: Sources `$DIR/settings` inside an isolated `sh -s` subshell and emits single-quoted `s_*` assignments so legacy or unquoted files cannot mutate the inspector's own `MINC_*` environment.
- **Runtime vs. static state**: Verifies liveness with `kill -0 "$PID"` and reads `/proc/<PID>/cmdline`, `/proc/<PID>/status` (`VmRSS`), `/proc/<PID>/stat` (`starttime` → uptime), and `$DIR/ipv4` only when `STATUS = RUNNING` (emitting `-` / `null` otherwise).
- **Pure POSIX JSON formatter**: Escapes strings via `awk` (`json_escape`) and supports single-object and multi-target array JSON output alongside structured human-readable output.

---

## 14. `libexec/minc-qmp` & `libexec/minc-mconsole` — Micro-VM Control Plane Clients

### Role & Features
Provide zero-daemon, pure-POSIX shell control clients for QEMU (`minc-qmp`) and User-Mode Linux (`minc-mconsole`) without requiring `libvirt`, `uml_mconsole`, or Python-only runtimes.

### Implementation Details
- **`libexec/minc-qmp`**:
  - Connects to QEMU's QMP Unix socket via a `socat` dual-FIFO non-blocking loop (falling back to `python3` if `socat` is absent), completes the `qmp_capabilities` handshake, skips asynchronous QMP `{"event":...}` notifications, and returns immediately on `{"return":...}` or `{"error":...}`.
  - Implements high-level subcommands: `status`, `machine`, `stop`, `cont`, `quit`, `call`, `migrate-save` / `migrate-incoming` (`--mapped-ram`), `migrate-live` (explicitly resetting `mapped-ram` to `false` before `unix:` migration), `wait-migrate`, `snapshot-blk` (`blockdev-snapshot-sync`), `block-job-wait` (`query-block-jobs`), and `agent` (line protocol over `agent.sock` to `ermine-agent`).
- **`libexec/minc-mconsole`**:
  - Sends framed `AF_UNIX` `SOCK_DGRAM` packets to UML's `mconsole` socket via `socat` (with `python3` / `uml_mconsole` fallbacks), assembling multi-packet responses cleanly.
  - Supports `version`, `checkpoint <path> [--leave-running]`, `halt`, `cad`, and arbitrary raw mconsole commands for rootless UML hibernation checkpoint/restore.
