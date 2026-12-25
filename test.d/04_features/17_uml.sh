#!/bin/sh
# description: Test User-Mode Linux (UML) launcher, networking, and end-to-end execution

. ./libexec/minc-moult

# --- Part A: Unit / mock tests (architecture-independent) ---

# 1. Verify prepare_arch normalization for um / uml
prepare_arch um
[ "$ARCH" = "um" ]
[ "$QEMU_TTY" = "tty1" ]

prepare_arch uml
[ "$ARCH" = "um" ]
[ "$QEMU_TTY" = "tty1" ]

# 2. Verify helpful error when Ermine UML image is missing
_err=$(LIBEXEC="$SHARED_DIR/no-ermine" minc_moult um "$SHARED_DIR" "ro quiet" 2>&1 ||:)
printf "%s\n" "$_err" | grep -q "ermine-breeder --arch um"

# 3. Mock vmlinuz.um argv / console / uml_dir / vector-net / SMP verification
MOCK_LIBEXEC=$(mktemp -d "$SHARED_DIR/uml-libexec-XXXXXX")
MOCK_VIRT=$(mktemp -d "$SHARED_DIR/uml-virt-XXXXXX")
mkdir -p "$MOCK_LIBEXEC/ermine"
cat > "$MOCK_LIBEXEC/ermine/vmlinuz.um" << 'EOF'
#!/bin/sh
# Record each argv element on its own line so tests can assert word splitting
_i=0
for _a in "$@"; do
  _i=$((_i + 1))
  printf "ARG%d=%s\n" "$_i" "$_a"
done > "$MOCK_ARGS_FILE"
EOF
chmod +x "$MOCK_LIBEXEC/ermine/vmlinuz.um"
: > "$MOCK_LIBEXEC/ermine/initramfs.um"

# 3a. Quiet non-TTY mode: $3 split into separate argv items, con0=null, con1=null,fd:1, noreboot
MOCK_ARGS_FILE="$SHARED_DIR/uml-args-quiet"
export MOCK_ARGS_FILE
(
  LIBEXEC=$MOCK_LIBEXEC
  MINC_DEBUG=
  MINC_IP=
  MINC_UML_NET=
  MINC_UM_NCPUS=
  MINC_UM_SECCOMP=
  minc_moult um "$MOCK_VIRT" "ro quiet extra=1" < /dev/null
)
grep -qx 'ARG[0-9]*=ro' "$MOCK_ARGS_FILE"
grep -qx 'ARG[0-9]*=quiet' "$MOCK_ARGS_FILE"
grep -qx 'ARG[0-9]*=extra=1' "$MOCK_ARGS_FILE"
grep -qx 'ARG[0-9]*=con=null' "$MOCK_ARGS_FILE"
grep -qx 'ARG[0-9]*=con0=null' "$MOCK_ARGS_FILE"
grep -qx 'ARG[0-9]*=con1=null,fd:1' "$MOCK_ARGS_FILE"
grep -qx 'ARG[0-9]*=ssl=null' "$MOCK_ARGS_FILE"
grep -qx 'ARG[0-9]*=minc.fs=hostfs' "$MOCK_ARGS_FILE"
grep -qx 'ARG[0-9]*=console=tty0' "$MOCK_ARGS_FILE"
grep -qx 'ARG[0-9]*=noreboot' "$MOCK_ARGS_FILE"
grep -qx "ARG[0-9]*=hostfs=$MOCK_VIRT" "$MOCK_ARGS_FILE"
grep -q '^ARG[0-9]*=uml_dir=' "$MOCK_ARGS_FILE"

# 3b. Debug / non-quiet mode routes kernel console (con0) to host stderr
MOCK_ARGS_FILE="$SHARED_DIR/uml-args-debug"
export MOCK_ARGS_FILE
(
  LIBEXEC=$MOCK_LIBEXEC
  MINC_DEBUG=1
  MINC_IP=
  MINC_UML_NET=
  minc_moult um "$MOCK_VIRT" "ro quiet"
)
grep -qx 'ARG[0-9]*=con0=null,fd:2' "$MOCK_ARGS_FILE"

# 3c. Long virtdir path (>70 chars) allocates a short /tmp/minc-uml-* uml_dir and cleans it up
LONG_VIRT="$SHARED_DIR/long-virtdir-0123456789-0123456789-0123456789-0123456789-0123456789"
mkdir -p "$LONG_VIRT"
MOCK_ARGS_FILE="$SHARED_DIR/uml-args-long"
export MOCK_ARGS_FILE
(
  LIBEXEC=$MOCK_LIBEXEC
  MINC_DEBUG=
  MINC_IP=
  MINC_UML_NET=
  minc_moult um "$LONG_VIRT" "ro quiet"
)
_used_umldir=$(sed -n 's/^ARG[0-9]*=uml_dir=//p' "$MOCK_ARGS_FILE")
case "$_used_umldir" in
  /tmp/minc-uml-*) ;;
  *) echo "Expected short /tmp/minc-uml-* uml_dir, got: $_used_umldir" 1>&2; exit 1 ;;
esac
[ ! -e "$_used_umldir" ]

# 3d. Privileged MINC_IP sets vector TAP transport with ifup=ermine-ifup
MOCK_ARGS_FILE="$SHARED_DIR/uml-args-net"
export MOCK_ARGS_FILE
(
  LIBEXEC=$MOCK_LIBEXEC
  MINC_DEBUG=
  MINC_IP=10.1.0.2
  MINC_NETNSIF=tap-test1
  MINC_UML_NET=
  minc_moult um "$MOCK_VIRT" "ro quiet ip=10.1.0.2::10.1.0.1:255.255.255.0::vec0::8.8.8.8:"
)
grep -qx "ARG[0-9]*=vec0:transport=tap,ifname=tap-test1,ifup=$MOCK_LIBEXEC/ermine-ifup,gro=1" "$MOCK_ARGS_FILE"

# 3e. SMP + seccomp tuning flags
MOCK_ARGS_FILE="$SHARED_DIR/uml-args-smp"
export MOCK_ARGS_FILE
(
  LIBEXEC=$MOCK_LIBEXEC
  MINC_DEBUG=
  MINC_IP=
  MINC_UML_NET=
  MINC_UM_NCPUS=2
  MINC_UM_SECCOMP=
  minc_moult um "$MOCK_VIRT" "ro quiet"
)
grep -qx 'ARG[0-9]*=ncpus=2' "$MOCK_ARGS_FILE"
grep -qx 'ARG[0-9]*=seccomp=auto' "$MOCK_ARGS_FILE"

rm -rf "$MOCK_LIBEXEC" "$MOCK_VIRT" "$LONG_VIRT" \
  "$SHARED_DIR/uml-args-quiet" "$SHARED_DIR/uml-args-debug" \
  "$SHARED_DIR/uml-args-long" "$SHARED_DIR/uml-args-net" "$SHARED_DIR/uml-args-smp"

# --- Part B: End-to-end UML micro-VM checks when Ermine UML image exists ---
case "$(uname -m)" in
  x86_64|i[3456]86) ;;
  *) exit 0 ;;
esac

if [ ! -x ./libexec/ermine/vmlinuz.um ] || [ ! -r ./libexec/ermine/initramfs.um ]; then
  exit 0
fi

# 1. Clean stdout (exact byte match: no CR, no kernel boot/poweroff banner)
UOUT=$(./minc --um echo hello)
[ "$UOUT" = "hello" ]

# 1b. Bare command names must execute container binaries, never Ermine BusyBox applets
if command -v ls > /dev/null 2>&1 && ls --version 2>&1 | grep -qi "coreutils"; then
  ULS_VER=$(./minc --um ls --version)
  printf "%s\n" "$ULS_VER" | grep -qi "coreutils"
fi

# 2. Verify guest runs under User-Mode Linux and /dev, /proc, /sys are distinct
UINFO=$(./minc --um sh -c '
  grep -m1 "^vendor_id" /proc/cpuinfo
  echo ok > /dev/null && echo DEV_OK
  [ -r /proc/self/stat ] && echo PROC_OK
  [ -d /sys/kernel ] && echo SYS_OK
')
printf "%s\n" "$UINFO" | grep -q "User Mode Linux"
printf "%s\n" "$UINFO" | grep -qx "DEV_OK"
printf "%s\n" "$UINFO" | grep -qx "PROC_OK"
printf "%s\n" "$UINFO" | grep -qx "SYS_OK"

# 3. Exit status propagation from guest command
_rc=0
./minc --um sh -c 'exit 42' || _rc=$?
[ "$_rc" -eq 42 ]

# 4. Option forwarding (-e, -w, --name, --dns, --no-new-privs, --readonly, --nocaps, --user)
UOPTS=$(./minc --um -e FOO=bar -w /tmp --name umltest --dns 1.1.1.1 --no-new-privs \
  sh -c 'printf "%s|%s|%s|%s|%s\n" "$FOO" "$(pwd)" "$(hostname)" "$(awk "/^nameserver/{print \$2; exit}" /etc/resolv.conf)" "$(awk "/^NoNewPrivs:/{print \$2}" /proc/self/status)"')
[ "$UOPTS" = "bar|/tmp|umltest|1.1.1.1|1" ]

URO=$(./minc --um --readonly sh -c 'touch /should_fail 2>/dev/null && echo WRITABLE || echo READONLY_OK')
[ "$URO" = "READONLY_OK" ]

UUID_OUT=$(./minc --um --user 65534:65534 id -u)
[ "$UUID_OUT" = "65534" ]

# 5. Bind mount (read-only host directory inside UML container)
UBIND=$(mktemp -d "$SHARED_DIR/uml-bind-XXXXXX")
echo "uml_bind_ok" > "$UBIND/data.txt"
UBOUT=$(./minc --um -b "$UBIND:/mnt_uml_bind:ro" sh -c 'cat /mnt_uml_bind/data.txt; touch /mnt_uml_bind/x 2>/dev/null && echo W || echo RO')
rm -rf "$UBIND"
printf "%s\n" "$UBOUT" | grep -qx "uml_bind_ok"
printf "%s\n" "$UBOUT" | grep -qx "RO"

# 6. Persistent container reuse (-t DIR)
UKEEP=$(mktemp -d "$SHARED_DIR/uml-keep-XXXXXX")
./minc --um -t "$UKEEP" sh -c 'echo persisted_uml > /uml_marker'
UPERSIST=$(./minc --um -t "$UKEEP" cat /uml_marker)
unshare --user --map-root-user --map-auto rm -rf "$UKEEP" 2>/dev/null || rm -rf "$UKEEP"
[ "$UPERSIST" = "persisted_uml" ]

# 7. Interactive PTY check: CRLF (onlcr), host window size, controlling TTY, exit status
if command -v python3 > /dev/null 2>&1; then
  python3 - << 'PY'
import os, pty, select, subprocess, time, fcntl, struct, termios

master, slave = pty.openpty()
fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 100, 0, 0))
p = subprocess.Popen(["./minc", "--um", "/bin/sh"], stdin=slave, stdout=slave, stderr=slave, close_fds=True)
os.close(slave)
out = b""
sent = False
deadline = time.time() + 15
while time.time() < deadline:
    r, _, _ = select.select([master], [], [], 0.2)
    if r:
        try:
            chunk = os.read(master, 4096)
            if not chunk:
                break
            out += chunk
        except OSError:
            break
    if not sent and (b"# " in out or b"$ " in out):
        os.write(master, b"stty size\n")
        time.sleep(0.25)
        os.write(master, b"echo PTY_OK\n")
        time.sleep(0.25)
        os.write(master, b"exit 7\n")
        sent = True
    if p.poll() is not None:
        while True:
            r, _, _ = select.select([master], [], [], 0.1)
            if not r:
                break
            try:
                c = os.read(master, 4096)
                if not c:
                    break
                out += c
            except OSError:
                break
        break
os.close(master)
rc = p.wait(timeout=3)
text = out.decode(errors="replace")
assert rc == 7, f"expected rc=7, got {rc} out={text!r}"
assert "30 100" in text, f"missing terminal size 30 100 in {text!r}"
assert "PTY_OK\r\n" in text, f"missing CRLF output in {text!r}"
assert not any(text[i] == "\n" and (i == 0 or text[i - 1] != "\r") for i in range(len(text))), f"bare LF found in {text!r}"
assert "Cannot set tty process group" not in text, f"controlling tty error in {text!r}"
PY

  # 7b. --debug on an interactive PTY must not leave the host terminal in raw mode (ECHO/ICANON lost)
  python3 - << 'PY'
import os, pty, select, subprocess, termios, time

master, slave = pty.openpty()
before = termios.tcgetattr(slave)
p = subprocess.Popen(
    ["./minc", "--debug", "--um", "true"],
    stdin=slave, stdout=slave, stderr=slave, close_fds=True,
)
os.close(slave)
deadline = time.time() + 20
while time.time() < deadline:
    r, _, _ = select.select([master], [], [], 0.2)
    if r:
        try:
            if not os.read(master, 4096):
                break
        except OSError:
            break
    if p.poll() is not None:
        while True:
            r, _, _ = select.select([master], [], [], 0.05)
            if not r:
                break
            try:
                if not os.read(master, 4096):
                    break
            except OSError:
                break
        break
after = termios.tcgetattr(master)
os.close(master)
rc = p.wait(timeout=3)
assert rc == 0, f"expected rc=0, got {rc}"
assert (after[3] & termios.ECHO) == (before[3] & termios.ECHO), \
    f"ECHO changed: before={hex(before[3])} after={hex(after[3])}"
assert (after[3] & termios.ICANON) == (before[3] & termios.ICANON), \
    f"ICANON changed: before={hex(before[3])} after={hex(after[3])}"
assert after[:4] == before[:4], f"termios flags altered: before={before[:4]} after={after[:4]}"
PY
fi

# 8. SMP + seccomp verification (when UML kernel was built with CONFIG_SMP=y)
if ./libexec/ermine/vmlinuz.um --showconfig 2>/dev/null | grep -qx 'CONFIG_SMP=y'; then
  UNCPU=$(./minc --um --cpus 2 nproc)
  [ "$UNCPU" = "2" ]
  UNCPU_ENV=$(MINC_UM_NCPUS=2 ./minc --um nproc)
  [ "$UNCPU_ENV" = "2" ]
fi

# 8. Rootless networking checks (non-root only)
if [ "$(id -u)" -ne 0 ]; then
  # 8a. Isolated loopback-only mode (-n raw)
  URAW=$(./minc --um -n raw sh -c 'ip -4 -o addr show')
  printf "%s\n" "$URAW" | grep -q "127.0.0.1"
  ! printf "%s\n" "$URAW" | grep -q "vec0"

  # 8b. Rootless pasta networking with real host TCP connectivity
  if command -v pasta > /dev/null 2>&1 && command -v python3 > /dev/null 2>&1; then
    python3 - << 'PY'
import socket, threading, subprocess

s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", 0))
port = s.getsockname()[1]
s.listen(1)
s.settimeout(10)
got = []
def srv():
    try:
        c, _ = s.accept()
        c.sendall(b"UML_PASTA_OK\n")
        c.close()
        got.append(True)
    finally:
        s.close()

t = threading.Thread(target=srv, daemon=True)
t.start()
r = subprocess.run(
    ["./minc", "--um", "-n", "pasta", "python3", "-c",
     f'import socket; c=socket.create_connection(("10.0.2.2", {port}), timeout=5); print(c.recv(64).decode().strip())'],
    capture_output=True, text=True, timeout=20
)
t.join(timeout=2)
assert r.returncode == 0, f"rc={r.returncode} stderr={r.stderr}"
assert r.stdout.strip() == "UML_PASTA_OK", f"stdout={r.stdout!r}"
assert got == [True], f"srv={got}"
PY
  fi

  # 8c. Rootless slirp4netns networking with real host TCP connectivity
  if command -v slirp4netns > /dev/null 2>&1 && command -v python3 > /dev/null 2>&1; then
    python3 - << 'PY'
import socket, threading, subprocess

s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", 0))
port = s.getsockname()[1]
s.listen(1)
s.settimeout(10)
got = []
def srv():
    try:
        c, _ = s.accept()
        c.sendall(b"UML_SLIRP_OK\n")
        c.close()
        got.append(True)
    finally:
        s.close()

t = threading.Thread(target=srv, daemon=True)
t.start()
r = subprocess.run(
    ["./minc", "--um", "-n", "slirp4netns", "python3", "-c",
     f'import socket; c=socket.create_connection(("10.0.2.2", {port}), timeout=5); print(c.recv(64).decode().strip())'],
    capture_output=True, text=True, timeout=20
)
t.join(timeout=2)
assert r.returncode == 0, f"rc={r.returncode} stderr={r.stderr}"
assert r.stdout.strip() == "UML_SLIRP_OK", f"stdout={r.stdout!r}"
assert got == [True], f"srv={got}"
PY
  fi
fi
