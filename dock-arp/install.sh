#!/usr/bin/env bash
set -euo pipefail

usage() { printf 'Usage: sudo bash %s [--uninstall]\n' "$0"; }
if (( $# > 1 )); then usage >&2; exit 2; fi
case "${1:-}" in
    '') action=install ;;
    --uninstall) action=uninstall ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
esac
if (( EUID != 0 )); then
    echo "Run this script with sudo." >&2
    exit 1
fi

name=99-framework-dock-arp.conf
conf=/etc/sysctl.d/$name
state=/var/lib/framework-dock-arp
previous=$state/previous.conf
keys=(net.ipv4.conf.{wlp0s20f3,enx6c1ff7cc0cef}.arp_{ignore,announce})

if [[ $action == uninstall ]]; then
    if [[ ! -f $previous ]]; then
        echo "No saved values at $previous. Nothing changed." >&2
        exit 1
    fi
    rm -f -- "$conf"
    # A removed device has no live values. Its next appearance uses normal policy.
    sysctl -e -p "$previous"
    rm -- "$previous"
    exit 0
fi

if [[ ! -f $previous ]]; then
    if [[ -e $conf ]]; then
        echo "Refusing to overwrite $conf without a saved baseline." >&2
        exit 1
    fi
    install -d -m 0700 "$state"
    temporary=$(mktemp "$state/previous.XXXXXX")
    trap 'rm -f -- "$temporary"' EXIT
    if ! sysctl "${keys[@]}" > "$temporary"; then
        echo "Both interfaces must be present for the first install." >&2
        exit 1
    fi
    mv -- "$temporary" "$previous"
fi

install -Dm 0644 -- "$(dirname -- "$0")/$name" "$conf"
sysctl -e -p "$conf"
