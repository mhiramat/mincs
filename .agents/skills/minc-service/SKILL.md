---
name: minc-service
description: >-
  Build, run, and operate persistent and server-mode application containers with
  MINCS (`marten` + `minc`). Use when creating or customizing container images
  (`marten pull`, `import`, `commit`, `tag`), running background services (`minc -B`),
  exposing listening TCP/UDP ports (`-p`), sharing Unix domain sockets via bind
  mounts (`-b`), inspecting container logs (`marten logs`), entering running
  containers (`marten exec`), or applying cgroup resource limits and graceful
  lifecycle management (`marten lc`, `stop`, `kill`, `rm`).
---

# MINCS Service & Application Container Skill

Use `marten` (image & container archive manager) together with `minc` to build
container environments and operate long-running server/daemon application
containers that listen on TCP/UDP ports or Unix domain sockets.

## When to Use This Skill

- **Server-mode / daemon application containers**: Running web servers, APIs,
  databases, or RPC daemons in the background (`minc -B`) with exposed listening
  TCP/UDP ports (`-p`) or Unix domain sockets (`-b`).
- **Reusable layered container images**: Pulling OCI/Docker Hub images
  (`marten pull`), importing directories or `docker save` tarballs
  (`marten import`), customizing a container and saving it as a new image layer
  (`marten commit` + `marten tag`).
- **Live operations & debugging**: Listing running containers (`marten lc`),
  viewing/following stdout & stderr logs (`marten logs`), running diagnostic
  commands inside a live container's namespaces (`marten exec`), and stopping
  or cleaning up containers (`marten stop` / `kill` / `rm`).

For one-shot ephemeral command sandboxes on the host rootfs, use `minc-sandbox`.
For packaging an app into a standalone self-executable `.sh` bundle, use
`minc-polecat`. For foreign CPU architectures, combine this skill with
`minc-cross-arch`.

## Locating Tools & Storage Paths

```sh
MINC=$(command -v minc || echo ./minc)
MARTEN=$(command -v marten || echo ./marten)
```

- **Rootless mode (non-root default)**: Images and containers are stored in
  `${XDG_DATA_HOME:-$HOME/.local/share}/mincs` (overridable via `MINCS_DIR` or
  `~/.config/mincs.conf`). Networking uses `pasta` (preferred, supports `-p`) or
  `slirp4netns`.
- **Root mode**: Storage defaults to `/var/lib/mincs`. Networking uses `dens`
  (`mincbr0` bridge + `veth` + `nftables`/`iptables` DNAT).

## Core Workflows

### 1. Creating & Customizing a Container Image

```sh
# Option A: Pull directly from Docker Hub (rootless supported)
marten pull alpine
marten pull debian:bookworm

# Option B: Import a local rootfs directory or docker save archive
marten import ./my-rootfs
marten import ./app-image.tar.gz

# Inspect stored images
marten li
```

To install server packages and commit a reusable image layer:

```sh
# Fork a persistent container from the base image (prints container UUID)
# Pass --user 0 in rootless mode when running package managers (apt/apk)
UUID=$(minc --user 0 -r alpine --name web-build sh -c 'apk add --no-cache nginx' | head -n 1)

# Commit the container's OverlayFS storage layer as a new image and tag it
IMG_ID=$(marten commit "$UUID")
marten tag "$IMG_ID" my-nginx
marten rm "$UUID"
```

### 2. Running a Background Server with Listening TCP/UDP Ports (`-B` + `-p`)

Servers must run in the **foreground** as container PID 1 (e.g. `nginx -g 'daemon off;'`)
and bind to `0.0.0.0` (or `::`) rather than `127.0.0.1` when port-forwarded
across a network namespace:

```sh
# Forward host TCP 8080 -> container TCP 80 (and optional UDP: -p 5353:53:udp)
# Rootless uses pasta (host port >= 1024); root uses mincbr0 + nftables DNAT
minc -B -r my-nginx --name web1 --user 0 -p 8080:80 \
  nginx -g 'daemon off;'

# Check status and logs
marten lc
marten logs web1

# Verify listening port from host
curl -fsS http://127.0.0.1:8080/
```

- **Rootless `-p` requirement**: Install `passt` (`pasta`); `slirp4netns` does
  not support `-p` port forwarding.
- **Rootless port numbers**: Host port must be unprivileged (`>= 1024`) unless
  `net.ipv4.ip_unprivileged_port_start` is lowered.
- **Custom DNS**: Pass `--dns 1.1.1.1` (repeatable) if host DNS is unsuitable.

### 3. Sharing Unix Domain Sockets (`-b`)

MINCS supports two Unix domain socket patterns depending on which side creates
the socket:

#### Pattern A: Container server creates a listening Unix domain socket

Bind-mount the **parent directory** (not the socket file path, which does not
exist yet before the server starts):

```sh
mkdir -p ./sock-dir

# Keep-id mode (rootless default) preserves your host UID:GID so both host
# clients and container server share ownership of ./sock-dir/app.sock cleanly.
minc -B -r my-app-image --name rpc1 \
  -b "$PWD/sock-dir:/run/app" \
  /usr/local/bin/my-rpc-server --socket /run/app/app.sock

# Connect from host once socket appears
test -S ./sock-dir/app.sock
```

> If the container server runs with `--user 0` in rootless mode (virtual root),
> ensure the socket directory and socket permissions (`chmod 0770` / `0666` or
> host-mapped UID 0) allow host access; inside `--map-root-user`, container UID
> 0 maps directly to your host UID!

#### Pattern B: Container connects to an existing host Unix domain socket

Bind-mount the existing socket file directly (or its parent directory if the
host daemon may recreate the socket):

```sh
minc -r my-app-image -b /run/host-svc/api.sock:/run/api.sock \
  sh -c 'test -S /run/api.sock && client --unix-socket /run/api.sock'
```

> **Note on abstract Unix domain sockets (`@name`)**: Abstract sockets live in
> the Linux network namespace, not the filesystem. Passing `-n` / `-p` isolates
> abstract sockets from the host; use filesystem-path Unix sockets under a `-b`
> bind mount when you need both `-n` network isolation and host-container IPC.

### 4. Inspecting, Managing & Stopping Running Services

```sh
# List containers (ID, PID, live RUNNING/STOPPED status, NAME)
marten lc

# Inspect stdout log or stderr/debug log (use -f to follow interactively)
marten logs web1
marten logs --debug web1

# Execute a diagnostic command inside the running container's namespaces (nsenter)
marten exec web1 sh -c 'ps aux && ls -la /run/app'

# Gracefully stop (SIGTERM, waits up to 5s, then SIGKILL / cgroup.kill)
marten stop web1

# Force-kill immediately
marten kill web1 KILL

# Remove stopped container (and optionally remove image with -f for dependents)
marten rm web1
marten rmi -f my-nginx
```

### 5. Security Hardening & Resource Limits

Combine service flags with least-privilege and cgroup controls:

```sh
# Read-only rootfs with writable bind-mounted data/socket dirs and dropped caps
minc -B -r my-app --name api1 -p 8443:8443 \
  --readonly --no-new-privs --nocaps net_raw,sys_admin \
  -b "$PWD/data:/var/lib/app" -b "$PWD/conf:/etc/app:ro" \
  /usr/local/bin/api-server

# Rootless Cgroup v2 resource limits require a delegated systemd user scope
systemd-run --user --scope -p Delegate=yes \
  minc -B -r my-app --name api2 --mem-limit 256M --pid-max 64 -p 8081:8080 \
  /usr/local/bin/api-server
```

## Verification Steps

1. Run `marten lc` and confirm the container status is `RUNNING` with a valid
   PID.
2. Check `marten logs <name>` and `marten logs --debug <name>` for startup
   errors.
3. Probe listening TCP/UDP ports (`curl` / `nc` / `ss`) or Unix domain sockets
   (`test -S <path>` and a client request) from the host.
4. Confirm clean teardown via `marten stop <name>` followed by `marten lc`
   showing `STOPPED`.

## Agent Best Practices & Caveats

1. **Avoid `marten logs -f` in non-interactive agent commands**: `-f` follows
   indefinitely and blocks the command; use `marten logs <name>` (or pipe to
   `tail -n 50`).
2. **Always check `marten logs --debug <name>` on startup failure**: `minc -B`
   sends container stdout to `log` and stderr (including `minc-exec`/`minc-leash`
   errors) to `debug`.
3. **Clean up ephemeral test containers**: Persistent containers forked from
   `marten` images remain in `$MINCS_DIR/containers/` until removed with
   `marten rm <UUID|name>`.
4. **Rootless `keep-id` vs `--user 0`**: Default rootless `minc` runs in
   `keep-id` mode (your host UID:GID, zero capabilities, ideal for accessing
   bind-mounted host directories and Unix sockets). Pass `--user 0` when the
   container workload requires virtual UID 0 (e.g. `apt`, `apk`, or services
   that expect root inside the container).
