#!/bin/sh
# description: Test rootless QEMU checkpoint/restore, blk CoW snapshots, port rebinding, and live migration (no CRIU)

case "$(uname -m)" in
  x86_64) ;;
  *) exit 0 ;;
esac

if [ ! -f ./libexec/ermine/vmlinuz.x86_64 ] || [ ! -r ./libexec/ermine/initramfs.x86_64 ]; then
  exit 0
fi

if ! command -v qemu-system-x86_64 > /dev/null 2>&1 || \
   ! command -v busybox > /dev/null 2>&1 || \
   ! command -v socat > /dev/null 2>&1; then
  exit 0
fi

if [ "$(id -u)" -ne 0 ] && ! unshare --user --map-root-user true 2>/dev/null; then
  exit 0
fi

TEST_BASE=$(mktemp -d "$SHARED_DIR/qemu_ckpt_test-XXXXXX")
SRC_MINCS="$TEST_BASE/src_mincs"
DST_MINCS="$TEST_BASE/dst_mincs"
export MINCS_DIR="$SRC_MINCS"
mkdir -p "$SRC_MINCS" "$DST_MINCS"

cleanup_qemu_ckpt() {
  _rc=$?
  for _d in "$SRC_MINCS/containers"/* "$DST_MINCS/containers"/*; do
    if [ -s "$_d/pid" ]; then
      _p=$(cat "$_d/pid" 2>/dev/null ||:)
      [ -n "$_p" ] && kill -9 "$_p" 2>/dev/null ||:
    fi
  done
  rm_rf_test "$TEST_BASE"
  return "$_rc"
}
trap cleanup_qemu_ckpt EXIT

# Build a minimal BusyBox rootfs image for marten
IMG_SRC="$TEST_BASE/imgsrc"
mkdir -p "$IMG_SRC/bin" "$IMG_SRC/etc" "$IMG_SRC/dev" "$IMG_SRC/proc" \
         "$IMG_SRC/sys" "$IMG_SRC/tmp" "$IMG_SRC/var/data"
BB_BIN=$(command -v busybox)
cp "$BB_BIN" "$IMG_SRC/bin/busybox"
for _c in sh sleep umount mkdir echo cat rm ls touch head tail grep awk env cut nc wc date; do
  ln -s busybox "$IMG_SRC/bin/$_c"
done
for _lib in $(ldd "$BB_BIN" 2>/dev/null | awk '/=> \//{print $3} /^\//{print $1}'); do
  [ -r "$_lib" ] || continue
  mkdir -p "$IMG_SRC$(dirname "$_lib")"
  cp -L "$_lib" "$IMG_SRC$_lib"
done

IMG_ID=$(./marten import "$IMG_SRC")
./marten tag "$IMG_ID" qemuckptbase

# ---------------------------------------------------------------------------
# 1. Phase 1: virtiofs mode (default) C/R + --leave-running + ermine-agent
# ---------------------------------------------------------------------------
VFS_UUID=$(./minc --qemu -r qemuckptbase -B --name qvfs --mem-limit 256M --cpus 1 sh -c '
  echo "REG_VFS_11" > /var/data/reg.txt
  exec 3</var/data/reg.txt
  _i=0
  while [ "$_i" -lt 200 ]; do
    _i=$((_i + 1))
    _r=$(cat /proc/self/fd/3 2>/dev/null || echo ERR3)
    echo "VTICK=$_i REG=$_r"
    sleep 1
  done
' < /dev/null | head -n 1)
VFS_CDIR=$(./libexec/minc-farm dir "$VFS_UUID")

_t=0
while [ "$_t" -lt 120 ]; do
  grep -q 'VTICK=2 REG=REG_VFS_11' "$VFS_CDIR/log" 2>/dev/null && break
  sleep 0.1 2>/dev/null || sleep 1
  _t=$((_t + 1))
done
grep -q 'VTICK=2 REG=REG_VFS_11' "$VFS_CDIR/log"

# Verify virtio-serial ermine-agent responds to ping/sync/hwclock
VFS_SOCKDIR=$(cat "$VFS_CDIR/vm.sockdir")
[ "$(./libexec/minc-qmp "$VFS_SOCKDIR/agent.sock" agent ping)" = "pong" ]
[ "$(./libexec/minc-qmp "$VFS_SOCKDIR/agent.sock" agent sync)" = "ok" ]

# Named --leave-running snapshot + inspect metadata
./marten checkpoint --leave-running qvfs snap1 > /dev/null
if command -v jq > /dev/null 2>&1; then
  ./marten inspect --json qvfs | jq -e '.checkpoints[] | select(.name == "snap1" and .backend == "qemu")' > /dev/null
fi

# Stop checkpoint -> CHECKPOINTED status -> local restore
./marten checkpoint qvfs > /dev/null
./marten lc -v | grep -q 'CHECKPOINTED.*qvfs'
VFS_BEFORE=$(awk -F= '/VTICK=/{split($2,a," "); v=a[1]} END{print v+0}' "$VFS_CDIR/log")
./marten restore qvfs > /dev/null

_t=0
VFS_AFTER=0
while [ "$_t" -lt 120 ]; do
  VFS_AFTER=$(awk -F= '/VTICK=/{split($2,a," "); v=a[1]} END{print v+0}' "$VFS_CDIR/log")
  [ "${VFS_AFTER:-0}" -gt "$VFS_BEFORE" ] && break
  sleep 0.1 2>/dev/null || sleep 1
  _t=$((_t + 1))
done
[ "$VFS_AFTER" -gt "$VFS_BEFORE" ]
tail -n 1 "$VFS_CDIR/log" | grep -q 'REG=REG_VFS_11'
./marten kill qvfs > /dev/null 2>&1 ||:

# ---------------------------------------------------------------------------
# 2. Phase 2 & 3: blk mode (unlinked FD + CoW rollback + clone + live migrate)
# ---------------------------------------------------------------------------
if command -v mksquashfs > /dev/null 2>&1 && \
   command -v mke2fs > /dev/null 2>&1 && \
   command -v qemu-img > /dev/null 2>&1; then

  BLK_UUID=$(MINC_QEMU_FS=blk ./minc --qemu -r qemuckptbase -B --name qblk --mem-limit 256M --cpus 1 -p 18941:8080 sh -c '
    echo "PRE_SNAP" > /var/data/state.txt
    echo "UNL_BLK_99" > /var/data/unl.txt
    exec 4</var/data/unl.txt
    rm -f /var/data/unl.txt
    (while true; do printf "HTTP/1.0 200 OK\r\n\r\nQEMU_LIVE_TCP_OK\n" | nc -l -p 8080 > /dev/null 2>&1; done) &
    _i=0
    while [ "$_i" -lt 200 ]; do
      _i=$((_i + 1))
      [ "$_i" -eq 6 ] && echo "POST_SNAP" > /var/data/state.txt
      echo "DISK_$_i" >> /var/data/live.log
      _u=$(cat /proc/self/fd/4 2>/dev/null || echo ERR4)
      _s=$(cat /var/data/state.txt 2>/dev/null || echo ERRS)
      echo "BTICK=$_i UNL=$_u STATE=$_s"
      sleep 1
    done
  ' < /dev/null | head -n 1)
  BLK_CDIR=$(./libexec/minc-farm dir "$BLK_UUID")

  _t=0
  while [ "$_t" -lt 120 ]; do
    grep -q 'BTICK=2 UNL=UNL_BLK_99 STATE=PRE_SNAP' "$BLK_CDIR/log" 2>/dev/null && break
    sleep 0.1 2>/dev/null || sleep 1
    _t=$((_t + 1))
  done
  grep -q 'BTICK=2 UNL=UNL_BLK_99 STATE=PRE_SNAP' "$BLK_CDIR/log"

  # Live CoW snapshot (blockdev-snapshot-sync) + standalone export at PRE_SNAP
  ./marten checkpoint --leave-running --export "$TEST_BASE/qblk-snap1.tar.gz" --standalone qblk snap1 > /dev/null

  # Wait for live container to mutate state.txt -> POST_SNAP
  _t=0
  while [ "$_t" -lt 120 ]; do
    grep -q 'STATE=POST_SNAP' "$BLK_CDIR/log" 2>/dev/null && break
    sleep 0.1 2>/dev/null || sleep 1
    _t=$((_t + 1))
  done
  grep -q 'STATE=POST_SNAP' "$BLK_CDIR/log"

  # Import standalone snap1 archive as concurrent branch clone while qblk keeps running
  ./marten restore --import "$TEST_BASE/qblk-snap1.tar.gz" --name qblkclone -p 18943:8080 > /dev/null
  CLONE_CDIR=$(./libexec/minc-farm dir qblkclone)

  _t=0
  while [ "$_t" -lt 120 ]; do
    grep -q 'BTICK=5 UNL=UNL_BLK_99 STATE=PRE_SNAP' "$CLONE_CDIR/log" 2>/dev/null && break
    sleep 0.1 2>/dev/null || sleep 1
    _t=$((_t + 1))
  done
  grep -q 'BTICK=5 UNL=UNL_BLK_99 STATE=PRE_SNAP' "$CLONE_CDIR/log"
  ./marten kill qblkclone > /dev/null 2>&1 ||:

  # Rootless Live Pre-Copy Migration (NBD drive-mirror + KVM live RAM + port rebind 18941 -> 18942)
  MOCK_SSH="$TEST_BASE/mock_ssh.sh"
  cat > "$MOCK_SSH" << 'EOF'
#!/bin/sh
while [ $# -gt 0 ]; do
  case "$1" in
    -o|-p|-i|-S) shift 2 ;;
    -*) shift 1 ;;
    *) break ;;
  esac
done
shift 1
exec sh -c "$*"
EOF
  chmod +x "$MOCK_SSH"

  MIG_OUT=$(MINC_SSH_BIN="$MOCK_SSH" ./marten migrate --live -p 18942:8080 \
    --remote-marten "$PWD/marten" --remote-mincs-dir "$DST_MINCS" qblk mockhost)
  printf "%s\n" "$MIG_OUT" | grep -q 'mode=live, backend=qemu'

  DST_CDIR=$(MINCS_DIR="$DST_MINCS" ./libexec/minc-farm dir qblk)
  MIG_BEFORE=$(awk -F= '/BTICK=/{split($2,a," "); v=a[1]} END{print v+0}' "$DST_CDIR/log")
  _t=0
  MIG_AFTER=0
  while [ "$_t" -lt 120 ]; do
    MIG_AFTER=$(awk -F= '/BTICK=/{split($2,a," "); v=a[1]} END{print v+0}' "$DST_CDIR/log")
    [ "${MIG_AFTER:-0}" -gt "$MIG_BEFORE" ] && break
    sleep 0.1 2>/dev/null || sleep 1
    _t=$((_t + 1))
  done
  [ "$MIG_AFTER" -gt "$MIG_BEFORE" ]
  tail -n 1 "$DST_CDIR/log" | grep -q 'UNL=UNL_BLK_99'

  # Confirm listening TCP service responds on rebound destination port 18942
  DST_TCP=$(nc -w 2 127.0.0.1 18942 < /dev/null 2>/dev/null | tr -d '\r' ||:)
  printf "%s\n" "$DST_TCP" | grep -q 'QEMU_LIVE_TCP_OK'

  MINCS_DIR="$DST_MINCS" ./marten kill qblk > /dev/null 2>&1 ||:
fi
