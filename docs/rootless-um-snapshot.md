# Rootless, CRIU-less Checkpoint/Restore for MINCS via User-Mode Linux (`--um`)

> **Navigation**: [README](../README.md) | [Architecture](./DESIGN.md) | [Frontend CLIs](./frontends.md) | [Backend Modules](./backends.md) | [CRIU Migration Guide](./migration.md)

This document specifies the design for **rootless, CRIU-less container checkpoint, restore, snapshot, and cold migration** in MINCS using a kernel-enhanced **User-Mode Linux (`--um`)** backend (`vmlinuz.um`).

---

## 1. Motivation & Strategic Positioning

MINCS already supports CRIU-based checkpoint/restore and live migration (`marten checkpoint` / `restore` / `migrate`), but CRIU requires **root privileges (`sudo`)**, kernel OverlayFS (rejecting rootless `fuse-overlayfs`), `CONFIG_CHECKPOINT_RESTORE`, and host-installed `criu`.

Dumping a virtual machine outside the container avoids CRIU and root privileges altogether. However, comparing the available VM/micro-kernel approaches reveals why **User-Mode Linux (`--um`) with in-kernel self-checkpointing** occupies a unique position in the ecosystem:

| Approach | Distribution / Setup | Works without `/dev/kvm` (CI / Nested VM) | Guest Userspace CPU Speed | Rootless, CRIU-less C/R |
| :--- | :--- | :---: | :---: | :---: |
| **Software-emulated kernels** (`go-linux`, `kakuji`, Wasm/ARM64 interpreters) | Single binary | Yes | Slow (10x–50x software emulation overhead) | Easy (flat RAM array), but low runtime throughput |
| **QEMU Micro-VM (`minc --qemu`)** | Heavy host packages (`qemu-system`, `virtiofsd`, firmware) | Falls back to slow TCG emulation | Native (only with `/dev/kvm`) | Yes (QMP `migrate`, but `9p` blocked and `virtiofs` fails on unlinked open files) |
| **Unmodified UML (`minc --um`)** | Single ~16 MiB ELF (`vmlinuz.um`) | Yes | **Native host CPU execution** | Not supported upstream |
| **Enhanced UML (this design)** | **Single ~16 MiB ELF (`vmlinuz.um`), bundleable via `polecat`** | **Yes** | **Native host CPU execution** | **Yes (in-kernel `swsusp`/`snapshot.c` + `hostfs` restore)** |

Key benefits for MINCS:
- **Zero hypervisor/daemon setup**: `vmlinuz.um` is an ordinary unprivileged ELF executable built by `ermine-breeder` (no QEMU, no `virtiofsd`, no `/dev/kvm` permissions, no `criu`, no `sudo`).
- **Native CPU execution**: Unlike software CPU interpreters, UML runs guest userspace code directly on the host CPU (intercepting only syscalls/faults via `PTRACE_SYSEMU` or `CONFIG_UML_SECCOMP`).
- **Compact, fast snapshots**: Because the UML kernel itself drives `kernel/power/snapshot.c`, free buddy-allocator pages are skipped automatically and only active pages are LZ4-compressed (~8–15 MiB for an idle container vs. ~90+ MiB for raw VM dumps).
- **Future warm-boot acceleration**: The same restore mechanism unlocks pre-booted `vmlinuz.um` template snapshots (~30–50 ms cold start) and instant-restore `polecat --um` single-file application bundles.

---

## 2. Scope & Design Decisions

### Phase 1 (Target of This Design)
1. **Kernel Strategy (Policy A — Upstreamable Hibernation Core)**:
   - Implement `ARCH_HIBERNATION_POSSIBLE` and `kernel/power/snapshot.c` integration in `arch/um`, plus a host-file direct checkpoint/restore path (`mconsole checkpoint` + `uml_restore=`) that requires **no guest swap partition**.
   - Develop kernel patches in `$HOME/ksrc/linux` on a new topic branch based on **`mhiramat.org/topic/um-fix-free-irq`** (Linux 7.4-rc7 + Masami's IRQ/channel RCU & workqueue fixes: `7379fceb27ac` and `6b13444b270b`).
2. **Storage Backend (`hostfs`-native)**:
   - Retain MINCS's existing `minc-coat` OverlayFS + `hostfs` architecture so `marten` images, `storage/`, `marten commit`, and `-b` bind mounts work with zero disk-image conversion.
   - Extend `fs/hostfs` to reopen host FDs on restore (including path relocation) and safely preserve **unlinked-but-open files** via an OverlayFS-aware orphan directory (`.minc-orphan/`).
3. **CPU Topology**:
   - Target **uniprocessor (`!CONFIG_SMP`)** in Phase 1 (matching MINCS's current `ermine-breeder` default).
4. **Migration Mode**:
   - Support local `marten checkpoint` (stop and `--leave-running` snapshot), `marten restore` (`--import`, `-p`, `-b`, `--name`), `--export` / `--standalone`, and rootless SSH **`marten migrate --cold`** (no `--remote-sudo` needed).

### Phase 2 (Deferred Future Work)
- **SMP (`CONFIG_SMP=y` + `seccomp` mode)**: Builds directly on `mhiramat.org/topic/um-fix-free-irq` by adding secondary host-thread teardown/respawn in `pm_sleep_disable_secondary_cpus()` / `pm_sleep_enable_secondary_cpus()`.
- **Pre-Copy Live Migration (`marten migrate --live`)**: Iterative dirty-page tracking on `physmem` (via write-protection faults or PTE `_PAGE_DIRTY` scanning) streamed over SSH before the final freeze.
- **Cross-architecture C/R**: Remains handled by `--qemu --arch` (or `--cross`), since UML natively executes host ISA instructions.
- **Warm-boot template snapshots & `polecat --um` instant-restore bundles**.

---

## 3. Why Unmodified UML Cannot Do Checkpoint/Restore Today

Inspecting a live `./minc --um` process tree (`/proc/<pid>/maps`, `/proc/<pid>/fd`) alongside Linux 7.4-rc7 `arch/um` reveals two distinct barriers:

### 3.1 Why External Dumping (Without CRIU) Fails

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

Reconstructing active `ptrace` tracer/tracee relationships, unlinked `O_TMPFILE` shared across $1 + N$ processes, `eventpoll` interest lists, POSIX timers, and dynamic `libc.so` state from *outside* UML without CRIU would require reimplementing CRIU itself.

### 3.2 Why Unmodified `arch/um` Cannot Dump Itself

1. `arch/um/Kconfig` only selects `ARCH_SUSPEND_POSSIBLE` (`PM_SUSPEND_MEM` in-RAM idle sleep); `ARCH_HIBERNATION_POSSIBLE`, `pfn_is_nosave()`, `swsusp_arch_suspend()`, and `swsusp_arch_resume()` do not exist.
2. `arch/um/drivers/mconsole_kern.c` only supports `stop`/`go` (spinning in RAM), with no state serialization command.
3. UML host-resource drivers (`irq`, `sigio`, `time`, `random`, `chan`, `vector`, `hostfs`, `mconsole`) have no suspend/restore hooks to rebind host file descriptors in a newly launched `vmlinuz.um` process.

---

## 4. Why Patching `arch/um` Solves Everything Cleanly

When checkpoint/restore is moved **inside `arch/um`**, five existing UML architectural properties make self-hibernation remarkably clean:

1. **Deterministic Virtual Addresses (ASLR Already Disabled)**:  
   `arch/um/os-Linux/main.c` calls `personality(PER_LINUX | ADDR_NO_RANDOMIZE)` and re-`execve`s at startup. For the same `vmlinuz.um` binary and `mem=` size, `__binary_start` (`0x60000000`), `.data`/`.bss`, `uml_reserved` (`0x60c00000`), `high_physmem`, and `VMALLOC_START` (`0xe0800000`) always map to identical virtual addresses.
2. **Raw, Unmangled Kernel Thread Contexts (`kernel_setjmp`)**:  
   `arch/um/Makefile` maps `setjmp`/`longjmp` to `kernel_setjmp`/`kernel_longjmp` (`arch/x86/um/setjmp_64.S`), which save raw `%rbx, %rsp, %rbp, %r12..%r15, %rip` without glibc `PTR_MANGLE` XOR cookies. All kernel thread stacks live inside fixed-address `physmem`.
3. **Disposable `[uml-userspace]` Stub Children (`mm_list`)**:  
   Once `freeze_processes()` halts user tasks, every guest task's general-purpose and FP registers are already saved inside `task->thread.regs` in `physmem` (pulled via `PTRACE_GETREGS` / `get_stub_state()`). Stub children hold zero private memory — only `MAP_SHARED` projections of `physmem_fd`. On restore, a new `vmlinuz.um` simply walks `mm_list`, calls `start_userspace()` to spawn fresh stubs, marks present PTEs `_PAGE_NEEDSYNC` (`0x002`), and invokes `flush_tlb_mm(mm)`.
4. **Reconstructible `vmalloc` Mappings (`init_mm`)**:  
   All `0xe0800000..` `vmalloc` VMAs are tracked in `swapper_pg_dir` (`init_mm`). Marking present PTEs across `VMALLOC_START .. end_vm` with `_PAGE_NEEDSYNC` and calling `um_tlb_sync(&init_mm)` rebuilds every `vmalloc` host `mmap()` automatically.
5. **Dynamic Linking Naturally Isolates Host `libc.so` State**:  
   Under UML's default dynamic linking (`CONFIG_LD_SCRIPT_DYN=y`), host `libc.so.6` and `ld-linux.so.2` live at `0x7ffff7...` (outside `memblock`), and early-boot `__real_malloc` lives in `[_end .. uml_reserved)`. Excluding `[_end .. uml_reserved)` via `pfn_is_nosave()` guarantees the restoring process's glibc internals remain completely untouched.

---

## 5. Kernel Design (`arch/um` & `fs/hostfs`)

### 5.1 Git Branch & Patch Series Structure

All kernel changes are developed in `$HOME/ksrc/linux` on a topic branch created from `mhiramat.org/topic/um-fix-free-irq` (e.g., `mhiramat.org/topic/um-hibernation-checkpoint`):

1. `um: lds: add NOSAVE_DATA section and _sdata symbol`
2. `um: mark host OS handles as __nosavedata and add resume reinit helpers`
3. `um: implement ARCH_HIBERNATION_POSSIBLE and swsusp arch hooks`
4. `um: hibernation: add host-file snapshot save/restore and mconsole checkpoint`
5. `um: vector: add PM freeze/thaw/restore ops for host socket rebind`
6. `hostfs: add PM restore FD reopen, root path relocation, and orphan unlink`

### 5.2 Memory Map & `pfn_is_nosave()` Boundaries

In `arch/um/kernel/dyn.lds.S` and `arch/um/kernel/uml.lds.S`, emit `_sdata` at the start of writable kernel data and include the generic `NOSAVE_DATA` macro (`__nosave_begin` .. `__nosave_end`, page-aligned, from `include/asm-generic/vmlinux.lds.h`) inside `.data`.

`pfn_is_nosave(unsigned long pfn)` in `arch/um/kernel/hibernate.c` classifies every PFN in `memblock` (`0 .. max_low_pfn`):

| Virtual Address Range | Content | `pfn_is_nosave()` | Rationale |
| :--- | :--- | :---: | :--- |
| `__binary_start .. _sdata` | `.text`, `.rodata`, `.syscall_stub` | **1 (nosave)** | Read-only immutable code/constants; overwriting causes `SIGSEGV`. |
| `_sdata .. __nosave_begin` | Kernel writable `.data` | **0 (save)** | Core kernel state (`init_task`, `mm_list`, `swapper_pg_dir`, VFS, net stack). |
| `__nosave_begin .. __nosave_end` | `.data..nosave` (`__nosavedata`) | **1 (nosave)** | Preserves fresh host OS handles created by the resuming `vmlinuz.um` process. |
| `__nosave_end .. _end` | Remaining `.data` and `.bss` | **0 (save)** | Core kernel globals and static tables. |
| `_end .. uml_reserved` | Early glibc `[heap]` + unmapped gap | **1 (nosave)** | Protects resuming process's glibc allocator heap and avoids faulting on unmapped gap pages. |
| `uml_reserved .. high_physmem` | Guest physical RAM (`physmem_fd`) | **0 (save)** | Filtered automatically by `kernel/power/snapshot.c` (allocated pages only). |
| `VMALLOC_START .. end_vm` | Kernel `vmalloc` VMAs | N/A (not in `memblock`) | Reconstructed post-copy via `um_tlb_sync(&init_mm)`. |
| `0x7ffff7...` | `libc.so.6`, `ld-linux.so.2`, host `[stack]` | N/A (not in `memblock`) | Untouched; resuming process keeps valid glibc TLS/state. |

> **Important invariant on early-boot pointers**: Any pointer saved in kernel `.data`/`.bss` that points into early `__real_malloc` heap (such as `command_line`, `vec_cmd_line`, `root_ino`, or `tempdir`) must either live in static kernel buffers (`.bss`/`__nosavedata`) or be copied into `kmalloc()` memory before `late_initcall`, so restored kernel pointers never dangle into the resuming process's glibc heap.

### 5.3 Inventory of Host OS Handles (`__nosavedata` & Resume Reinitialization)

| File | Symbol(s) | Strategy on Restore |
| :--- | :--- | :--- |
| `arch/um/kernel/physmem.c` | `physmem_fd` | `__nosavedata`; kept from resuming process. Ensure `os_write_file(physmem_fd, __syscall_stub_start, PAGE_SIZE)` at `__pa(__syscall_stub_start)` remains intact after PBE copy. |
| `arch/um/os-Linux/mem.c` | `tempdir` | `__nosavedata`; kept from resuming process. |
| `arch/um/os-Linux/skas/process.c` | `stub_exe_fd`, `initial_jmpbuf`, `using_seccomp` | `__nosavedata` (`stub_exe_fd`, `initial_jmpbuf`); fresh sealed `memfd:uml-userspace` is used when respawning stubs. Verify `using_seccomp` matches checkpoint header. |
| `arch/um/os-Linux/irq.c` | `epollfd`, `epoll_events` | `__nosavedata`; `syscore_resume` clears old registration state and re-adds every active `irq_entry` in `active_fds` to the new `epollfd` via `os_add_epoll_fd()`. |
| `arch/um/os-Linux/sigio.c` | `epollfd` (sigio), `write_sigio_td` | `__nosavedata`; `write_sigio_thread` continues running in the resuming process; `syscore_resume` re-adds any `sigio_workaround` FDs via `__add_sigio_fd()`. |
| `arch/um/os-Linux/time.c` | `event_high_res_timer[]`, `wake_signals` | `__nosavedata`; `clockevents` resume re-arms `os_timer_one_shot()` / `os_timer_set_interval()`. `timekeeping_resume()` automatically calls `read_persistent_clock64()` -> `os_persistent_clock_emulation()` (`clock_gettime(CLOCK_REALTIME)`), **syncing guest wall-clock time to the host automatically**. |
| `arch/um/drivers/mconsole_user.c` & `mconsole_kern.c` | `mconsole_socket_name`, `notify_sock`, mconsole listening `fd` | `__nosavedata` + `syscore_resume` updates the `MCONSOLE_IRQ` entry in `active_fds` to the new listening `fd`, allowing **repeated checkpoint -> restore -> checkpoint cycles**. |
| `arch/um/drivers/random.c` | `random_fd` | `__nosavedata` (or `syscore_ops` re-open `/dev/random`) + update `RANDOM_IRQ` FD in `active_fds`. |
| `arch/um/drivers/chan_kern.c` & `line.c` | `con0`/`con1` (`fd:0`, `fd:1`, `fd:2`) | Flush the `irqs_to_free` workqueue (added by `mhiramat.org/topic/um-fix-free-irq`) in PM `.freeze`; on `.restore`, re-apply `os_set_fd_block(fd, 0)` and re-arm `epoll` on stdio FDs (`0`, `1`, `2` keep identical numbers). |
| `arch/um/drivers/vector_kern.c` | `vector_private->fds` (`rx_fd`, `tx_fd`), `vec_cmd_line` | Implement `dev_pm_ops` (`.freeze` / `.thaw` / `.restore`): `.freeze` calls `netif_device_detach()`, frees IRQs, and closes old raw/TAP socket; `.restore` reads the **resuming boot's** `vec0:` command line (saved in `__nosavedata`) to open the new netns interface (`umlv1` / `tap`), re-requests IRQs, and calls `netif_device_attach()`. |
| `fs/hostfs/hostfs_kern.c` | `root_ino`, `fsi->host_root_path`, `HOSTFS_I(inode)->fd` | See Section 5.6 below. |

### 5.4 Hibernation Execution Flow (`arch/um/kernel/hibernate.c`)

#### Architecture Header Validation (`arch_hibernation_header_save` / `restore`)
Store and validate in the hibernation header:
- Magic & format version
- Build-ID / kernel text checksum (ensuring exact `vmlinuz.um` binary match so fixed text/data addresses match)
- `physmem_size`, `uml_physmem`, `uml_reserved`, `using_seccomp`, `nr_cpus` (`1`)
- Saved `kernel_jmp_buf` (`saved_hibernation_jmpbuf`) for `swsusp_arch_resume()`

#### Checkpoint Flow (`swsusp_arch_suspend` + `uml_checkpoint_to_file`)
1. Triggered via `mconsole` command (`MCONSOLE_PROC` context, running on non-freezable `system_wq`):
   ```text
   checkpoint <host_path> [leave-running]
   ```
2. Acquire `system_transition_mutex`, set `in_suspend = 1`, call `freeze_processes()`, then `hibernation_snapshot(0)`:
   - Calls `freeze_kernel_threads()`, `dpm_prepare(PMSG_FREEZE)`, `hibernate_preallocate_memory()`, `dpm_suspend(PMSG_FREEZE)`, `dpm_suspend_end(PMSG_FREEZE)`, `local_irq_disable()`, `syscore_suspend()`.
   - Calls `swsusp_arch_suspend()`:
     - Saves current CPU/stack context via `kernel_setjmp(&saved_hibernation_jmpbuf)`.
     - When `kernel_setjmp` returns `0` (save path), calls `swsusp_save()` to capture all allocated non-nosave pages into `snapshot.c`'s internal memory bitmap/page list, and returns `0`.
     - When resumed via `kernel_longjmp(&saved_hibernation_jmpbuf, 1)` (restore path), `in_suspend` is `0` and `swsusp_arch_suspend()` returns `0` directly into `create_image()`'s resume path!
3. Back in `uml_checkpoint_to_file()`:
   - **If `in_suspend == 1` (Save Path)**:
     1. Open `<host_path>` on host via `os_open_file()` (write to `<host_path>.tmp` then atomic `rename()`).
     2. Stream pages from `snapshot_read_next(&handle)`, compress in chunks with `LZ4` (kernel `lib/lz4` or raw header + LZ4 frames), write via `os_write_file()`, `fsync()`, close.
     3. Call `swsusp_free()`.
     4. Send `mconsole_reply(req, "OK", 0, 0)` so `marten checkpoint` receives synchronous completion.
     5. If `leave-running` was requested: call `thaw_processes()`, release mutex, and continue running.
     6. Otherwise (stop mode): call `halt_skas()` to terminate `vmlinuz.um` cleanly without invoking guest shutdown/unmount scripts.
   - **If `in_suspend == 0` (Restore Path — we just woke up inside the NEW `vmlinuz.um`!)**:
     1. `hibernation_snapshot()` has already run `syscore_resume()`, `dpm_resume(PMSG_RESTORE)`, and `swsusp_free()`.
     2. Call `thaw_processes()` and release `system_transition_mutex`.
     3. Do **not** call `mconsole_reply()` (the old `req` originated from the previous host process). Instead, write the optional readiness marker file (`uml_restore_ready=<path>`) so `marten restore` receives synchronous confirmation that all processes have resumed.

#### Restore Flow (`uml_restore=<host_path>` in `late_initcall_sync`)
1. `minc-moult` launches a fresh `vmlinuz.um` with matching `mem=`, new `hostfs=`, new `uml_dir=`, new `vec0:...`, plus `uml_restore=<host_path>` and `uml_restore_ready=<ready_file>`.
2. The fresh `vmlinuz.um` completes normal early boot (~30–40 ms), initializing fresh `physmem_fd`, `epollfd`, `stub_exe_fd`, `mconsole` socket, `stdio`, `random_fd`, and POSIX timer (all protected in `__nosavedata`).
3. At `late_initcall_sync` (before userspace `/init` runs), `uml_do_restore()` executes:
   1. Opens `<host_path>` via `os_open_file()`, verifies magic/header, decompresses LZ4 frames, and feeds each 4 KiB page into `snapshot_write_next(&handle)` followed by `snapshot_write_finalize(&handle)`.
   2. Calls `hibernation_restore(0)` -> `resume_target_kernel(0)` -> `swsusp_arch_resume()`.
4. **`swsusp_arch_resume()`** executes with local IRQs disabled:
   1. Allocates a safe temporary stack page (`get_safe_page(GFP_ATOMIC)`) guaranteed not to collide with any destination PFN in `restore_pblist`, and switches `%rsp` onto it.
   2. Copies every `struct pbe` page from `restore_pblist` into `pbe->orig_address` (`memcpy(pbe->orig_address, pbe->address, PAGE_SIZE)`).
   3. Restores the `__syscall_stub_start` page into `physmem_fd` at `__pa(__syscall_stub_start)` (ensuring the stub trampoline is present in the fresh `physmem_fd`).
   4. **Rebuilds kernel `vmalloc` host mappings**: walks `swapper_pg_dir` (`init_mm`) over `[VMALLOC_START, end_vm)`, marks every present PTE with `_PAGE_NEEDSYNC`, sets `init_mm.context.sync_tlb_range_from/to`, and calls `um_tlb_sync(&init_mm)`.
   5. **Rebuilds all `[uml-userspace]` stub children**: iterates `mm_list`; for each `mm_struct`:
      - Resets `mm->context.id.pid = -1`, `sock = -1`, `syscall_data_len = 0`, `syscall_fd_num = 0`.
      - Calls `start_userspace(&mm->context.id)` to `clone` + `execveat(stub_exe_fd)` a fresh stub child sharing the new `physmem_fd`.
      - Calls `unmap(&mm->context.id, 0, STUB_START)`.
      - Walks `mm`'s page tables setting `_PAGE_NEEDSYNC` on all present PTEs and calls `flush_tlb_mm(mm)` (so each task's first `current_mm_sync()` in `userspace()` replays its exact VMA mappings).
   6. Sets `in_suspend = 0` and executes `kernel_longjmp(&saved_hibernation_jmpbuf, 1)`.

```mermaid
flowchart LR
    A["Fresh vmlinuz.um boot (~30ms)<br/>Init __nosavedata host FDs"] --> B["late_initcall_sync:<br/>Load & LZ4-decompress uml.ckpt<br/>into snapshot_write_next()"]
    B --> C["swsusp_arch_resume():<br/>Switch to safe stack &<br/>copy PBE pages"]
    C --> D["Rebuild init_mm vmalloc<br/>(_PAGE_NEEDSYNC + um_tlb_sync)"]
    D --> E["Respawn mm_list stubs<br/>(start_userspace + flush_tlb_mm)"]
    E --> F["kernel_longjmp() into<br/>swsusp_arch_suspend()"]
    F --> G["syscore_resume():<br/>Clock sync + epoll re-add"]
    G --> H["dpm_resume(PMSG_RESTORE):<br/>hostfs FD reopen + vec0 rebind"]
    H --> I["thaw_processes() +<br/>touch uml-restore.ok"]
```

### 5.5 Subtlety Check: `physmem` Backing File vs. `memcpy` Target

In UML, `setup_physmem()` maps `[uml_reserved, high_physmem)` as `MAP_SHARED` onto `physmem_fd` (`os_map_memory`). Therefore, when `swsusp_arch_resume()` performs `memcpy(pbe->orig_address, pbe->address, PAGE_SIZE)` into `[uml_reserved, high_physmem)`, those writes go directly into the fresh `physmem_fd` page cache — automatically visible to both `vmlinuz.um` (including `vmalloc` aliases) and every newly spawned `[uml-userspace]` child process.

For `[_sdata, _end)` (non-nosave `.data`/`.bss`), the mapping is `MAP_PRIVATE` writable memory of `vmlinuz.um`, so `memcpy()` updates kernel globals directly in place.

### 5.6 `fs/hostfs` Checkpoint/Restore & Unlinked-Open-File Support

MINCS runs containers over `hostfs` (`hostfs=$MINC_TMPDIR`, mounted at `/mnt`, with the container's OverlayFS rootfs at `/mnt/root`). Three targeted enhancements to `fs/hostfs/hostfs_kern.c` and `fs/hostfs/hostfs_user.c` make `hostfs` 100% checkpoint/restore safe:

#### 1. Root Path Relocation (`hostfs=` Override on Restore)
- Record the resuming boot's `hostfs=` argument in `static char resume_hostfs_root[PATH_MAX] __nosavedata;`.
- Track mounted `hostfs` superblocks on a global list `hostfs_sb_list` (protected by `hostfs_sb_lock`) and register a `syscore_ops` or PM notifier callback (`hostfs_pm_restore()`).
- On `PMSG_RESTORE`, for each `hostfs` superblock:
  - Compute the relative suffix of `fsi->host_root_path` beyond the old `root_ino`.
  - Replace `fsi->host_root_path` with `"<resume_hostfs_root><suffix>"` and update `root_ino` to `resume_hostfs_root`.
  - This enables restoring into a **different container directory, cloned container, or different destination host (`MINCS_DIR`)** seamlessly.

#### 2. Host FD Reopening Across All Active Inodes
- On `PMSG_FREEZE`: flush dirty pages (`sync_filesystem(sb)` / `filemap_write_and_wait`), leaving `hi->fd` intact if `--leave-running` will thaw.
- On `PMSG_RESTORE`: iterate `sb->s_inodes` (all userspace tasks are still frozen):
  - Skip inodes with `hi->fd == -1`.
  - Determine host path:
    - If `hi->orphan_path != NULL` (unlinked-but-open file): construct `"<fsi->host_root_path><hi->orphan_path>"`.
    - Otherwise: resolve via `inode_name(inode)` (`d_find_alias()` -> `dentry_name()`), which automatically uses the updated `fsi->host_root_path`.
  - Re-open on the host using `open_file(path, r, w, append)` matching `hi->mode` (`FMODE_READ` / `FMODE_WRITE`), and assign the new descriptor to `hi->fd`.
  - Note: Host `f_pos` does not need syncing because `hostfs` uses positional `pread`/`pwrite` (`read_file`/`write_file` take explicit `loff_t *offset` from Linux VFS `struct file->f_pos`).

#### 3. Preserving Unlinked-but-Open Files (OverlayFS-Aware Orphan Redirect)
Standard `hostfs_unlink()` immediately calls `unlink_file(file)` on the host, which destroys the host path so a restored process could never reopen an unlinked-but-open file (the exact failure mode observed with QEMU `virtiofsd --migration-mode=find-paths`).

Because MINCS controls `fs/hostfs/hostfs_kern.c`, we solve this cleanly inside the kernel:

- Add `char *orphan_path;` (relative to `fsi->host_root_path`) to `struct hostfs_inode_info`.
- In `hostfs_unlink(dir, dentry)` (and `hostfs_rename2()` when overwriting an open destination inode):
  - Check whether the target inode is currently open (`HOSTFS_I(target)->fd != -1` and `target->i_nlink <= 1`).
  - If **not open**: perform normal `unlink_file(file)` (zero overhead for normal file deletions).
  - If **open**:
    1. Attempt atomic `rename_file(file, "<mount_root>/.minc-orphan/<seq>-<ino>")` where `<mount_root>` is `/mnt/root` (when `file` resides under `<host_root>/root/`, i.e. on the container's OverlayFS mount!) or `<host_root>` otherwise.
    2. If `rename_file()` returns `-EXDEV` (e.g., inside a separate user `--bind` mountpoint), fall back to same-directory hidden rename `<parent>/.hostfs_deleted_<seq>_<ino>`.
    3. Record the relative orphan path in `HOSTFS_I(target)->orphan_path`.
- In `hostfs_readdir()`: filter out `.minc-orphan` and `.hostfs_deleted_*` entries so container processes never see them and `rmdir` on user directories under `/var`, `/etc`, etc. is never blocked.
- In `hostfs_evict_inode()`: after closing `hi->fd`, if `hi->orphan_path != NULL`, call `unlink_file(full_orphan_path)` and `kfree(hi->orphan_path)` so disk space is immediately reclaimed when the last FD closes.
- **MINCS `storage/` synergy**: Because `$MINC_TMPDIR/root/.minc-orphan/` lives inside the OverlayFS mount, any unlinked-but-open file is materialized inside `$MINC_TMPDIR/storage/.minc-orphan/`. Consequently:
  - `cp -a storage/` (named snapshots / `--leave-running`) and `rsync storage/` (`marten migrate --cold`) **automatically capture and transfer unlinked-but-open files**.
  - `marten commit` simply excludes `.minc-orphan` and `.hostfs_deleted_*` when committing a container layer to an image.

---

## 6. MINCS Integration Design (Pure POSIX `#!/bin/sh`)

All MINCS scripts adhere strictly to `AGENTS.md` (pure POSIX `#!/bin/sh`, 2-space indentation, `set -eu`, `:;: '...' ;:` trace markers, zero Bashisms).

### 6.1 Checkpoint Storage Layout (Coexisting with CRIU)

Existing CRIU checkpoints live under `$CDIR/checkpoints/<name>/criu/`. UML checkpoints use a sibling `uml/` directory with a `backend='uml'` field in `meta`:

```text
$MINC_TMPDIR/
├── settings                    # Persisted MINC_* variables (MINC_QEMU=1, MINC_ARCH=um, ...)
├── vm.meta                     # UML runtime parameters (mem, vmlinuz_sha256, seccomp, net_mode)
├── vm.sockdir                  # Short runtime dir path (${XDG_RUNTIME_DIR:-/tmp}/mincs-uml-<12hex>)
├── pid                         # minc-core / vmlinuz.um supervisor PID
├── log / debug                 # Container stdout/stderr log (fd:1 / fd:2)
├── storage/                    # OverlayFS upperdir (includes .minc-orphan/ if any)
└── checkpoints/
    └── <ckpt_name>/
        ├── meta                # format_version='1', backend='uml', arch='um', host_arch='x86_64',
        │                       # vmlinuz_sha256='...', vm_mem='2G', timestamp='...', leave_running='0|1',
        │                       # has_storage_snapshot='0|1'
        ├── log                 # Console log snapshot
        ├── storage/            # Independent upperdir copy (for --leave-running or named checkpoints)
        └── uml/
            └── vmstate.img     # LZ4-compressed UML hibernation image (written by kernel)
```

- `libexec/minc-farm` (`count_checkpoints`, `list_containers`) and `libexec/minc-appraiser` (`inspect`) recognize checkpoints where either `checkpoints/*/criu` **or** `checkpoints/*/uml` exists, exposing `"backend": "uml"` in `marten inspect --json`.

### 6.2 Pure POSIX `mconsole` Client (`libexec/minc-mconsole`)

MINCS should not require users to install the legacy `uml-utilities` (`uml_mconsole`) package. The UML `mconsole` v2 protocol (`arch/um/drivers/mconsole.h`) is a simple `AF_UNIX` `SOCK_DGRAM` packet exchange:

- **Request**: 12-byte little-endian header (`magic=0xcafebabe`, `version=2`, `len=<strlen>`) + ASCII command payload (up to 512 bytes), sent to `$UML_DIR/<umid>/mconsole`.
- **Reply**: 12-byte little-endian header (`err`, `more`, `len`) + ASCII reply string, sent back to the client's bound temporary Unix datagram socket.

`libexec/minc-mconsole` implements this directly using `socat` (`UNIX-DATAGRAM:$SOCK,bind=$REPLY_SOCK`) + `printf` (falling back to `uml_mconsole` if installed, or `python3` if `socat` is absent).

### 6.3 Short Runtime Socket Directory (`UNIX_PATH_MAX` Avoidance)

Container paths under `~/.local/share/mincs/containers/<64-hex-uuid>/.uml/<umid>/mconsole` exceed Linux's 108-byte `sun_path` limit (`UNIX_PATH_MAX`). `libexec/minc-moult` creates a short runtime directory `${XDG_RUNTIME_DIR:-/tmp}/mincs-uml-<12-hex-id>` (using fixed `umid=vm` so the socket path is always `<sockdir>/vm/mconsole`, ~48 bytes), records its path in `$MINC_TMPDIR/vm.sockdir`, and cleans it up on exit.

### 6.4 Component-by-Component MINCS Changes

| File | Responsibility & Changes |
| :--- | :--- |
| **`libexec/minc-mconsole` (new)** | Pure POSIX client for UML `mconsole` v2 datagram protocol (`checkpoint`, `version`, `halt`, `stop`, `go`). |
| **`libexec/minc-moult`** | 1. Pass explicit `umid=vm` and short `uml_dir` recorded in `$MINC_TMPDIR/vm.sockdir`.<br>2. Save `$MINC_TMPDIR/vm.meta` (`mem`, `vmlinuz_sha256`, `MINC_UM_SECCOMP`).<br>3. When `MINC_UML_RESTORE` is set, append `uml_restore=$MINC_UML_RESTORE/uml/vmstate.img` and `uml_restore_ready=$MINC_TMPDIR/uml-restore.ok` to `vmlinuz.um` argv.<br>4. Ensure background `-B` runs append cleanly (`1>> "$MINC_TMPDIR/log"`) on restore. |
| **`libexec/minc-exec`** | 1. Add `MINC_UML_RESTORE` branch (parallel to `MINC_CRIU_RESTORE`): re-enter rootless user/mount/net namespaces, re-attach `pasta` (with any overridden `-p` port mappings!), mount OverlayFS via `minc-coat`, and launch `minc-moult` in restore mode.<br>2. Skip or gracefully degrade host `minc-cage` cgroup creation when `MINC_QEMU=1` in rootless mode so `--mem-limit 256M` sizes UML's `mem=256M` without failing on non-delegated systemd user slices. |
| **`libexec/minc-porter`** | 1. **`cmd_checkpoint`**: When `MINC_QEMU=1` and `MINC_ARCH=um`, bypass root/CRIU checks and dispatch to `cmd_checkpoint_uml()`: validate `-B` + persistent dir, invoke `minc-mconsole checkpoint "$CKPT_IMG" [leave-running]`, snapshot `storage/` (for `--leave-running` or named checkpoints), wait for `vmlinuz.um` exit (in stop mode), and write `meta` with `backend='uml'`.<br>2. **`cmd_restore`**: Read `backend` from `meta`; if `uml`, bypass root/CRIU checks and dispatch to `cmd_restore_uml()`: verify `vmlinuz.um` SHA256 matches `meta`, restore `storage/` if snapshotted, apply `-p` / `-b` / `--name` overrides, launch `minc-exec` with `MINC_UML_RESTORE`, and wait synchronously for `$CDIR/uml-restore.ok`.<br>3. **`export` / `import`**: Support `checkpoint/uml/` in `.tar.gz` archives (`mincs-checkpoint.meta` carries `backend='uml'`).<br>4. **`cmd_migrate`**: For `uml` containers, run rootless `--cold` migration over multiplexed SSH (`ControlMaster`) **without `--remote-sudo` or `criu`**: probe remote `vmlinuz.um` SHA256 + arch, sync missing base layers, pre-sync `storage/`, checkpoint UML locally, transfer final `storage/` delta + `uml/vmstate.img` + `meta`, and invoke remote `marten _migrate finish` (which runs `cmd_restore_uml`). |
| **`libexec/minc-farm` & `minc-appraiser`** | Detect `checkpoints/*/uml` alongside `checkpoints/*/criu`; exclude `.minc-orphan` and `.hostfs_deleted_*` during `minc-farm commit`. |
| **`ermine-breeder`** | For `ARCH=um`, enable `CONFIG_SWAP=y`, `CONFIG_HIBERNATION=y`, `CONFIG_HIBERNATION_COMP_LZ4=y`, `CONFIG_UML_CHECKPOINT=y` (and apply/track `ermine/patches/` if building from upstream tarball instead of pre-patched `KERNEL_DIR`). |

### 6.5 Networking & Port Remapping Across Restore / Cold Migration

In rootless `--um -p 18080:8080`, `minc-exec` attaches `pasta -I umlnet0 -a 10.0.2.100 -n 24 -g 10.0.2.2 -t 18080:8080` to the container's unprivileged netns, and `minc-moult` bridges `umlnet0` to `umlv0`/`umlv1` for UML's `vec0:transport=raw,ifname=umlv1`.

Because the guest IP (`10.0.2.100/24`) is fixed inside UML's network stack while host port forwarding lives outside in `pasta`:
- On `marten restore -p 18081:8080`, `minc-exec` simply starts a new `pasta` with `-t 18081:8080` in the new netns, and `vector_kern.c`'s `.restore()` binds `vec0` to the new `umlv1`.
- All guest listening sockets (`0.0.0.0:8080`, `10.0.2.100:8080`) and in-container loopback (`127.0.0.1`) TCP connections survive intact, and the server immediately accepts traffic on host port `18081`.

---

## 7. Security, Compatibility & Edge-Case Analysis

| Edge Case | Handling |
| :--- | :--- |
| **Different `vmlinuz.um` binary between checkpoint & restore** | Kernel hibernation header stores build-ID / `.text` checksum, and `meta` stores `vmlinuz_sha256`. Mismatch fails fast with a clear error before touching memory. |
| **Container `--leave-running` storage consistency** | To guarantee `storage/` matches the exact frozen memory state during `--leave-running`, `hostfs` flushes dirty pages in `.freeze`, or `marten checkpoint` can optionally pause via `mconsole` / copy `storage/` while frozen (using an optional `post-snapshot` wait or `sync` before thaw). |
| **Stale `vmlinuz.um` orphan files after crash (`SIGKILL`)** | On fresh container start (not restore), `minc-core` cleans `$MINC_TMPDIR/storage/.minc-orphan/` if no checkpoint references it. |
| **Rootless `fuse-overlayfs` + `hostfs` inode collision** | Preserved as-is: `minc-coat` already pre-creates `storage/{dev,proc,sys,tmp}`; `.minc-orphan` also lives in `storage/` (unique upperdir inodes). |
| **`hostfs` open file deleted externally on host** | If an external host process deletes a bound file before restore, `hostfs_pm_restore()` logs a clear warning and marks that inode invalid rather than panicking the kernel. |
| **Repeated Checkpoint -> Restore -> Checkpoint** | Guaranteed because `mconsole` socket, `epollfd`, `physmem_fd`, `random_fd`, and `stub_exe_fd` all live in `__nosavedata` and are re-registered on restore. |

---

## 8. Implementation & Verification Plan

### Step 1: Kernel Implementation (`$HOME/ksrc/linux`)
1. Create branch from `mhiramat.org/topic/um-fix-free-irq`:
   ```sh
   git -C "$HOME/ksrc/linux" checkout -b mhiramat.org/topic/um-hibernation-checkpoint mhiramat.org/topic/um-fix-free-irq
   ```
2. Implement the 6 kernel commits listed in Section 5.1.
3. Build `vmlinuz.um` via `./ermine-breeder --arch um rebuild` (pointing `ermine.config` / `work/linux/linux` at the patched tree).

### Step 2: Kernel Smoke Verification (Standalone `vmlinuz.um`)
Verify directly on `vmlinuz.um` (unprivileged user, no CRIU):
1. Boot `vmlinuz.um` with a loop printing an in-memory counter, holding an open pipe, an open regular file on `hostfs`, and an **unlinked-but-open file** on `hostfs`.
2. Send `mconsole checkpoint /tmp/test.ckpt` -> verify `vmlinuz.um` exits cleanly and `/tmp/test.ckpt` is compact (~10–15 MiB).
3. Launch fresh `vmlinuz.um ... uml_restore=/tmp/test.ckpt` (even with `hostfs=` pointing to a **copied directory**) -> verify counter resumes seamlessly, pipe and both FDs (regular + unlinked) remain readable, `date` syncs to host wall-clock, and a **second** `mconsole checkpoint` succeeds.
4. Repeat with `leave-running` flag -> verify source continues AND cloned restore diverges cleanly.

### Step 3: MINCS Integration & Automated Test Suite
1. Implement `libexec/minc-mconsole`, `minc-moult`, `minc-exec`, `minc-porter`, `minc-farm`, `minc-appraiser`, and `ermine-breeder` updates in atomic commits.
2. Add `test.d/04_features/18_uml_checkpoint_restore.sh` (running **rootless** — no `# requires: root`!) covering:
   - `minc --um -B` + `marten checkpoint` + `marten lc` (`CHECKPOINTED`) + `marten inspect --json` (`"backend": "uml"`) + `marten restore`
   - In-memory state, regular open file, and unlinked-but-open file on `hostfs`
   - `--leave-running` snapshot + named checkpoints (`--list`, `--rm`)
   - `--export` / `--import` round-trip
   - Listening TCP server over rootless `pasta` (`-p 18080:8080`) restored with overridden port (`-p 18081:8080`)
   - Repeated checkpoint -> restore -> checkpoint -> restore
   - Rootless `marten migrate --cold` to a separate `--remote-mincs-dir` over localhost SSH (when SSH loopback is available)
3. Pass all existing gates:
   - `./runtests.sh test.d/04_features/00_posix_syntax.sh`
   - `./runtests.sh --rootless test.d/00_basic test.d/04_features`
