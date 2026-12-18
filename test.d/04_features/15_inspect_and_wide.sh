#!/bin/sh
# description: Test marten lc -v/--wide and marten inspect [--json]

TEST_BASE=$(mktemp -d "$SHARED_DIR/inspect_test-XXXXXX")
export MINCS_DIR="$TEST_BASE/mincs"
mkdir -p "$MINCS_DIR"

SRC=$(mktemp -d "$TEST_BASE/src-XXXXXX")
echo "base-layer" > "$SRC/file1"
IMG_ID=$(./marten import "$SRC")
./marten tag "$IMG_ID" inspbase

CID1=$(./libexec/minc-farm fork inspbase)
./marten rename "$CID1" inspapp
CDIR1=$(./libexec/minc-farm dir inspapp)

mkdir -p "$CDIR1/storage" "$CDIR1/checkpoints/default/criu"
echo "runtime-data" > "$CDIR1/storage/hello.txt"
echo "192.168.139.2" > "$CDIR1/ipv4"
echo "18080:8080 8443:443:tcp" > "$CDIR1/portmap"
echo "app log line" > "$CDIR1/log"
echo "debug line" > "$CDIR1/debug"
echo "mock-img" > "$CDIR1/checkpoints/default/criu/core-1.img"
cat > "$CDIR1/checkpoints/default/meta" << 'EOF'
timestamp='2026-12-18T00:00:00Z'
leave_running='0'
has_storage_snapshot='0'
pre_dumps='1'
EOF

eval "$(awk '/^shell_quote\(\)/,/^}/' libexec/minc-exec)"
eval "$(awk '/^save_minc_settings\(\)/,/^}/' libexec/minc-exec)"
(
  export MINC_UTSNAME="inspapp"
  export MINC_NETNS="minc123"
  export MINC_NETMODE="dens"
  export MINC_PORT_MAP="18080:8080 8443:443:tcp"
  export MINC_DNS="1.1.1.1 8.8.8.8"
  export MINC_RWBIND="/tmp/host_a:/mnt/data:ro"
  export MINC_USERSPEC="1000:1000"
  export MINC_DROPCAPS="net_raw"
  export MINC_NO_NEW_PRIVS=1
  export MINC_READONLY=0
  export MINC_ARCH="x86_64"
  export MINC_MEM_LIMIT="256M"
  export MINC_CPU_QUOTA="50000"
  export MINC_KEEPDIR=1
  save_minc_settings "$CDIR1/settings"
)

# --- 1. Stopped / Checkpointed wide listing (IPv4 must be '-' when not RUNNING) ---
WIDE_OUT=$(./marten lc -v)
printf "%s\n" "$WIDE_OUT" | head -n 1 | grep -q "IMAGE	IPV4	PORTS	CKPTS"
printf "%s\n" "$WIDE_OUT" | grep "inspapp" | grep -q "CHECKPOINTED	inspapp	inspbase	-	18080:8080,8443:443:tcp	1"
./marten lc --wide | grep "inspapp" | grep -q "inspbase"
# Default lc output remains unchanged (4 header fields)
[ "$(./marten lc | head -n 1 | awk '{print NF}')" -eq 4 ]

# --- 2. Human-readable inspect on CHECKPOINTED container ---
INSP_TXT=$(./marten inspect inspapp)
printf "%s\n" "$INSP_TXT" | grep -q "Name:         inspapp"
printf "%s\n" "$INSP_TXT" | grep -q "Status:       CHECKPOINTED"
printf "%s\n" "$INSP_TXT" | grep -q "NetMode:      dens"
printf "%s\n" "$INSP_TXT" | grep -q "IPv4:         -"
printf "%s\n" "$INSP_TXT" | grep -q "Ports:        18080:8080, 8443:443:tcp"
printf "%s\n" "$INSP_TXT" | grep -q "DNS:          1.1.1.1, 8.8.8.8"
printf "%s\n" "$INSP_TXT" | grep -q "BaseImage:    inspbase"
printf "%s\n" "$INSP_TXT" | grep -q "MemLimit:     256M"
printf "%s\n" "$INSP_TXT" | grep -q "pre_dumps=1"

# --- 3. JSON inspect on CHECKPOINTED container ---
INSP_JSON=$(./marten inspect --json inspapp)
if command -v jq > /dev/null 2>&1; then
  printf "%s\n" "$INSP_JSON" | jq -e '
    .name == "inspapp" and
    .status == "CHECKPOINTED" and
    .network.mode == "dens" and
    .network.ipv4 == null and
    (.network.ports | length) == 2 and
    (.network.dns | length) == 2 and
    .image.base_name == "inspbase" and
    (.image.binds | length) == 1 and
    .process.pid == null and
    .process.no_new_privs == true and
    .resources.mem_limit == "256M" and
    (.checkpoints | length) == 1 and
    .checkpoints[0].pre_dumps == 1
  ' > /dev/null
fi

# --- 4. RUNNING container exposes live IPv4, PID, Cmdline, RSS, and Uptime ---
sleep 30 &
DUMMY_PID=$!
echo "$DUMMY_PID" > "$CDIR1/pid"

./marten lc -v | grep "inspapp" | grep -q "RUNNING	inspapp	inspbase	192.168.139.2	"
RUN_JSON=$(./marten inspect --json inspapp)
if command -v jq > /dev/null 2>&1; then
  printf "%s\n" "$RUN_JSON" | jq -e --argjson p "$DUMMY_PID" '
    .status == "RUNNING" and
    .network.ipv4 == "192.168.139.2" and
    .process.pid == $p and
    (.process.cmdline | contains("sleep")) and
    .process.rss != null and
    .process.uptime_sec >= 0
  ' > /dev/null
fi
./marten stop inspapp
! kill -0 "$DUMMY_PID" 2>/dev/null
rm -f "$CDIR1/pid"

# --- 5. Multiple targets, directory path fallback, and missing target error ---
CID2=$(./libexec/minc-farm fork inspbase)
./marten rename "$CID2" inspapp2
MULTI_TXT=$(./marten inspect inspapp inspapp2)
printf "%s\n" "$MULTI_TXT" | grep -q "^---$"
if command -v jq > /dev/null 2>&1; then
  ./marten inspect --json inspapp inspapp2 | jq -e 'length == 2' > /dev/null
fi
./marten inspect "$CDIR1" | grep -q "Name:         inspapp"
! ./marten inspect no_such_container 2>/dev/null

./marten rmi -f inspbase
rm -rf "$TEST_BASE"
