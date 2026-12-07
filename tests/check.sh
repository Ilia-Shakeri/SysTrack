#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
bash -n SysTrack.sh
bash -n tests/check.sh
test -x SysTrack.sh
