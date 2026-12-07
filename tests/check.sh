#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
bash -n SysTrack.sh
bash -n tests/check.sh
bash -n tests/cron-live.sh
test -x SysTrack.sh
shellcheck SysTrack.sh tests/check.sh tests/cron-live.sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_*.py'
