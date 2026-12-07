#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
work=$(mktemp -d)
unit=systrack-check-$$
# Called by the EXIT trap.
# shellcheck disable=SC2317
cleanup() {
    systemctl --user stop "$unit.timer" "$unit.service" 2>/dev/null || true
    systemctl --user disable --runtime "$unit.timer" "$unit.service" 2>/dev/null || true
    rm -rf -- "$work"
}
trap cleanup EXIT

mkdir -- "$work/bin"
ln -s -- "$PWD/SysTrack.sh" "$work/bin/systrack"
cat systemd/systrack.service > "$work/$unit.service"
printf 'Environment="PATH=%s/bin:/usr/local/bin:/usr/sbin:/usr/bin:/bin"\n' "$work" >> "$work/$unit.service"
printf 'Environment="HOME=%s" "XDG_CONFIG_HOME=%s/config"\n' "$work" "$work" >> "$work/$unit.service"
sed 's/^OnCalendar=.*/OnActiveSec=1s\nAccuracySec=1s/' systemd/systrack.timer > "$work/$unit.timer"
systemctl --user link --runtime "$work/$unit.service" "$work/$unit.timer"
systemctl --user start "$unit.timer"
for ((attempt=0; attempt<15; attempt++)); do
    if [[ -s $work/SysTrack.log ]] && grep -q '^Uptime:' "$work/SysTrack.log"; then
        printf 'The systemd user timer wrote a SysTrack report.\n'
        exit 0
    fi
    sleep 1
done
systemctl --user status "$unit.service" --no-pager >&2 || true
exit 1
