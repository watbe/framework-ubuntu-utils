#!/usr/bin/env bash
set -euo pipefail
if [[ $EUID -eq 0 ]]; then
    echo 'Run as your desktop user, without sudo.' >&2
    exit 1
fi
unit=framework-dock-wake.service
base="$HOME/.local/share/framework-dock-wake"
units="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
case "${1:-}" in
    --uninstall)
        systemctl --user disable --now "$unit" || true
        rm -f "$units/$unit" "$base/dock-wake-diagnostics.py" "$base/keep-awake.json"
        rmdir "$base" 2>/dev/null || true
        systemctl --user daemon-reload
        echo 'Removed service. Diagnostic logs retained in your XDG state directory.'
        exit 0 ;;
    ''|--keep-awake) ;;
    *) echo "Usage: $0 [--keep-awake|--uninstall]" >&2; exit 2 ;;
esac
/usr/bin/python3 -c 'from gi.repository import Gio, GLib'
source_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
# Install at the same home-relative path used by the service's %h specifier.
install -d "$base" "$units"
install -m 755 "$source_dir/dock-wake-diagnostics.py" "$base/dock-wake-diagnostics.py"
if [[ "${1:-}" == --keep-awake ]]; then
    /usr/bin/python3 "$base/dock-wake-diagnostics.py" --configure-keep-awake "$base/keep-awake.json"
fi
cat > "$units/$unit" <<'UNIT'
[Unit]
Description=Record dock display state around suspend and resume

[Service]
ExecStart=/usr/bin/python3 "%h/.local/share/framework-dock-wake/dock-wake-diagnostics.py"
Restart=on-failure
RestartSec=10
UMask=0077
NoNewPrivileges=yes

[Install]
WantedBy=default.target
UNIT
if [[ "${1:-}" == --keep-awake ]]; then
    sed -i 's|^ExecStart=.*|ExecStart=/usr/bin/python3 "%h/.local/share/framework-dock-wake/dock-wake-diagnostics.py" --keep-awake-config "%h/.local/share/framework-dock-wake/keep-awake.json"|' "$units/$unit"
fi
systemctl --user daemon-reload
systemctl --user enable --now "$unit"
systemctl --user restart "$unit"
echo 'Dock wake service enabled. See systemd-inhibit --list for active keep-awake policy.'
