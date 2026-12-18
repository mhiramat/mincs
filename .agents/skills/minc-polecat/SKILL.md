---
name: minc-polecat
description: >-
  Containerize an application together with its minimal runtime environment (traced
  files, transitive ELF shared libraries, dynamic loader, and MINCS runtime helpers)
  into a portable self-executable shell/SquashFS bundle (or .sfs/.tgz archive) using
  `polecat`. Use when packaging a CLI tool or server/daemon application into a
  standalone container executable, writing `polecat -s` build scripts with automated
  `test_command()` server trapping, inspecting listening ports and open files/pipes
  via `minc-trapper`, or building cross-architecture application bundles.
---

# MINCS Polecat Application Bundler Skill

Use `polecat` (from MINCS — Minimum Container Shellscripts) to trace an
application's exact runtime dependencies and package it into a minimal,
portable, self-executable container (`polecat-out.sh`) or archive (`sfs`/`tgz`).

## When to Use This Skill

- **Self-executable portable app container**: Turn a CLI tool or service plus
  only the files and shared libraries it actually opens into a single
  `chmod +x` `.sh` executable (SquashFS payload appended to a POSIX shell stub).
- **Automated server/daemon packaging**: Install an application inside an
  ephemeral overlay (`install_command()`), probe its listening TCP/UDP ports or
  Unix domain sockets (`test_command()`), capture every opened file/library and
  open port/fd (`netstat` + `/proc/<PID>/fd`), and bundle it cleanly.
- **Minimal archive export (`-f tgz` / `-f sfs`)**: Build a stripped-down
  application rootfs tarball for `marten import` or embedded SquashFS deployment.
- **Cross-architecture bundling (`--arch`)**: Build a bundle from a foreign-arch
  rootfs that runs natively on the target CPU and transparently via
  `qemu-user-binfmt` / `qemu-user-static` on foreign hosts.

For one-shot host sandboxing without packaging, use `minc-sandbox`. For running
full persistent/multi-process services managed by `marten`, use `minc-service`.
For creating foreign-architecture rootfs images and micro-VMs, use
`minc-cross-arch`.

## Prerequisites & Locating `polecat`

- **Build-time tools**: `squashfs-tools` (`mksquashfs`), `strace`, `binutils`
  (`readelf`), optional `net-tools` (`netstat`) or `iproute2` (`ss`) for
  listening-port detection.
- **Runtime tools** (for generated `.sh` bundles): root loop mount, or rootless
  `squashfuse` (preferred) / `unsquashfs` (`squashfs-tools`).
- **Rootless support**: Both building (`polecat`) and running (`./app.sh`)
  automatically run in rootless mode when invoked as a non-root user (no `sudo`
  needed when unprivileged user namespaces are enabled).

```sh
POLECAT=$(command -v polecat || echo ./polecat)
```

## Core Workflows

### 1. Direct Command Bundling (CLI Apps)

Trace a single command against a rootfs directory (or `/` or a `marten` image
name/UUID) and emit a self-executable `.sh` bundle:

```sh
# Bundle /bin/ps from host rootfs (or a marten image such as debian/alpine)
polecat -o ./my-ps.sh / /bin/ps

# Inspect bundled command, target arch, and detected ports/fds
./my-ps.sh --info

# Execute the self-contained container (pass extra command args after --)
./my-ps.sh
./my-ps.sh -n raw -e LANG=C -- -e
```

### 2. Build-Script Mode (`-s <script>`) for Server / Daemon Apps

For applications that need installation steps, config edits, empty runtime
directories (`MKDIRS`), cache cleanup (`RMDIRS`), or server traffic during
trapping, write a POSIX build script defining:

- `COMMAND`: Command to trace and embed (servers **must** run in the foreground,
  e.g. `daemon off;` for nginx, so PID 1 stays attached). Shebang (`#!`)
  entrypoint scripts (including `#!/usr/bin/env <cmd>`) are supported directly;
  `minc-trapper` automatically bundles the script interpreter and its shared
  libraries.
- `RMDIRS` / `MKDIRS`: Space-separated paths under the bundle rootfs. `RMDIRS`
  runs **first**, followed by `MKDIRS`, so listing the same path in both
  (e.g. `RMDIRS="/var/lib/app"` and `MKDIRS="/var/lib/app"`) wipes test data
  and leaves a clean empty directory.
- `EXCLUDE_PATHS` *(optional)*: Space-separated container path globs excluded
  from bundling (e.g. `EXCLUDE_PATHS="/home/* /usr/share/fonts/X11/*"`), also
  available via repeatable `--exclude <PATTERN>` CLI flags.
- `TRAP_ENV` *(optional)*: Extra `KEY=VAL` environment variables applied during
  trapping and `test_command()` (in addition to default `LC_ALL=C`, `LANG=C`,
  and scrubbed host proxy vars; pass `--keep-env` to opt out).
- `SQUASHFS_COMP` *(optional)*: SquashFS compressor override (`auto` defaults
  to `zstd` when supported by `mksquashfs`/`unsquashfs`, else `gzip`; also
  configurable via `--comp <ALGO>`).
- `install_command()`: Runs once inside the container overlay before trapping
  to install packages or configure the app.
- `test_command()` *(recommended for agents & CI)*: Runs on the host inside a
  fresh `sh -eu` process (so any failing command immediately aborts the build)
  while `minc-trapper` traces `$COMMAND`. Exercise all code paths (HTTP
  requests, Unix socket queries, dynamic module loads); once `test_command()`
  returns `0`, `polecat` snapshots `netstat` + `/proc/<PID>/fd` and stops the
  server cleanly.

```sh
cat > app.polecat << 'EOF'
COMMAND="/usr/bin/python3 /opt/server.py"
MKDIRS="/run/app /var/log/app"
RMDIRS="/var/cache"

install_command() {
  mkdir -p /opt /run/app /var/log/app
  # Install or copy application files and write foreground server config
  cp /path/to/server.py /opt/server.py
}

test_command() {
  # Wait for listening port / Unix socket and exercise runtime code paths
  i=0
  while [ "$i" -lt 40 ]; do
    if curl -fsS http://127.0.0.1:8080/health >/dev/null 2>&1; then
      return 0
    fi
    sleep 0.1
    i=$((i + 1))
  done
  return 1
}
EOF

polecat -o ./my-server.sh -s ./app.polecat <rootfs-or-marten-image>
```

> **Interactive fallback**: If `test_command()` is omitted, `polecat` pauses in
> `--- Testing stage (Press ^C after test run) ---` until manually interrupted;
> always define `test_command()` in automated agent workflows so `polecat` never
> hangs waiting for interactive `^C`.

### 3. Inspecting Trapped Ports, Unix Sockets, Open Files & Pipes

During trapping, `libexec/minc-trapper` automatically inspects the container
process tree using:

- **`netstat -lntup` / `netstat -lnxp`** (with `ss` and `/proc/<PID>/net/*`
  fallbacks) to identify listening TCP/UDP ports and Unix domain sockets.
- **`/proc/<PID>/fd`** to identify open regular files, named pipes (FIFOs),
  anonymous pipes (`pipe:[inode]`), and sockets while filtering out inherited
  host descriptors.

The findings are printed at build completion and embedded into the generated
bundle's `--info` / `--help` output so callers immediately know which ports
(`-p`) and socket directories (`-b`) to expose at runtime:

```sh
./my-server.sh --info
```

### 4. Running Bundled Applications with Runtime Options

Generated `.sh` executables accept `minc`-compatible runtime flags before `--`:

```sh
# Expose listening TCP port 8080 inside container on host port 18080 (rootless pasta / root dens)
# and share a host directory for a Unix domain socket created at /run/app/srv.sock
mkdir -p ./run-sock
./my-server.sh -B -p 18080:8080 -b "$PWD/run-sock:/run/app" --name my-server

# Read-only rootfs with explicit config bind-mount and environment variables
./my-server.sh --readonly -b "$PWD/app.conf:/etc/app.conf:ro" -e APP_ENV=prod

# Pass extra arguments to the bundled command after --
./my-cli.sh -b "$PWD/data:/data:ro" -- --input /data/sample.json
```

When `-B` (`--background`) is passed, the stub prints the temporary runtime
directory (`Dir: ...`) and log file (`Log: .../log`), and keeps the SquashFS
mounted until the background process exits (stop it via
`kill -TERM "$(cat "$DIR/tmp/pid")"`).

### 5. Alternative Output Formats (`-f sfs` / `-f tgz`)

```sh
# Emit a minimal tar.gz rootfs and import it into marten for full container management
polecat -f tgz -o ./my-app.tgz -s ./app.polecat debian
marten import ./my-app.tgz

# Emit a standalone SquashFS image
polecat -f sfs -o ./my-app.sfs -s ./app.polecat debian
```

### 6. Cross-Architecture Bundling (`--arch`)

Build a bundle from a foreign-architecture rootfs or `marten` image (requires
`qemu-user-static` / `qemu-user-binfmt` on the build host; see `minc-cross-arch`
for preparing the foreign rootfs):

```sh
polecat --arch arm64 -o ./my-app-arm64.sh -s ./app.polecat debian-arm64

# Runs via qemu-aarch64 on x86_64 hosts, and natively on arm64 hosts with zero overhead
./my-app-arm64.sh --info
./my-app-arm64.sh
```

## Verification Steps

1. Confirm build output and inspect metadata:
   `ls -sh ./my-app.sh && ./my-app.sh --info`
2. Verify listening ports / Unix sockets / pipes reported in `--info` match the
   application's expected runtime behavior.
3. Run the bundle (with `-p` / `-b` if it is a server) and verify responses from
   the host, then stop it and verify its temporary `polecat-run-*` directory is
   cleaned up.

## Agent Best Practices & Caveats

1. **Exercise all runtime paths during trapping**: Files loaded lazily (plugins,
   templates, SSL certs, error pages, locales) are only captured if opened while
   `strace` is tracing. Have `test_command()` hit representative endpoints/modes.
2. **Avoid pre-creating `-o` paths in `/tmp` as another user**: Under Linux
   `fs.protected_regular >= 1`, writing to a pre-existing file owned by another
   UID in sticky `/tmp` fails; let `polecat` create the output file in a private
   directory (`mktemp -d`).
3. **Rootless execution defaults to virtual root (`MINC_USERSPEC=0`)**: Minimal
   `polecat` bundles usually omit `setpriv`, so rootless bundles default to
   virtual UID 0 inside their user namespace. Pass `--user UID:GID` only if the
   bundle includes `setpriv`/`chroot`.
4. **Always run servers in foreground inside `COMMAND`**: Daemonizing/forking
   to background causes `minc-exec` and `strace` to exit immediately when PID 1
   returns.
