#!/bin/sh
# runtest.sh: Test Running Framework
# Inspired by ftracetest :)
#
# Copyright (C) 2017 Masami Hiramatsu <masami.hiramatsu@gmail.com>
# This program is released under the MIT License, see LICENSE.

set -eu

usage() {
  cat << EOF
Usage: runtests.sh [--debug] [--rootless] [-v] [TESTDIR] [TESTCASE]
  --rootless   Run only tests that do not require root privileges
EOF
  exit 1
}

err_exit() { # @message
  echo "ERROR: $1"
  exit 1
}

abs_path() { # @path
  printf "%s/%s\n" "$(cd "$(dirname "$1")" && pwd)" "$(basename "$1")"
}

find_tests() { # @dir
  find "$1" -name \*.sh | sort
}

TEST_DIR=
TEST_FILE=
TOP_DIR=$(cd "$(dirname "$0")" && pwd)
LOG_DIR=$TOP_DIR/logs/$(date +%F.%T)/
VERBOSE=0
ROOTLESS_ONLY=0

:;: "Parsing options" ;:
while [ $# -ne 0 ] && [ -n "$1" ]; do
  case $1 in
  -v)
    VERBOSE=$((VERBOSE + 1))
    shift 1;;
  -vv)
    VERBOSE=$((VERBOSE + 2))
    shift 1;;
  --rootless)
    ROOTLESS_ONLY=1
    shift 1;;
  --debug)
    set -x
    shift 1;;
  --help|-h|--usage)
    usage ;;
  *)
    break;;
  esac
done

if [ "$ROOTLESS_ONLY" -eq 1 ] && [ "$(id -u)" -eq 0 ]; then
  err_exit "--rootless mode must be run as a non-root user."
fi

:;: "Parsing test dirs and files" ;:
while [ $# -ne 0 ] && [ -n "$1" ]; do
  if [ -d "$1" ]; then
    TEST_DIR="$TEST_DIR $(abs_path "$1")"
  elif [ -f "$1" ]; then
    TEST_FILE="$TEST_FILE $(abs_path "$1")"
  else
    err_exit "$1 is not a file or directory"
  fi
  shift 1
done

if [ -z "$TEST_DIR" ] && [ -z "$TEST_FILE" ]; then
  TEST_DIR=$(abs_path "./test.d")
fi

:;: "Expand test directory to test case list" ;:
for d in $TEST_DIR; do
  TEST_FILE="$TEST_FILE $(find_tests "$d")"
done


:;: "Setup log directory" ;:
mkdir -p "$LOG_DIR" || err_exit "Failed to mkdir $LOG_DIR."
LOG_FILE=$LOG_DIR/runtest.log

log_echo() { #@message
  echo "$@" | tee -a "$LOG_FILE"
}

log_cat() { # @file
  tee -a "$LOG_FILE" < "$1"
}


TEST_RESULT=

# Use realtime signals for sending result
SIG_PASS=36 # Test passed
SIG_FAIL=37 # Test failure
SIG_UNRESOLVED=38 # Can not run test because lack of tools etc.
SIG_UNSUPPORTED=39 # Feature is unsupported
SIG_PID=$$

send_result() { # @result-signal
  kill -s "$1" "$SIG_PID"
}

# shellcheck disable=SC2317
test_succeed() {
  exit 0
}
# shellcheck disable=SC2317
test_fail() {
  send_result "$SIG_FAIL"
  exit 0
}
trap 'TEST_RESULT=$SIG_FAIL' "$SIG_FAIL"

# shellcheck disable=SC2317
test_unsupported() {
  send_result "$SIG_UNSUPPORTED"
  exit 0
}
trap 'TEST_RESULT=$SIG_UNSUPPORTED' "$SIG_UNSUPPORTED"

# shellcheck disable=SC2317
test_unresolved() {
  send_result "$SIG_UNRESOLVED"
  exit 0
}
trap 'TEST_RESULT=$SIG_UNRESOLVED' "$SIG_UNRESOLVED"

# Helper for test cases that require root privileges: runs the command directly
# when already root, or via sudo when invoked as a non-root user.
# shellcheck disable=SC2317
run_root() { # cmd [args...]
  if [ "$(id -u)" -eq 0 ]; then
    "$@"
  elif command -v sudo > /dev/null 2>&1; then
    sudo "$@"
  else
    echo "Root privilege (or sudo) is required" 1>&2
    test_unresolved
  fi
}

# Helper for removing temporary directories that may contain subuid-owned files
# created inside a rootless user namespace.
# shellcheck disable=SC2317
rm_rf_test() { # dir
  [ -e "$1" ] || return 0
  rm -rf "$1" 2>/dev/null && return 0
  if [ "$(id -u)" -ne 0 ]; then
    unshare --user --map-root-user --map-auto rm -rf "$1" 2>/dev/null && return 0
  fi
  rm -rf "$1"
}

# Check whether a test file declares "# requires: root"
test_requires_root() { # @testfile
  grep -q '^#[ 	]*requires:[ 	]*root\([ 	]*$\|[ 	]\)' "$1"
}

CASE_NO=0

log_desc() { # @testfile
  DESC=$(grep "^#[ 	]*description:" "$1" | cut -f2 -d:)
  printf "[%s]%s" "$CASE_NO" "$DESC" | tee -a "$LOG_FILE"
}

NR_PASS=0
NR_FAIL=0
NR_UNRE=0
NR_UNSU=0
NR_BUGS=0

init_result() {
  TEST_RESULT=$SIG_PASS
}

count_result() {
  case $TEST_RESULT in
  "$SIG_PASS")
    log_echo "   [PASS]"
    NR_PASS=$((NR_PASS + 1))
    return 0 ;;
  "$SIG_FAIL")
    log_echo "   [FAIL]"
    NR_FAIL=$((NR_FAIL + 1))
    return 1 ;;
  "$SIG_UNRESOLVED")
    log_echo "   [UNRESOLVED]"
    NR_UNRE=$((NR_UNRE + 1))
    return 1 ;;
  "$SIG_UNSUPPORTED")
    log_echo "   [UNSUPPORTED]"
    NR_UNSU=$((NR_UNSU + 1))
    return 0 ;;
  *)
    log_echo "   [BUG] ($TEST_RESULT)"
    NR_BUGS=$((NR_BUGS + 1))
    return 1 ;;
  esac
}

exec_test() { # @testfile
  (cd "$TOP_DIR"
   # shellcheck disable=SC2034
   read -r PID _ < /proc/self/stat # Note: we can not use $$ in subshell
   set -ex
   # shellcheck disable=SC1090
   . "$1"
  ) || send_result "$SIG_FAIL"
}

run_test() { # @testfile
  CASE_NO=$((CASE_NO + 1))
  TEST_NAME=$(basename "$1")
  TEST_LOG=$(mktemp "${LOG_DIR}/${CASE_NO}_${TEST_NAME}.log.XXXXXX")
  log_desc "$1"
  init_result
  case $VERBOSE in
  0)
    exec_test "$1" >> "$TEST_LOG" 2>&1 ;;
  1)
    (exec_test "$1" | tee -a "/proc/$$/fd/1") > "$TEST_LOG" 2>&1 ;;
  *)
    exec_test "$1" | tee -a "$TEST_LOG" 2>&1 ;;
  esac
  if count_result ; then
    rm "$TEST_LOG"
    return 0
  else
    log_cat "$TEST_LOG"
    return 1
  fi
}

# Shared among tests
SHARED_DIR=$TOP_DIR/shared
mkdir -p "$SHARED_DIR"

log_echo "===== Test Start ====="
RUNTEST_FAIL=0
for t in $TEST_FILE; do
  if [ "$ROOTLESS_ONLY" -eq 1 ] && test_requires_root "$t"; then
    continue
  fi
  run_test "$t" || RUNTEST_FAIL=1
done

log_echo "===== Test Results ====="
log_echo "# of passed: $NR_PASS"
log_echo "# of failed: $NR_FAIL"
log_echo "# of unresolved: $NR_UNRE"
log_echo "# of unsupported: $NR_UNSU"
log_echo "# of test bugs: $NR_BUGS"

exit "$RUNTEST_FAIL"
