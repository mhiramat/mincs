# Rootless, CRIU-less Checkpoint/Restore for MINCS via User-Mode Linux (`--um`)

> **Navigation**: [README](../README.md) | [Architecture](./DESIGN.md) | [Frontend CLIs](./frontends.md) | [Backend Modules](./backends.md) | [CRIU Migration Guide](./migration.md) | [日本語版](./ja/rootless-um-snapshot.md)

This document covers both the **hands-on user guide (with runnable examples)** and the **kernel & MINCS architecture** for **rootless, CRIU-less container checkpoint, restore, snapshot, and cold migration** using MINCS's enhanced **User-Mode Linux (`--um`)** backend (`vmlinuz.um`).

---

## 1. Quick Start & Practical Usage Guide

With a checkpoint-enabled `vmlinuz.um` kernel (`CONFIG_UML_CHECKPOINT=y`), ordinary unprivileged users can checkpoint, snapshot, rollback, export/import, and cold-migrate stateful `--um` containers **without `sudo`, without `criu`, without `qemu`, and without `/dev/kvm`**.

### 1.1 Prerequisites & Setup

1. **Host architecture**: `x86_64` or `i386` (matching UML's native host ISA).
2. **Host tools (unprivileged)**:
   - Standard MINCS rootless dependencies (`util-linux`, `iproute2`, `tar`, `jq`)
   - `socat` (preferred, pure POSIX `libexec/minc-mconsole` backend) or `python3` / `uml_mconsole`
   - `pasta` (`passt` package) for rootless networking and `-p` port forwarding / port rebinding
   - `openssh-client` / `openssh-server` (and optionally `rsync`) for rootless SSH cold migration
3. **Checkpoint-enabled Ermine UML kernel (`libexec/ermine/vmlinuz.um` and `initramfs.um`)**:
   - Build from the [`topic/um-unified`](https://github.com/mhiramat/linux/tree/topic/um-unified) Linux kernel branch, which includes all UML fixes, UP + SMP hibernation checkpoint/restore, monotonic high-resolution `sched_clock()`, and `nosetsid` (`SIGWINCH`) patches (`ermine-breeder --arch um` automatically enables `CONFIG_SMP=y`, `CONFIG_NR_CPUS=min(nproc, 8)`, `CONFIG_HOTPLUG_CPU=y`, `CONFIG_SWAP=y`, `CONFIG_HIBERNATION=y`, `CONFIG_HIBERNATION_COMP_LZ4=y`, and `CONFIG_UML_CHECKPOINT=y`).
   - Create an `ermine.config` in the MINCS repository root (or pass a separate file via `--config <file>`):
     ```sh
     # ermine.config - Build Ermine UML kernel with rootless C/R (UP + SMP)
     # Ref: https://github.com/mhiramat/linux/tree/topic/um-unified
     LINUX_URL="https://github.com/mhiramat/linux.git"
     LINUX_BRANCH="topic/um-unified"
     ```
     *(If you already have a local checkout of that branch, you can instead set `LINUX_URL="file:/path/to/linux"`.)*
   - Run `ermine-breeder --arch um` to build `libexec/ermine/vmlinuz.um` and `libexec/ermine/initramfs.um`:
     ```sh
     # If work/linux already exists from a previous kernel tree, remove it first:
     # rm -rf work/linux
     ./ermine-breeder --arch um
     # Or with an explicit config file instead of ./ermine.config:
     # ./ermine-breeder --arch um --config ermine-um-ckpt.config
     ```
   - Verify that your installed `vmlinuz.um` has checkpoint (and optional SMP) support enabled:
     ```sh
     ./libexec/ermine/vmlinuz.um --showconfig | grep -E '^CONFIG_(SMP|NR_CPUS|HOTPLUG_CPU|HIBERNATION|UML_CHECKPOINT)='
     # Expected output:
     # CONFIG_SMP=y
     # CONFIG_NR_CPUS=8
     # CONFIG_HOTPLUG_CPU=y
     # CONFIG_HIBERNATION=y
     # CONFIG_UML_CHECKPOINT=y
     ```
4. **Container eligibility**:
   - Started with `--um` and background mode (`-B` / `--background`)
   - Backed by a persistent container directory (`marten` image `-r <image>`, or explicit `-k` / `-t <dir>`)
   - Default `--cpus 1` uses safe `ptrace` isolation; pass `--cpus N` (`N >= 2`) for SMP mode (automatically enables UML `seccomp=auto` — note that UML's seccomp mode is intended for trusted workloads as host `physmem` isolation is weaker than `ptrace`).

> **Tip (`--mem-limit`)**: In rootless `--um` mode, `--mem-limit 128M` (or `256M`) sizes UML's guest RAM (`mem=128M`) directly without requiring delegated host Cgroup v2 permissions. Smaller RAM sizes make checkpoint/restore even faster while keeping memory footprint minimal.

---

### 1.2 Example 1: Basic Checkpoint & Restore (Memory State + Unlinked Open FDs)

This example runs a rootless `--um` container holding an in-memory counter, a regular open file, and an **unlinked-but-open file** on `hostfs` OverlayFS, checkpoints it to disk (stopping the VM), and restores it cleanly:

```sh
# 1. Pull or import a base image (if you don't have one yet)
marten pull alpine

# 2. Launch a background rootless UML container with stateful memory & open FDs
minc --um -r alpine -B --name counter --mem-limit 128M sh -c '
  echo "REGULAR_OK" > /tmp/reg.txt
  echo "UNLINKED_OK" > /tmp/unl.txt
  exec 3</tmp/reg.txt
  exec 4</tmp/unl.txt
  rm -f /tmp/unl.txt
  i=0
  while true; do
    i=$((i + 1))
    echo "TICK=$i REG=$(cat /proc/self/fd/3) UNL=$(cat /proc/self/fd/4)"
    sleep 1
  done
'

# 3. Wait a few seconds and inspect logs
sleep 3
marten logs counter
# TICK=1 REG=REGULAR_OK UNL=UNLINKED_OK
# TICK=2 REG=REGULAR_OK UNL=UNLINKED_OK

# 4. Checkpoint the container (stops the UML VM and writes LZ4 snapshot)
marten checkpoint counter
# Checkpointed counter (default, backend=uml)

# 5. Verify CHECKPOINTED status and backend metadata
marten lc -v
# ID            PID   STATUS        NAME     IMAGE   IPV4  PORTS  CKPTS
# a1b2c3d4e5f6  -     CHECKPOINTED  counter  alpine  -     -      1

marten inspect --json counter | jq '{name, status, checkpoints}'
# {
#   "name": "counter",
#   "status": "CHECKPOINTED",
#   "checkpoints": [
#     { "name": "default", "backend": "uml", "mode": "stopped", ... }
#   ]
# }

# 6. Restore the container (no sudo, no CRIU!)
marten restore counter
# Restored counter (default, backend=uml) pid=...

# 7. Confirm the counter and BOTH open FDs resumed seamlessly
sleep 3
marten logs counter
# TICK=1 REG=REGULAR_OK UNL=UNLINKED_OK
# TICK=2 REG=REGULAR_OK UNL=UNLINKED_OK
# TICK=3 REG=REGULAR_OK UNL=UNLINKED_OK
# TICK=4 REG=REGULAR_OK UNL=UNLINKED_OK
```

---

### 1.3 Example 2: Live Snapshot (`--leave-running`) & Time-Travel Rollback

Use `--leave-running` with a named checkpoint to capture a consistent point-in-time snapshot (memory + `storage/` upperdir copy) while the container keeps running, and optionally roll back to that earlier state later:

```sh
# Take a named snapshot while 'counter' continues running
marten checkpoint --leave-running counter snap1
# Checkpointed counter (snap1, backend=uml)

# List all checkpoints for this container
marten checkpoint --list counter
# NAME     BACKEND  CREATED               MODE     FS_SNAPSHOT  PRE_DUMPS
# default  uml      2026-12-22T14:00:00Z  stopped  no           0
# snap1    uml      2026-12-22T14:01:05Z  running  yes          0

# Let the container advance further, then stop and roll back to 'snap1'
sleep 5
marten stop counter
marten restore counter snap1

# Remove an unneeded named snapshot
marten checkpoint --rm counter snap1
```

---

### 1.4 Example 3: Stateful Network Server with Port Rebinding (`-p`) & Bind Relocation (`-b`)

Rootless `--um` uses `pasta` on the outside and UML's `vec0` (`10.0.2.100/24`) on the inside. Because host port mappings live outside the VM in `pasta`, you can checkpoint a listening TCP server and restore it onto a **different host port (`-p`)** and **different host bind directory (`-b`)** while keeping its in-memory state intact:

```sh
mkdir -p ./bind-v1 ./bind-v2 ./srv-cont
echo "CONFIG_V1" > ./bind-v1/conf.txt
echo "CONFIG_V2" > ./bind-v2/conf.txt

# 1. Start a stateful Python TCP server inside rootless UML on host port 18080
minc --um -t ./srv-cont -B --name web --mem-limit 160M \
  -p 18080:8080 -b ./bind-v1:/mnt/conf:ro \
  python3 -u -c '
import socket
s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("0.0.0.0", 8080))
s.listen(5)
print("READY", flush=True)
n = 0
while True:
    c, _ = s.accept()
    n += 1
    cfg = open("/mnt/conf/conf.txt").read().strip()
    c.sendall((f"REQ={n} CFG={cfg}" + chr(10)).encode())
    c.close()
'

# 2. Send request #1 on port 18080
nc 127.0.0.1 18080
# REQ=1 CFG=CONFIG_V1

# 3. Take a live snapshot (snap1), then send request #2
marten checkpoint --leave-running ./srv-cont snap1
nc 127.0.0.1 18080
# REQ=2 CFG=CONFIG_V1

# 4. Stop-checkpoint the server
marten checkpoint ./srv-cont

# 5. Restore on NEW host port 18081 with NEW bind mount ./bind-v2
marten restore -p 18081:8080 -b ./bind-v2:/mnt/conf:ro ./srv-cont

# 6. Request #3 continues from in-memory n=2 and reads the relocated bind mount!
nc 127.0.0.1 18081
# REQ=3 CFG=CONFIG_V2

# 7. Stop and roll back to 'snap1' on port 18080 (in-memory counter rewinds to n=1)
kill -9 "$(cat ./srv-cont/pid)"
marten restore -p 18080:8080 -b ./bind-v1:/mnt/conf:ro ./srv-cont snap1
nc 127.0.0.1 18080
# REQ=2 CFG=CONFIG_V1
```

---

### 1.5 Example 4: Portable Archive Export & Import (`--standalone --export` / `--import`)

Package a checkpoint (including base image layers with `--standalone`, `storage/`, metadata, and `uml/vmstate.img`) into a compact `.tar.gz` archive (~4 MiB for a minimal BusyBox/Alpine container) and restore it on another directory or another host with an identical `vmlinuz.um`:

```sh
# Export to a standalone archive file
marten checkpoint --standalone --export ./counter.ckpt.tar.gz counter

# Import and immediately resume into a separate MINCS_DIR (or on another machine)
MINCS_DIR=/tmp/other-mincs marten restore \
  --import ./counter.ckpt.tar.gz \
  --name counter-clone

# Or stream directly over a pipe / SSH using '-'
marten checkpoint --standalone --export - counter \
  | ssh user@hostB 'marten restore --import - --name counter-clone'
```

> **Note**: Both source and destination must have the **exact same `vmlinuz.um` binary** (validated automatically via SHA-256 in `meta` and `.text` CRC32 inside the hibernation header).

---

### 1.6 Example 5: Rootless SSH Cold Migration (`marten migrate --cold`)

`marten migrate` supports **rootless SSH cold migration** for `--um` containers — **no `--remote-sudo`, no `root`, and no `criu`** are needed on either host. Ensure MINCS (with matching `vmlinuz.um`) is installed under `~/.local` (default `./install.sh`) on both hosts and passwordless SSH key login works:

```sh
# 1. Run preflight check (verifies arch, vmlinuz.um SHA-256, and missing base layers)
marten migrate --check \
  --remote-marten ~/.local/bin/marten \
  counter user@hostB
# Migration preflight OK:
#   source: counter (<uuid>, backend=uml, arch=x86_64)
#   dest:   user@hostB (uid=1000, arch=x86_64, kernel=..., backend=uml, mincs_dir=/home/user/.local/share/mincs)
#   mode:   cold, sync=rsync, missing_layers=0

# 2. Migrate the running container over SSH (automatically uses --cold for UML)
marten migrate --cold \
  --remote-marten ~/.local/bin/marten \
  --name counter-migrated \
  counter user@hostB
# Migrated counter -> user@hostB:<dst-uuid> (mode=cold, pre_dumps=0, stop_and_copy=1220ms)

# Optional flags:
#   --rollback        Auto-restore the source container if destination restore fails
#   --remove-source   Delete source container after successful remote restore
#   -p HPORT:CPORT    Rebind host port on the destination host
#   -b HOST:CONT      Relocate host bind mounts on the destination host
#   --remote-mincs-dir DIR  Override destination MINCS_DIR
```

### 1.7 Example 6: Multi-CPU SMP Checkpoint/Restore (`--cpus N`)

When `vmlinuz.um` is built with `CONFIG_SMP=y` (the `ermine-breeder --arch um` default on multi-core hosts, setting `CONFIG_NR_CPUS = min(nproc, 8)`), pass `--cpus N` to run a multi-vCPU rootless UML container. `minc` automatically enables `seccomp=auto` for `N > 1` and persists both CPU count and seccomp mode across `marten checkpoint` / `marten restore`:

```sh
# Launch a 2-vCPU rootless UML container
minc --um --cpus 2 -r alpine -B --name worker --mem-limit 128M sh -c '
  echo "CPUs=$(nproc)"
  i=0
  while true; do
    i=$((i + 1))
    echo "TICK=$i NPROC=$(nproc)"
    sleep 1
  done
'

# Checkpoint (parks secondary CPUs via CPU hotplug, saves LZ4 snapshot) and restore
marten checkpoint --leave-running worker snap1
marten checkpoint worker
marten restore worker
marten logs worker
```

---

## 2. Motivation & Strategic Positioning

MINCS already supports CRIU-based checkpoint/restore and live migration (`marten checkpoint` / `restore` / `migrate`), but CRIU requires **root privileges (`sudo`)**, kernel OverlayFS (rejecting rootless `fuse-overlayfs`), `CONFIG_CHECKPOINT_RESTORE`, and host-installed `criu`.

Dumping a virtual machine outside the container avoids CRIU and root privileges altogether. Comparing the available VM/micro-kernel approaches shows why **User-Mode Linux (`--um`) with in-kernel self-checkpointing** occupies a unique position:

| Approach | Distribution / Setup | Works without `/dev/kvm` (CI / Nested VM) | Guest Userspace CPU Speed | Rootless, CRIU-less C/R |
| :--- | :--- | :---: | :---: | :---: |
| **Software-emulated kernels** (`go-linux`, `kakuji`, Wasm/ARM64 interpreters) | Single binary | Yes | Slow (10x–50x software emulation overhead) | Easy (flat RAM array), but low runtime throughput |
| **QEMU Micro-VM (`minc --qemu`)** | Heavy host packages (`qemu-system`, `virtiofsd`, firmware) | Falls back to slow TCG emulation | Native (only with `/dev/kvm`) | Yes (QMP `migrate`, but `9p` blocked and `virtiofs` fails on unlinked open files) |
| **Unmodified UML (`minc --um`)** | Single ~6–16 MiB ELF (`vmlinuz.um`) | Yes | **Native host CPU execution** | Not supported upstream |
| **Enhanced UML (this design)** | **Single ~6.4 MiB stripped ELF (`vmlinuz.um`), bundleable via `polecat`** | **Yes** | **Native host CPU execution** | **Yes (in-kernel `swsusp`/`snapshot.c` + `hostfs` restore)** |

Key benefits for MINCS:
- **Zero hypervisor/daemon setup**: `vmlinuz.um` is an ordinary unprivileged ELF executable built by `ermine-breeder` (no QEMU, no `virtiofsd`, no `/dev/kvm` permissions, no `criu`, no `sudo`).
- **Native CPU execution**: Unlike software CPU interpreters, UML runs guest userspace code directly on the host CPU (intercepting only syscalls/faults via `PTRACE_SYSEMU` or `CONFIG_UML_SECCOMP`).
- **Compact, fast snapshots**: Because the UML kernel itself drives `kernel/power/snapshot.c`, free buddy-allocator pages are skipped automatically and only active pages are LZ4-compressed (**~3.2 MiB** standalone / **~4.0 MiB** exported archive for an idle BusyBox container, **~123 ms** checkpoint, **~642 ms** restore).
- **Future warm-boot acceleration**: The same restore mechanism unlocks pre-booted `vmlinuz.um` template snapshots and instant-restore `polecat --um` single-file application bundles.

---

## 3. Scope & Roadmap

### Implemented (UP + SMP)
1. **Kernel Strategy (Policy A — Upstreamable 3-Tier Branch Stack on `v7.4`)**:
   - `topic/um-fixes`: Standalone upstream bugfixes (RCU IRQ free, deferred channel IRQ free workqueue, `PM: hibernate` `ARCH_HAS_SET_MEMORY` guard, `vector_net_close()` `timer_delete_sync()`, `init_new_context()` `mm_list` cleanup).
   - `topic/um-hibernation-up`: UP hibernation (`ARCH_HIBERNATION_POSSIBLE` `depends on !SMP && MMU`), `mconsole checkpoint` + `uml_restore=` host-file LZ4 snapshots, `vector` PM ops, and `hostfs` FD reopen/relocation/`.minc-orphan`.
   - `topic/um-hibernation-smp`: Per-CPU timer/signalfd teardown, `CONFIG_HOTPLUG_CPU` via parked `__nosavedata` host `pthread`s (avoiding `PR_SET_PDEATHSIG` kills on `[uml-userspace]` stubs), `seccomp`/SMP restore safety (`exec_fp_regs` `__nosavedata`, lockless `vmalloc` rebuild, `stub_data` zeroing), and `ARCH_HIBERNATION_POSSIBLE` on SMP.
   - `topic/um-unified` (**recommended unified branch**): Integrates all of the above together with high-resolution `os_nsecs()` `udelay()`/`sched_clock()` (hibernation-safe monotonic offset) and the `nosetsid` cmdline option for interactive `SIGWINCH` forwarding.
2. **Storage Backend (`hostfs`-native)**:
   - Retains MINCS's existing `minc-coat` OverlayFS + `hostfs` architecture so `marten` images, `storage/`, `marten commit`, and `-b` bind mounts work with zero disk-image conversion.
3. **CPU Topology (`--cpus N`)**:
   - Single `CONFIG_SMP=y` (`CONFIG_NR_CPUS = min(nproc, 8)`) `vmlinuz.um` binary supports both default 1-CPU `ptrace` mode and opt-in multi-CPU `--cpus N` (`seccomp=auto`) mode.
4. **Migration Mode**:
   - Local `marten checkpoint` (stop & `--leave-running` snapshot), `marten restore` (`--import`, `-p`, `-b`, `--name`, `-r`), `--export`/`--standalone`, and rootless SSH **`marten migrate --cold`** (no `--remote-sudo` needed).

### Future Work
- **Pre-Copy Live Migration (`marten migrate --live`)**: Iterative dirty-page tracking on `physmem` (via write-protection faults or PTE `_PAGE_DIRTY` scanning) streamed over SSH before the final freeze.
- **Cross-architecture C/R**: Remains handled by `--qemu --arch` (or `--cross`), since UML natively executes host ISA instructions.
- **Warm-boot template snapshots & `polecat --um` instant-restore bundles**.

---

## 4. Why Unmodified UML Cannot Do Checkpoint/Restore Today

Inspecting a live `./minc --um` process tree (`/proc/<pid>/maps`, `/proc/<pid>/fd`) alongside `arch/um` reveals two distinct barriers:

### 4.1 Why External Dumping (Without CRIU) Fails

Unlike a single-process CPU emulator holding guest RAM in one `malloc()` buffer, a running `vmlinuz.um` instance spans multiple host kernel objects:

```text
Host Linux Kernel
 ├── Parent process: vmlinuz.um
 │    ├── 0x60000000..0x60519000  vmlinuz.um (.text / .rodata)
 │    ├── 0x60519000..0x6063f000  vmlinuz.um (.data / .bss)
 │    ├── 0x6063f000..0x60660000  [heap] (early-boot glibc __real_malloc)
 │    ├── 0x60660000..0xe0000000  /dev/shm/#<ino> (deleted)  [physmem_fd, O_TMPFILE]
 │    ├── 0xe0800000.. (hundreds) /dev/shm/#<ino> (deleted)  [vmalloc non-contiguous MAP_SHARED]
 │    ├── 0x7ffff7......          host libc.so.6, ld-linux.so.2, [stack]
 │    ├── FD 3:      /dev/shm/#<ino> (deleted)   (physmem_fd)
 │    ├── FD 5, 10:  anon_inode:[eventpoll]      (os-Linux/irq.c & os-Linux/sigio.c)
 │    ├── FD 6:      /memfd:uml-userspace        (F_SEAL_* stub binary)
 │    ├── FD 8:      AF_UNIX SOCK_DGRAM          (mconsole socket)
 │    ├── FD 9:      /dev/random                 (arch/um/drivers/random.c)
 │    ├── FD 13..M:  hostfs open file FDs, vec0 raw/TAP socket FD
 │    ├── POSIX timer: timer_create(CLOCK_MONOTONIC -> SIGALRM) + signalfd
 │    └── Helper thread: write_sigio_thread (CLONE_VM, when SIGIO workaround active)
 │
 └── Child processes: [uml-userspace] x N  (one per guest mm_struct)
      ├── Attached via ptrace(PTRACE_SYSEMU) (or seccomp + shared futex + SCM_RIGHTS sock)
      ├── FD 3: same unlinked /dev/shm/#<ino> (deleted)
      └── Tens/hundreds of per-PTE MAP_SHARED VMAs into physmem_fd
```

Reconstructing active `ptrace` tracer/tracee relationships, unlinked `O_TMPFILE` shared across 1 + N processes, `eventpoll` interest lists, POSIX timers, and dynamic `libc.so` state from *outside* UML without CRIU would require reimplementing CRIU itself.

### 4.2 Why Unmodified `arch/um` Cannot Dump Itself

1. `arch/um/Kconfig` only selects `ARCH_SUSPEND_POSSIBLE` (`PM_SUSPEND_MEM` in-RAM idle sleep); `ARCH_HIBERNATION_POSSIBLE`, `pfn_is_nosave()`, `swsusp_arch_suspend()`, and `swsusp_arch_resume()` do not exist.
2. `arch/um/drivers/mconsole_kern.c` only supports `stop`/`go` (spinning in RAM), with no state serialization command.
3. UML host-resource drivers (`irq`, `sigio`, `time`, `random`, `chan`, `vector`, `hostfs`, `mconsole`) have no suspend/restore hooks to rebind host file descriptors in a newly launched `vmlinuz.um` process.

---

## 5. Why Patching `arch/um` Solves Everything Cleanly

When checkpoint/restore is moved **inside `arch/um`**, five existing UML architectural properties make self-hibernation remarkably clean:

1. **Deterministic Virtual Addresses (ASLR Already Disabled)**:
   `arch/um/os-Linux/main.c` calls `personality(PER_LINUX | ADDR_NO_RANDOMIZE)` and re-`execve`s at startup. Pinning `uml_reserved` to `ROUND_4M(&_end)` under `CONFIG_HIBERNATION` ensures that for the same `vmlinuz.um` binary and `mem=` size, `.data`/`.bss`, `uml_reserved`, `high_physmem`, and `VMALLOC_START` always map to identical virtual addresses regardless of `argv` length.
2. **Raw, Unmangled Kernel Thread Contexts (`kernel_setjmp`)**:
   `arch/um/Makefile` maps `setjmp`/`longjmp` to `kernel_setjmp`/`kernel_longjmp` (`arch/x86/um/setjmp_64.S`), saving raw `%rbx, %rsp, %rbp, %r12..%r15, %rip` without glibc `PTR_MANGLE` XOR cookies.
3. **Disposable `[uml-userspace]` Stub Children (`mm_list`)**:
   Once `freeze_processes()` halts user tasks, every guest task's registers are already saved in `task->thread.regs` inside `physmem`. Stub children hold zero private memory — only `MAP_SHARED` projections of `physmem_fd`. On restore, a new `vmlinuz.um` walks `mm_list`, calls `start_userspace()` to spawn fresh stubs, marks present PTEs `_PAGE_NEEDSYNC`, and invokes `flush_tlb_mm(mm)`.
4. **Reconstructible `vmalloc` Mappings (`init_mm`)**:
   All `vmalloc` VMAs are tracked in `swapper_pg_dir` (`init_mm`). Unmapping stale host mappings, marking present PTEs across `[VMALLOC_START, end_vm)` with `_PAGE_NEEDSYNC`, and calling `um_tlb_sync(&init_mm)` rebuilds every `vmalloc` host `mmap()` automatically.
5. **Dynamic Linking Naturally Isolates Host `libc.so` State**:
   Under UML's default dynamic linking (`CONFIG_LD_SCRIPT_DYN=y`), host `libc.so.6` and `ld-linux.so.2` live outside `memblock`, and early-boot `__real_malloc` lives in `[_end .. uml_reserved)`. Excluding `[_end .. uml_reserved)` via `pfn_is_nosave()` guarantees the restoring process's glibc internals remain completely untouched.

---

## 6. Kernel Architecture (`arch/um` & `fs/hostfs`)

### 6.1 Patch Series Structure ([`topic/um-unified`](https://github.com/mhiramat/linux/tree/topic/um-unified))

1. `PM: hibernate: guard enable_restore_image_protection() with CONFIG_ARCH_HAS_SET_MEMORY`
2. `um: lds: add .data..nosave section and writable data bounds`
3. `um: preserve host OS handles in __nosavedata and add resume helpers`
4. `um: implement ARCH_HIBERNATION_POSSIBLE and mconsole host-file checkpoint`
5. `um: vector: add PM freeze/thaw/restore ops for checkpoint/restore`
6. `hostfs: support checkpoint/restore FD reopen, relocation, and orphan unlink`

### 6.2 Memory Map & `pfn_is_nosave()` Boundaries

In `arch/um/kernel/dyn.lds.S` and `arch/um/kernel/uml.lds.S`, `.data..nosave` (`__nosave_begin` .. `__nosave_end`, page-aligned) is placed **before** `.data` (so `*(.data.*)` cannot swallow it), and explicit `__uml_data_start`/`__uml_data_end` markers bound writable kernel data without crossing the unmapped alignment hole before `.bss` or `PROT_NONE` freed initmem.

`pfn_is_nosave(unsigned long pfn)` in `arch/um/kernel/hibernate.c` classifies every PFN in `memblock`:

| Virtual Address Range | Content | `pfn_is_nosave()` | Rationale |
| :--- | :--- | :---: | :--- |
| `__binary_start .. __uml_data_start` | `.text`, `.rodata`, `.syscall_stub`, freed initmem | **1 (nosave)** | Read-only immutable code/constants or `PROT_NONE` freed initmem. |
| `__nosave_begin .. __nosave_end` | `.data..nosave` (`__nosavedata`) | **1 (nosave)** | Preserves fresh host OS handles created by the resuming `vmlinuz.um` process. |
| `__uml_data_start .. __uml_data_end` | Writable kernel `.data` (excl. nosave) | **0 (save)** | Core kernel state (`init_task`, `mm_list`, `swapper_pg_dir`, VFS, net stack). |
| `__uml_data_end .. __bss_start` | `.got` / `.dynamic` + ELF alignment hole | **1 (nosave)** | Avoids touching dynamic loader GOT/PLT or unmapped alignment gap. |
| `__bss_start .. PAGE_ALIGN(__bss_stop)` | Kernel `.bss` | **0 (save)** | Core kernel globals and static tables. |
| `_end .. uml_reserved` | Early glibc `[heap]` + gap | **1 (nosave)** | Protects resuming process's glibc allocator heap. |
| `uml_reserved .. high_physmem` | Guest physical RAM (`physmem_fd`) | **0 (save)** | Filtered automatically by `kernel/power/snapshot.c` (allocated pages only). |
| `VMALLOC_START .. end_vm` | Kernel `vmalloc` VMAs | N/A (not in `memblock`) | Reconstructed post-copy via `os_unmap_memory` + `_PAGE_NEEDSYNC` + `um_tlb_sync(&init_mm)`. |

### 6.3 Inventory of Host OS Handles (`__nosavedata` & Resume Reinitialization)

| File | Symbol(s) | Strategy on Restore |
| :--- | :--- | :--- |
| `arch/um/kernel/physmem.c` | `physmem_fd` | `__nosavedata`; kept from resuming process. `physmem_restore_syscall_stub()` re-writes `__syscall_stub_start` into `physmem_fd` after PBE copy. |
| `arch/um/os-Linux/mem.c` | `tempdir` | `__nosavedata`; kept from resuming process. |
| `arch/um/os-Linux/skas/process.c` | `stub_exe_fd`, `initial_jmpbuf` | `__nosavedata`; fresh sealed `memfd:uml-userspace` is used when respawning stubs. `using_seccomp` is validated in the hibernation header. |
| `arch/um/os-Linux/irq.c` | `epollfd`, `epoll_events` | `__nosavedata`; `um_irqs_reinit_epoll()` re-registers every active `irq_entry` on the new `epollfd`. |
| `arch/um/os-Linux/sigio.c` | `sigio` `epollfd`, `write_sigio_td` | `__nosavedata`; `write_sigio_thread` continues running in the resuming process. |
| `arch/um/os-Linux/time.c` | `event_high_res_timer[]`, `wake_signals` | `__nosavedata`; `clockevents` resume re-arms timers and `timekeeping_resume()` syncs guest `CLOCK_REALTIME` to host wall-clock automatically. |
| `arch/um/drivers/mconsole_user.c` & `mconsole_kern.c` | `mconsole_socket_name`, `notify_sock`, mconsole listening `fd` | `__nosavedata` + `syscore_resume` updates `MCONSOLE_IRQ` FD, enabling **repeated checkpoint -> restore -> checkpoint cycles**. |
| `arch/um/drivers/random.c` | `random_fd` | `__nosavedata` + `syscore_resume` updates `RANDOM_IRQ` FD. |
| `arch/um/drivers/chan_kern.c` & `line.c` | `con0`/`con1` (`fd:0`, `fd:1`, `fd:2`) | Flushes `irqs_to_free` workqueue before freeze; `con0`/`con1` stdio FDs stay consistent across restore. |
| `arch/um/drivers/vector_kern.c` | `vector_private->fds`, `vec_cmd_line` | `dev_pm_ops` (`.freeze` / `.thaw` / `.restore`): `.freeze` detaches netdev, closes old socket, and stops timer; `.restore` re-opens the fresh host interface (`umlnet0` / `tap`), re-initializes `timer_setup()`, re-requests IRQs, and re-attaches netdev. |
| `fs/hostfs/hostfs_kern.c` | `root_ino`, `fsi->host_root_path`, `HOSTFS_I(inode)->fd` | See Section 6.5 below. |

### 6.4 Hibernation & Restore Flow (`arch/um/kernel/hibernate.c`)

```mermaid
flowchart LR
    A["Fresh vmlinuz.um boot (~30ms)<br/>Init __nosavedata host FDs"] --> B["late_initcall_sync:<br/>Load & LZ4-decompress vmstate.img<br/>into snapshot_write_next()"]
    B --> C["swsusp_arch_resume():<br/>Switch to safe physmem stack &<br/>copy PBE pages"]
    C --> D["Rebuild init_mm vmalloc<br/>(os_unmap + _PAGE_NEEDSYNC + um_tlb_sync)"]
    D --> E["longjmp() onto restored<br/>vmap stack in swsusp_arch_suspend()"]
    E --> F["syscore_resume() + dpm_resume():<br/>Clock sync, epoll re-add, vec0 rebind"]
    F --> G["PM_POST_RESTORE notifier:<br/>hostfs root relocation & FD reopen"]
    G --> H["uml_mm_restore_userspace():<br/>Respawn mm_list stubs + flush_tlb_mm"]
    H --> I["thaw_processes() +<br/>write uml-restore.ok"]
```

Because `arch/um` enables `HAVE_ARCH_VMAP_STACK`, `swsusp_arch_resume()` switches `%rsp` onto a linear `get_safe_page()` (inside `physmem`, not `vmalloc`), restores all PBE pages, rebuilds `init_mm` `vmalloc` mappings, and then executes `longjmp()` back onto the restored `vmap` stack.

### 6.5 `fs/hostfs` Checkpoint/Restore & Unlinked-Open-File Support

MINCS mounts the container's OverlayFS rootfs over `hostfs` (`hostfs=$MINC_TMPDIR`, guest `/mnt/root`). Three kernel enhancements make `hostfs` fully checkpoint/restore safe:

1. **Root Path Relocation (`hostfs=` Override on Restore)**:
   `resume_hostfs_root[PATH_MAX]` (`__nosavedata`) captures the resuming boot's `hostfs=` path. On `PM_POST_RESTORE`, every mounted `hostfs` superblock remaps its `fsi->host_root_path` to the new container directory, enabling seamless restore into cloned containers or destination hosts (`MINCS_DIR`).
2. **Host FD Reopening Across All Active Inodes**:
   On `PM_HIBERNATION_PREPARE`, dirty pages are flushed (`sync_filesystem`). On `PM_POST_RESTORE` (while all user tasks remain frozen), every open inode (`hi->fd != -1`) is re-opened at its relocated host path (or `orphan_path`) matching `hi->mode`. Host `f_pos` needs no syncing because `hostfs` uses positional `pread`/`pwrite`.
3. **Preserving Unlinked-but-Open Files (OverlayFS-Aware `.minc-orphan/` Redirect)**:
   - When `hostfs_unlink()` (or `hostfs_rename2()` overwriting an open target) targets an open inode (`fd != -1`, `i_nlink <= 1`), instead of destroying the host path immediately, it atomically renames the file to `<mount_root>/.minc-orphan/<seq>-<ino>` (falling back to same-directory `.hostfs_deleted_<seq>_<ino>` on `-EXDEV` across separate `--bind` mounts) and stores the relative path in `hi->orphan_path`.
   - Both `dentry_name()` and `inode_name()` check `orphan_full_name()` first so operations like `cat /proc/self/fd/4` or `hostfs_permission()` resolve cleanly.
   - `hostfs_readdir()` filters `.minc-orphan` and `.hostfs_deleted_*` so container processes never see them and `rmdir` is never blocked.
   - `hostfs_evict_inode()` unlinks the orphan file as soon as the final FD closes.
   - Because `$MINC_TMPDIR/root/.minc-orphan/` resides inside the OverlayFS mount, it is stored in `$MINC_TMPDIR/storage/.minc-orphan/`, so `cp -a storage/` (named snapshots) and `rsync`/`tar` (`marten migrate --cold`) transfer unlinked-but-open files automatically, while `marten commit` excludes `.minc-orphan` and `.hostfs_deleted_*`.

---

## 7. MINCS Integration Architecture (Pure POSIX `#!/bin/sh`)

### 7.1 Checkpoint Storage Layout (Coexisting with CRIU)

```text
$MINC_TMPDIR/
├── settings                    # Persisted MINC_* variables (MINC_QEMU=1, MINC_ARCH=um, ...)
├── vm.meta                     # UML runtime parameters (vm_mem, vmlinuz_sha256, um_seccomp, um_ncpus)
├── vm.sockdir                  # Short runtime dir path (/tmp/minc-uml-XXXXXX)
├── pid                         # minc-core supervisor PID
├── log / debug                 # Container stdout/stderr log (con1 / con0)
├── storage/                    # OverlayFS upperdir (includes .minc-orphan/ if any)
└── checkpoints/
    └── <ckpt_name>/
        ├── meta                # format_version='1', backend='uml', arch='um', host_arch='x86_64',
        │                       # vmlinuz_sha256='...', vm_mem='128M', timestamp='...', leave_running='0|1',
        │                       # has_storage_snapshot='0|1', pre_dumps='0'
        ├── log                 # Console log snapshot
        ├── storage/            # Independent upperdir copy (for --leave-running or named checkpoints)
        └── uml/
            └── vmstate.img     # LZ4-compressed UML hibernation image (written by kernel)
```

### 7.2 Component Summary

| File | Role |
| :--- | :--- |
| **[libexec/minc-mconsole](../libexec/minc-mconsole)** | Pure POSIX `#!/bin/sh` UML `mconsole` v2 datagram client (`socat UNIX-SENDTO` + `od` + octal `printf`, with `python3` and `uml_mconsole` fallbacks). |
| **[libexec/minc-moult](../libexec/minc-moult)** | Allocates short `/tmp/minc-uml-XXXXXX` `uml_dir` (`umid=vm`, `< UNIX_PATH_MAX`), writes `vm.sockdir` and `vm.meta`, attaches `vec0:transport=raw` directly to `pasta`'s `umlnet0` TAP with fixed MAC `02:55:4d:4c:00:01` and IPv6 disabled on the outer TAP, and passes `uml_restore=` / `uml_restore_ready=` on restore (omitting `ip=` to avoid racing `uml_try_restore()`). |
| **[libexec/minc-exec](../libexec/minc-exec)** | Launches `pasta` with `--ns-mac-addr 02:55:4d:4c:00:01 --no-splice -4` for UML inbound `-p` forwarding, skips delegated cgroups in rootless VM mode (letting `--mem-limit` size VM RAM directly), and cleans up `vm.sockdir` in `cleanup_exec`. |
| **[libexec/minc-core](../libexec/minc-core)** | Preserves existing `run.sh` when `MINC_UML_RESTORE` is set. |
| **[libexec/minc-porter](../libexec/minc-porter)** | Implements the `uml` backend for `checkpoint`, `restore`, `--export`/`--import`, `--list`, and rootless SSH `migrate --cold`, including `vmlinuz.um` SHA-256 verification and subuid-safe `cp_a_safe` / `tar` helpers. |
| **[libexec/minc-farm](../libexec/minc-farm)** & **[libexec/minc-appraiser](../libexec/minc-appraiser)** | Recognizes `checkpoints/*/uml/vmstate.img` alongside CRIU checkpoints, reports `backend=uml` in `inspect` / `inspect --json`, and excludes `.minc-orphan` / `.hostfs_deleted_*` in `commit`. |
| **[ermine-breeder](../ermine-breeder)** | Enables `CONFIG_SWAP`, `CONFIG_HIBERNATION`, `CONFIG_HIBERNATION_COMP_LZ4`, and `CONFIG_UML_CHECKPOINT` for `ARCH=um`. |

---

## 8. Measured Performance & Automated Verification

Measured on Linux 7.0 host (`x86_64`, unprivileged user `uid=1000`, `mem=128M`, no `/dev/kvm`, no CRIU):

| Operation | Measured Result |
| :--- | :--- |
| Standalone kernel stop checkpoint (UP `ncpus=1` ptrace) | **~123 ms**, **3.2 MiB** (LZ4) |
| Standalone kernel restore (UP `ncpus=1`, relocated `hostfs`) | **~642 ms** |
| Standalone kernel stop checkpoint (SMP `ncpus=2 seccomp=auto`) | **~430 ms**, **2.9 MiB** (LZ4) |
| Standalone kernel restore (SMP `ncpus=2`, relocated `hostfs`) | **~331 ms** |
| Standalone exported container archive (`--standalone --export`) | **~4.0 MiB** (`.tar.gz`) |
| Rootless SSH cold migration (`marten migrate --cold`, `stop_and_copy`) | **~1220 ms** |

Automated rootless test suite: [test.d/04_features/18_uml_checkpoint_restore.sh](../test.d/04_features/18_uml_checkpoint_restore.sh)

```sh
# Syntax check
./runtests.sh test.d/04_features/00_posix_syntax.sh

# Rootless UML checkpoint/restore, port rebinding, rollback, and cold migration tests
./runtests.sh --rootless test.d/04_features/18_uml_checkpoint_restore.sh
```
