#!/bin/sh
# description: Test minc-leash setpriv capability formatting and option building

# Extract helper functions from libexec/minc-leash for unit testing
eval "$(awk '/^format_setpriv_caps\(\)/,/^}/' libexec/minc-leash)"
eval "$(awk '/^format_drop_all_caps\(\)/,/^}/' libexec/minc-leash)"
eval "$(awk '/^build_setpriv_opts\(\)/,/^}/' libexec/minc-leash)"

# Legacy capsh-style "cap_*" names and bare names should normalize cleanly
[ "$(format_setpriv_caps "cap_sys_admin,CAP_NET_RAW,sys_chroot")" = "-sys_admin,-net_raw,-sys_chroot" ]
[ "$(format_setpriv_caps "cap_sys_admin,sys_chroot" "sys_chroot")" = "-sys_admin" ]
[ "$(format_setpriv_caps "all")" = "-all" ]
[ "$(format_setpriv_caps "")" = "" ]
[ "$(format_drop_all_caps "chown,sys_chroot,cap_38")" = "-chown,-sys_chroot,-cap_38" ]
[ "$(format_drop_all_caps "[none]")" = "" ]
[ "$(format_drop_all_caps "")" = "" ]

if command -v setpriv > /dev/null 2>&1; then
  # Both --nocaps and --user must work together (regression test for old capsh skip bug)
  OPTS=$(build_setpriv_opts "-sys_admin,-sys_chroot" "1000:1234" 1)
  printf "%s\n" "$OPTS" | grep -q -- "--bounding-set=-sys_admin,-sys_chroot"
  printf "%s\n" "$OPTS" | grep -q -- "--reuid=1000"
  printf "%s\n" "$OPTS" | grep -q -- "--regid=1234"
  printf "%s\n" "$OPTS" | grep -q -- "--no-new-privs"

  # UID-only userspec should set --reuid without --regid
  OPTS_UID=$(build_setpriv_opts "-sys_chroot" "1000" 0)
  printf "%s\n" "$OPTS_UID" | grep -q -- "--reuid=1000"
  ! printf "%s\n" "$OPTS_UID" | grep -q -- "--regid="
  ! printf "%s\n" "$OPTS_UID" | grep -q -- "--no-new-privs"

  # Rootless keep-id mode should drop ambient/inheritable caps without switching UID/groups
  if setpriv --help 2>&1 | grep -q -- "--ambient-caps"; then
    OPTS_KEEP=$(build_setpriv_opts "-sys_admin,-sys_chroot" "1000" 1 1)
    printf "%s\n" "$OPTS_KEEP" | grep -q -- "--bounding-set=-sys_admin,-sys_chroot"
    printf "%s\n" "$OPTS_KEEP" | grep -q -- "--ambient-caps=-all"
    printf "%s\n" "$OPTS_KEEP" | grep -q -- "--inh-caps=-all"
    printf "%s\n" "$OPTS_KEEP" | grep -q -- "--no-new-privs"
    ! printf "%s\n" "$OPTS_KEEP" | grep -q -- "--reuid="
    ! printf "%s\n" "$OPTS_KEEP" | grep -q -- "--clear-groups"
  fi
fi

# Cached MINC_SETPRIV_FEATS should work without invoking setpriv --help
OPTS_CACHE_UL=$(MINC_SETPRIV_FEATS=" bs inh amb nnp reuid cg " build_setpriv_opts "-sys_chroot" "1000:1234" 1)
printf "%s\n" "$OPTS_CACHE_UL" | grep -q -- "--bounding-set=-sys_chroot"
printf "%s\n" "$OPTS_CACHE_UL" | grep -q -- "--inh-caps=-sys_chroot"
printf "%s\n" "$OPTS_CACHE_UL" | grep -q -- "--no-new-privs"
printf "%s\n" "$OPTS_CACHE_UL" | grep -q -- "--reuid=1000"
printf "%s\n" "$OPTS_CACHE_UL" | grep -q -- "--regid=1234"

# BusyBox-like cached feature set (no --bounding-set / --reuid / --clear-groups)
OPTS_CACHE_BB=$(MINC_SETPRIV_FEATS=" inh amb nnp " build_setpriv_opts "-sys_chroot" "1000:1234" 1)
! printf "%s\n" "$OPTS_CACHE_BB" | grep -q -- "--bounding-set="
printf "%s\n" "$OPTS_CACHE_BB" | grep -q -- "--inh-caps=-sys_chroot"
printf "%s\n" "$OPTS_CACHE_BB" | grep -q -- "--no-new-privs"
! printf "%s\n" "$OPTS_CACHE_BB" | grep -q -- "--reuid="
