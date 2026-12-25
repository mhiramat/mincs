# MINCS

MINCS (Minimum Container Shellscripts) is a collection of shell scripts
for light-weight containers. Since MINCS just requires posix shell and
some tools, it is easy to run it even on busybox ( see [Ermine](#ermine) for busybox combination).

* [*minc*](#minc-usage) is a shell script (frontend) of mini-container script, which works as the chroot, but it also changes namespace.

* [*polecat*](#polecat-usage) is a shell script to build a self-executable containered application.

* [*marten*](#marten-usage) is a shell script to manage uuid-based containers and images.

* [*ermine*](#ermine) is a micro linux bootimage for qemu. MINCS has *ermine-breeder* to build ermine (vmlinuz and initramfs.)

## Documentation

For architecture, design philosophy, and detailed implementation walkthroughs:

- **English**:
  - [Architecture & Design Philosophy](docs/DESIGN.md)
  - [Frontend CLIs (`minc`, `marten`, `polecat`, `ermine-breeder`)](docs/frontends.md)
  - [Backend Modules (`libexec/minc-*`, `libexec/ermine-ifup`)](docs/backends.md)
  - [Container Migration & SSH Setup Guide (CRIU)](docs/migration.md)
  - [Rootless, CRIU-less Checkpoint/Restore via UML (`--um`)](docs/rootless-um-snapshot.md)
  - [Rootless, CRIU-less Checkpoint/Restore & Live Migration via QEMU (`--qemu`)](docs/rootless-qemu-snapshot.md)
- **日本語**:
  - [設計思想とアーキテクチャ](docs/ja/DESIGN.md)
  - [フロントエンド CLI (`minc`, `marten`, `polecat`, `ermine-breeder`)](docs/ja/frontends.md)
  - [バックエンドモジュール (`libexec/minc-*`, `libexec/ermine-ifup`)](docs/ja/backends.md)
  - [コンテナマイグレーション・SSH 設定ガイド (CRIU)](docs/ja/migration.md)
  - [ルートレス・CRIU レス Checkpoint/Restore ガイド (`--um`)](docs/ja/rootless-um-snapshot.md)
  - [ルートレス・CRIU レス Checkpoint/Restore & Live Migration ガイド (`--qemu`)](docs/ja/rootless-qemu-snapshot.md)

## Pre-requisites

### Core runtime (`minc`)
- POSIX shell (`dash`, `bash`, BusyBox `ash`, etc.)
- `coreutils`
- `util-linux` (>= 2.24 for basic usage; >= 2.28 for `setpriv` / rootless; >= 2.35 for `--map-current-user --keep-caps` keep-id rootless; >= 2.38 for `--map-auto` multi-UID rootless; provides `unshare`, `setpriv`, `nsenter`, `flock`, `pivot_root`)
- OverlayFS (Linux >= 5.11 recommended for kernel-native `userxattr` rootless OverlayFS)
- Or, BusyBox (>= 1.25 with `setpriv` enabled) for minimal / Ermine environments

### Optional feature dependencies
- **Networking (root)**: `iproute2`, `nftables` (preferred) or `iptables`, optional `bridge-utils`
- **Rootless containers**: `uidmap` (`newuidmap`/`newgidmap` for multi-UID mapping), `passt` (`pasta`, preferred) or `slirp4netns` (for rootless `--net`/`-p`), `fuse-overlayfs` (fallback on kernels < 5.11)
- **Image management (`marten`)**: `curl`, `jq`, `tar`, optional `debootstrap`
- **Checkpoint/Restart & Migration (`marten checkpoint`/`restore`/`migrate`)**:
  - **Rootless QEMU (`--qemu`, no CRIU/root required)**: `qemu-system`, `socat` (or `python3`), `jq`, `virtiofsd >= 1.13` (default `virtiofs` mode) or `mksquashfs` + `mke2fs` + `qemu-img` (`MINC_QEMU_FS=blk` mode for unlinked open FDs, CoW snapshots, and live Pre-Copy migration) (see [Rootless QEMU C/R & Live Migration Guide](docs/rootless-qemu-snapshot.md) / [日本語](docs/ja/rootless-qemu-snapshot.md))
  - **Rootless UML (`--um`, no CRIU/root required)**: checkpoint-enabled `vmlinuz.um` (`CONFIG_UML_CHECKPOINT=y`), `socat` (or `python3`), `pasta` (for `-p` port forwarding/rebinding), `openssh-client` / `openssh-server` (see [Rootless UML Checkpoint/Restore Guide](docs/rootless-um-snapshot.md) / [日本語](docs/ja/rootless-um-snapshot.md))
  - **Standard containers (root + CRIU)**: `criu` (with kernel OverlayFS), `openssh-client` / `openssh-server`, optional `rsync` (see [Container Migration & SSH Setup Guide](docs/migration.md) / [日本語](docs/ja/migration.md))
- **Self-executable bundler (`polecat`)**: `squashfs-tools` (`mksquashfs`, `unsquashfs`), `strace`, `binutils` (`objdump`, `readelf`), optional `squashfuse` (for rootless execution)
- **Cross-arch & Micro-VM (`--cross`, `--qemu`)**: `qemu-user-binfmt` (or `qemu-user-static` on older Debian/Ubuntu), `qemu-system`, optional `virtiofsd` (for high-speed `virtiofs` sharing; falls back to 9p)
- **Signed packages (`sigpack`)**: `openssl`

## Install MINCS

### Installing dependent packages

On Debian / Ubuntu:

```sh
# Core + networking + marten
sudo apt install util-linux iproute2 nftables curl jq

# Optional: full rootless support (multi-UID, networking, FUSE fallbacks)
sudo apt install uidmap passt fuse-overlayfs squashfuse

# Optional: polecat, micro-VM (QEMU + virtiofs), and cross-arch
# (Use qemu-user-static instead of qemu-user-binfmt on older Debian/Ubuntu)
sudo apt install squashfs-tools strace binutils qemu-system-x86 virtiofsd qemu-user-binfmt
```

On Fedora / RHEL-based distributions:

```sh
# Core + networking + marten
sudo dnf install util-linux iproute nftables curl jq

# Optional: full rootless support
sudo dnf install shadow-utils passt fuse-overlayfs squashfuse

# Optional: polecat and micro-VM
sudo dnf install squashfs-tools strace binutils qemu-system-x86 virtiofsd
```

### Installing MINCS scripts

You can run commands in MINCS without installing, or install them using `install.sh`.
By default, `install.sh` installs MINCS for the current user under `$HOME/.local/` (commands into `$HOME/.local/bin/`, helpers into `$HOME/.local/libexec/`, and bash-completion scripts into `$HOME/.local/share/bash-completion/completions/`), requiring no `sudo`:

```sh
 $ cd mincs
 $ ./install.sh
```

Pass `--no-completion` to skip installing bash-completion scripts (override destination with `COMPLETION_DIR`).
When running commands directly from a git checkout without installing, source the loader script in your shell:

```sh
 $ source ./samples/completion/mincs.bash
```

To also install the MINCS Antigravity agent skills (`minc-sandbox`, `minc-polecat`, `minc-service`, `minc-cross-arch`) into `~/.gemini/config/skills/`:

```sh
 $ ./install.sh --skill
```

For a system-wide installation under `/usr/local/`:

```sh
 $ sudo ./install.sh --system
```

You can also override the target prefix explicitly with `PREFIX`:

```sh
 $ sudo PREFIX=/usr ./install.sh
```

To uninstall, pass `--uninstall` (with `--system`, `--skill`, or `PREFIX` matching how you installed it):

```sh
 $ ./install.sh --uninstall --skill
```


## minc usage

` minc [options] [command [arguments]] `

### Options

* -h or --help  
       Show help message

* -k or --keep  
       Keep the temporary directory

* -t or --tempdir *DIR*  
       Set DIR for temporary directory (imply -k)

* -r or --rootdir *DIR*|*UUID*|*NAME*  
       Set DIR for original root directory

* -b or --bind *HOSTPATH*:*PATH*  
       Bind HOSTPATH to PATH inside container.
       The PATH must be an absolute path.

* -B or --background  
       Run container in background. The output of stdout and stderr are
       stored under tempororary directory.

* -X or --X11  
       Export local X11 unix socket. If XAUTHORITY is defined, this
       exports it too. (no need to setup xhost)

* -n or --net *[MODE]*  
       Use network namespace (IP address is assigned). MODE can be specified
       as a option. Currently available MODE is *raw[,IF]* and *dens*.
       In raw mode, minc makes new namespace but do nothing. In dens mode,
       minc generate bridge and veth pair and masquerade the network.

* -p or --port *PORT1[:PORT2[:PROTO]]*  
       Map host PORT1 to container PORT2 of PROTO (tcp or udp)

* -c or --cpu *BITMASK*  
       Set runnable CPU bitmask

* --name *UTSNAME*  
       Set container's utsname

* --user *USERSPEC*  
       Run command as given uid:gid. In rootless mode, `minc` preserves the
       invoking user's UID:GID by default (keep-id); pass `--user 0` to run as
       virtual root inside the container.

* --cross *arch*  
       Run command with given arch (require setting up qemu-user-mode)

* --arch *arch*  
       Same as --cross.

* --nopriv *rootdir*  
       Run command in given rootfs without root privilege

* --qemu  
       Run command in Qemu (like Clear Container, see [Ermine](#ermine))

* --nocaps *CAPLIST*  
       Drop capabilities (e.g. cap_sys_admin)

* --pivot  
       Use pivot\_root forcibly instead of chroot. This requires chroot and
       umount installed on container's rootfs.

## marten usage

` marten <command> [arguments...]`

### Command

* lc or list *[-l|--long] [-v|--wide]*  
	List containers (`-v`/`--wide` adds image, IPv4, ports, and checkpoint count)

* li or images  
	List images

* inspect *[--json] UUID [UUID...]*  
	Show detailed metadata and runtime status for one or more containers

* rm *UUID*  
	Remove specified container

* import *DIR*|*DOCKERIMAGE*  
	Import DIR or DOCKERIMAGE as an image

* pull *[--arch ARCH] [--name NAME] DOCKERTAG*  
	Import Docker image from dockerhub (without docker; supports cross-arch OCI manifests)

* commit *UUID*  
	Commit specified container to image

* checkpoint *[OPTIONS] UUID [NAME]*  
	Checkpoint a running background container via CRIU (root), UML (`--um`, rootless), or QEMU (`--qemu`, rootless QMP + `blk` CoW) (supports `--leave-running`, `--pre-dump`, `--export FILE|-`, `--standalone`, `--list`, `--rm`)

* restore *[OPTIONS] [UUID [NAME]]*  
	Restore a checkpointed container (CRIU, UML, or QEMU; supports `--import FILE|-`, `--no-start`, `--name`, `--bind`, `--port`, `--net`)

* migrate *[OPTIONS] UUID [USER@]HOST [NAME]*  
	Migrate a running container over SSH (`--live` default for CRIU and QEMU `MINC_QEMU_FS=blk`, `--cold` for UML / QEMU `virtiofs`; see [QEMU Rootless C/R & Live Migration Guide](docs/rootless-qemu-snapshot.md), [UML Rootless C/R Guide](docs/rootless-um-snapshot.md), and [CRIU Migration Guide](docs/migration.md))

* rename *UUID* *NAME*  
	Rename given UUID container to NAME

* renamei *UUID* *NAME*  
	Rename given UUID image to NAME

* tag *UUID* *NAME*  
	An alias of renamei (for image)

### Opitons

* -h or --help  
       Show help message

* --long  
       Show full 64-character IDs with `li`/`lc`

* -v or --wide  
       Show extra columns (`IMAGE`, `IPV4`, `PORTS`, `CKPTS`) with `lc`

### Mixed example of minc and marten

```sh
 $ sudo debootstrap stable debroot
 $ sudo marten import debroot
c45554627579e3f7aed7ae83a976ed37b5f5cc76be1b37088f4870f5b212ae35
 $ sudo minc -r c455 /bin/bash
```

### Mixed example of minc and Docker :)

```sh
 $ sudo docker save centos | gzip - > centos.tar.gz
 $ sudo marten import centos.tar.gz
Importing image: centos
511136ea3c5a64f264b78b5433614aec563103b4d4702f3ba7d4d2698e22c158
5b12ef8fd57065237a6833039acc0e7f68e363c15d8abb5cacce7143a1f7de8a
8efe422e6104930bd0975c199faa15da985b6694513d2e873aa2da9ee402174c
 $ sudo marten images
ID              SIZE    NAME
511136ea3c5a    4.0K    (noname)
5b12ef8fd570    4.0K    (noname)
8efe422e6104    224M    centos
 $ sudo minc -r centos /bin/bash
```
Or, you can now download docker image from marten directly.

```sh
 $ sudo marten pull ubuntu
Trying to pull library/ubuntu:latest
Downloading manifest.json
Downloading config.json
######################################################################## 100.0%
Downloading sha256:c62795f78da9ad31d9669cb4feb4e8fba995a299a0b2bd0f05b10fdc05b1f35e
######################################################################## 100.0%
Downloading sha256:d4fceeeb758e5103c39daf44c73404bf476ef6fd6b7a9a11e2260fcc1797c806
######################################################################## 100.0%
Downloading sha256:5c9125a401ae0cf5a5b4128633e7a4e84230d3eb4c541c661618a70e5d29aeff
######################################################################## 100.0%
Downloading sha256:0062f774e9942f61d13928855ab8111adc27def6f41bd6f7902c329ec836882b
######################################################################## 100.0%
Downloading sha256:6b33fd031facf4d7dd97afeea8a93260c2f15c3e795eeccd8969198a3d52678d
######################################################################## 100.0%
Pulled. Importing image: library/ubuntu
c62795f78da9ad31d9669cb4feb4e8fba995a299a0b2bd0f05b10fdc05b1f35e
d4fceeeb758e5103c39daf44c73404bf476ef6fd6b7a9a11e2260fcc1797c806
5c9125a401ae0cf5a5b4128633e7a4e84230d3eb4c541c661618a70e5d29aeff
0062f774e9942f61d13928855ab8111adc27def6f41bd6f7902c329ec836882b
6b33fd031facf4d7dd97afeea8a93260c2f15c3e795eeccd8969198a3d52678d
```

### Checkpoint, Restore & Migration (Rootless QEMU / Rootless UML / CRIU)

`marten` supports stateful checkpoint, restore, snapshotting, and SSH migration via `libexec/minc-porter` across three backends:

1. **Rootless QEMU (`--qemu`, no `sudo`, no CRIU, unmodified upstream kernel)** — supports `virtiofs` C/R (default) as well as `MINC_QEMU_FS=blk` (rootless SquashFS lowers + sparse `ext4`-in-`qcow2` upper) for unlinked open FDs, instant CoW snapshots / branching clones, and **Live Pre-Copy Migration (~10 ms downtime)**. See the **[Rootless QEMU C/R & Live Migration Guide](docs/rootless-qemu-snapshot.md)** ([日本語ガイド](docs/ja/rootless-qemu-snapshot.md)).

```sh
# Start a rootless QEMU container in blk mode (no sudo, no CRIU!)
MINC_QEMU_FS=blk minc --qemu -r alpine -B --name web --mem-limit 256M --cpus 1 \
  -p 18080:8080 sh -c 'while true; do printf "HTTP/1.0 200 OK\r\n\r\nhello\n" | nc -l -p 8080; done'

# Instant live CoW snapshot + standalone export -> concurrent branch clone
marten checkpoint --leave-running --export /tmp/web-v1.tar.gz --standalone web v1
marten restore --import /tmp/web-v1.tar.gz --name web-clone -p 18082:8080

# Rootless Live Pre-Copy Migration over a single SSH connection with port rebinding
marten migrate --live -p 18081:8080 web user@hostB
```

2. **Rootless UML (`--um`, no `sudo`, no CRIU, no QEMU/KVM)** — lightweight (~3–4 MiB) hibernation checkpoints & cold SSH migration using a checkpoint-enabled `vmlinuz.um`. See the **[Rootless UML C/R Guide](docs/rootless-um-snapshot.md)** ([日本語ガイド](docs/ja/rootless-um-snapshot.md)).

3. **Native CRIU (root + kernel OverlayFS)** — integrates with [CRIU](https://criu.org/) for host-native containers. For full host prerequisites, CRIU installation, and destination SSH / `sudoers` configuration, see the **[Container Migration & SSH Setup Guide](docs/migration.md)** ([日本語ガイド](docs/ja/migration.md)).

```sh
# Start a background container
sudo minc -r ubuntu -B --name myweb -n dens -p 8080:80 /usr/sbin/nginx -g 'daemon off;'

# Suspend (checkpoint) and resume (restore) locally
sudo marten checkpoint myweb
sudo marten lc                 # STATUS: CHECKPOINTED
sudo marten restore myweb

# Snapshot without stopping and list/remove checkpoints
sudo marten checkpoint --leave-running myweb snap1
sudo marten checkpoint --list myweb
sudo marten checkpoint --rm myweb snap1

# Live-migrate to another host over SSH (default) or use --cold to skip pre-dump
sudo marten migrate --remote-sudo myweb minc-migrator@hostB
sudo marten migrate --cold --remote-sudo myweb minc-migrator@hostB
sudo marten migrate --iterations 3 --rollback --remote-sudo myweb minc-migrator@hostB

# Or export/import manually over an SSH pipe
sudo marten checkpoint --standalone --export - myweb | \
  ssh hostB "sudo marten restore --import - --port 8080:80"
```


## polecat usage

` polecat [options] <rootdir> <command> `

### Options

* -h or --help  
       Show help message

* -o or --output *FILE*  
       Output to FILE instead of *polecat-out.sh*

* -s or --script *FILE*  
       Use FILE as build script (`COMMAND`, `RMDIRS`, `MKDIRS`, `EXCLUDE_PATHS`, `TRAP_ENV`, `SQUASHFS_COMP`, `install_command()`, and optional non-interactive `test_command()`)

* -f or --format *FORMAT*  
       Output format: `sh` (default self-executable), `squashfs`/`sfs`, or `tgz`

* --comp *ALGO*  
       SquashFS compressor (`auto` prefers `zstd` when available, else `gzip`; supports `zstd`, `gzip`, `lz4`, `lzo`, `xz`, `lzma`, `none`)

* --exclude *PATTERN*  
       Exclude matching container path globs from the bundle (repeatable)

* -e or --env *KEY=VAL* / --keep-env  
       Inject env vars during trapping (`polecat` defaults to `LC_ALL=C`/`LANG=C` and scrubs host proxy vars unless `--keep-env` is given)

* --arch / --cross *ARCH*  
       Build a cross-architecture bundle (uses `qemu-user-binfmt` / `qemu-user-static` on foreign hosts, runs natively on matching hosts)

* --ignore-state  
       Ignore non-zero exit status during dependency trapping (useful for servers stopped by signal)

### Examples

To build an executable container (works both as root and rootless):

```sh
 $ polecat -o ./my-ps.sh / /bin/ps
```

You'll see `my-ps.sh` in the current directory, which is a self-executable
container accepting `minc`-compatible runtime flags (`-b`, `-p`, `-n`, `-B`,
`-e`, `-w`, `--readonly`, `--arch`, `-- <args>`):

```sh
 $ ./my-ps.sh --info
 $ ./my-ps.sh -B -p 18080:8080 -b ./sock:/run/app
```

## Ermine

Ermine is not a shell script, but it is a micro linux boot image which is
used for qemu container (minc --qemu). MINCS has a build script for ermine
called "ermine-breeder". You can build your own ermine on your machine.

### ermine-breeder usage

` ermine-breeder [command] [option(s)]`

### Commands

* build  
	Build ermine by using host toolchain (default)

* clean  
	Cleanup workdir

* selfbuild *[DIR]* *[OPT]*  
	Setup new rootfs and build (will need sudo)
	If *DIR* is given for rootfs, use the directory as new rootfs.

* testrun *[--arch <ARCH>]* *[DIR]*  
	Run qemu with ermine image

### Options

* --repack  
	Rebuild ermine image without cleanup workdir
	(only the kernel will be rebuilt)

* --rebuild  
	Rebuild ermine image with cleanup workdir

* --config *CONF_FILE*  
	Use *CONF_FILE* as config

* --arch *ARCH*  
	Build ermine for ARCH (`x86_64`, `i386`, `arm`, `arm64`, `powerpc`, `riscv`, `loongarch`, `s390`, `um`)

### Example

To build the ermine by ermine-breeder, you can choose either one of below.

- Install build tools for kernel and busybox (also static-linked glibc) on
  your environment by using apt/yum/dnf etc.
- Install debootstrap and setup sudo (since debootstrap requires root
  privilege)

If you choose the former, you'll just need to run `ermine-breeder`.
For latter, run `ermine-breeder selfbuild` to build it.

Under samples/ermine/, there are some example configs. E.g.

```
 $ ./ermine-breeder --config samples/ermine/smallconfig
```

This will build ermine with small-size configuration, result in less than 5MB.

Multi config files are also supported, so that you can combine different configs by giving multi --config CONF options. Note that settings in configs are overwritten by latter config.

## Building Cross-arch Rootfs

When you run minc with --arch/--cross option, you'll need a rootfs directory for the target architecture. One recommended way to get it is using cross-debootstrap which allow you to build debian-based cross-arch rootfs.
To setup it easily, there is a sample script. For example, if you would like to build a rootfs for arm, run below command.

```
$ sudo ./samples/scripts/build-debian-rootfs.sh ./rootfs/arm arm
```

This build debian jessie (debian 8) rootfs arm port under ./rootfs/arm directory. So after it finished, you can run minc as below;

```
$ sudo minc -r ./rootfs/arm --arch arm
```

### Known issues on major distros

- On Fedora 24/x86\_64, qemu-static's aarch64 setup has an [issue](https://bugzilla.redhat.com/show_bug.cgi?id=1394859). You must setup a binfmt config file for qemu-aarch64 to run with --cross aarch64.

- On Ubuntu 16.04/x86\_64, qemu-system's aarch64 will not work without installing qemu's UEFI image. (It seems that qemu-efi package doesn't help, you need to install it from pcbios directory in qemu's source code to /usr/share/qemu/)

- If you can't make it work, you can also build your own qemu-system-arm/aarch64 from source as below:

```
$ cd qemu
$ ./configure --target-list=arm-softmmu,aarch64-softmmu --enable-virtfs
$ make
```


## Troubleshooting

### `unshare: write failed /proc/self/uid_map: Operation not permitted` (Ubuntu 24.04+)

On Ubuntu 24.04 and newer distributions with `kernel.apparmor_restrict_unprivileged_userns = 1`, AppArmor blocks unprivileged user namespace creation for binaries that do not have an explicit `userns` profile (including `/usr/bin/unshare`).

**Recommended fix** — install the sample AppArmor profile from `samples/apparmor/unshare`:

```sh
sudo cp samples/apparmor/unshare /etc/apparmor.d/unshare
sudo apparmor_parser -r /etc/apparmor.d/unshare
```

**Alternative (temporary, for development machines)** — disable the sysctl restriction:

```sh
sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0
```

### Multi-UID operations (`apt`, `chown`, `--user`) fail in rootless mode

By default, rootless `minc` preserves your host UID:GID (`keep-id` mode) so you can access your own files (e.g. `~/.local`, X11/Wayland sockets, GUI apps) naturally without root privileges. To run commands as virtual root (UID `0`) or switch to other UIDs/GIDs, pass `--user 0` (or `--user UID:GID`). For multi-UID operations (`apt`, `chown`, alternate UIDs), ensure `uidmap` (`newuidmap` / `newgidmap`) is installed and your user has subordinate UID/GID ranges in `/etc/subuid` and `/etc/subgid` (e.g. `username:100000:65536`). When `util-linux >= 2.38` and `newuidmap` are available, `minc` automatically enables `unshare --map-auto`.

### Rootless Cgroup v2 resource limits fail (`not writable`)

Unprivileged users can only create cgroups under a delegated cgroup v2 subtree. Launch `minc` inside a delegated systemd user scope:

```sh
systemd-run --user --scope -p Delegate=yes ./minc --mem-limit 256M ...
```

### Rootless networking (`--net` / `-p`) reports missing tools

Rootless containers cannot create host bridges or `ip netns` objects. Install `passt` (provides `pasta`, preferred, supports `-p` port forwarding) or `slirp4netns`, or use `--net raw` for an isolated loopback-only network namespace.

## License

This program is released under the MIT License, see LICENSE.
