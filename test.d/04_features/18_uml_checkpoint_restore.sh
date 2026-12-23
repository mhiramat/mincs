#!/bin/sh
# description: Test rootless UML checkpoint/restore, port rebinding, and cold migration (no CRIU)

case "$(uname -m)" in
  x86_64|i[3456]86) ;;
  *) exit 0 ;;
esac

if [ ! -x ./libexec/ermine/vmlinuz.um ] || [ ! -r ./libexec/ermine/initramfs.um ]; then
  exit 0
fi

if ! ./libexec/ermine/vmlinuz.um --showconfig 2>/dev/null | grep -qx 'CONFIG_UML_CHECKPOINT=y'; then
  exit 0
fi

if [ "$(id -u)" -ne 0 ] && ! unshare --user --map-root-user true 2>/dev/null; then
  exit 0
fi

if ! command -v busybox > /dev/null 2>&1; then
  exit 0
fi

TEST_BASE=$(mktemp -d "$SHARED_DIR/uml_ckpt_test-XXXXXX")
SRC_MINCS="$TEST_BASE/src_mincs"
DST_MINCS="$TEST_BASE/dst_mincs"
export MINCS_DIR="$SRC_MINCS"
mkdir -p "$SRC_MINCS" "$DST_MINCS"

cleanup_uml_ckpt() {
  _rc=$?
  for _d in "$SRC_MINCS/containers"/* "$DST_MINCS/containers"/* "$TEST_BASE/netcont"; do
    if [ -s "$_d/pid" ]; then
      _p=$(cat "$_d/pid" 2>/dev/null ||:)
      [ -n "$_p" ] && kill -9 "$_p" 2>/dev/null ||:
    fi
  done
  rm_rf_test "$TEST_BASE"
  return "$_rc"
}
trap cleanup_uml_ckpt EXIT

wait_for_stopped() { # cdir
  _w_cdir=$1
  _w_i=0
  while [ "$_w_i" -lt 60 ]; do
    if [ ! -s "$_w_cdir/pid" ]; then
      return 0
    fi
    _w_p=$(cat "$_w_cdir/pid" 2>/dev/null ||:)
    if [ -z "$_w_p" ] || ! kill -0 "$_w_p" 2>/dev/null; then
      return 0
    fi
    sleep 0.1 2>/dev/null || sleep 1
    _w_i=$((_w_i + 1))
  done
  return 1
}

# Build a minimal BusyBox rootfs image
IMG_SRC=$(mktemp -d "$TEST_BASE/imgsrc-XXXXXX")
mkdir -p "$IMG_SRC/bin" "$IMG_SRC/etc" "$IMG_SRC/dev" "$IMG_SRC/proc" \
  "$IMG_SRC/sys" "$IMG_SRC/tmp" "$IMG_SRC/var/data"
echo "uml-base-v1" > "$IMG_SRC/var/data/base.txt"

BB_BIN=$(command -v busybox)
cp "$BB_BIN" "$IMG_SRC/bin/busybox"
for _cmd in sh sleep umount mkdir echo cat rm ls touch head tail grep awk env cut nproc; do
  ln -s busybox "$IMG_SRC/bin/$_cmd"
done
for _lib in $(ldd "$BB_BIN" 2>/dev/null | awk '/=> \//{print $3} /^\//{print $1}'); do
  [ -f "$_lib" ] || continue
  mkdir -p "$IMG_SRC$(dirname "$_lib")"
  cp -L "$_lib" "$IMG_SRC$_lib"
done

IMG_ID=$(./marten import "$IMG_SRC")
./marten tag "$IMG_ID" umlckptbase

# --- 1. Stateful counter + regular & unlinked open files over hostfs OverlayFS ---
CONT_UUID=$(./minc --um -r umlckptbase -B --name umlapp --mem-limit 128M sh -c '
  echo "REG_DATA_11" > /var/data/reg.txt
  echo "UNL_DATA_22" > /var/data/unl.txt
  exec 3</var/data/reg.txt
  exec 4</var/data/unl.txt
  rm -f /var/data/unl.txt
  _i=0
  while [ "$_i" -lt 200 ]; do
    _i=$((_i + 1))
    _r=$(cat /proc/self/fd/3 2>/dev/null || echo ERR3)
    _u=$(cat /proc/self/fd/4 2>/dev/null || echo ERR4)
    _h=$(ls -a /var/data | grep -c "minc-orphan" ||:)
    echo "TICK=$_i REG=$_r UNL=$_u HID=$_h"
    sleep 1
  done
' | head -n 1)
CONT_DIR=$(./libexec/minc-farm dir "$CONT_UUID")

_tries=0
while [ "$_tries" -lt 100 ]; do
  if grep -q "TICK=2 " "$CONT_DIR/log" 2>/dev/null; then
    break
  fi
  sleep 0.1 2>/dev/null || sleep 1
  _tries=$((_tries + 1))
done
grep -q "TICK=2 REG=REG_DATA_11 UNL=UNL_DATA_22 HID=0" "$CONT_DIR/log"

# 1a. Named snapshot with --leave-running
./marten checkpoint --leave-running umlapp snap1
./marten lc | grep "umlapp" | grep -q "RUNNING"
[ -f "$CONT_DIR/checkpoints/snap1/uml/vmstate.img" ]
[ -f "$CONT_DIR/checkpoints/snap1/storage/var/data/reg.txt" ]
./marten checkpoint --list umlapp | grep "snap1" | grep -q "uml"

if command -v jq > /dev/null 2>&1; then
  ./marten inspect --json umlapp | jq -e '
    .name == "umlapp" and
    .status == "RUNNING" and
    (.checkpoints | length) == 1 and
    .checkpoints[0].name == "snap1" and
    .checkpoints[0].backend == "uml" and
    .checkpoints[0].mode == "running" and
    .checkpoints[0].fs_snapshot == true
  ' > /dev/null
fi

# 1b. Default stop checkpoint
./marten checkpoint umlapp
./marten lc | grep "umlapp" | grep -q "CHECKPOINTED"
./marten inspect umlapp | grep -q "backend=uml"

_tick_before=$(awk '/^TICK=/{t=$1} END{sub(/^TICK=/,"",t); print t}' "$CONT_DIR/log")
[ "${_tick_before:-0}" -ge 2 ]

# 1c. Local restore and verify counter + unlinked open FD + hidden .minc-orphan
./marten restore umlapp
./marten lc | grep "umlapp" | grep -q "RUNNING"

_tries=0
_want_tick=$((_tick_before + 2))
while [ "$_tries" -lt 80 ]; do
  if grep -q "TICK=$_want_tick " "$CONT_DIR/log" 2>/dev/null; then
    break
  fi
  sleep 0.1 2>/dev/null || sleep 1
  _tries=$((_tries + 1))
done
grep -q "TICK=$_want_tick REG=REG_DATA_11 UNL=UNL_DATA_22 HID=0" "$CONT_DIR/log"

# 1d. Remove named snapshot
./marten checkpoint --rm umlapp snap1
! ./marten checkpoint --list umlapp | grep -q "snap1"

# 1e. Repeated checkpoint + standalone archive export + import into fresh MINCS_DIR
./marten checkpoint --standalone --export "$TEST_BASE/umlapp.ckpt.tar.gz" umlapp
[ -s "$TEST_BASE/umlapp.ckpt.tar.gz" ]

MINCS_DIR="$DST_MINCS" ./marten restore --import "$TEST_BASE/umlapp.ckpt.tar.gz" --name umlapp-imp
MINCS_DIR="$DST_MINCS" ./marten lc | grep "umlapp-imp" | grep -q "RUNNING"
IMP_DIR=$(MINCS_DIR="$DST_MINCS" ./libexec/minc-farm dir umlapp-imp)

_imp_before=$(awk '/^TICK=/{t=$1} END{sub(/^TICK=/,"",t); print t}' "$IMP_DIR/log")
_imp_want=$((_imp_before + 2))
_tries=0
while [ "$_tries" -lt 80 ]; do
  if grep -q "TICK=$_imp_want " "$IMP_DIR/log" 2>/dev/null; then
    break
  fi
  sleep 0.1 2>/dev/null || sleep 1
  _tries=$((_tries + 1))
done
grep -q "TICK=$_imp_want REG=REG_DATA_11 UNL=UNL_DATA_22 HID=0" "$IMP_DIR/log"

# Verify marten commit excludes .minc-orphan directory
COMMIT_ID=$(MINCS_DIR="$DST_MINCS" ./marten commit umlapp-imp | tail -n 1)
COMMIT_DIR=$(MINCS_DIR="$DST_MINCS" ./libexec/minc-farm idir "$COMMIT_ID")
[ ! -e "$COMMIT_DIR/root/.minc-orphan" ]
[ -f "$COMMIT_DIR/root/var/data/reg.txt" ]

MINCS_DIR="$DST_MINCS" ./marten kill umlapp-imp KILL
wait_for_stopped "$IMP_DIR"

# --- 2. Rootless SSH cold migration via mock SSH (no CRIU, no root) ---
MOCK_SSH="$TEST_BASE/mock-ssh"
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
exec sh -c "$2"
EOF
chmod 755 "$MOCK_SSH"

./marten restore umlapp
./marten lc | grep "umlapp" | grep -q "RUNNING"

PREFLIGHT=$(MINC_SSH_BIN="$MOCK_SSH" ./marten migrate --check \
  --remote-marten "$PWD/marten" \
  --remote-mincs-dir "$DST_MINCS" \
  umlapp mockhost)
printf "%s\n" "$PREFLIGHT" | grep -q "Migration preflight OK:"
printf "%s\n" "$PREFLIGHT" | grep -q "backend=uml"
printf "%s\n" "$PREFLIGHT" | grep -q "mode:   cold"

MINC_SSH_BIN="$MOCK_SSH" ./marten migrate --cold \
  --remote-marten "$PWD/marten" \
  --remote-mincs-dir "$DST_MINCS" \
  --name umlapp-mig \
  umlapp mockhost | grep -q "mode=cold, pre_dumps=0"
./marten lc | grep "umlapp" | grep -q "CHECKPOINTED"
MINCS_DIR="$DST_MINCS" ./marten lc | grep "umlapp-mig" | grep -q "RUNNING"

MIG_DIR=$(MINCS_DIR="$DST_MINCS" ./libexec/minc-farm dir umlapp-mig)
_mig_before=$(awk '/^TICK=/{t=$1} END{sub(/^TICK=/,"",t); print t}' "$MIG_DIR/log")
_mig_want=$((_mig_before + 2))
_tries=0
while [ "$_tries" -lt 80 ]; do
  if grep -q "TICK=$_mig_want " "$MIG_DIR/log" 2>/dev/null; then
    break
  fi
  sleep 0.1 2>/dev/null || sleep 1
  _tries=$((_tries + 1))
done
grep -q "TICK=$_mig_want REG=REG_DATA_11 UNL=UNL_DATA_22 HID=0" "$MIG_DIR/log"
MINCS_DIR="$DST_MINCS" ./marten kill umlapp-mig KILL
wait_for_stopped "$MIG_DIR"

# --- 3. Rootless networking: pasta + vec0 port rebinding, bind relocation, snapshot rollback ---
if [ "$(id -u)" -ne 0 ] && command -v pasta > /dev/null 2>&1 && command -v python3 > /dev/null 2>&1; then
  BIND1="$TEST_BASE/bind1"
  BIND2="$TEST_BASE/bind2"
  mkdir -p "$BIND1" "$BIND2"
  echo "FROM_BIND_1" > "$BIND1/data.txt"
  echo "FROM_BIND_2" > "$BIND2/data.txt"

  PORTS=$(python3 -c '
import socket
s1 = socket.socket(); s1.bind(("127.0.0.1", 0))
s2 = socket.socket(); s2.bind(("127.0.0.1", 0))
print(s1.getsockname()[1], s2.getsockname()[1])
s1.close(); s2.close()
')
  P1=${PORTS%% *}
  P2=${PORTS##* }

  NET_CDIR="$TEST_BASE/netcont"
  mkdir -p "$NET_CDIR"
  ./minc --um -t "$NET_CDIR" -B --name umlnet --mem-limit 160M \
    -p "${P1}:8080" -b "$BIND1:/mnt/ext:ro" \
    python3 -u -c '
import socket
s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("0.0.0.0", 8080))
s.listen(5)
print("READY", flush=True)
n = 0
while True:
    c, _ = s.accept()
    n += 1
    b = open("/mnt/ext/data.txt").read().strip()
    c.sendall((f"REQ={n} BIND={b}" + chr(10)).encode())
    c.close()
'

  _tries=0
  while [ "$_tries" -lt 100 ]; do
    grep -q "READY" "$NET_CDIR/log" 2>/dev/null && break
    sleep 0.1 2>/dev/null || sleep 1
    _tries=$((_tries + 1))
  done
  grep -q "READY" "$NET_CDIR/log"

  R1=$(python3 -c "import socket; c=socket.create_connection(('127.0.0.1', $P1), timeout=5); print(c.recv(128).decode().strip()); c.close()")
  [ "$R1" = "REQ=1 BIND=FROM_BIND_1" ]

  # Snapshot while serving on P1
  ./marten checkpoint --leave-running "$NET_CDIR" snap1
  R2=$(python3 -c "import socket; c=socket.create_connection(('127.0.0.1', $P1), timeout=5); print(c.recv(128).decode().strip()); c.close()")
  [ "$R2" = "REQ=2 BIND=FROM_BIND_1" ]

  # Stop checkpoint and restore on new host port P2 + relocated bind mount BIND2
  ./marten checkpoint "$NET_CDIR"
  ./marten restore -p "${P2}:8080" -b "$BIND2:/mnt/ext:ro" "$NET_CDIR"
  R3=$(python3 -c "import socket; c=socket.create_connection(('127.0.0.1', $P2), timeout=5); print(c.recv(128).decode().strip()); c.close()")
  [ "$R3" = "REQ=3 BIND=FROM_BIND_2" ]

  # Stop and time-travel restore earlier snapshot snap1 on P1 + BIND1
  kill -9 "$(cat "$NET_CDIR/pid")" 2>/dev/null ||:
  wait_for_stopped "$NET_CDIR"
  ./marten restore -p "${P1}:8080" -b "$BIND1:/mnt/ext:ro" "$NET_CDIR" snap1
  R4=$(python3 -c "import socket; c=socket.create_connection(('127.0.0.1', $P1), timeout=5); print(c.recv(128).decode().strip()); c.close()")
  [ "$R4" = "REQ=2 BIND=FROM_BIND_1" ]

  kill -9 "$(cat "$NET_CDIR/pid")" 2>/dev/null ||:
  wait_for_stopped "$NET_CDIR"
fi

# --- 4. SMP (--cpus 2, seccomp=auto) rootless UML checkpoint/restore ---
if ./libexec/ermine/vmlinuz.um --showconfig 2>/dev/null | grep -qx 'CONFIG_SMP=y'; then
  SMP_UUID=$(./minc --um --cpus 2 -r umlckptbase -B --name umlsmp --mem-limit 128M sh -c '
    echo "SMP_REG_55" > /var/data/sreg.txt
    echo "SMP_UNL_66" > /var/data/sunl.txt
    exec 3</var/data/sreg.txt
    exec 4</var/data/sunl.txt
    rm -f /var/data/sunl.txt
    (
      _j=0
      while [ "$_j" -lt 200 ]; do
        _j=$((_j + 1))
        echo "SUB=$_j"
        sleep 1
      done
    ) &
    _i=0
    while [ "$_i" -lt 200 ]; do
      _i=$((_i + 1))
      _r=$(cat /proc/self/fd/3 2>/dev/null || echo ERR3)
      _u=$(cat /proc/self/fd/4 2>/dev/null || echo ERR4)
      echo "STCK=$_i NPROC=$(nproc) REG=$_r UNL=$_u"
      sleep 1
    done
  ' | head -n 1)
  SMP_DIR=$(./libexec/minc-farm dir "$SMP_UUID")

  _tries=0
  while [ "$_tries" -lt 100 ]; do
    grep -q "STCK=2 " "$SMP_DIR/log" 2>/dev/null && break
    sleep 0.1 2>/dev/null || sleep 1
    _tries=$((_tries + 1))
  done
  grep -q "STCK=2 NPROC=2 REG=SMP_REG_55 UNL=SMP_UNL_66" "$SMP_DIR/log"

  # Live snapshot (--leave-running) followed by stop checkpoint
  ./marten checkpoint --leave-running umlsmp snap1
  ./marten lc | grep "umlsmp" | grep -q "RUNNING"

  ./marten checkpoint umlsmp
  ./marten lc | grep "umlsmp" | grep -q "CHECKPOINTED"

  _stck_before=$(awk '/^STCK=/{t=$1} END{sub(/^STCK=/,"",t); print t}' "$SMP_DIR/log")
  [ "${_stck_before:-0}" -ge 2 ]

  # Restore SMP container (automatically preserves --cpus 2 and seccomp=auto)
  ./marten restore umlsmp
  ./marten lc | grep "umlsmp" | grep -q "RUNNING"

  _stck_want=$((_stck_before + 2))
  _tries=0
  while [ "$_tries" -lt 80 ]; do
    grep -q "STCK=$_stck_want " "$SMP_DIR/log" 2>/dev/null && break
    sleep 0.1 2>/dev/null || sleep 1
    _tries=$((_tries + 1))
  done
  grep -q "STCK=$_stck_want NPROC=2 REG=SMP_REG_55 UNL=SMP_UNL_66" "$SMP_DIR/log"

  ./marten kill umlsmp KILL
  wait_for_stopped "$SMP_DIR"
fi
