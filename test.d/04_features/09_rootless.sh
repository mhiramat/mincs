#!/bin/sh
# description: Test rootless container helpers and end-to-end rootless execution

# --- 1. Unit tests for rootless helper functions ---

eval "$(awk '/^build_pasta_port_opts\(\)/,/^}/' libexec/minc-exec)"
eval "$(awk '/^build_rootless_unshare_opts\(\)/,/^}/' libexec/minc-exec)"

OPTS=$(build_pasta_port_opts "8080:80 5353:53:udp 9000")
printf "%s\n" "$OPTS" | grep -q -- "-t 8080:80"
printf "%s\n" "$OPTS" | grep -q -- "-u 5353:53"
printf "%s\n" "$OPTS" | grep -q -- "-t 9000:9000"

# Rootless unshare options must always include --map-root-user
UOPTS=$(build_rootless_unshare_opts)
printf "%s\n" "$UOPTS" | grep -q -- "--map-root-user"

# --- 2. Rootless XDG storage test (non-root only) ---

if [ "$(id -u)" -ne 0 ]; then
  XDG_TMP=$(mktemp -d "$SHARED_DIR/xdg-XXXXXX")
  (
    unset MINCS_DIR
    XDG_DATA_HOME="$XDG_TMP" ./marten li | grep -q "ID"
  )
  [ -d "$XDG_TMP/mincs/images" ]
  [ -d "$XDG_TMP/mincs/containers" ]
  rm -rf "$XDG_TMP"
fi

# --- 3. End-to-end rootless container execution tests ---
# Run only when invoked as a non-root user and unprivileged user namespaces
# are permitted (e.g. AppArmor profile installed or sysctl disabled).
if [ "$(id -u)" -ne 0 ] && unshare --user --map-root-user true 2>/dev/null; then
  RT_DIR=$(mktemp -d "$SHARED_DIR/rootless-rt-XXXXXX")
  export XDG_RUNTIME_DIR="$RT_DIR"

  # 3a. Basic execution with Debian-like non-root PATH (no /sbin or /usr/sbin)
  #     Verifies PATH augmentation, pivot_root, umount -n, fuse-overlayfs/userxattr,
  #     and clean exit status 0.
  OUT=$(PATH=/usr/bin:/bin ./minc echo HELLO)
  [ "$OUT" = "HELLO" ]

  # 3b. Verify subuid-owned files in temporary storage are cleaned up completely
  LEFT=$(find "$RT_DIR" -mindepth 1 -maxdepth 1 -name 'minc*' | wc -l)
  [ "$LEFT" -eq 0 ]

  # 3c. Verify --name, -e, -w, --no-new-privs, /dev/null writeability (mode 0755),
  #     /dev devices, and DISPLAY scrubbing without -X
  OUT=$(DISPLAY=:0 ./minc --name rtest -e FOO=bar -w /tmp --no-new-privs \
    sh -c 'echo ok > /dev/null && [ -e /dev/full ] && [ -d /dev/shm ] && [ -L /dev/fd ] && grep -q "^NoNewPrivs:[[:space:]]*1" /proc/self/status && printf "%s %s %s %s %s\n" "$(hostname)" "$FOO" "$(pwd)" "$(id -u)" "${DISPLAY:-UNSET}"')
  [ "$OUT" = "rtest bar /tmp 0 UNSET" ]

  # 3d. Verify explicit -e DISPLAY overrides default DISPLAY scrubbing
  OUT=$(DISPLAY=:0 ./minc -n raw -e DISPLAY=:99 sh -c 'printf "%s\n" "${DISPLAY:-UNSET}"')
  [ "$OUT" = ":99" ]

  # 3e. Verify isolated network namespace (--net raw) scrubs DISPLAY by default
  OUT=$(DISPLAY=:0 ./minc -n raw sh -c 'printf "%s\n" "${DISPLAY:-UNSET}"')
  [ "$OUT" = "UNSET" ]

  # 3f. Verify --readonly rootfs (applied after pivot_root .orig cleanup)
  ./minc --readonly sh -c '! touch /ro-test-file 2>/dev/null && touch /tmp/rw-test-file'

  # 3g. Verify --bind HOST:CONT:ro read-only bind mount
  BIND_SRC=$(mktemp -d "$SHARED_DIR/bind-ro-XXXXXX")
  echo "readonly-data" > "$BIND_SRC/data.txt"
  OUT=$(./minc --bind "$BIND_SRC:/mnt:ro" sh -c 'cat /mnt/data.txt && ! touch /mnt/should-fail 2>/dev/null')
  [ "$OUT" = "readonly-data" ]
  rm -rf "$BIND_SRC"

  # 3h. Verify --user and --nocaps work together when multi-UID (--map-auto) is available
  if unshare --user --map-root-user --map-auto true 2>/dev/null; then
    OUT=$(./minc --user 1000:1000 --nocaps sys_admin sh -c 'printf "%s:%s\n" "$(id -u)" "$(id -g)"')
    [ "$OUT" = "1000:1000" ]
  fi

  # 3i. Verify rootless networking via pasta PID-attach mode (when pasta is installed)
  if command -v pasta > /dev/null 2>&1; then
    OUT=$(./minc -n sh -c 'i=0; while [ "$i" -lt 40 ]; do ip -4 addr show | grep -q "scope global" && break; sleep 0.05 2>/dev/null || sleep 1; i=$((i + 1)); done; ip -4 addr show')
    printf "%s\n" "$OUT" | grep -q "scope global"
  fi

  # Final check: no leftover minc temp directories remain
  LEFT=$(find "$RT_DIR" -mindepth 1 -maxdepth 1 -name 'minc*' | wc -l)
  [ "$LEFT" -eq 0 ]
  rm -rf "$RT_DIR"
fi
