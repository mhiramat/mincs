#!/bin/sh
# description: Test bash-completion scripts and install.sh completion handling

COMP_FILES="completions/minc completions/marten completions/polecat completions/ermine-breeder samples/completion/mincs.bash"

# --- 1. install.sh installs/uninstalls completion files (and skips on --minimum) ---
INST_HOME=$(mktemp -d "$SHARED_DIR/comp-inst-XXXXXX")
HOME="$INST_HOME" ./install.sh
for _c in minc marten polecat ermine-breeder; do
  _dst="$INST_HOME/.local/share/bash-completion/completions/$_c"
  [ -f "$_dst" ]
  [ ! -x "$_dst" ]
done
HOME="$INST_HOME" ./install.sh --uninstall
for _c in minc marten polecat ermine-breeder; do
  [ ! -e "$INST_HOME/.local/share/bash-completion/completions/$_c" ]
done
HOME="$INST_HOME" ./install.sh --minimum
for _c in minc marten polecat ermine-breeder; do
  [ ! -e "$INST_HOME/.local/share/bash-completion/completions/$_c" ]
done
HOME="$INST_HOME" ./install.sh --no-completion
for _c in minc marten polecat ermine-breeder; do
  [ ! -e "$INST_HOME/.local/share/bash-completion/completions/$_c" ]
done
rm -rf "$INST_HOME"

# --- 2. Bash syntax, shellcheck, and functional COMPREPLY tests ---
if ! command -v bash > /dev/null 2>&1; then
  exit 0
fi

for _f in $COMP_FILES; do
  bash -n "$_f"
done

if command -v shellcheck > /dev/null 2>&1; then
  for _f in $COMP_FILES; do
    shellcheck -s bash "$_f"
  done
fi

TEST_BASE=$(mktemp -d "$SHARED_DIR/comp_test-XXXXXX")
export MINCS_DIR="$TEST_BASE/mincs"
mkdir -p "$MINCS_DIR"

SRC=$(mktemp -d "$TEST_BASE/src-XXXXXX")
echo "data" > "$SRC/file"
IMG_ID=$(./marten import "$SRC")
./marten tag "$IMG_ID" compimg

CID_RUN=$(./libexec/minc-farm fork compimg)
./marten rename "$CID_RUN" comprun
CDIR_RUN=$(./libexec/minc-farm dir comprun)
sleep 30 &
DUMMY_PID=$!
echo "$DUMMY_PID" > "$CDIR_RUN/pid"

CID_CKPT=$(./libexec/minc-farm fork compimg)
./marten rename "$CID_CKPT" compckpt
CDIR_CKPT=$(./libexec/minc-farm dir compckpt)
mkdir -p "$CDIR_CKPT/checkpoints/snap1/criu"

cleanup_comp_test() {
  _rc=$?
  kill "$DUMMY_PID" 2>/dev/null || :
  rm -rf "$TEST_BASE"
  return "$_rc"
}
trap cleanup_comp_test EXIT

run_comp() { # script_file func_name cword words...
  _sf=$1
  _fn=$2
  _cw=$3
  shift 3
  bash --norc --noprofile -c '
    sf=$1; fn=$2; cw=$3; shift 3
    source "$sf"
    COMP_WORDS=("$@")
    COMP_CWORD=$cw
    COMPREPLY=()
    "$fn"
    printf "%s\n" "${COMPREPLY[@]}"
  ' _ "$_sf" "$_fn" "$_cw" "$@"
}

has_word() { # haystack needle
  printf "%s\n" "$1" | grep -qxF -- "$2"
}

# minc completion checks
OUT=$(run_comp completions/minc _minc 1 minc --read)
has_word "$OUT" "--readonly"
OUT=$(run_comp completions/minc _minc 2 minc --arch arm6)
has_word "$OUT" "arm64"
OUT=$(run_comp completions/minc _minc 2 minc -n "")
has_word "$OUT" "dens"
has_word "$OUT" "pasta"
OUT=$(run_comp completions/minc _minc 2 minc -r comp)
has_word "$OUT" "compimg"
OUT=$(run_comp completions/minc _minc 2 minc -t comp)
has_word "$OUT" "comprun"
OUT=$(run_comp completions/minc _minc 2 minc --nocaps sys_admin,net_)
has_word "$OUT" "sys_admin,net_raw"
OUT=$(run_comp completions/minc _minc 3 minc -k /bin/ls --)
! has_word "$OUT" "--qemu"

# marten completion checks
OUT=$(run_comp completions/marten _marten 1 marten ins)
has_word "$OUT" "inspect"
OUT=$(run_comp completions/marten _marten 2 marten lc -)
has_word "$OUT" "-v"
has_word "$OUT" "--wide"
OUT=$(run_comp completions/marten _marten 2 marten inspect --)
has_word "$OUT" "--json"
OUT=$(run_comp completions/marten _marten 2 marten inspect "")
has_word "$OUT" "comprun"
has_word "$OUT" "compckpt"
OUT=$(run_comp completions/marten _marten 2 marten rmi comp)
has_word "$OUT" "compimg"
OUT=$(run_comp completions/marten _marten 2 marten stop "")
has_word "$OUT" "comprun"
! has_word "$OUT" "compckpt"
OUT=$(run_comp completions/marten _marten 2 marten restore "")
has_word "$OUT" "compckpt"
! has_word "$OUT" "comprun"
OUT=$(run_comp completions/marten _marten 3 marten restore compckpt "")
has_word "$OUT" "snap1"
OUT=$(run_comp completions/marten _marten 3 marten checkpoint --pre-dump-mode "")
has_word "$OUT" "splice"
has_word "$OUT" "read"
OUT=$(run_comp completions/marten _marten 3 marten migrate --sync-tool "")
has_word "$OUT" "auto"
has_word "$OUT" "rsync"
has_word "$OUT" "tar"

# polecat completion checks
OUT=$(run_comp completions/polecat _polecat 1 polecat --fo)
has_word "$OUT" "--format"
OUT=$(run_comp completions/polecat _polecat 2 polecat -f sq)
has_word "$OUT" "squashfs"
OUT=$(run_comp completions/polecat _polecat 2 polecat --comp zs)
has_word "$OUT" "zstd"
OUT=$(run_comp completions/polecat _polecat 1 polecat comp)
has_word "$OUT" "compimg"

# ermine-breeder completion checks
OUT=$(run_comp completions/ermine-breeder _ermine_breeder 1 ermine-breeder test)
has_word "$OUT" "testrun"
OUT=$(run_comp completions/ermine-breeder _ermine_breeder 3 ermine-breeder build --arch "")
has_word "$OUT" "arm64"
has_word "$OUT" "all"
OUT=$(run_comp completions/ermine-breeder _ermine_breeder 2 ermine-breeder testrun --)
has_word "$OUT" "--work"
has_word "$OUT" "--net"
has_word "$OUT" "--cmdline"

# samples/completion/mincs.bash loader registers all 4 commands
bash --norc --noprofile -c '
  source samples/completion/mincs.bash
  complete -p minc > /dev/null
  complete -p marten > /dev/null
  complete -p polecat > /dev/null
  complete -p ermine-breeder > /dev/null
'
