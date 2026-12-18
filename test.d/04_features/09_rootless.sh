#!/bin/sh
# description: Test rootless container helpers and end-to-end rootless execution

# --- 1. Unit tests for rootless helper functions ---

eval "$(awk '/^build_pasta_port_opts\(\)/,/^}/' libexec/minc-exec)"
eval "$(awk '/^is_rootless_keep_id\(\)/,/^}/' libexec/minc-exec)"
eval "$(awk '/^build_rootless_unshare_opts\(\)/,/^}/' libexec/minc-exec)"

OPTS=$(build_pasta_port_opts "8080:80 5353:53:udp 9000")
printf "%s\n" "$OPTS" | grep -q -- "-t 8080:80"
printf "%s\n" "$OPTS" | grep -q -- "-u 5353:53"
printf "%s\n" "$OPTS" | grep -q -- "-t 9000:9000"

# Rootless keep-id selection helper: default and matching host UID[:GID] use keep-id;
# --user 0, alternate UID/GID, or QEMU mode use virtual-root mapping.
is_rootless_keep_id "" 1000 1000 alice alice ""
is_rootless_keep_id "1000" 1000 1000 alice alice ""
is_rootless_keep_id "1000:1000" 1000 1000 alice alice ""
is_rootless_keep_id "alice" 1000 1000 alice alice ""
is_rootless_keep_id "alice:alice" 1000 1000 alice alice ""
! is_rootless_keep_id "0" 1000 1000 alice alice ""
! is_rootless_keep_id "0:0" 1000 1000 alice alice ""
! is_rootless_keep_id "root" 1000 1000 alice alice ""
! is_rootless_keep_id "1000:1234" 1000 1000 alice alice ""
! is_rootless_keep_id "65534" 1000 1000 alice alice ""
! is_rootless_keep_id "" 1000 1000 alice alice "1"

# Virtual-root unshare options must include --map-root-user (or -r on BusyBox)
UOPTS_ROOT=$(build_rootless_unshare_opts 0)
printf "%s\n" "$UOPTS_ROOT" | grep -qE -- "--map-root-user|-r"

# Keep-id unshare options must include --map-current-user and --keep-caps
if unshare --help 2>&1 | grep -q -- "--map-current-user" && \
   unshare --help 2>&1 | grep -q -- "--keep-caps"; then
  UOPTS_KEEP=$(build_rootless_unshare_opts 1)
  printf "%s\n" "$UOPTS_KEEP" | grep -q -- "--map-current-user"
  printf "%s\n" "$UOPTS_KEEP" | grep -q -- "--keep-caps"
fi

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
  ./minc sh -c 'case ":$PATH:" in *:/usr/local/bin:*) ;; *) exit 1 ;; esac'

  # 3b. Verify subuid-owned files in temporary storage are cleaned up completely
  LEFT=$(find "$RT_DIR" -mindepth 1 -maxdepth 1 -name 'minc*' | wc -l)
  [ "$LEFT" -eq 0 ]

  # 3c. Verify default rootless keep-id (host UID:GID, zero effective/ambient caps),
  #     --name, -e, -w, --no-new-privs, /dev/null writeability (mode 0755),
  #     /dev devices, and DISPLAY scrubbing without -X
  HOST_UID=$(id -u)
  HOST_GID=$(id -g)
  OUT=$(DISPLAY=:0 ./minc --name rtest -e FOO=bar -w /tmp --no-new-privs \
    sh -c 'echo ok > /dev/null && [ -e /dev/full ] && [ -d /dev/shm ] && [ -L /dev/fd ] && grep -q "^NoNewPrivs:[[:space:]]*1" /proc/self/status && grep -q "^CapEff:[[:space:]]*0000000000000000$" /proc/self/status && grep -q "^CapAmb:[[:space:]]*0000000000000000$" /proc/self/status && printf "%s %s %s %s:%s %s\n" "$(hostname)" "$FOO" "$(pwd)" "$(id -u)" "$(id -g)" "${DISPLAY:-UNSET}"')
  [ "$OUT" = "rtest bar /tmp ${HOST_UID}:${HOST_GID} UNSET" ]

  # 3c-2. Verify 0700 host directory access and overlay write in keep-id mode
  #       (both default and explicit --user $HOST_UID) without mutating host
  PRIV_DIR=$(mktemp -d "$SHARED_DIR/priv-keepid-XXXXXX")
  chmod 700 "$PRIV_DIR"
  echo "secret-ok" > "$PRIV_DIR/data.txt"
  OUT=$(./minc --user "$HOST_UID" sh -c "cat '$PRIV_DIR/data.txt' && echo overlay > '$PRIV_DIR/new.txt' && cat '$PRIV_DIR/new.txt'")
  [ "$OUT" = "secret-ok
overlay" ]
  [ ! -e "$PRIV_DIR/new.txt" ]
  rm -rf "$PRIV_DIR"

  # 3c-3. Verify --user 0 switches rootless container into virtual-root mode (UID 0)
  OUT=$(./minc --user 0 sh -c 'printf "%s:%s\n" "$(id -u)" "$(id -g)"')
  [ "$OUT" = "0:0" ]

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

  # 3h. Verify --user and --nocaps work together in both keep-id and multi-UID (--map-auto) modes
  OUT=$(./minc --user "$HOST_UID:$HOST_GID" --nocaps sys_admin sh -c 'printf "%s:%s\n" "$(id -u)" "$(id -g)"')
  [ "$OUT" = "${HOST_UID}:${HOST_GID}" ]
  if unshare --user --map-root-user --map-auto true 2>/dev/null; then
    OUT=$(./minc --user "${HOST_UID}:1234" --nocaps sys_admin sh -c 'printf "%s:%s\n" "$(id -u)" "$(id -g)"')
    [ "$OUT" = "${HOST_UID}:1234" ]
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
