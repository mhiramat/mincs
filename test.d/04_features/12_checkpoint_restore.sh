#!/bin/sh
# description: Test checkpoint/restore lifecycle, settings quoting, setsid, and archive migration (mock CRIU)

TEST_BASE=$(mktemp -d "$SHARED_DIR/ckpt_test-XXXXXX")
export MINCS_DIR="$TEST_BASE/mincs"
mkdir -p "$MINCS_DIR"

# --- 1. Unit test: save_minc_settings round-trip with spaces, quotes, newlines ---
eval "$(awk '/^shell_quote\(\)/,/^}/' libexec/minc-exec)"
eval "$(awk '/^save_minc_settings\(\)/,/^}/' libexec/minc-exec)"

(
  export MINC_UTSNAME="app's box"
  export MINC_RWBIND="/tmp/a b:/mnt/c d:ro"
  export MINC_ENV_LIST="FOO=hello world
BAR=line'two"
  export MINC_BACKGROUND=":;: 'Exit.';:"
  export MINC_KEEPDIR=1
  export MINC_CRIU_RESTORE="/should/not/be/saved"
  save_minc_settings "$TEST_BASE/settings.out"
)
! grep -q "MINC_CRIU_RESTORE" "$TEST_BASE/settings.out"
(
  # shellcheck disable=SC1091
  . "$TEST_BASE/settings.out"
  [ "$MINC_UTSNAME" = "app's box" ]
  [ "$MINC_RWBIND" = "/tmp/a b:/mnt/c d:ro" ]
  [ "$MINC_KEEPDIR" = "1" ]
  [ "$MINC_BACKGROUND" = ":;: 'Exit.';:" ]
  [ "$(printf "%s" "$MINC_ENV_LIST" | wc -l)" -eq 1 ]
)

# --- 2. Unit test: validation errors without requiring root or CRIU ---
! ./marten checkpoint --list nonexistent_container 2>/dev/null
! ./marten checkpoint nonexistent_container ../bad 2>/dev/null
! ./marten restore --import "$TEST_BASE/missing.tar.gz" 2>/dev/null

# --- 3. End-to-end rootless container + mock CRIU lifecycle test ---
if [ "$(id -u)" -eq 0 ] || unshare --user --map-root-user true 2>/dev/null; then
  RT_DIR=$(mktemp -d "$TEST_BASE/rt-XXXXXX")
  export XDG_RUNTIME_DIR="$RT_DIR"

  # 3a. Verify setsid session leader and /dev/null stdin in -B mode
  BG_TMP=$(mktemp -d "$TEST_BASE/bg_setsid-XXXXXX")
  ./minc -t "$BG_TMP" -B sh -c 'read -r p c s pp pg sid rest < /proc/1/stat; echo "pg=$pg sid=$sid fd0=$(readlink /proc/1/fd/0)"'
  _tries=0
  while [ "$_tries" -lt 50 ]; do
    if [ -f "$BG_TMP/log" ] && grep -q "fd0=" "$BG_TMP/log" 2>/dev/null; then
      break
    fi
    sleep 0.1 2>/dev/null || sleep 1
    _tries=$((_tries + 1))
  done
  grep -q "pg=1 sid=1 fd0=/dev/null" "$BG_TMP/log"
  # Ensure background supervisor cleaned up pid file
  _tries=0
  while [ "$_tries" -lt 30 ] && [ -f "$BG_TMP/pid" ]; do
    sleep 0.1 2>/dev/null || sleep 1
    _tries=$((_tries + 1))
  done
  rm_rf_test "$BG_TMP"

  # 3b. Prepare a minimal marten image using host busybox
  IMG_SRC=$(mktemp -d "$TEST_BASE/imgsrc-XXXXXX")
  mkdir -p "$IMG_SRC/bin" "$IMG_SRC/etc" "$IMG_SRC/dev" "$IMG_SRC/proc" "$IMG_SRC/tmp" "$IMG_SRC/var/data"
  echo "base-v1" > "$IMG_SRC/var/data/base.txt"

  # Create host bind directories
  BIND_HOST1=$(mktemp -d "$TEST_BASE/bind1-XXXXXX")
  BIND_HOST2=$(mktemp -d "$TEST_BASE/bind2-XXXXXX")
  echo "from-bind-1" > "$BIND_HOST1/info.txt"
  echo "from-bind-2" > "$BIND_HOST2/info.txt"

  if command -v busybox > /dev/null 2>&1; then
    BB_BIN=$(command -v busybox)
    cp "$BB_BIN" "$IMG_SRC/bin/busybox"
    for _cmd in sh sleep umount mkdir echo cat rm; do
      ln -s busybox "$IMG_SRC/bin/$_cmd"
    done
    for _lib in $(ldd "$BB_BIN" 2>/dev/null | awk '/=> \//{print $3} /^\//{print $1}'); do
      [ -f "$_lib" ] || continue
      mkdir -p "$IMG_SRC$(dirname "$_lib")"
      cp -L "$_lib" "$IMG_SRC$_lib"
    done
  fi

  IMG_ID=$(./marten import "$IMG_SRC")
  ./marten tag "$IMG_ID" ckptbase

  # Launch container in background with --bind and -n raw
  if [ -x "$IMG_SRC/bin/sh" ]; then
    CONT_UUID=$(./minc -r ckptbase -B --user 0 --name myweb -n raw -b "$BIND_HOST1:/mnt/ext" \
      sh -c 'echo "initial-log-line"; echo "runtime-state" > /var/data/state.txt; sleep 60' | head -n 1)
    CONT_DIR=$(./libexec/minc-farm dir "$CONT_UUID")

    # Wait until container writes utsname, pid, initial-log-line, and runtime-state
    _tries=0
    while [ "$_tries" -lt 50 ]; do
      if [ -s "$CONT_DIR/utsname" ] && [ -s "$CONT_DIR/pid" ] && \
         grep -q "initial-log-line" "$CONT_DIR/log" 2>/dev/null && \
         [ -f "$CONT_DIR/storage/var/data/state.txt" ]; then
        break
      fi
      sleep 0.1 2>/dev/null || sleep 1
      _tries=$((_tries + 1))
    done
    grep -q "initial-log-line" "$CONT_DIR/log"

    # Check if rootless used kernel overlayfs (not fuse-overlayfs)
    _cpid=$(cat "$CONT_DIR/pid")
    _rootfs=$(awk '$5 == "/" { for (i=6;i<=NF;i++) if ($i == "-") { fs=$(i+1); break } } END { print fs }' "/proc/$_cpid/mountinfo" 2>/dev/null ||:)

    if [ "$_rootfs" != "fuse.fuse-overlayfs" ]; then
      # Build mock CRIU script
      MOCK_CRIU="$TEST_BASE/mock-criu"
      MOCK_LOG="$TEST_BASE/mock-criu.calls"
      cat > "$MOCK_CRIU" << 'EOF'
#!/bin/sh
set -eu
cmd=${1:-}
shift 1
[ -n "${MOCK_CRIU_LOG:-}" ] && printf "%s %s\n" "$cmd" "$*" >> "$MOCK_CRIU_LOG"
case "$cmd" in
  dump)
    _tpid=""
    _ddir=""
    _act=""
    _leave=0
    while [ $# -ne 0 ]; do
      case "$1" in
        -t) _tpid=$2; shift 2 ;;
        -D) _ddir=$2; shift 2 ;;
        --action-script) _act=$2; shift 2 ;;
        --leave-running) _leave=1; shift 1 ;;
        *) shift 1 ;;
      esac
    done
    mkdir -p "$_ddir"
    echo "mock-img" > "$_ddir/core-1.img"
    if [ -n "$_act" ]; then
      CRTOOLS_SCRIPT_ACTION=post-dump "$_act"
    fi
    if [ "$_leave" -eq 0 ] && [ -n "$_tpid" ]; then
      kill -KILL "$_tpid" 2>/dev/null ||:
    fi
    ;;
  restore)
    _ddir=""
    _root=""
    _pidfile=""
    _act=""
    _console=""
    while [ $# -ne 0 ]; do
      case "$1" in
        -D) _ddir=$2; shift 2 ;;
        --root) _root=$2; shift 2 ;;
        --pidfile) _pidfile=$2; shift 2 ;;
        --action-script) _act=$2; shift 2 ;;
        --external)
          case "$2" in
            mnt\[minc_console\]:*) _console=${2#mnt\[minc_console\]:} ;;
          esac
          shift 2
          ;;
        *) shift 1 ;;
      esac
    done
    [ -d "$_root/bin" ]
    [ -f "$_ddir/core-1.img" ]
    if [ -n "$_console" ]; then
      echo "resumed-by-mock" >> "$_console"
    fi
    sleep 60 < /dev/null > /dev/null 2>&1 &
    _child=$!
    echo "$_child" > "$_pidfile"
    if [ -n "$_act" ]; then
      CRTOOLS_SCRIPT_ACTION=post-resume "$_act"
    fi
    wait "$_child" ||:
    ;;
  *)
    exit 1
    ;;
esac
EOF
      chmod 755 "$MOCK_CRIU"
      export MINC_CRIU_BIN="$MOCK_CRIU"
      export MOCK_CRIU_LOG="$MOCK_LOG"

      # 3c. Named snapshot with --leave-running
      ./marten checkpoint --leave-running myweb snap1
      ./marten lc | grep "myweb" | grep -q "RUNNING"
      [ -f "$CONT_DIR/checkpoints/snap1/criu/core-1.img" ]
      [ -f "$CONT_DIR/checkpoints/snap1/storage/var/data/state.txt" ]
      ./marten checkpoint --list myweb | grep -q "snap1"

      # 3d. Default checkpoint (stops container)
      ./marten checkpoint myweb
      ./marten lc | grep "myweb" | grep -q "CHECKPOINTED"
      grep -q -- "--external mnt\[/mnt/ext\]:minc_bind_" "$CONT_DIR/checkpoints/default/criu/../dump.log" 2>/dev/null || \
        grep -q -- "--external mnt\[/mnt/ext\]:minc_bind_" "$MOCK_LOG"
      grep -q -- "--external net\[[0-9]*\]:minc_net" "$MOCK_LOG"

      # 3e. Export existing checkpoint (both standalone file and stdout pipe '-')
      ./marten checkpoint --standalone --export "$TEST_BASE/myweb.ckpt.tar.gz" myweb
      [ -s "$TEST_BASE/myweb.ckpt.tar.gz" ]
      ./marten checkpoint --export - myweb snap1 > "$TEST_BASE/snap1.ckpt.tar.gz"
      [ -s "$TEST_BASE/snap1.ckpt.tar.gz" ]

      # 3f. Restore local container and verify logs + status + stop
      ./marten restore myweb
      ./marten lc | grep "myweb" | grep -q "RUNNING"
      ./marten logs myweb | grep -q "initial-log-line"
      ./marten logs myweb | grep -q "resumed-by-mock"
      ./marten stop myweb
      _tries=0
      while [ "$_tries" -lt 30 ] && ./marten lc | grep "myweb" | grep -q "RUNNING"; do
        sleep 0.1 2>/dev/null || sleep 1
        _tries=$((_tries + 1))
      done
      ./marten lc | grep "myweb" | grep -q "CHECKPOINTED"

      # 3g. Remove named checkpoint
      ./marten checkpoint --rm myweb snap1
      ! ./marten checkpoint --list myweb | grep -q "snap1"

      # 3h. Cold migration test: import into a fresh MINCS_DIR via stdin '-' with --bind override
      MIG_MINCS="$TEST_BASE/mincs_dst"
      mkdir -p "$MIG_MINCS"
      MINCS_DIR="$MIG_MINCS" ./marten restore --import - --name myweb-mig -b "$BIND_HOST2:/mnt/ext" < "$TEST_BASE/myweb.ckpt.tar.gz"
      MINCS_DIR="$MIG_MINCS" ./marten lc | grep "myweb-mig" | grep -q "RUNNING"
      MINCS_DIR="$MIG_MINCS" ./marten li | grep -q "ckptbase"
      MINCS_DIR="$MIG_MINCS" ./marten logs myweb-mig | grep -q "initial-log-line"
      grep -q -- "--external mnt\[minc_bind_1\]:$BIND_HOST2" "$MOCK_LOG"
      MINCS_DIR="$MIG_MINCS" ./marten stop myweb-mig
      _tries=0
      while [ "$_tries" -lt 30 ] && MINCS_DIR="$MIG_MINCS" ./marten lc | grep "myweb-mig" | grep -q "RUNNING"; do
        sleep 0.1 2>/dev/null || sleep 1
        _tries=$((_tries + 1))
      done

      unset MINC_CRIU_BIN MOCK_CRIU_LOG
    fi
  fi

  rm_rf_test "$RT_DIR"
fi

rm_rf_test "$TEST_BASE"
