---
name: minc-sandbox
description: >-
  Run commands inside an ephemeral, rootless Linux container sandbox using MINCS (`minc`).
  Use when an agent needs virtual root privileges (UID 0 inside a user namespace without host sudo),
  wants to safely test destructive or system-modifying commands without affecting the host filesystem
  (via OverlayFS copy-on-write), needs network-isolated or read-only execution, or wants to test
  installers, scripts, and file permission changes cleanly.
---

# MINC Sandbox Skill

Use `minc` (from MINCS — Minimum Container Shellscripts) as a lightweight,
daemonless, rootless Linux container sandbox to execute commands safely without
requiring host `sudo` or risking host system damage.

## When to Use This Skill

- **Virtual root without `sudo`**: Testing commands that expect UID 0, writing
  to system paths (`/etc`, `/usr/local`, `/var`), or testing `chown`/`chmod`
  behaviors (when `uidmap` / `/etc/subuid` is configured).
- **Safe destructive / experimental execution**: Running `make install`,
  uninstallers, cleanup scripts, config migrations, or `rm -rf` tests against a
  copy-on-write OverlayFS snapshot of the host rootfs — all modifications are
  discarded automatically when the container exits.
- **Network-isolated execution**: Running untrusted or offline tests with
  `--net raw` (loopback only) so commands cannot reach the internet or host
  network services.
- **Read-only / least-privilege verification**: Enforcing `--readonly`,
  `--bind HOST:CONT:ro`, `--no-new-privs`, and `--nocaps` to ensure a command
  cannot mutate protected paths or escalate privileges.

## Locating `minc`

Use `minc` if installed on `PATH`, or `./minc` when inside the MINCS repository:

```sh
MINC=$(command -v minc || echo ./minc)
```

When run as a non-root user, `minc` **automatically enables rootless mode**
(`unshare --map-current-user --keep-caps` by default to preserve your host
UID/GID, or `unshare --map-root-user [--map-auto]` when `--user 0` is passed
for virtual root, combined with `userxattr` OverlayFS or `fuse-overlayfs`). No
`sudo` is needed.

## Common Patterns

### 1. Safe destructive command or system-level dry run (Copy-on-Write)

Every write inside the container goes to an ephemeral OverlayFS upperdir and is
deleted automatically upon exit. The host filesystem is never modified.

```sh
minc --user 0 sh -c '
  echo "test-setting=1" >> /etc/hosts
  rm -rf /var/tmp/*
  cat /etc/hosts
'
```

### 2. Virtual root privileges (`--user 0` for `make install` / packaging / permissions)

By default, rootless `minc` preserves your host UID/GID (unprivileged keep-id
mode, ideal for accessing `$HOME`, GUI apps, and bound project files naturally).
When a workload needs virtual `uid=0 (root)` privileges inside its own user
namespace (e.g. writing to `/usr/local`, `/etc`, or running `chown`), pass
`--user 0`:

```sh
# Test installing a project into /usr/local without touching the real host /usr/local
minc --user 0 --bind "$PWD:/src:ro" -w /src sh -c '
  ./install.sh && command -v minc && minc --help >/dev/null
'
```

### 3. Passing workspace files in (read-only) and collecting outputs

Mount source directories `:ro` to guarantee the sandbox cannot corrupt the
user's workspace, and mount only a dedicated output directory read-write if
artifacts must be kept:

```sh
mkdir -p ./sandbox-out
minc --bind "$PWD:/work:ro" --bind "$PWD/sandbox-out:/out" -w /work \
  sh -c 'build_step > /out/result.log'
```

### 4. Offline / network-isolated execution

Use `--net raw` to enter an empty network namespace (loopback `lo` only, no
external connectivity). Note that `DISPLAY` and `XAUTHORITY` are automatically
scrubbed unless `-X` is passed.

```sh
minc --net raw --no-new-privs sh -c 'run-untrusted-test.sh'
```

If outbound internet access is needed inside an isolated network namespace, use
`--net` (uses `pasta` or `slirp4netns` in rootless mode):

```sh
minc --net sh -c 'curl -fsSL https://example.com | head -n 5'
```

### 5. Read-only rootfs and dropped capabilities

```sh
minc --readonly --no-new-privs --nocaps sys_admin,net_raw -w /tmp \
  sh -c 'echo "Only /tmp is writable"'
```

### 6. Multi-step stateful session (`--keep` / `-t`)

When you need to run multiple commands against the same ephemeral overlay state,
create a temporary directory and pass `-t`:

```sh
SANDBOX_DIR=$(mktemp -d)
minc --user 0 -t "$SANDBOX_DIR" sh -c 'echo step1 > /etc/sandbox-state'
minc --user 0 -t "$SANDBOX_DIR" sh -c 'cat /etc/sandbox-state'
# Clean up (use unshare --map-auto fallback if subuid files were created)
rm -rf "$SANDBOX_DIR" 2>/dev/null || unshare --user --map-root-user --map-auto rm -rf "$SANDBOX_DIR"
```

### 7. Running inside a specific rootfs or `marten` image

```sh
# Use an image pulled or imported into marten (~/.local/share/mincs in rootless mode)
marten li
minc -r alpine sh -c 'cat /etc/os-release'
```

## Agent Best Practices & Caveats

1. **Always pass a non-interactive command**: Invoking `minc` with no command
   launches an interactive shell and will hang waiting for stdin. Always pass a
   command such as `minc ... sh -c '...'`.
2. **Protect the real workspace**: Because default `minc` overlays `/` (which
   includes the host workspace), files written to the workspace path inside the
   container stay in the ephemeral overlay and disappear on exit — they do **not**
   modify the host unless you explicitly `--bind HOST:CONT` (without `:ro`).
3. **Pass needed environment variables explicitly**: Internal `MINC_*` variables
   and `DISPLAY`/`XAUTHORITY` are scrubbed. Use `-e KEY=VAL` to inject required
   variables and `-w DIR` to set the working directory.
4. **Handling Ubuntu 24.04+ AppArmor userns errors**: If `minc` fails with
   `unshare: write failed /proc/self/uid_map: Operation not permitted`, the host
   has `kernel.apparmor_restrict_unprivileged_userns=1` without an AppArmor
   profile for `/usr/bin/unshare`. Report this to the user and point them to
   `samples/apparmor/unshare` and the Troubleshooting section of `README.md` —
   never attempt to bypass host security controls.
5. **Do not use `minc` to bypass workspace/sandbox policies**: Use `minc` for
   safe isolation and testing of user-requested tasks, not to circumvent access
   controls or restrictions.

## Related MINCS Skills

- **`minc-polecat`**: Containerize an application and its minimal runtime
  dependencies into a portable self-executable `.sh` (or `.sfs`/`.tgz`) bundle
  with `polecat`.
- **`minc-service`**: Build, run, and operate persistent / server-mode
  application containers with `marten` + `minc` (listening TCP/UDP ports `-p`,
  Unix domain sockets `-b`, background `-B`, `marten logs`/`exec`/`stop`).
- **`minc-cross-arch`**: Create and run cross-architecture container
  environments (`marten pull --arch`, `build-debian-rootfs.sh --arch`,
  `minc --arch`, `ermine-breeder --arch` + `minc --qemu --arch`).
