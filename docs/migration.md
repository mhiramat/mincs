# MINCS Container Migration & SSH Setup Guide

> **Navigation**: [README](../README.md) | [Architecture](./DESIGN.md) | [Frontend CLIs](./frontends.md) | [Backend Modules](./backends.md) | [Rootless UML C/R Guide](./rootless-um-snapshot.md) | [日本語版](./ja/migration.md)

This guide covers all prerequisites, CRIU installation/build steps, destination SSH server & `sudoers` configuration, and operational workflows for migrating running MINCS containers between hosts with `marten migrate`.

---

## 1. Overview: Cold vs. Live Migration

MINCS implements container migration in `marten` (`libexec/minc-porter`) over a **single multiplexed SSH connection (`ControlMaster`)**. Unlike multi-port schemes such as CRIU `page-server`, only **TCP port 22 (SSH)** needs to be reachable between the source and destination hosts.

| Mode | Flag | How it Works | Best For |
| :--- | :--- | :--- | :--- |
| **Live Migration** (Pre-Copy, default) | `--live` | Runs iterative `criu pre-dump --track-mem` passes (`--iterations N`, default `2`) and streams each memory snapshot over SSH *while the container keeps running*, then stops briefly for the final dirty-page delta and resumes on destination. Automatically falls back to `--cold` if `mem_dirty_track` is unavailable or `pre-dump` fails. | Most workloads; minimizes stop-and-copy downtime without manual tuning. |
| **Cold Migration** | `--cold` | Pre-syncs missing base image layers and `storage/` while running, then freezes/dumps the container, transfers final deltas + CRIU images, and resumes on destination. | Strictly single-pass dump when extra memory/disk overhead of `pre-dump` is undesirable. |

```text
Source Host (Host A)                       Destination Host (Host B / SSH)
====================                       ===============================
1. probe (arch, CRIU, dirty_track, rsync)  -->  marten _migrate probe
2. Sync missing base image layers          -->  marten _migrate recv-layer
3. Initialize destination container        -->  marten _migrate init
4. Pre-sync storage/ (while running)       -->  rsync / marten _migrate recv-subdir
5. [--live] Iterative criu pre-dump (1..N) -->  marten _migrate recv-subdir predump
   --- Short stop-and-copy window ---
6. Final criu dump (stops source)
7. Transfer final storage/ + meta + criu/  -->  marten _migrate recv-subdir
8. Wait for post-resume confirmation       <--  marten _migrate finish (restore)
```

---

## 2. Host Prerequisites & Software Installation

Both **source** and **destination** hosts must satisfy the following requirements:

1. **Matching CPU architecture**: `uname -m` must match (e.g., `x86_64` -> `x86_64`, `aarch64` -> `aarch64`).
2. **Linux kernel support**:
   - `CONFIG_CHECKPOINT_RESTORE=y` (and `CONFIG_NAMESPACES`, `CONFIG_OVERLAY_FS`, `CONFIG_USER_NS`)
   - For `--live` (`pre-dump --track-mem`): `CONFIG_MEM_SOFT_DIRTY=y` (verified via `criu check --feature mem_dirty_track`)
   - Compatible kernel versions (or newer destination kernel); container rootfs must use kernel OverlayFS (not FUSE) and `pivot_root` (not `chroot` fallback).
3. **Required runtime packages** (both hosts):
   - `util-linux`, `iproute2`, `nftables` (or `iptables`), `tar`, `jq`, `curl`
   - `openssh-client` (source), `openssh-server` (destination)
   - `rsync` (recommended on both hosts for fast incremental `storage/` transfer; falls back automatically to `tar` over SSH if absent)
4. **Privileges**: CRIU dump/restore requires **root privileges** (`sudo` on source, root or `sudo -n` on destination).
5. **Container eligibility**:
   - Launched in background mode (`-B` / `--background`)
   - Persistent storage (`marten` image `-r <image>`, or `-k`/`-t`)
   - Standard native container (not `--um` or `--qemu`); for **rootless, CRIU-less checkpoint/restore and migration** without `sudo`, see [Rootless QEMU C/R & Live Migration Guide](./rootless-qemu-snapshot.md) (`--qemu`, supports `--live`) or [Rootless UML Checkpoint/Restore Guide](./rootless-um-snapshot.md) (`--um`, cold migration)

### 2.1 Installing MINCS System-Wide

Install MINCS into `/usr/local/bin` and `/usr/local/libexec` on **both** hosts so `sudo` and non-interactive SSH sessions find `marten` in the default `PATH`:

```sh
sudo ./install.sh --system
```

Verify:

```sh
command -v marten
# -> /usr/local/bin/marten
```

### 2.2 Installing or Building CRIU

#### Option A: Distribution Package

On distributions that ship `criu` (e.g., Debian, Fedora, RHEL):

```sh
# Debian
sudo apt update && sudo apt install -y criu

# Fedora / RHEL
sudo dnf install -y criu
```

#### Option B: Building CRIU from Source (Ubuntu 24.04+ / Latest Upstream)

If your distribution repository does not provide `criu` (or you need CRIU >= 4.x):

```sh
# 1. Install build dependencies (Ubuntu / Debian)
sudo apt update && sudo apt install -y \
  build-essential pkg-config git \
  protobuf-c-compiler libprotobuf-c-dev \
  protobuf-compiler libprotobuf-dev python3-protobuf \
  libnl-3-dev libnl-route-3-dev libnet1-dev \
  libcap-dev libbsd-dev libaio-dev uuid-dev \
  libgnutls28-dev libnftables-dev liblz4-dev

# 2. Clone and build CRIU
git clone https://github.com/checkpoint-restore/criu.git
make -C criu -j"$(nproc)" criu/criu

# 3. Install into /usr/local/sbin/criu (or pass --remote-criu / MINC_CRIU_BIN)
sudo make -C criu install-criu
```

> **Note**: `sudo` resets `PATH` on many systems (`secure_path`). Ensure `criu` is installed in `/usr/sbin`, `/usr/local/sbin`, `/usr/bin`, or `/usr/local/bin` (MINCS automatically appends `/usr/sbin` and `/sbin`), or specify `--remote-criu /path/to/criu`.

#### Verify CRIU Kernel Support

Run on **both** hosts:

```sh
sudo criu check
# Expected: "Looks good." (exit code 0)

sudo criu check --feature mem_dirty_track
# Exit code 0 -> --live pre-copy migration is supported
# Non-zero    -> only --cold migration is supported
```

---

## 3. Destination SSH Server Configuration

`marten migrate` runs non-interactively (`ssh -o BatchMode=yes`), so password prompts are disabled and SSH key authentication is required.

### 3.1 Install & Enable `openssh-server`

On the destination host:

```sh
sudo apt install -y openssh-server
sudo systemctl enable --now ssh
```

Ensure firewall rules permit TCP port `22` from the source host (no extra CRIU ports are needed):

```sh
# Example with ufw
sudo ufw allow from <SOURCE_IP> to any port 22 proto tcp
```

### 3.2 Option A (Recommended): Dedicated User + Least-Privilege `sudoers`

Using a dedicated non-root SSH account (`minc-migrator`) with a tightly scoped `sudoers` rule avoids exposing direct `root` SSH login.

1. **Create the dedicated user on the destination host**:

   ```sh
   sudo useradd -r -m -s /bin/sh minc-migrator
   sudo install -d -m 700 -o minc-migrator -g minc-migrator /home/minc-migrator/.ssh
   ```

2. **Install the source host's SSH public key**:

   On the source host (under the account that runs `sudo marten migrate`, e.g. `/root/.ssh/id_ed25519` or a dedicated operator key):

   ```sh
   sudo ssh-keygen -t ed25519 -N "" -f /root/.ssh/id_mincs_migrate
   sudo cat /root/.ssh/id_mincs_migrate.pub
   ```

   Append that public key on the destination host:

   ```sh
   cat << 'EOF' | sudo tee -a /home/minc-migrator/.ssh/authorized_keys
   ssh-ed25519 AAAA... mincs-migrate
   EOF
   sudo chmod 600 /home/minc-migrator/.ssh/authorized_keys
   sudo chown minc-migrator:minc-migrator /home/minc-migrator/.ssh/authorized_keys
   ```

3. **Harden SSH access for `minc-migrator` (optional, recommended)**:

   Create `/etc/ssh/sshd_config.d/90-mincs-migrate.conf`, validate, and reload `sshd`:

   ```sh
   cat << 'EOF' | sudo tee /etc/ssh/sshd_config.d/90-mincs-migrate.conf
   Match User minc-migrator
       PasswordAuthentication no
       KbdInteractiveAuthentication no
       PubkeyAuthentication yes
       AllowTcpForwarding no
       X11Forwarding no
       AllowAgentForwarding no
   EOF
   sudo sshd -t && sudo systemctl reload ssh
   ```

4. **Configure passwordless least-privilege `sudoers`**:

   Create `/etc/sudoers.d/mincs-migrate` (adjust paths if installed under `/usr/bin` instead of `/usr/local/bin`), set permissions to `0440`, and validate with `visudo -cf`:

   ```sh
   cat << 'EOF' | sudo tee /etc/sudoers.d/mincs-migrate
   minc-migrator ALL=(root) NOPASSWD: /usr/local/bin/marten, /usr/bin/rsync
   EOF
   sudo chmod 440 /etc/sudoers.d/mincs-migrate
   sudo visudo -cf /etc/sudoers.d/mincs-migrate
   ```

   > **Security note**: `marten migrate --remote-sudo` passes `--mincs-dir` and `--criu` as CLI arguments to `marten _migrate` rather than relying on environment variables, so standard `sudo` `env_reset` hardening stays intact. If you omit `/usr/bin/rsync` from `sudoers`, MINCS automatically falls back to streaming `storage/` via `tar` through `marten _migrate recv-subdir`.

### 3.3 Option B (Lab / Isolated Network): Key-Only `root` SSH

In trusted lab environments, you can SSH directly as `root` with key-only authentication in `/etc/ssh/sshd_config.d/90-mincs-root.conf`:

```sh
cat << 'EOF' | sudo tee /etc/ssh/sshd_config.d/90-mincs-root.conf
PermitRootLogin prohibit-password
PasswordAuthentication no
EOF
sudo sshd -t && sudo systemctl reload ssh
```

Then place the operator's public key in `/root/.ssh/authorized_keys` (`0600`). In this mode `--remote-sudo` is not required.

### 3.4 First-Time Host Key Verification

Because `marten migrate` sets `BatchMode=yes`, add the destination host's SSH fingerprint to `known_hosts` once beforehand:

```sh
sudo ssh -i /root/.ssh/id_mincs_migrate minc-migrator@hostB true
```

---

## 4. Usage & Examples

### 4.1 Preflight Check (`--check`)

Verify SSH login, `sudo`, CRIU health, `mem_dirty_track`, architecture, and missing base image layers without touching the running container:

```sh
sudo marten migrate --check --remote-sudo -i /root/.ssh/id_mincs_migrate \
  myweb minc-migrator@hostB
```

### 4.2 Live Migration (Default)

Migrates a running container with iterative `pre-dump` (automatically falling back to `--cold` if `mem_dirty_track` is unsupported), preserving the source container in `CHECKPOINTED` state:

```sh
sudo marten migrate --remote-sudo -i /root/.ssh/id_mincs_migrate \
  myweb minc-migrator@hostB
```

### 4.3 Live Migration with Explicit Options & Automatic Rollback

Tune iteration count / mode, roll back automatically if destination restore fails, and remove the source container only after destination startup succeeds:

```sh
sudo marten migrate --iterations 3 --pre-dump-mode read \
  --rollback --remove-source \
  --remote-sudo -i /root/.ssh/id_mincs_migrate \
  myweb minc-migrator@hostB
```

### 4.4 Cold Migration (`--cold`, Skip `pre-dump`)

```sh
sudo marten migrate --cold --remote-sudo -i /root/.ssh/id_mincs_migrate \
  myweb minc-migrator@hostB
```

### 4.5 Remapping Ports, Bind Mounts, or Container Name on Destination

```sh
sudo marten migrate --remote-sudo \
  --name myweb-prod \
  -p 18080:80 \
  -b /srv/hostB/data:/var/lib/app \
  myweb minc-migrator@hostB
```

### 4.6 Local Standalone Iterative Pre-Dump

You can also drive CRIU `pre-dump` directly for local experiments or offline export:

```sh
sudo marten checkpoint --pre-dump myweb
sudo marten checkpoint --pre-dump myweb
sudo marten checkpoint myweb
sudo marten checkpoint --standalone --export myweb.ckpt.tar.gz myweb
```

---

## 5. Networking, Bind Mounts & TCP Caveats

- **Listening sockets (`0.0.0.0` / `::`)**: Server sockets bound to wildcard addresses migrate cleanly (`--cold` and `--live` alike). On the destination host, `minc-dens` allocates a fresh container IP on `mincbr0` (plus any `-p` DNAT rules) and attaches it via `--inherit-fd fd[3]:minc_net`. Note: applications bound explicitly to the old container IP (e.g. `192.168.139.2:80`) will fail to restore if the destination assigns a different IP.
- **Established TCP connections**:
  - **Default (neither flag)**: CRIU refuses to dump a container with active `ESTABLISHED` TCP sockets so connections are never silently dropped.
  - **`--tcp-close` (recommended when host/NAT IP changes)**: Restores active TCP sockets in a clean closed state (`ECONNRESET`/`EOF`) so clients and connection pools immediately reconnect to the destination host.
  - **`--tcp-established`**: Uses Linux `TCP_REPAIR` to preserve send/receive queues and sequence numbers, but across hosts behind `minc-dens` NAT/MASQUERADE external peers still send packets to Host A (which replies with `RST`) and Host A's `conntrack` state does not move. Use `--tcp-established` when:
    1. Connections are intra-container loopback (`127.0.0.1`, where both endpoints move together),
    2. Restoring on the same host (`marten checkpoint` / `marten restore`), or
    3. Container IPs remain identical across hosts (`--net raw,<IF>` over VLAN/VXLAN/shared L2 bridge or BGP Anycast).
- **UDP sockets**: Restored transparently; datagrams arriving during the stop-and-copy window are dropped and recovered by application/protocol retries (e.g. DNS, QUIC).
- **Unix domain sockets (`AF_UNIX`)**: Container-internal Unix sockets (e.g. `nginx` ↔ `php-fpm`) migrate with their socket state intact. Sockets connected to external host daemons (via `-b` host socket bind mounts or `-X` X11) cannot be checkpointed.
- **External bind mounts (`-b HOST:CONT`)**: Any host path bound into the container must exist on the destination host at the same path, or be remapped with `-b NEW_HOST_PATH:CONT`.

---

## 6. Single-Host Loopback Verification Recipe

To test `marten migrate` end-to-end on a single machine via `localhost` without touching `/var/lib/mincs` on the destination side:

1. Ensure `sshd` is running locally and key-based SSH to `$(whoami)@localhost` works (`ssh localhost true`).
2. Allow `sudo -n /usr/local/bin/marten` (and optionally `/usr/bin/rsync`) for your user, or test as root via `root@localhost`.
3. Run against an isolated destination store `--remote-mincs-dir /tmp/mincs-dst`:

```sh
sudo marten migrate --live --remote-sudo \
  --remote-mincs-dir /tmp/mincs-dst \
  --name counter-b \
  counter "$(whoami)@localhost"

sudo MINCS_DIR=/tmp/mincs-dst marten lc
sudo MINCS_DIR=/tmp/mincs-dst marten logs counter-b
```

---

## 7. Troubleshooting

| Symptom | Cause | Resolution |
| :--- | :--- | :--- |
| `Permission denied (publickey)` | Missing SSH key or `BatchMode=yes` cannot prompt | Register key in `authorized_keys` and verify `ssh -o BatchMode=yes user@host true`. |
| `Host key verification failed` | Destination host key not yet in `known_hosts` | Run `sudo ssh user@host true` interactively once to accept the host key. |
| `sudo: a password is required` | `NOPASSWD` rule missing in `/etc/sudoers.d/` | Add `NOPASSWD: /usr/local/bin/marten, /usr/bin/rsync` and verify with `visudo -cf`. |
| `CRIU is missing or failed 'criu check'` | `criu` not in root/sudo `PATH` or kernel lacks `CONFIG_CHECKPOINT_RESTORE` | Install `criu` in `/usr/local/sbin` or pass `--remote-criu /path/to/criu`. |
| `mem_dirty_track unsupported; falling back to --cold` | Kernel built without `CONFIG_MEM_SOFT_DIRTY` | Use default `--cold` migration or enable `CONFIG_MEM_SOFT_DIRTY=y` in kernel config. |
| `CRIU does not support FUSE root filesystems` | Container started in rootless mode with `fuse-overlayfs` | Start and migrate containers as `root` (`sudo minc ...`). |
