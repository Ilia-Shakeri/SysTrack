#!/usr/bin/env bash
set -euo pipefail

write_limit() {
    local temporary
    temporary=$(mktemp /state/.limit.XXXXXX)
    printf '%s\n' "$1" > "$temporary"
    mv -fT -- "$temporary" /state/disk-limit
}

case ${1:-run} in
    alert) write_limit 0; exit ;;
    recover) write_limit 100; exit ;;
    run) ;;
    *) printf 'Use run, alert, or recover.\n' >&2; exit 2 ;;
esac

install -d -m 0755 /state/dashboard
# The dashboard contains a literal data source placeholder.
# shellcheck disable=SC2016
sed -e 's/\${DS_PROMETHEUS}/systrack-lab/g' -e 's/now-24h/now-15m/g' \
    observability/grafana-dashboard.json > /state/dashboard/systrack.json
if [[ ! -f /state/disk-limit ]]; then write_limit 100; fi
while true; do
    read -r limit < /state/disk-limit
    ./SysTrack.sh --no-config --scope cgroup --cpu-limit 100 --ram-limit 100 \
        --disk-limit "$limit" --email alerts@example.test --alert-state /state/alerts.db \
        --log /state/report.log --prometheus-file /state/systrack.prom > /dev/null || true
    sleep 5
done
