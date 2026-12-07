#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
work=$(mktemp -d)
system_install=0
# Called by the EXIT trap.
# shellcheck disable=SC2317
cleanup() {
    if (( system_install )); then dpkg --remove systrack > /dev/null || true; fi
    rm -rf -- "$work"
}
trap cleanup EXIT

case ${1:---isolated} in
    --isolated)
        mkdir -p "$work/root/var/lib/dpkg"
        touch "$work/root/var/lib/dpkg/status"
        dpkg_command=(dpkg --root="$work/root" --log="$work/dpkg.log" --force-not-root
            '--ignore-depends=bash,coreutils,awk,iproute2,util-linux,python3')
        launcher=$work/root/usr/bin/systrack ;;
    --system)
        if dpkg-query --status systrack > /dev/null 2>&1; then
            printf 'The system package check needs a clean runner.\n' >&2
            exit 1
        fi
        system_install=1
        dpkg_command=(dpkg)
        launcher=/usr/bin/systrack ;;
    *) exit 2 ;;
esac

mkdir -- "$work/home"
export HOME=$work/home XDG_CONFIG_HOME=$work/home/.config
for version in 0.9.0 0.9.1; do
    package=$(bash packaging/build-deb.sh "$version" "$work")
    "${dpkg_command[@]}" --install "$package"
    [[ $("$launcher" --version) == "SysTrack $version" ]]
    "$launcher" --no-config --format json --log "$work/report" > "$work/report.json"
    python3 - "$work/report.json" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as source:
    result = json.load(source)
assert result["schema_version"] == 1 and result["exit_code"] == 0
PY
done

"${dpkg_command[@]}" --remove systrack
system_install=0
[[ ! -e $launcher && -s $work/report ]]
printf 'Debian package install, upgrade, and removal passed.\n'
