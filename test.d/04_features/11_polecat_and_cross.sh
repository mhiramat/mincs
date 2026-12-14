#!/bin/sh
# description: Test cross-arch helpers, Unix socket binds, minc-trapper ports/fds, and rootless polecat

# --- 1. Unit tests for minc-smuggler OCI arch/variant mapping ---

eval "$(awk '/^oci_arch\(\)/,/^}/' libexec/minc-smuggler)"
eval "$(awk '/^oci_variant\(\)/,/^}/' libexec/minc-smuggler)"

[ "$(oci_arch x86_64)" = "amd64" ]
[ "$(oci_arch aarch64)" = "arm64" ]
[ "$(oci_arch arm64)" = "arm64" ]
[ "$(oci_arch armhf)" = "arm" ]
[ "$(oci_variant armhf)" = "v7" ]
[ "$(oci_arch armel)" = "arm" ]
[ "$(oci_variant armel)" = "v5" ]
[ "$(oci_arch i686)" = "386" ]
[ "$(oci_arch ppc64le)" = "ppc64le" ]
[ "$(oci_arch riscv64)" = "riscv64" ]
[ "$(oci_arch s390x)" = "s390x" ]
[ "$(oci_arch loongarch64)" = "loongarch64" ]

# --- 2. Unit tests for minc-trapper helpers (readelf -d, normalize_path) ---

eval "$(awk '/^getreqlibs\(\)/,/^}/' libexec/minc-trapper)"
eval "$(awk '/^normalize_path\(\)/,/^}/' libexec/minc-trapper)"
REQ_SH=$(getreqlibs /bin/sh)
[ -n "$REQ_SH" ]
[ "$(normalize_path '/opt/a/b/../../.pnpm/pkg')" = "/opt/.pnpm/pkg" ]
[ "$(normalize_path '//usr/lib/locale/ja_JP.utf8/../C.utf8/LC_PAPER')" = "/usr/lib/locale/C.utf8/LC_PAPER" ]
[ "$(normalize_path '/../../..')" = "/" ]

# --- 3. Unit test for minc-trapper --inspect (netstat ports + /proc/PID/fd) ---

if command -v python3 > /dev/null 2>&1; then
  INSP_DIR=$(mktemp -d "$SHARED_DIR/trapper-insp-XXXXXX")
  HELD_FILE=$(mktemp "$SHARED_DIR/trapper-held-XXXXXX")
  python3 -c '
import os, socket, sys, time
d, hf = sys.argv[1], sys.argv[2]
r, w = os.pipe()
f = open(hf, "w")
f.write("ok\n"); f.flush()
st = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
st.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
st.bind(("127.0.0.1", 0))
st.listen(2)
port = st.getsockname()[1]
sp = os.path.join(d, "insp.sock")
su = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
su.bind(sp)
su.listen(2)
with open(os.path.join(d, "port"), "w") as pf:
    pf.write(str(port))
with open(os.path.join(d, "pid"), "w") as pidf:
    pidf.write(str(os.getpid()))
time.sleep(10)
' "$INSP_DIR" "$HELD_FILE" &
  INSP_BG=$!
  _i=0
  while [ ! -s "$INSP_DIR/pid" ] && [ "$_i" -lt 40 ]; do
    sleep 0.05 2>/dev/null || sleep 1
    _i=$((_i + 1))
  done
  [ -s "$INSP_DIR/pid" ]
  ./libexec/minc-trapper --inspect "$INSP_DIR"
  INSP_PORT=$(cat "$INSP_DIR/port")
  grep -q "tcp 127.0.0.1:${INSP_PORT}" "$INSP_DIR/trapped.ports" || \
    grep -q "tcp \*:${INSP_PORT}" "$INSP_DIR/trapped.ports"
  grep -q "unix $INSP_DIR/insp.sock" "$INSP_DIR/trapped.ports"
  grep -q "^pipe pipe:\[" "$INSP_DIR/trapped.fds"
  grep -q "^file ${HELD_FILE}$" "$INSP_DIR/trapped.fds"
  kill -TERM "$INSP_BG" 2>/dev/null ||:
  wait "$INSP_BG" 2>/dev/null ||:
  rm -rf "$INSP_DIR" "$HELD_FILE"
fi

# --- 4. Rootless end-to-end checks ---

if [ "$(id -u)" -ne 0 ] && unshare --user --map-root-user true 2>/dev/null; then
  RT_DIR=$(mktemp -d "$SHARED_DIR/polecat-cross-rt-XXXXXX")
  export XDG_RUNTIME_DIR="$RT_DIR"

  # 4a. Passing host's own --arch should succeed without binfmt_misc
  OUT=$(./minc --arch "$(uname -m)" echo ARCH_SELF_OK)
  [ "$OUT" = "ARCH_SELF_OK" ]

  # 4b. Direct Unix domain socket file bind mount (-b host.sock:/run/host.sock)
  if command -v python3 > /dev/null 2>&1; then
    SOCK_DIR=$(mktemp -d "$SHARED_DIR/unix-sock-XXXXXX")
    python3 -c '
import socket, sys, os
sp = sys.argv[1]
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.bind(sp)
s.listen(2)
conn, _ = s.accept()
conn.sendall(b"HOST_SOCK_PING\n")
conn.close()
s.close()
' "$SOCK_DIR/host.sock" &
    HS_PID=$!
    _i=0
    while [ ! -S "$SOCK_DIR/host.sock" ] && [ "$_i" -lt 40 ]; do
      sleep 0.05 2>/dev/null || sleep 1
      _i=$((_i + 1))
    done
    [ -S "$SOCK_DIR/host.sock" ]
    OUT=$(./minc -b "$SOCK_DIR/host.sock:/run/host.sock" \
      python3 -c 'import socket; s=socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.connect("/run/host.sock"); print(s.recv(64).decode().strip()); s.close()')
    [ "$OUT" = "HOST_SOCK_PING" ]
    wait "$HS_PID" ||:
    rm -rf "$SOCK_DIR"
  fi

  # 4c. Rootless polecat CLI + scripted server trapping with test_command(),
  #     netstat port detection, /proc/PID/fd inspection, and runtime -B/-b/-p
  if command -v mksquashfs > /dev/null 2>&1 && \
     command -v strace > /dev/null 2>&1 && \
     command -v readelf > /dev/null 2>&1 && \
     (command -v squashfuse > /dev/null 2>&1 || command -v unsquashfs > /dev/null 2>&1); then
    PDIR=$(mktemp -d "$SHARED_DIR/polecat-e2e-XXXXXX")

    # Simple CLI bundle + runtime options
    ./polecat -o "$PDIR/ps-app.sh" / /bin/ps > /dev/null
    [ -x "$PDIR/ps-app.sh" ]
    "$PDIR/ps-app.sh" --info | grep -q "Bundled command : /bin/ps"
    "$PDIR/ps-app.sh" | grep -q '^[[:space:]]*1[[:space:]].*ps$'
    "$PDIR/ps-app.sh" -n raw -e FOO=bar -- -e | grep -q 'ps$'

    # Server bundle with test_command() + TCP port + Unix socket + pipe
    if command -v python3 > /dev/null 2>&1 && command -v pasta > /dev/null 2>&1; then
      cat > "$PDIR/srv.polecat" << 'SCRIPT'
COMMAND="/usr/bin/python3 /opt/srv.py"
MKDIRS="/run/app"

install_command() {
  mkdir -p /opt /run/app
  cat > /opt/srv.py << 'PY'
import os, socket, signal, sys, time
r, w = os.pipe()
logf = open("/tmp/srv-open.log", "w")
logf.write("started\n")
logf.flush()
s_tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s_tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s_tcp.bind(("0.0.0.0", 18945))
s_tcp.listen(5)
sockpath = "/run/app/srv.sock"
if os.path.exists(sockpath):
    os.unlink(sockpath)
s_ux = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s_ux.bind(sockpath)
s_ux.listen(5)
def stop(sig, frame):
    s_tcp.close()
    s_ux.close()
    logf.close()
    os.close(r)
    os.close(w)
    sys.exit(0)
signal.signal(signal.SIGTERM, stop)
signal.signal(signal.SIGINT, stop)
while True:
    time.sleep(0.2)
PY
}

test_command() {
  i=0
  while [ "$i" -lt 40 ]; do
    if python3 -c 'import socket; s=socket.create_connection(("127.0.0.1", 18945), 0.5); s.close()' 2>/dev/null; then
      return 0
    fi
    sleep 0.1
    i=$((i + 1))
  done
  return 1
}
SCRIPT
      ./polecat -o "$PDIR/srv-app.sh" -s "$PDIR/srv.polecat" / > /dev/null
      INFO=$("$PDIR/srv-app.sh" --info)
      printf "%s\n" "$INFO" | grep -q "tcp 0.0.0.0:18945"
      printf "%s\n" "$INFO" | grep -q "unix /run/app/srv.sock"
      printf "%s\n" "$INFO" | grep -q "pipe pipe:\["
      printf "%s\n" "$INFO" | grep -q "file /tmp/srv-open.log"

      mkdir -p "$PDIR/host-run"
      BGOUT=$("$PDIR/srv-app.sh" -B -b "$PDIR/host-run:/run/app" -p 18946:18945)
      BGDIR=$(printf "%s\n" "$BGOUT" | awk '{for(i=1;i<=NF;i++) if($i=="Dir:") print $(i+1)}')
      _i=0
      while [ "$_i" -lt 50 ]; do
        if [ -S "$PDIR/host-run/srv.sock" ] && \
           python3 -c 'import socket; s=socket.create_connection(("127.0.0.1", 18946), 0.5); s.close()' 2>/dev/null; then
          break
        fi
        sleep 0.1
        _i=$((_i + 1))
      done
      [ -S "$PDIR/host-run/srv.sock" ]
      python3 -c 'import socket; s=socket.create_connection(("127.0.0.1", 18946), 0.5); s.close()'
      python3 -c "import socket; s=socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.connect('$PDIR/host-run/srv.sock'); s.close()"
      if [ -s "$BGDIR/tmp/pid" ]; then
        kill -TERM "$(cat "$BGDIR/tmp/pid")" 2>/dev/null ||:
        _w=0
        while [ -d "$BGDIR" ] && [ "$_w" -lt 30 ]; do
          sleep 0.1
          _w=$((_w + 1))
        done
      fi
      [ ! -d "$BGDIR" ]
    fi

    # 4d. Regression tests for bugreport.md (#1-#7):
    #     - #1: Relative (pnpm-style) and absolute directory symlinks (no EEXIST)
    #     - #2: Shebang (#!) entrypoint script (#!/bin/sh and #!/usr/bin/env)
    #     - #3: RMDIRS runs before MKDIRS (wipes test data, leaves empty dir)
    #     - #4: set -e enforced inside test_command() (failing cmd fails build)
    #     - #5: No double-copying of upperdir files installed by install_command()
    #     - #6: Env hygiene (LC_ALL=C, proxy scrub, TRAP_ENV) & EXCLUDE_PATHS
    #     - #7: SquashFS --comp (auto/zstd and gzip)
    mkdir -p "$PDIR/lower-src/opt/ext-real" "$PDIR/lower-src/opt/skip"
    echo "EXT_ABS_OK" > "$PDIR/lower-src/opt/ext-real/data.txt"
    echo "SKIP_SECRET" > "$PDIR/lower-src/opt/skip/secret.txt"
    ln -s "$PDIR/lower-src/opt/ext-real" "$PDIR/lower-src/opt/ext-link"

    cat > "$PDIR/bugfixes.polecat" << SCRIPT
COMMAND="/opt/app/entrypoint.sh"
RMDIRS="/var/lib/app"
MKDIRS="/var/lib/app"
EXCLUDE_PATHS="/opt/skip/*"
TRAP_ENV="MY_TRAP_VAR=hello_trap"

install_command() {
  mkdir -p /opt/app/node_modules/.pnpm/sdk/node_modules/@scope/sdk \
           /opt/app/node_modules/@scope \
           /var/lib/app
  echo "PNPM_REL_OK" > /opt/app/node_modules/.pnpm/sdk/node_modules/@scope/sdk/pkg.txt
  ln -s ../.pnpm/sdk/node_modules/@scope/sdk /opt/app/node_modules/@scope/sdk
  mkdir -p /opt/abs-real
  echo "ABS_DIR_OK" > /opt/abs-real/item.txt
  ln -s /opt/abs-real /opt/abs-link
  cat > /opt/app/entrypoint.sh << 'SH'
#!/bin/sh
set -eu
cat /opt/app/node_modules/@scope/sdk/pkg.txt
cat /opt/abs-link/item.txt
cat "$PDIR/lower-src/opt/ext-link/data.txt"
printf "ENV:%s:%s:%s\n" "\${LC_ALL:-UNSET}" "\${HTTP_PROXY:-UNSET}" "\${MY_TRAP_VAR:-UNSET}"
echo "dirty" > /var/lib/app/dirty.txt
[ -f "$PDIR/lower-src/opt/skip/secret.txt" ] && cat "$PDIR/lower-src/opt/skip/secret.txt" > /dev/null || true
if [ -f /var/lib/app/dirty.txt ]; then
  echo "VAR_DIR_READY"
fi
SH
  chmod 755 /opt/app/entrypoint.sh
}
SCRIPT
    # Run with poisoned host locale/proxy env and --exclude for the lowerdir file
    BUILD_LOG=$(HTTP_PROXY="http://127.0.0.1:1" LANG="ja_JP.UTF-8" \
      ./polecat --exclude "$PDIR/lower-src/opt/skip/*" -o "$PDIR/bugfixes.sh" -s "$PDIR/bugfixes.polecat" /)
    [ -x "$PDIR/bugfixes.sh" ]
    # #5: install_command() regular file should not be double-copied
    ! printf "%s\n" "$BUILD_LOG" | grep -q "^Install /opt/app/entrypoint.sh$"
    # #6: Verify LC_ALL=C, scrubbed HTTP_PROXY, and TRAP_ENV during trapping
    printf "%s\n" "$BUILD_LOG" | grep -qx "ENV:C:UNSET:hello_trap"
    # Run the built bundle: #1 (symlinks), #2 (#!/bin/sh), #3 (RMDIRS->MKDIRS), #6 (exclude)
    RUN_OUT=$("$PDIR/bugfixes.sh")
    printf "%s\n" "$RUN_OUT" | grep -qx "PNPM_REL_OK"
    printf "%s\n" "$RUN_OUT" | grep -qx "ABS_DIR_OK"
    printf "%s\n" "$RUN_OUT" | grep -qx "EXT_ABS_OK"
    printf "%s\n" "$RUN_OUT" | grep -qx "VAR_DIR_READY"
    # Verify RMDIRS wiped dirty.txt during build while MKDIRS recreated /var/lib/app,
    # and EXCLUDE_PATHS prevented secret.txt from being bundled.
    "$PDIR/bugfixes.sh" -- -c 'test -d /var/lib/app' 2>/dev/null || true
    UNS_DIR=$(mktemp -d "$PDIR/uns-XXXXXX")
    SIZE_SFS=$(awk -F= '/^SIZE=/{print $2; exit}' "$PDIR/bugfixes.sh")
    TOTAL_SFS=$(stat --format=%s "$PDIR/bugfixes.sh")
    OFFS_SFS=$((TOTAL_SFS - SIZE_SFS))
    tail -c +"$((OFFS_SFS + 1))" "$PDIR/bugfixes.sh" > "$PDIR/bugfixes.sfs"
    unsquashfs -f -d "$UNS_DIR" "$PDIR/bugfixes.sfs" > /dev/null
    [ -d "$UNS_DIR/var/lib/app" ]
    [ ! -e "$UNS_DIR/var/lib/app/dirty.txt" ]
    [ ! -e "$UNS_DIR/$PDIR/lower-src/opt/skip/secret.txt" ]
    [ -L "$UNS_DIR/opt/app/node_modules/@scope/sdk" ]
    [ -L "$UNS_DIR/opt/abs-link" ]

    # #2b: #!/usr/bin/env sh shebang script + #7 explicit --comp gzip
    cat > "$PDIR/envsb.polecat" << 'SCRIPT'
COMMAND="/opt/env-hello.sh"
install_command() {
  mkdir -p /opt
  cat > /opt/env-hello.sh << 'SH'
#!/usr/bin/env sh
echo "ENV_SHEBANG_OK"
SH
  chmod 755 /opt/env-hello.sh
}
SCRIPT
    ./polecat --comp gzip -o "$PDIR/envsb.sh" -s "$PDIR/envsb.polecat" / > /dev/null
    [ "$("$PDIR/envsb.sh")" = "ENV_SHEBANG_OK" ]

    # #4: Failing command inside test_command() before trailing "return 0" must fail build
    cat > "$PDIR/failtest.polecat" << 'SCRIPT'
COMMAND="/bin/sleep 5"
test_command() {
  false
  return 0
}
SCRIPT
    ! ./polecat -o "$PDIR/should-fail.sh" -s "$PDIR/failtest.polecat" / > /dev/null 2>&1

    rm -rf "$PDIR"
  fi

  rm -rf "$RT_DIR"
fi
