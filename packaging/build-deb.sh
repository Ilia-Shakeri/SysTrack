#!/usr/bin/env bash
set -euo pipefail

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
version=${1:-}
destination=${2:-$repo/dist}
if [[ ! $version =~ ^[0-9]+\.[0-9]+\.[0-9]+([+~.-][A-Za-z0-9.+~-]+)?$ ]] ||
    ! dpkg --validate-version "$version"; then
    printf 'Usage: bash packaging/build-deb.sh VERSION [OUTPUT_DIRECTORY]\n' >&2
    exit 2
fi

mkdir -p -- "$destination"
destination=$(realpath -- "$destination")
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
stage=$work/systrack
app=$stage/usr/share/systrack
docs=$stage/usr/share/doc/systrack
units=$stage/usr/lib/systemd/user
install -d -m 0755 -- "$stage/DEBIAN" "$stage/usr/bin" "$app/lib" "$docs" "$units" \
    "$docs/docs" "$docs/assets" "$docs/observability"

cat > "$stage/DEBIAN/control" <<EOF
Package: systrack
Version: $version
Section: admin
Priority: optional
Architecture: all
Maintainer: Ilia Shakeri <174327705+Ilia-Shakeri@users.noreply.github.com>
Depends: bash, coreutils, awk, iproute2, util-linux, python3 (>= 3.9)
Recommends: whiptail
Suggests: cron, mailx, prometheus-node-exporter
Description: Linux resource reports, alerts, and schedules
 SysTrack samples CPU, memory, disks, network counters, and uptime.
 It supports text and JSON reports, optional SQLite history, and
 Prometheus textfile output.
EOF
install -m 0755 -- "$repo/SysTrack.sh" "$app/SysTrack.sh"
install -m 0644 -- "$repo/lib/systrack_data.py" "$repo/lib/systrack_cgroup.py" "$repo/lib/systrack_support.py" "$app/lib/"
printf '%s\n' "$version" > "$app/VERSION"
ln -s -- ../share/systrack/SysTrack.sh "$stage/usr/bin/systrack"
install -m 0644 -- "$repo/systemd/systrack.service" "$repo/systemd/systrack.timer" "$units/"
install -m 0644 -- "$repo/LICENSE" "$docs/copyright"
install -m 0644 -- "$repo/README.md" "$repo/LICENSE" "$docs/"
install -m 0644 -- "$repo/docs/ENGINEERING.md" "$repo/docs/ROADMAP.md" "$repo/docs/BENCHMARK.md" "$docs/docs/"
install -m 0644 -- "$repo/docs/LAB.md" "$docs/docs/"
install -m 0644 -- "$repo/docs/CASE-STUDY.md" "$docs/docs/"
install -m 0644 -- "$repo/assets/systrack.svg" "$docs/assets/"
install -m 0644 -- "$repo/assets/terminal-menu.png" "$repo/assets/resource-report.png" "$docs/assets/"
install -m 0644 -- "$repo/assets/grafana-lab.png" "$docs/assets/"
install -m 0644 -- "$repo/observability/grafana-dashboard.json" "$docs/observability/"
install -m 0644 -- "$repo/observability/alerts.yml" "$docs/observability/"
chmod 0644 -- "$stage/DEBIAN/control" "$app/VERSION"
package=$destination/systrack_${version}_all.deb
dpkg-deb --root-owner-group --build "$stage" "$package" > /dev/null
printf '%s\n' "$package"
