#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../observability"
if command -v promtool > /dev/null; then
    promtool test rules alerts.test.yml
else
    docker run --rm --network none \
        --mount "type=bind,source=$PWD,target=/rules,readonly" --workdir /rules \
        --entrypoint /bin/promtool \
        prom/prometheus:v3.5.0@sha256:63805ebb8d2b3920190daf1cb14a60871b16fd38bed42b857a3182bc621f4996 \
        test rules alerts.test.yml
fi
