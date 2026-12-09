#!/bin/sh
# description: Test rootless helper logic (pasta port opts, unshare opts, XDG storage)

# Test pasta port forwarding option generator from libexec/minc-exec
eval "$(awk '/^build_pasta_port_opts\(\)/,/^}/' libexec/minc-exec)"
eval "$(awk '/^build_rootless_unshare_opts\(\)/,/^}/' libexec/minc-exec)"

OPTS=$(build_pasta_port_opts "8080:80 5353:53:udp 9000")
printf "%s\n" "$OPTS" | grep -q -- "-t 8080:80"
printf "%s\n" "$OPTS" | grep -q -- "-u 5353:53"
printf "%s\n" "$OPTS" | grep -q -- "-t 9000:9000"

# Rootless unshare options must always include --map-root-user
UOPTS=$(build_rootless_unshare_opts)
printf "%s\n" "$UOPTS" | grep -q -- "--map-root-user"

# Verify non-root marten defaults to XDG_DATA_HOME/mincs when MINCS_DIR is unset
if [ "$(id -u)" -ne 0 ]; then
  XDG_TMP=$(mktemp -d "$SHARED_DIR/xdg-XXXXXX")
  (
    unset MINCS_DIR
    XDG_DATA_HOME="$XDG_TMP" ./marten li | grep -q "ID"
  )
  [ -d "$XDG_TMP/mincs/images" ]
  [ -d "$XDG_TMP/mincs/containers" ]
  rm -rf "$XDG_TMP"
fi
