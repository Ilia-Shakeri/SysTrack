#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
work=$(mktemp -d)
account=systrack-check-$$
account_created=0

cleanup() {
    if (( account_created )); then
        crontab -u "$account" -r 2>/dev/null || true
        userdel "$account" || true
    fi
    rm -rf -- "$work"
}
trap cleanup EXIT

useradd --system --home-dir "$work" --no-create-home --shell /bin/sh "$account"
account_created=1
chown "$account" "$work"

script=$work/"SysTrack 'live' %.sh"
log=$work/"System 'live' %.log"
baseline=$work/baseline
install -o "$account" -m 700 -- SysTrack.sh "$script"
printf '%s\n' 'SHELL=/bin/false' '0 1 * * * /bin/true' > "$baseline"
crontab -u "$account" "$baseline"

runuser -u "$account" -- /bin/bash "$script" --install-cron --log "$log"
installed=$work/installed
crontab -u "$account" -l > "$installed"
runuser -u "$account" -- /bin/bash "$script" --install-cron --log "$log"
diff -u "$installed" <(crontab -u "$account" -l)

# Shorten the wait without changing the generated command.
sed '1s|^0 \*/12 \* \* \* |* * * * * |' "$installed" > "$work/every-minute"
crontab -u "$account" "$work/every-minute"
service cron start
for ((attempt = 0; attempt < 45; attempt++)); do
    if [[ -s $log ]] && grep -q '^Uptime:' "$log"; then break; fi
    sleep 2
done
if ! [[ -s $log ]] || ! grep -q '^Uptime:' "$log"; then
    printf 'Cron did not write the expected report.\n' >&2
    exit 1
fi

runuser -u "$account" -- /bin/bash "$script" --remove-cron
diff -u "$baseline" <(crontab -u "$account" -l)
printf 'Cron daemon wrote the report and the unrelated job stayed in place.\n'
