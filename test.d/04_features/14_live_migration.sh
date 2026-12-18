#!/bin/sh
# description: Test pre-dump iterative checkpoints and SSH cold/live migration (mock SSH + mock CRIU)

TEST_BASE=$(mktemp -d "$SHARED_DIR/live_mig_test-XXXXXX")
SRC_MINCS="$TEST_BASE/src_mincs"
DST_MINCS="$TEST_BASE/dst_mincs"
export MINCS_DIR="$SRC_MINCS"
mkdir -p "$SRC_MINCS" "$DST_MINCS"

if [ "$(id -u)" -ne 0 ] && ! unshare --user --map-root-user true 2>/dev/null; then
  rm_rf_test "$TEST_BASE"
  exit 0
fi

RT_DIR=$(mktemp -d "$TEST_BASE/rt-XXXXXX")
export XDG_RUNTIME_DIR="$RT_DIR"

# Build minimal busybox image in SRC_MINCS
IMG_SRC=$(mktemp -d "$TEST_BASE/imgsrc-XXXXXX")
mkdir -p "$IMG_SRC/bin" "$IMG_SRC/etc" "$IMG_SRC/dev" "$IMG_SRC/proc" "$IMG_SRC/tmp" "$IMG_SRC/var/data"
echo "mig-base-v1" > "$IMG_SRC/var/data/base.txt"

if ! command -v busybox > /dev/null 2>&1; then
  rm_rf_test "$TEST_BASE"
  exit 0
fi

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

IMG_ID=$(./marten import "$IMG_SRC")
./marten tag "$IMG_ID" migbase

# Launch background container and verify kernel overlayfs (not fuse)
CONT_UUID=$(./minc -r migbase -B --user 0 --name migapp -n raw \
  sh -c 'echo "mig-log-start"; echo "state-ok" > /var/data/state.txt; sleep 60' | head -n 1)
CONT_DIR=$(./libexec/minc-farm dir "$CONT_UUID")

_tries=0
while [ "$_tries" -lt 50 ]; do
  if [ -s "$CONT_DIR/utsname" ] && [ -s "$CONT_DIR/pid" ] && \
     grep -q "mig-log-start" "$CONT_DIR/log" 2>/dev/null && \
     [ -f "$CONT_DIR/storage/var/data/state.txt" ]; then
    break
  fi
  sleep 0.1 2>/dev/null || sleep 1
  _tries=$((_tries + 1))
done
grep -q "mig-log-start" "$CONT_DIR/log"

_cpid=$(cat "$CONT_DIR/pid")
_rootfs=$(awk '$5 == "/" { for (i=6;i<=NF;i++) if ($i == "-") { fs=$(i+1); break } } END { print fs }' "/proc/$_cpid/mountinfo" 2>/dev/null ||:)
if [ "$_rootfs" = "fuse.fuse-overlayfs" ]; then
  ./marten stop migapp ||:
  rm_rf_test "$TEST_BASE"
  exit 0
fi

# Mock CRIU supporting check, pre-dump, dump (--prev-images-dir), and restore
MOCK_CRIU="$TEST_BASE/mock-criu"
MOCK_CRIU_FAIL="$TEST_BASE/mock-criu-fail"
MOCK_SSH="$TEST_BASE/mock-ssh"
MOCK_LOG="$TEST_BASE/mock.calls"

cat > "$MOCK_CRIU" << 'EOF'
#!/bin/sh
set -eu
cmd=${1:-}
shift 1
[ -n "${MOCK_CRIU_LOG:-}" ] && printf "criu %s %s\n" "$cmd" "$*" >> "$MOCK_CRIU_LOG"
case "$cmd" in
  check)
    exit 0
    ;;
  pre-dump)
    _tpid=""
    _ddir=""
    _prev=""
    _track=0
    while [ $# -ne 0 ]; do
      case "$1" in
        -t) _tpid=$2; shift 2 ;;
        -D) _ddir=$2; shift 2 ;;
        --prev-images-dir) _prev=$2; shift 2 ;;
        --track-mem) _track=1; shift 1 ;;
        *) shift 1 ;;
      esac
    done
    [ "$_track" -eq 1 ]
    [ -n "$_tpid" ] && kill -0 "$_tpid"
    mkdir -p "$_ddir"
    # Simulate shrinking dirty-page working set across iterations
    if [ -n "$_prev" ]; then
      ln -s "$_prev" "$_ddir/parent"
      dd if=/dev/zero of="$_ddir/pages-1.img" bs=1024 count=32 2>/dev/null
    else
      dd if=/dev/zero of="$_ddir/pages-1.img" bs=1024 count=128 2>/dev/null
    fi
    echo "mock-pd" > "$_ddir/pagemap-1.img"
    ;;
  dump)
    _tpid=""
    _ddir=""
    _act=""
    _prev=""
    _leave=0
    while [ $# -ne 0 ]; do
      case "$1" in
        -t) _tpid=$2; shift 2 ;;
        -D) _ddir=$2; shift 2 ;;
        --action-script) _act=$2; shift 2 ;;
        --prev-images-dir) _prev=$2; shift 2 ;;
        --leave-running) _leave=1; shift 1 ;;
        *) shift 1 ;;
      esac
    done
    mkdir -p "$_ddir"
    if [ -n "$_prev" ]; then
      [ -d "$_ddir/$_prev" ]
      ln -s "$_prev" "$_ddir/parent"
    fi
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
    if [ -L "$_ddir/parent" ]; then
      _ptgt=$(readlink "$_ddir/parent")
      [ -d "$_ddir/$_ptgt" ]
    fi
    if [ -n "$_console" ]; then
      echo "resumed-after-mig" >> "$_console"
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

cat > "$MOCK_CRIU_FAIL" << EOF
#!/bin/sh
if [ "\${1:-}" = "restore" ]; then
  echo "simulated remote restore failure" 1>&2
  exit 1
fi
exec "$MOCK_CRIU" "\$@"
EOF
chmod 755 "$MOCK_CRIU_FAIL"

# Mock SSH executing remote command locally via sh -c
cat > "$MOCK_SSH" << 'EOF'
#!/bin/sh
set -eu
while [ $# -gt 2 ]; do
  case "$1" in
    -o|-p|-i|-S) shift 2 ;;
    -*) shift 1 ;;
    *) break ;;
  esac
done
[ $# -eq 2 ] || exit 1
_host=$1
_cmd=$2
[ -n "${MOCK_CRIU_LOG:-}" ] && printf "ssh %s %s\n" "$_host" "$_cmd" >> "$MOCK_CRIU_LOG"
exec sh -c "$_cmd"
EOF
chmod 755 "$MOCK_SSH"

export MINC_CRIU_BIN="$MOCK_CRIU"
export MINC_SSH_BIN="$MOCK_SSH"
export MOCK_CRIU_LOG="$MOCK_LOG"

# --- 1. Local iterative pre-dump + final checkpoint + archive export/import ---
./marten checkpoint --pre-dump migapp
./marten checkpoint --pre-dump --pre-dump-mode read migapp
./marten lc | grep "migapp" | grep -q "RUNNING"
[ -L "$CONT_DIR/checkpoints/default/pre-2/parent" ]
[ "$(readlink "$CONT_DIR/checkpoints/default/pre-2/parent")" = "../pre-1" ]

./marten checkpoint migapp
./marten lc | grep "migapp" | grep -q "CHECKPOINTED"
[ -L "$CONT_DIR/checkpoints/default/criu/parent" ]
[ "$(readlink "$CONT_DIR/checkpoints/default/criu/parent")" = "../pre-2" ]
./marten checkpoint --list migapp | grep -E "default.*2$"

./marten checkpoint --standalone --export "$TEST_BASE/predump.ckpt.tar.gz" migapp
[ -s "$TEST_BASE/predump.ckpt.tar.gz" ]
tar -ztf "$TEST_BASE/predump.ckpt.tar.gz" | grep -q "checkpoint/pre-2/pages-1.img"

./marten restore migapp
./marten lc | grep "migapp" | grep -q "RUNNING"

# --- 2. Preflight check via marten migrate --check (defaults to --live) ---
PREFLIGHT=$(./marten migrate --check \
  --remote-marten "$PWD/marten" \
  --remote-criu "$MOCK_CRIU" \
  --remote-mincs-dir "$DST_MINCS" \
  migapp mockhost)
printf "%s\n" "$PREFLIGHT" | grep -q "Migration preflight OK:"
printf "%s\n" "$PREFLIGHT" | grep -q "mode:   live"
printf "%s\n" "$PREFLIGHT" | grep -q "missing_layers=1"

# --- 3. Explicit --cold migration ---
./marten migrate --cold \
  --remote-marten "$PWD/marten" \
  --remote-criu "$MOCK_CRIU" \
  --remote-mincs-dir "$DST_MINCS" \
  --name migapp-cold \
  migapp mockhost | grep -q "mode=cold, pre_dumps=0"
./marten lc | grep "migapp" | grep -q "CHECKPOINTED"
MINCS_DIR="$DST_MINCS" ./marten lc | grep "migapp-cold" | grep -q "RUNNING"
MINCS_DIR="$DST_MINCS" ./marten logs migapp-cold | grep -q "mig-log-start"
MINCS_DIR="$DST_MINCS" ./marten stop migapp-cold
_tries=0
while [ "$_tries" -lt 30 ] && MINCS_DIR="$DST_MINCS" ./marten lc | grep "migapp-cold" | grep -q "RUNNING"; do
  sleep 0.1 2>/dev/null || sleep 1
  _tries=$((_tries + 1))
done

# Resume source container for default live migration test
./marten restore migapp
./marten lc | grep "migapp" | grep -q "RUNNING"

# --- 4. Default live migration (no --live flag needed; 2 pre-dumps by default) ---
./marten migrate \
  --remote-marten "$PWD/marten" \
  --remote-criu "$MOCK_CRIU" \
  --remote-mincs-dir "$DST_MINCS" \
  --name migapp-live \
  migapp mockhost | grep -q "mode=live, pre_dumps=2"
MINCS_DIR="$DST_MINCS" ./marten lc | grep "migapp-live" | grep -q "RUNNING"
DST_CDIR=$(MINCS_DIR="$DST_MINCS" ./libexec/minc-farm dir migapp-live)
[ -d "$DST_CDIR/checkpoints/default/pre-1" ]
[ -d "$DST_CDIR/checkpoints/default/pre-2" ]
[ -L "$DST_CDIR/checkpoints/default/criu/parent" ]
[ -f "$DST_CDIR/storage/var/data/state.txt" ]
MINCS_DIR="$DST_MINCS" ./marten stop migapp-live
_tries=0
while [ "$_tries" -lt 30 ] && MINCS_DIR="$DST_MINCS" ./marten lc | grep "migapp-live" | grep -q "RUNNING"; do
  sleep 0.1 2>/dev/null || sleep 1
  _tries=$((_tries + 1))
done

# --- 5. Auto-fallback from --live to --cold when pre-dump fails ---
MOCK_CRIU_PD_FAIL="$TEST_BASE/mock-criu-pdfail"
cat > "$MOCK_CRIU_PD_FAIL" << EOF
#!/bin/sh
if [ "\${1:-}" = "pre-dump" ]; then
  echo "simulated pre-dump failure" 1>&2
  exit 1
fi
exec "$MOCK_CRIU" "\$@"
EOF
chmod 755 "$MOCK_CRIU_PD_FAIL"

./marten restore migapp
./marten lc | grep "migapp" | grep -q "RUNNING"
MINC_CRIU_BIN="$MOCK_CRIU_PD_FAIL" ./marten migrate \
  --remote-marten "$PWD/marten" \
  --remote-criu "$MOCK_CRIU" \
  --remote-mincs-dir "$DST_MINCS" \
  --name migapp-fallback \
  migapp mockhost | grep -q "mode=cold, pre_dumps=0"
MINCS_DIR="$DST_MINCS" ./marten lc | grep "migapp-fallback" | grep -q "RUNNING"
MINCS_DIR="$DST_MINCS" ./marten stop migapp-fallback
_tries=0
while [ "$_tries" -lt 30 ] && MINCS_DIR="$DST_MINCS" ./marten lc | grep "migapp-fallback" | grep -q "RUNNING"; do
  sleep 0.1 2>/dev/null || sleep 1
  _tries=$((_tries + 1))
done

# --- 6. Failure rollback test (--rollback restores source container) ---
./marten restore migapp
./marten lc | grep "migapp" | grep -q "RUNNING"
! ./marten migrate --live --rollback \
  --remote-marten "$PWD/marten" \
  --remote-criu "$MOCK_CRIU_FAIL" \
  --remote-mincs-dir "$DST_MINCS" \
  --name migapp-fail \
  migapp mockhost
./marten lc | grep "migapp" | grep -q "RUNNING"
! MINCS_DIR="$DST_MINCS" ./marten lc | grep -q "migapp-fail"

# --- 7. --remove-source test ---
./marten migrate --live --remove-source \
  --remote-marten "$PWD/marten" \
  --remote-criu "$MOCK_CRIU" \
  --remote-mincs-dir "$DST_MINCS" \
  --name migapp-final \
  migapp mockhost
! ./marten lc | grep -q "migapp"
MINCS_DIR="$DST_MINCS" ./marten lc | grep "migapp-final" | grep -q "RUNNING"
MINCS_DIR="$DST_MINCS" ./marten stop migapp-final
_tries=0
while [ "$_tries" -lt 30 ] && MINCS_DIR="$DST_MINCS" ./marten lc | grep "migapp-final" | grep -q "RUNNING"; do
  sleep 0.1 2>/dev/null || sleep 1
  _tries=$((_tries + 1))
done

unset MINC_CRIU_BIN MINC_SSH_BIN MOCK_CRIU_LOG
rm_rf_test "$RT_DIR"
rm_rf_test "$TEST_BASE"
