# Rootless, CRIU-less Checkpoint/Restore & Live Migration for MINCS via QEMU (`--qemu`)

> **Navigation**: [README](../README.md) | [Architecture](./DESIGN.md) | [Rootless UML C/R Guide](./rootless-um-snapshot.md) | [CRIU Migration Guide](./migration.md) | [日本語版](./ja/rootless-qemu-snapshot.md)

This guide explains how to checkpoint, snapshot, clone, export/import, and **live-migrate** stateful `--qemu` containers as an **unprivileged user without `sudo` and without `criu`**, using QEMU's built-in QMP migration engine, KVM dirty-page tracking, and Ermine micro-VMs.

---

## 1. Overview & Comparison with `--um` and CRIU

| Capability | CRIU (`minc`) | UML (`minc --um`) | QEMU (`minc --qemu`) |
| :--- | :---: | :---: | :---: |
| **Rootless (no `sudo`)** | No | Yes | **Yes** |
| **No CRIU required** | No | Yes | **Yes** |
| **Unmodified upstream kernel** | Yes | No (needs `topic/um-hibernation-*`) | **Yes** |
| **Live Pre-Copy Migration (`--live`)** | Yes (`CONFIG_MEM_SOFT_DIRTY`) | Cold only (Phase 1) | **Yes (`MINC_QEMU_FS=blk`, ~10 ms downtime)** |
| **Unlinked-but-open files on rootfs** | Yes | Yes (`hostfs` `.minc-orphan`) | **Yes (`MINC_QEMU_FS=blk`)** / No (`virtiofs`) |
| **Cross-architecture C/R** | No | No | **Yes (`--qemu --arch arm64`, etc.)** |
| **Snapshot size (idle 256M VM)** | Few MiB | ~3–4 MiB | ~20–48 MiB (`tar -S` / `zstd`) |

---

## 2. Prerequisites & Setup

1. **Host tools (all unprivileged)**:
   - `qemu-system-x86_64` (or target arch QEMU; `/dev/kvm` read/write recommended for KVM speed, TCG works as fallback)
   - `socat` (preferred, pure POSIX `libexec/minc-qmp` client) or `python3`, plus `jq`
   - For `virtiofs` mode (default): `virtiofsd >= 1.13` and `QEMU >= 10.0`
   - For `blk` mode (`MINC_QEMU_FS=blk`, recommended for unlinked FDs, CoW snapshots, and live migration): `mksquashfs`, `mke2fs` (`e2fsprogs`), and `qemu-img`
   - Optional: `zstd` for compressed `MINC_QEMU_CKPT_FORMAT=zstd` snapshots
2. **Ermine QEMU image (`libexec/ermine/vmlinuz.x86_64` and `initramfs.x86_64`)**:
   ```sh
   ./ermine-breeder --arch x86_64
   ```
   `ermine-breeder` automatically enables `EXT4_FS`, `SQUASHFS`, `VIRTIO_BLK`, `VIRTIO_CONSOLE`, `VIRTIO_FS`, `RTC_HCTOSYS`, `minc.fs=blk`, and the lightweight `virtio-serial` guest agent (`ermine-agent`) for pre-checkpoint `sync` and post-restore `hwclock -s`.

---

## 3. Storage Modes (`MINC_QEMU_FS`)

| Mode | How it works | Pros | Caveats |
| :--- | :--- | :--- | :--- |
| **`auto` / `virtiofs`** (default) | Shares host OverlayFS via `virtiofsd --migration-mode=find-paths` | Zero conversion, full `-b` host bind-mount & `marten commit` compatibility | Unlinked-but-open files on container rootfs fail on restore (`-EIO`); live migration falls back to `--cold` |
| **`blk`** (`MINC_QEMU_FS=blk`) | Caches read-only `marten` image layers as rootless SquashFS (`/dev/vdb..`) + sparse `ext4`-inside-`qcow2` upper (`/dev/vda`) + in-guest OverlayFS | **100% C/R safe** (unlinked open FDs, POSIX locks, all QEMU versions), instant CoW `blockdev-snapshot-sync` snapshots, concurrent branch clones, and **true Live Pre-Copy Migration (~10 ms downtime)** | Requires an explicit image (`-r <image\|dir>`) and `mksquashfs` + `mke2fs` + `qemu-img` |
| **`9p`** | Legacy VirtIO 9p | Fallback when `virtiofsd` absent | Blocked by QEMU from VM migration |

---

## 4. Practical Examples

### 4.1 Basic Rootless Checkpoint & Restore (`virtiofs` mode)

```sh
marten pull alpine

# Start a background rootless QEMU container
minc --qemu -r alpine -B --name qapp --mem-limit 256M --cpus 1 sh -c '
  i=0
  while true; do
    i=$((i + 1))
    echo "TICK=$i"
    sleep 1
  done
'

# Live snapshot while running (QMP stop -> migrate -> cont)
marten checkpoint --leave-running qapp snap1

# Stop checkpoint and inspect metadata
marten checkpoint qapp
marten lc -v
marten inspect --json qapp | jq '{name, status, checkpoints}'

# Restore (no sudo, no CRIU; ermine-agent resyncs CLOCK_REALTIME via hwclock -s)
marten restore qapp
marten logs qapp
```

### 4.2 Unlinked Open FDs, CoW Rollback & Branch Cloning (`MINC_QEMU_FS=blk`)

```sh
# Launch in virtio-blk mode (cached SquashFS lower + sparse ext4 qcow2 upper)
MINC_QEMU_FS=blk minc --qemu -r alpine -B --name blkapp --mem-limit 256M --cpus 1 sh -c '
  echo "V1" > /var/state.txt
  echo "UNLINKED_OK" > /tmp_unl
  exec 4</tmp_unl
  rm -f /tmp_unl
  i=0
  while true; do
    i=$((i + 1))
    [ "$i" -eq 5 ] && echo "V2" > /var/state.txt
    echo "TICK=$i STATE=$(cat /var/state.txt) UNL=$(cat /proc/self/fd/4)"
    sleep 1
  done
'

# Instant CoW snapshot via QMP blockdev-snapshot-sync + standalone export
marten checkpoint --leave-running --export /tmp/blkapp-v1.tar.gz --standalone blkapp v1

# Spin up an independent branch clone concurrently while blkapp keeps running
marten restore --import /tmp/blkapp-v1.tar.gz --name blkclone

# Or roll back the original container to v1
marten kill blkapp
marten restore blkapp v1
```

### 4.3 Rootless Live Pre-Copy Migration with Port Rebinding (`marten migrate --live`)

In `MINC_QEMU_FS=blk` mode, `marten migrate --live` runs QEMU's built-in NBD `drive-mirror` followed by KVM dirty-page Pre-Copy RAM migration over a **single SSH connection** (`ssh -L` Unix socket forwarding) — with **no `--remote-sudo` and no CRIU**:

```sh
# Launch a stateful web service on host port 18080
MINC_QEMU_FS=blk minc --qemu -r alpine -B --name web --mem-limit 256M --cpus 1 -p 18080:8080 \
  sh -c 'while true; do printf "HTTP/1.0 200 OK\r\n\r\nhello\n" | nc -l -p 8080; done'

# Live-migrate to another host (or another user account) and rebind to port 18081
# Set MINC_QEMU_CPU=x86_64-v2 at launch if migrating across different CPU models.
marten migrate --live -p 18081:8080 web user@host-b
# Migrated web -> user@host-b:<uuid> (mode=live, backend=qemu, total=818ms, downtime=11ms)
```

---

## 5. Architecture Notes & Tuning Variables

- **Runtime sockets**: Stored in a short directory `${XDG_RUNTIME_DIR:-/tmp}/mincs-vm-XXXXXX/` (recorded in `$CDIR/vm.sockdir`) so long 64-character `marten` UUID paths never exceed `UNIX_PATH_MAX` (108 bytes).
- **QMP client (`libexec/minc-qmp`)**: Pure POSIX `#!/bin/sh` using `socat` dual-FIFO handshake (`python3` fallback) and `jq` (`sed` fallback) with zero fixed sleeps.
- **Guest agent (`ermine-agent`)**: Runs over `virtio-serial` (`name=minc.agent`), handling `ping`, `sync` (before checkpoint), `hwclock` (after restore/live-migration), and `poweroff`.
- **Environment variables**:
  - `MINC_QEMU_FS=auto|virtiofs|blk|9p`: Select QEMU storage backend.
  - `MINC_QEMU_CKPT_FORMAT=mapped-ram|zstd`: Choose sparse `mapped-ram` (`vmstate.bin`, default, fastest) or `zstd` (`vmstate.zst`, smallest).
  - `MINC_QEMU_DISK_SIZE=1G`: Virtual size of the sparse ext4-in-qcow2 upper disk in `blk` mode.
  - `MINC_QEMU_CPU=x86_64-v2`: Override `-cpu host` with a portable baseline CPU model for cross-host live migration across heterogeneous CPUs.
