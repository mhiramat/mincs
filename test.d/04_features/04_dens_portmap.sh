#!/bin/sh
# description: Test minc-dens portmap parser and IP lease management

. ./libexec/minc-dens

# Verify portmap parsing with 1, 2, and 3 colon-separated fields
test "$(_parse_portmap 8080)" = "8080 8080 tcp"
test "$(_parse_portmap 8080:80)" = "8080 80 tcp"
test "$(_parse_portmap 8080:80:tcp)" = "8080 80 tcp"
test "$(_parse_portmap 5353:53:udp)" = "5353 53 udp"

# Verify IP lease allocation and release
MINC_LEASE=$(mktemp "$SHARED_DIR/lease-XXXXXX")
init_minclease
IP1=$(_get_unused_ipaddr veth0-test1)
IP2=$(_get_unused_ipaddr veth0-test2)
test "$IP1" = "192.168.139.2/24"
test "$IP2" = "192.168.139.3/24"

delmincip veth0-test1
IP3=$(_get_unused_ipaddr veth0-test3)
test "$IP3" = "192.168.139.2/24"

# Verify firewall backend detection (prefers nft when available)
if command -v nft > /dev/null 2>&1; then
  [ "$MINC_FW" = "nft" ]
else
  [ "$MINC_FW" = "iptables" ]
fi

# Verify concurrent IP lease allocations produce unique addresses
init_minclease
for n in 1 2 3 4 5 6; do
  _get_unused_ipaddr "veth0-par$n" > /dev/null &
done
wait
UNIQ_IPS=$(awk '{print $1}' "$MINC_LEASE" | sort -u | wc -l)
[ "$UNIQ_IPS" -eq 6 ]

# Verify make_ifname keeps interface names within Linux IFNAMSIZ - 1 (15 chars)
eval "$(awk '/^make_ifname\(\)/,/^}/' libexec/minc-exec)"
for _id in minc12345 minc4194304 minc1234567890123456; do
  _if0=$(make_ifname "v0-" "$_id")
  _if1=$(make_ifname "v1-" "$_id")
  _ift=$(make_ifname "tap-" "$_id")
  [ "${#_if0}" -le 15 ]
  [ "${#_if1}" -le 15 ]
  [ "${#_ift}" -le 15 ]
  [ "$_if0" != "$_if1" ]
done

rm -f "$MINC_LEASE" "${MINC_LEASE}.lock"
