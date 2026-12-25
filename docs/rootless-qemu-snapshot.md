# Rootless, CRIU-less Checkpoint/Restore & Live Migration for MINCS via QEMU (`--qemu`)

> **Navigation**: [README](../README.md) | [Architecture](./DESIGN.md) | [Frontend CLIs](./frontends.md) | [Backend Modules](./backends.md) | [Rootless UML C/R Guide](./rootless-um-snapshot.md) | [CRIU Migration Guide](./migration.md) | [日本語版](./ja/rootless-qemu-snapshot.md)

This document is the complete **user guide (with runnable examples)** and **technical reference** for **rootless, CRIU-less container checkpoint, restore, Copy-on-Write (CoW) snapshotting, branching clones, and Live Pre-Copy Migration** in MINCS using the QEMU/KVM micro-VM backend (`minc --qemu`).

---

## 1. Overview & Comparison Across MINCS C/R Backends

MINCS supports three checkpoint/restore backends under the same `marten checkpoint` / `restore` / `migrate` CLI:

| Capability | Native CRIU (`minc`) | UML (`minc --um`) | QEMU `virtiofs` (`minc --qemu`) | QEMU `blk` (`MINC_QEMU_FS=blk minc --qemu`) |
| :--- | :---: | :---: | :---: | :---: |
| **Rootless (no `sudo`)** | No | Yes | **Yes** | **Yes** |
| **No CRIU required** | No | Yes | **Yes** | **Yes** |
| **Unmodified upstream Linux kernel** | Yes | No (`topic/um-hibernation-smp`) | **Yes** | **Yes** |
| **Live Pre-Copy Migration (`--live`)** | Yes (`CONFIG_MEM_SOFT_DIRTY`) | Cold only | Cold fallback | **Yes (NBD `drive-mirror` + KVM Pre-Copy, ~10 ms downtime)** |
| **Unlinked-but-open files on rootfs** | Yes | Yes (`hostfs` `.minc-orphan`) | No (`virtiofsd` `-EIO`) | **Yes (in-guest ext4 OverlayFS)** |
| **Instant CoW snapshot & branch clone** | `storage/` copy | `storage/` copy | `storage/` copy | **Yes (`blockdev-snapshot-sync` + `qcow2` backing)** |
| **Cross-architecture C/R** | No | No | **Yes (`--qemu --arch arm64`, etc.)** | **Yes (`--qemu --arch arm64`, etc.)** |
| **Host `-b` bind mounts** | Yes | Yes | Yes | Not mounted inside `blk` rootfs |
| **Snapshot size (idle 256M VM)** | Few MiB | ~3–4 MiB | ~20–48 MiB (`tar -S` / `zstd`) | ~20–50 MiB (`vmstate` + sparse `disk.qcow2`) |

**Choosing between `virtiofs` and `blk`:**
- Use **`virtiofs`** (default, `MINC_QEMU_FS=auto`) for zero-conversion host OverlayFS sharing, `-b` host bind mounts, `marten commit`, and cold checkpoint/restore of workloads that do not keep unlinked files open on the rootfs.
- Use **`blk`** (`MINC_QEMU_FS=blk`) whenever you need **100% POSIX C/R fidelity** (unlinked open FDs, POSIX locks, older QEMU/no `virtiofsd`), **instant CoW snapshots / time-travel rollback / concurrent branch clones**, or **true rootless Live Pre-Copy Migration (`marten migrate --live`)**.

---

## 2. Quick Start & Practical Usage Guide

### 2.1 Prerequisites & Setup

1. **Host tools (all run unprivileged — no `sudo`, no `criu`)**:
   - `qemu-system-x86_64` (or `qemu-system-aarch64`, etc. for cross-arch). `/dev/kvm` read/write access (typically via the `kvm` group) is strongly recommended for near-native speed; TCG works automatically as a fallback.
   - `socat` (preferred for pure-POSIX non-blocking `libexec/minc-qmp`) or `python3`, plus `jq` (recommended for fast QMP/JSON parsing).
   - For default **`virtiofs`** mode: `virtiofsd >= 1.13` and `QEMU >= 10.0` (required for `virtiofsd --migration-mode=find-paths`).
   - For **`blk`** mode (`MINC_QEMU_FS=blk`): `mksquashfs` (`squashfs-tools`), `mke2fs` (`e2fsprogs`), and `qemu-img` (`qemu-utils`).
   - Optional: `zstd` for compressed `MINC_QEMU_CKPT_FORMAT=zstd` checkpoints, `openssh-client` / `openssh-server` (and optional `rsync`) for SSH migration.
2. **Build the Ermine QEMU micro-VM image (`libexec/ermine/vmlinuz.<arch>` & `initramfs.<arch>`)**:
   ```sh
   ./ermine-breeder --arch x86_64
   ```
   `ermine-breeder` builds a standard upstream Linux kernel and BusyBox initramfs with:
   - `CONFIG_EXT4_FS=y`, `CONFIG_SQUASHFS=y` (+ `ZSTD`/`XZ`/`LZ4`), `CONFIG_OVERLAY_FS=y`, `CONFIG_VIRTIO_BLK=y`, `CONFIG_VIRTIO_FS=y`, `CONFIG_VIRTIO_CONSOLE=y`, `CONFIG_RTC_CLASS=y`, `CONFIG_RTC_DRV_CMOS=y`, `CONFIG_RTC_HCTOSYS=y`
   - `mincshell.sh` support for `minc.fs=virtiofs`, `minc.fs=blk`, and `minc.fs=9p`
   - `/usr/libexec/ermine-agent` launched on `virtio-serial` (`name=minc.agent`) for pre-checkpoint `sync` and post-restore `hwclock -s`.
3. **Container eligibility**:
   - Launched with `--qemu` and background mode (`-B` / `--background`)
   - Backed by a persistent container directory (`-r <image>` via `marten`, or `-k` / `-t <dir>`)
   - In `MINC_QEMU_FS=blk` mode, an explicit rootfs image (`-r <image|dir>`) is required so read-only lower layers can be packaged as SquashFS disks.

> **Tip (`--mem-limit` & `--cpus`)**: `--mem-limit 256M` directly sizes QEMU's `-m 256M` guest RAM (minimum `128M`, default `2G`) without requiring host Cgroup v2 delegation. Smaller RAM values reduce checkpoint image size and migration transfer time.

---

### 2.2 Example 1: Basic Rootless Checkpoint & Restore (`virtiofs` mode)

```sh
# 1. Pull or import a base image
marten pull alpine

# 2. Launch a background rootless QEMU container (default MINC_QEMU_FS=auto -> virtiofs)
minc --qemu -r alpine -B --name qapp --mem-limit 256M --cpus 1 sh -c '
  echo "STATE_OK" > /var/data.txt
  exec 3</var/data.txt
  i=0
  while true; do
    i=$((i + 1))
    echo "TICK=$i FD3=$(cat /proc/self/fd/3)"
    sleep 1
  done
'

# 3. Verify live output
sleep 3
marten logs qapp
# TICK=1 FD3=STATE_OK
# TICK=2 FD3=STATE_OK

# 4. Take a live named snapshot while qapp keeps running
marten checkpoint --leave-running qapp snap1
# Checkpointed qapp (snap1, backend=qemu)

# 5. Stop-checkpoint (default sparse mapped-ram format)
marten checkpoint qapp
# Checkpointed qapp (default, backend=qemu)

# 6. Inspect container status and checkpoint metadata
marten lc -v
# ID            PID   STATUS        NAME  IMAGE   IPV4  PORTS  CKPTS
# e41481bf37d0  -     CHECKPOINTED  qapp  alpine  -     -      2

marten inspect --json qapp | jq '{name, status, checkpoints}'
# {
#   "name": "qapp",
#   "status": "CHECKPOINTED",
#   "checkpoints": [
#     { "name": "default", "backend": "qemu", "mode": "stopped", ... },
#     { "name": "snap1",   "backend": "qemu", "mode": "running", ... }
#   ]
# }

# 7. Restore (no sudo, no CRIU; ermine-agent resyncs guest CLOCK_REALTIME via hwclock -s)
marten restore qapp
# Restored qapp (default, backend=qemu) pid=...

sleep 3
marten logs qapp
# TICK=1 FD3=STATE_OK
# TICK=2 FD3=STATE_OK
# TICK=3 FD3=STATE_OK
# TICK=4 FD3=STATE_OK
```

To store smaller compressed snapshots instead of sparse `mapped-ram` (`vmstate.bin`), set `MINC_QEMU_CKPT_FORMAT=zstd`:

```sh
MINC_QEMU_CKPT_FORMAT=zstd marten checkpoint qapp compact1
```

---

### 2.3 Example 2: Unlinked Open FDs, CoW Snapshots, Rollback & Branch Clones (`MINC_QEMU_FS=blk`)

In `blk` mode, the container rootfs lives completely inside guest-mounted VirtIO block devices (SquashFS lowers + ext4-in-qcow2 upper). This preserves unlinked-but-open files across C/R, supports zero-copy live CoW snapshots via `blockdev-snapshot-sync`, and lets you spawn multiple concurrent branch clones from the same snapshot:

```sh
# 1. Start in blk mode with an unlinked open FD and mutable state file
MINC_QEMU_FS=blk minc --qemu -r alpine -B --name blkapp --mem-limit 256M --cpus 1 sh -c '
  echo "V1" > /var/state.txt
  echo "UNLINKED_OK" > /var/unl.txt
  exec 4</var/unl.txt
  rm -f /var/unl.txt
  i=0
  while true; do
    i=$((i + 1))
    [ "$i" -eq 6 ] && echo "V2" > /var/state.txt
    echo "TICK=$i STATE=$(cat /var/state.txt) UNL=$(cat /proc/self/fd/4)"
    sleep 1
  done
'

# 2. Wait until TICK=2 (STATE=V1), then take an instant live CoW snapshot
#    AND export it as a standalone archive while blkapp keeps running
sleep 3
marten checkpoint --leave-running \
  --export /tmp/blkapp-v1.tar.gz --standalone \
  blkapp v1

# 3. Let blkapp advance past TICK=6 so its live state mutates to V2
sleep 5
marten logs blkapp | tail -n 2
# TICK=7 STATE=V2 UNL=UNLINKED_OK

# 4. Spin up an independent branch clone concurrently from the v1 archive!
#    blkclone starts at V1 with FD 4 (UNLINKED_OK) intact while blkapp keeps running at V2.
marten restore --import /tmp/blkapp-v1.tar.gz --name blkclone
sleep 2
marten logs blkclone | tail -n 2
# TICK=4 STATE=V1 UNL=UNLINKED_OK

# 5. Clean up clone, and optionally roll back the original blkapp to v1
marten kill blkclone
marten kill blkapp
marten restore blkapp v1
```

---

### 2.4 Example 3: Stateful TCP Service with Port Rebinding (`-p`) & Cold SSH Migration

Rootless QEMU uses SLIRP user-mode networking (`-netdev user,hostfwd=...`) with host port bindings controlled outside the VM, so you can rebind host ports on restore or cold migration:

```sh
# 1. Start a stateful TCP counter listening inside QEMU on port 8080 (host port 18080)
MINC_QEMU_FS=blk minc --qemu -r alpine -B --name websrv --mem-limit 256M --cpus 1 \
  -p 18080:8080 sh -c '
  n=0
  while true; do
    n=$((n + 1))
    printf "HTTP/1.0 200 OK\r\n\r\nREQ=%d\n" "$n" | nc -l -p 8080 > /dev/null 2>&1
  done
'

# 2. Send request #1 on port 18080
nc 127.0.0.1 18080
# HTTP/1.0 200 OK
# REQ=1

# 3. Checkpoint and restore onto a NEW host port 18081
marten checkpoint websrv
marten restore -p 18081:8080 websrv
nc 127.0.0.1 18081
# HTTP/1.0 200 OK
# REQ=2

# 4. Or cold-migrate directly to another host over rootless SSH (no --remote-sudo)
marten migrate --cold -p 18082:8080 \
  --remote-marten ~/.local/bin/marten \
  websrv user@host-b
```

---

### 2.5 Example 4: Rootless Live Pre-Copy Migration (`marten migrate --live`)

In `MINC_QEMU_FS=blk` mode, `marten migrate --live` performs **true zero-CRIU, zero-root Live Pre-Copy Migration** (live NBD `drive-mirror` + KVM dirty-page Pre-Copy RAM transfer) over a **single SSH connection** (`ssh -L` Unix socket forwarding), achieving ~10 ms downtime on a LAN/loopback link:

```sh
# 1. Launch a stateful server in blk mode.
#    If migrating between hosts with DIFFERENT CPU models, pin a portable CPU baseline
#    such as MINC_QEMU_CPU=x86_64-v2 at launch time.
MINC_QEMU_FS=blk MINC_QEMU_CPU=x86_64-v2 \
  minc --qemu -r alpine -B --name liveweb --mem-limit 256M --cpus 1 \
  -p 18080:8080 sh -c '
  echo "UNLINKED_LIVE" > /var/secret.tmp
  exec 4</var/secret.tmp
  rm -f /var/secret.tmp
  (while true; do
    printf "HTTP/1.0 200 OK\r\n\r\nLIVE_OK:%s\n" "$(cat /proc/self/fd/4)" \
      | nc -l -p 8080 > /dev/null 2>&1
  done) &
  i=0
  while true; do
    i=$((i + 1))
    echo "TICK=$i" >> /var/activity.log
    sleep 1
  done
'

# 2. Run preflight compatibility check (verifies arch, QEMU/QMP, kernel SHA-256, layers)
marten migrate --check \
  --remote-marten ~/.local/bin/marten \
  liveweb user@host-b
# Migration preflight OK:
#   source: liveweb (<uuid>, backend=qemu, arch=x86_64)
#   dest:   user@host-b (uid=1000, arch=x86_64, kernel=..., backend=qemu, mincs_dir=/home/user/.local/share/mincs)
#   mode:   live, sync=rsync, missing_layers=0

# 3. Live-migrate to host-b while rebinding host port 18080 -> 18081!
#    Source VM stays running throughout disk mirror & RAM pre-copy; if anything fails
#    before final switchover, the source container continues running untouched.
marten migrate --live -p 18081:8080 \
  --remote-marten ~/.local/bin/marten \
  liveweb user@host-b
# Migrated liveweb -> user@host-b:<dst-uuid> (mode=live, backend=qemu, total=818ms, downtime=11ms)

# 4. Verify service on host-b immediately answers with the preserved unlinked FD!
ssh user@host-b 'nc -w 2 127.0.0.1 18081'
# HTTP/1.0 200 OK
# LIVE_OK:UNLINKED_LIVE
```

> **Note (`--live` vs `virtiofs`)**: If you run `marten migrate --live` (or `marten migrate` without `--cold`) on a container started in `virtiofs` mode, MINCS prints a notice and automatically falls back to `--cold` migration, because `virtiofsd` cannot live-mirror host directories over NBD.

---

### 2.6 Example 5: Cross-Architecture QEMU Checkpoint & Restore

Because QEMU snapshots guest CPU and device state in software regardless of host ISA, you can checkpoint and restore foreign-architecture containers (e.g., `arm64` on an `x86_64` host) using the exact same commands:

```sh
# 1. Build the target Ermine kernel + pull an arm64 image
./ermine-breeder --arch arm64
marten pull --arch arm64 --name alpine-arm64 alpine

# 2. Run and checkpoint/restore rootless arm64 container on x86_64
MINC_QEMU_FS=blk minc --qemu --arch arm64 -r alpine-arm64 -B --name armapp --mem-limit 256M \
  sh -c 'i=0; while true; do i=$((i + 1)); echo "$(uname -m) TICK=$i"; sleep 1; done'

marten checkpoint armapp
marten restore armapp
```

---

## 3. Architecture & Internal Mechanics

### 3.1 Runtime Layout & Short Socket Directory (`vm.sockdir`)

QEMU relies on Unix domain sockets for QMP control, `virtiofsd`, `ermine-agent`, and live migration. Because `$MINC_TMPDIR` under `~/.local/share/mincs/containers/<64-char-uuid>/` can easily exceed Linux's `SUN_LEN` (108-byte) socket path limit, `libexec/minc-moult` creates a short runtime directory (`0700`):

```text
${XDG_RUNTIME_DIR:-/tmp}/mincs-vm-XXXXXX/   (path recorded in $CDIR/vm.sockdir)
├── qmp.sock          # QEMU Machine Protocol (QMP) control socket
├── vfs.sock          # virtiofsd vhost-user socket (virtiofs mode only)
├── agent.sock        # virtio-serial socket for guest ermine-agent
├── mig.sock          # Incoming live RAM migration socket (dest VM during --live)
└── nbd.sock          # Destination NBD block-export socket (dest VM during --live)
```

At startup, `minc-moult` also writes `$CDIR/vm.meta` capturing the exact VM hardware contract required for deterministic restore:
- `vm_backend=qemu`, `vm_arch`, `vm_qemu_arch`, `vm_mem`, `vm_smp`
- `vm_machine`: resolved via QMP `qom-get /machine type` (stripping `-machine`, e.g., `pc-q35-10.2`) so a later QEMU upgrade does not silently change the default machine alias (`q35`) and break vmstate deserialization
- `vm_cpu` (e.g., `host` or `MINC_QEMU_CPU`), `vm_fs_mode` (`virtiofs` / `blk` / `9p`), `vm_agent=1`
- `vmlinuz_sha256` and `initramfs_sha256`

In `-B` background mode, QEMU connects its serial console via `-chardev file,id=ser0,path=$CDIR/log,append=on` so restored and migrated containers append cleanly to `$CDIR/log` without truncating pre-checkpoint logs.

---

### 3.2 Pure-POSIX QMP Client (`libexec/minc-qmp`)

`libexec/minc-qmp` is a standalone, daemonless POSIX shell client for QEMU Machine Protocol (QMP):

- **Transport**: Uses `socat` over a **dual-FIFO non-blocking loop** (sending `qmp_capabilities` then the requested JSON command, ignoring asynchronous QMP `{"event":...}` lines, and returning the instant `{"return":...}` or `{"error":...}` arrives — zero fixed `sleep` latency). Automatically falls back to `python3` if `socat` is unavailable.
- **JSON extraction**: Uses `jq` when available with pure-POSIX `sed` fallbacks.
- **Subcommands**:
  - `status`, `machine`, `stop`, `cont`, `quit`, `call <json>`
  - `migrate-save <uri> [--mapped-ram] [--bandwidth N]` & `migrate-incoming <uri> [--mapped-ram]`
  - `migrate-live <uri> [--downtime-ms N] [--bandwidth N]` (explicitly clears `mapped-ram` so a prior `--leave-running` file snapshot never blocks a subsequent `unix:` live migration)
  - `wait-migrate [timeout_s]`
  - `snapshot-blk <dev> <file> [fmt]` (`blockdev-snapshot-sync`)
  - `block-job-wait <dev> [timeout_s]` (polls `query-block-jobs` until `ready: true`)
  - `agent <ping|sync|hwclock|poweroff> [timeout_s]` (talks to `agent.sock`)

---

### 3.3 Storage Backends (`virtiofs` vs `blk`)

```mermaid
flowchart TB
  subgraph VFS["Mode 1: virtiofs (MINC_QEMU_FS=auto|virtiofs)"]
    HOV["Host OverlayFS<br/>lowerdir: image layers<br/>upperdir: $CDIR/storage"]
    VFSD["virtiofsd --sandbox=none<br/>--migration-mode=find-paths"]
    G1["Guest Ermine<br/>mount -t virtiofs minc /mnt<br/>minc -r /mnt/root -D"]
    HOV --> VFSD --> G1
  end

  subgraph BLK["Mode 2: blk (MINC_QEMU_FS=blk)"]
    SFS["Cached rootless SquashFS layers<br/>$IMAGE/layer.sfs -> /dev/vdb.. (ro)"]
    QCOW["Sparse ext4-in-qcow2 upper<br/>$CDIR/storage.qcow2 -> /dev/vda (rw0)"]
    G2["Guest Ermine mount_blk()<br/>in-guest OverlayFS:<br/>lowerdir=/mnt/lowers/*<br/>upperdir=/mnt/rw/upper"]
    SFS --> G2
    QCOW --> G2
  end
```

1. **`virtiofs` mode**:
   - `minc-moult` probes `virtiofsd --help` for `--migration-mode` and launches `virtiofsd --sandbox=none --migration-mode=find-paths` with `memory-backend-memfd,share=on`.
   - On checkpoint, `virtiofsd` serializes open file paths into QEMU's migration stream. On restore, the destination `virtiofsd` re-opens those paths.
   - Because `find-paths` re-opens files by path, unlinked-but-open files on the container rootfs return `-EIO` after restore.

2. **`blk` mode (`MINC_QEMU_FS=blk`)**:
   - **Read-only lower layers (`prepare_qemu_blk_lowers`)**: Each image layer in `$MINC_BASEDIR` is packed once (completely rootless) via `mksquashfs` into `<image_dir>/layer.sfs` (cached for reuse across all containers using that image) and attached read-only as `/dev/vdb`, `/dev/vdc`, ... (`virtio-blk`).
   - **Read-write upper disk (`prepare_qemu_blk_rw`)**: A sparse `ext4` image (default `MINC_QEMU_DISK_SIZE=1G`, occupying only a few MiB on disk) containing `/upper`, `/work`, and `/run.sh` is populated rootlessly with `mke2fs -t ext4 -d` and converted to `qcow2` (`$CDIR/storage.qcow2`), attached as `-drive id=rw0,node-name=rw0-node,file=...,format=qcow2`.
   - **In-guest OverlayFS (`mount_blk()` in Ermine `mincshell.sh`)**: Mounts `/dev/vda` (`ext4`) at `/mnt/rw` and each `/dev/vd[b-z]` (`squashfs`) at `/mnt/lowers/<i>`, then mounts a native guest kernel OverlayFS at `/mnt/root` and runs `minc -r /mnt/root -D` inside the VM.
   - **CoW Snapshots & Non-Destructive Restore**:
     - On `--leave-running` checkpoint: while the VM is paused after RAM dump, `minc-porter` calls QMP `blockdev-snapshot-sync` (`snapshot-blk rw0 storage.snap-<name>-<pid>.qcow2`), immediately resumes the VM on the new delta disk, and then flattens the frozen backing disk into `checkpoints/<NAME>/qemu/disk.qcow2` asynchronously with `qemu-img convert`.
     - On `marten restore`: `minc-porter` creates a fresh CoW overlay (`qemu-img create -f qcow2 -F qcow2 -b <ckpt>/qemu/disk.qcow2 $CDIR/storage.restore-<pid>.qcow2`), leaving the checkpoint disk strictly immutable so the same snapshot can be rolled back or branch-cloned any number of times.

---

### 3.4 Guest Clock & Filesystem Sync Agent (`ermine-agent`)

Inside the Ermine initramfs, `mincinit` launches `/usr/libexec/ermine-agent` attached to `/dev/virtio-ports/minc.agent` (`virtio-serial-pci` + `virtserialport,name=minc.agent`):

- Opens the port **once** in read-write mode (`exec 3<>"$_port"`) to satisfy Linux `virtio_console`'s single-open (`-EBUSY`) rule, and reads line-delimited commands (`ping`, `sync`, `hwclock`, `poweroff`).
- **Pre-checkpoint**: `minc-porter` calls `minc-qmp agent sync` before QMP `stop` to flush guest dirty page cache cleanly to `rw0` / `virtiofs`.
- **Post-restore / Post-live-migration**: QEMU runs with `-rtc base=utc,clock=host`, so the virtual RTC always reflects host wall-clock time. Immediately after `cont`, `minc-moult` / `minc-porter` calls `minc-qmp agent hwclock` (`hwclock -s -u`), instantaneously resynchronizing the guest's `CLOCK_REALTIME` across arbitrary hibernation durations.

---

### 3.5 Cold Checkpoint / Restore & Directory Layout

A QEMU checkpoint stored under `$CDIR/checkpoints/<NAME>/` has the following structure:

```text
$CDIR/checkpoints/<NAME>/
├── meta                # Key=value metadata (backend=qemu, vm_machine, vm_fs_mode, vm_format, sha256, ...)
├── log                 # Point-in-time snapshot of $CDIR/log
├── storage/            # OverlayFS upperdir snapshot (virtiofs mode when --leave-running or named)
└── qemu/
    ├── vmstate.bin     # Guest RAM + device state (mapped-ram sparse file, default)
    │                   #   or vmstate.zst (when MINC_QEMU_CKPT_FORMAT=zstd)
    └── disk.qcow2      # Self-contained flattened rw0 disk image (blk mode only)
```

**Checkpoint flow (`marten checkpoint`)**:
1. `minc-qmp agent sync` (best-effort guest page-cache flush).
2. `minc-qmp stop` (freeze vCPUs).
3. `minc-qmp migrate-save`:
   - `mapped-ram` (default): `file:<ckpt>/qemu/vmstate.bin` with `mapped-ram=true` (writes sparse RAM pages directly at guest-physical offsets — fastest save/load, minimal disk allocation with `tar -S`).
   - `zstd`: `exec:zstd -q -1 -T0 -o <ckpt>/qemu/vmstate.zst` (compact single-file stream).
4. Snapshot storage (`blockdev-snapshot-sync` in `blk` mode; `cp -a` of `storage/` in `virtiofs` mode) and `$CDIR/log`.
5. If `--leave-running`: `minc-qmp cont` (and flatten frozen disk into `disk.qcow2` in `blk` mode); otherwise `minc-qmp quit`.

**Restore flow (`marten restore`)**:
1. Validate architecture, `vmlinuz`/`initramfs` SHA-256, and prepare storage (CoW `qemu-img create -b` overlay in `blk` mode, or `storage/` restore in `virtiofs` mode).
2. Launch `minc-exec` → `minc-moult` with `MINC_QEMU_RESTORE=<ckpt_dir>` (boots QEMU with `-M <saved_vm_machine> -incoming defer` and `-S`).
3. Wait for `qmp.sock`, issue `minc-qmp migrate-incoming` (`file:... --mapped-ram` or `exec:zstd -d -c ...`), call `minc-qmp cont`, call `minc-qmp agent hwclock`, and signal `$CDIR/qemu-restore.ok`.

---

### 3.6 Rootless Live Pre-Copy Migration (`marten migrate --live`)

```mermaid
sequenceDiagram
  autonumber
  participant Src as Source Host (minc-porter)
  participant SQ as Source QEMU (running)
  participant SSH as Single SSH Tunnel (ControlMaster + ssh -L)
  participant Dst as Dest Host (marten _migrate)
  participant DQ as Dest QEMU (-incoming unix:auto)

  Src->>Dst: probe (arch, QEMU/QMP, vmlinuz/initramfs SHA-256)
  Src->>Dst: has-layers / recv-layer (sync missing base image layers only)
  Src->>Dst: init + recv-subdir container-meta (settings, vm.meta, run.sh, log)
  Src->>Dst: qemu-live-start <uuid> <disk_vsize> [-p H:C]
  Dst->>DQ: Launch QEMU with fresh sparse qcow2 + -incoming unix:<mig.sock>
  DQ-->>Dst: QMP nbd-server-start (unix:<nbd.sock>) + block-export-add (rw0-node)
  Dst-->>Src: Return dst_mig_sock & dst_nbd_sock paths
  Src->>SSH: Open ssh -N -L fwd-mig:dst_mig_sock -L fwd-nbd:dst_nbd_sock
  Src->>SQ: QMP drive-mirror (rw0 -> nbd+unix:///rw0?socket=fwd-nbd, sync=full)
  Note over SQ,DQ: Source VM keeps running while full disk + live writes mirror to Dest
  SQ-->>Src: query-block-jobs -> ready: true
  Src->>SQ: QMP migrate-live (unix:fwd-mig, downtime-limit=50ms, mapped-ram=false)
  Note over SQ,DQ: KVM dirty-page Pre-Copy iterations while VM stays running
  Note over SQ,DQ: Brief ~10 ms switchover pause -> final dirty pages + vCPU/device state
  SQ-->>Src: query-migrate -> status: completed (downtime ~11ms)
  Src->>SQ: QMP quit (source VM was in postmigrate state)
  Src->>Dst: qemu-live-finish <uuid>
  Dst->>DQ: block-export-del + nbd-server-stop + cont + ermine-agent hwclock
  DQ-->>Dst: Container live on Dest with new port bindings!
```

**Fault tolerance**: If `drive-mirror` or `migrate-live` fails at any point before final switchover, `minc-porter` cancels the block job (`block-job-cancel`), aborts and cleans up the destination (`marten _migrate abort`), and leaves the source container **running without interruption**.

---

### 3.7 Rootless QEMU SLIRP Networking & Port Rebinding

In rootless mode, non-UML QEMU uses QEMU's built-in SLIRP stack (`-netdev user,id=net0[,hostfwd=...]`) directly in the host network namespace:
- `libexec/minc-exec` skips outer `unshare -n` + `pasta` for rootless `--qemu` (avoiding double NAT and letting QEMU bind `-p HOST:CONT` ports directly on the host).
- `libexec/minc-moult` passes `ip=10.0.2.15::10.0.2.2:255.255.255.0::eth0:off:10.0.2.3:` to the Ermine kernel so `eth0` is immediately configured with SLIRP's default gateway and DNS without DHCP delay.
- Because the guest IP (`10.0.2.15`) is invariant across restores and migrations while `hostfwd` bindings live on the host side, `-p NEW_HOST:CONT` works transparently on both `marten restore` and `marten migrate`.
- **Established external TCP connections**: Listening sockets survive restore and live migration seamlessly. Active external TCP connections traversing SLIRP user-mode NAT are reset across host switchover (clients reconnect cleanly to the destination port).

---

## 4. Environment Variables & CLI Reference

| Variable / Option | Default | Description |
| :--- | :--- | :--- |
| `MINC_QEMU_FS` | `auto` | Storage backend: `auto` (`virtiofs` if `virtiofsd` present, else `9p`), `virtiofs`, `blk` (SquashFS + sparse ext4 qcow2), or `9p` |
| `MINC_QEMU_CKPT_FORMAT` | `mapped-ram` | Checkpoint RAM format: `mapped-ram` (`vmstate.bin`, sparse, fastest) or `zstd` (`vmstate.zst`, compressed) |
| `MINC_QEMU_DISK_SIZE` | `1G` | Virtual size of the sparse `ext4`-in-`qcow2` upper disk in `blk` mode |
| `MINC_QEMU_CPU` | `host` (KVM) | Override QEMU `-cpu` model (e.g., `x86_64-v2`, `x86_64-v3`, `qemu64`) for live migration across heterogeneous CPUs |
| `--mem-limit SIZE` | `2G` | Guest VM RAM size (`-m`, minimum `128M`; e.g., `--mem-limit 256M`) |
| `--cpus N` | `1` | Guest vCPU count (`-smp N`) |
| `marten checkpoint` | — | `--leave-running`, `--export FILE\|-`, `--standalone`, `--list`, `--rm` |
| `marten restore` | — | `--import FILE\|-`, `--no-start`, `--name NAME`, `-p H:C[:proto]`, `-b HOST:CONT[:ro]` |
| `marten migrate` | — | `--live` (default; uses NBD+Pre-Copy on `blk`, cold fallback on `virtiofs`), `--cold`, `--check`, `--rollback`, `--remove-source`, `--name`, `-p`, `--remote-marten`, `--remote-mincs-dir`, `--ssh-port`, `--ssh-identity`, `--ssh-opt` |

---

## 5. Limitations & Troubleshooting

- **`virtiofsd` migration fails or refuses to start**: Ensure `virtiofsd >= 1.13` and `QEMU >= 10.0` (`virtiofsd --help | grep migration-mode`), or switch to `MINC_QEMU_FS=blk` which does not depend on `virtiofsd` at all.
- **Unlinked open file returns `I/O error` after restore in `virtiofs` mode**: Expected limitation of `virtiofsd --migration-mode=find-paths`. Use `MINC_QEMU_FS=blk` for workloads that keep unlinked files open on the container rootfs.
- **Live migration fails across hosts with different CPUs (`Unknown feature` / CPU mismatch)**: Start the source container with a common CPU baseline such as `MINC_QEMU_CPU=x86_64-v2` (or `qemu64`).
- **`Error: QEMU blk mode requires an image or rootdir (-r)`**: `MINC_QEMU_FS=blk` packs the lower rootfs into SquashFS images and cannot mount the live host `/` directly; always pass `-r <marten-image|dir>`.
- **`marten commit` in `blk` mode**: `marten commit` reads `$CDIR/storage/` (OverlayFS upperdir used by native / UML / `virtiofs` modes); in `blk` mode, upper changes live inside `storage.qcow2` rather than `$CDIR/storage/`.
- **Slow VM boot / migration without KVM**: Check `ls -l /dev/kvm`. Adding your user to the `kvm` group enables KVM hardware acceleration (`~10 ms` live downtime vs slower TCG emulation).
