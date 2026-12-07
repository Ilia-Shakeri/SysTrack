#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
bash -n SysTrack.sh
bash -n tests/check.sh
bash -n tests/cron-live.sh
bash -n tests/systemd-live.sh
bash -n packaging/build-deb.sh
bash -n tests/package-live.sh
bash -n tests/prometheus-check.sh
bash -n lab/run.sh
test -x SysTrack.sh
shellcheck SysTrack.sh tests/check.sh tests/cron-live.sh tests/systemd-live.sh \
    packaging/build-deb.sh tests/package-live.sh tests/prometheus-check.sh lab/run.sh
if command -v systemd-analyze > /dev/null; then
    units=$(mktemp -d)
    trap 'rm -f -- "$units/systrack.service" "$units/systrack.timer"; rmdir -- "$units"' EXIT
    install -m 0644 systemd/systrack.service systemd/systrack.timer "$units"
    systemd-analyze verify "$units/systrack.service" "$units/systrack.timer"
fi
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_*.py'
