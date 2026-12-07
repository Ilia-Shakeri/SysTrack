#!/usr/bin/env bash

usage() {
    cat <<'EOF'
Usage: SysTrack.sh [options]

Print one Linux resource report and append it to the log.

  --email ADDRESS          Send alerts to this address when a limit is exceeded
  --cpu-limit PERCENT      CPU limit (default 80)
  --ram-limit PERCENT      RAM limit (default 80)
  --disk-limit PERCENT     Per-filesystem limit (default 80)
  --log FILE               Log path (default ~/SysTrack.log)
  -h, --help               Show this help

Exit codes: 0 report complete, 1 metric or log failure, 2 usage error,
            3 mail handoff failed.
EOF
}

error() {
    printf 'SysTrack: %s\n' "$1" >&2
}

valid_limit() {
    [[ $1 =~ ^([0-9]{1,2}|100)(\.[0-9]{1,2})?$ ]] &&
        awk -v value="$1" 'BEGIN { exit !(value <= 100) }'
}

valid_email() {
    local address=$1 local_part=${1%@*}
    local pattern='^[A-Za-z0-9_%+-]+(\.[A-Za-z0-9_%+-]+)*@([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$'
    [[ $address != -* && ${#address} -le 254 && ${#local_part} -le 64 && $address =~ $pattern ]]
}

collect_cpu() {
    local stat_file=$1 before after
    read -r before < "$stat_file" && sleep 1 && read -r after < "$stat_file" || return 1
    awk -v before="$before" -v after="$after" 'BEGIN {
        if (split(before, old) < 5 || split(after, now) < 5 || old[1] != "cpu" || now[1] != "cpu") exit 1
        for (i = 2; i <= 9; i++) {
            if (old[i] == "" && now[i] == "" && i > 5) continue
            if (old[i] !~ /^[0-9]+$/ || now[i] !~ /^[0-9]+$/) exit 1
            delta = now[i] - old[i]
            # Linux can report a smaller iowait counter in the next sample.
            if (i == 6 && delta < 0) delta = 0
            if (delta < 0) exit 1
            total += delta
            if (i == 5 || i == 6) idle += delta
        }
        if (total <= 0) exit 1
        printf "%.2f\n", 100 * (total - idle) / total
    }'
}

collect_ram() {
    awk '
        $1 == "MemTotal:" { total = $2 }
        $1 == "MemAvailable:" { available = $2 }
        END {
            if (total !~ /^[0-9]+$/ || available !~ /^[0-9]+$/ || total <= 0 || available > total) exit 1
            printf "%.2f\n", 100 * (total - available) / total
        }
    ' "$1"
}

collect_disks() {
    df -k --output=size,used,pcent,target -x tmpfs -x devtmpfs -x squashfs -x iso9660 |
        awk '
            NR == 1 { next }
            {
                if ($1 !~ /^[0-9]+$/ || $2 !~ /^[0-9]+$/ || $3 !~ /^[0-9]+%$/ || NF < 4) exit 1
                total = $1; used = $2; percent = $3
                sub(/^[[:space:]]*[0-9]+[[:space:]]+[0-9]+[[:space:]]+[0-9]+%[[:space:]]+/, "")
                printf "%s\t%s\t%s\t%s\n", percent, total, used, $0
                found = 1
            }
            END { if (!found) exit 1 }
        '
}

collect_network() {
    local net_root=$1 routes interface rx tx
    routes=$(ip -o route show default) || return 1
    if [[ -z $routes ]]; then
        routes=$(ip -o -6 route show default) || return 1
    fi
    interface=$(awk '{ for (i = 1; i < NF; i++) if ($i == "dev") { print $(i+1); exit } }' <<< "$routes") || return 1
    if [[ -z $interface ]]; then
        printf 'No default interface\n'
        return 0
    fi
    [[ $interface != */* && $interface != . && $interface != .. ]] || return 1
    read -r rx < "$net_root/$interface/statistics/rx_bytes" &&
        read -r tx < "$net_root/$interface/statistics/tx_bytes" || return 1
    [[ $rx =~ ^[0-9]+$ && $tx =~ ^[0-9]+$ ]] || return 1
    awk -v rx="$rx" -v tx="$tx" -v interface="$interface" 'BEGIN {
        printf "%s, received %.2f MiB, sent %.2f MiB (cumulative)\n", interface, rx/1048576, tx/1048576
    }'
}

collect_uptime() {
    awk 'NR == 1 && $1 ~ /^[0-9]+([.][0-9]+)?$/ {
        printf "%dd %02dh %02dm %02ds\n", int($1/86400), int($1/3600)%24, int($1/60)%60, int($1)%60
        found = 1
    } END { if (!found) exit 1 }' "$1"
}

is_over() {
    awk -v value="${1%%%}" -v limit="$2" 'BEGIN { exit !(value > limit) }'
}

regular_or_missing() {
    [[ ! -L $1 && ( ! -e $1 || -f $1 ) ]]
}

rotate_log() {
    local log_file=$1 index source
    for index in 1 2 3; do
        regular_or_missing "$log_file.$index" || return 1
    done
    for index in 3 2; do
        source=$log_file.$((index - 1))
        if [[ -f $source ]]; then
            mv -fT -- "$source" "$log_file.$index" || return 1
        fi
    done
    mv -fT -- "$log_file" "$log_file.1"
}

append_log() (
    local log_file=$1 report=$2 lock_fd size=0 max_size=$((10 * 1024 * 1024))
    local lock_file=$log_file.lock record_size=$((${#report} + 2))
    umask 077

    regular_or_missing "$lock_file" || return 1
    exec {lock_fd}>> "$lock_file" || return 1
    flock -x -w 10 "$lock_fd" || return 1
    regular_or_missing "$log_file" || return 1
    if [[ -f $log_file ]]; then
        size=$(stat -c %s -- "$log_file") || return 1
    fi
    if (( record_size > max_size )); then
        error 'Report is too large for the log'
        return 1
    fi
    if (( size > max_size - record_size )); then
        rotate_log "$log_file" || return 1
    fi
    printf '%s\n\n' "$report" >> "$log_file"
)

run_report() {
    local email=$1 cpu_limit=$2 ram_limit=$3 disk_limit=$4 log_file=$5
    local timestamp value disks usage total used mount report status=0
    local -a lines alerts=()
    timestamp=$(date -u '+%Y-%m-%dT%H:%M:%SZ') || return 1
    lines=("SysTrack report $timestamp")

    if value=$(collect_cpu /proc/stat); then
        lines+=("CPU Usage: $value%")
        if is_over "$value" "$cpu_limit"; then alerts+=("CPU usage $value% exceeds $cpu_limit%."); fi
    else
        lines+=('CPU Usage: Unavailable')
        status=1
    fi

    if value=$(collect_ram /proc/meminfo); then
        lines+=("RAM Usage: $value%")
        if is_over "$value" "$ram_limit"; then alerts+=("RAM usage $value% exceeds $ram_limit%."); fi
    else
        lines+=('RAM Usage: Unavailable')
        status=1
    fi

    lines+=('Disk Usage (KiB):')
    if disks=$(collect_disks); then
        while IFS=$'\t' read -r usage total used mount; do
            lines+=("  $mount: $usage ($used / $total)")
            if is_over "$usage" "$disk_limit"; then alerts+=("Disk usage for $mount is $usage and exceeds $disk_limit%."); fi
        done <<< "$disks"
    else
        lines+=('  Unavailable')
        status=1
    fi

    if value=$(collect_network /sys/class/net); then
        lines+=("Network Usage: $value")
    else
        lines+=('Network Usage: Unavailable')
        status=1
    fi

    if value=$(collect_uptime /proc/uptime); then
        lines+=("Uptime: $value")
    else
        lines+=('Uptime: Unavailable')
        status=1
    fi

    if ((${#alerts[@]})); then
        lines+=("${alerts[@]}")
        if [[ -z $email ]]; then
            lines+=('Alert email disabled.')
        elif printf '%s\n' "${alerts[@]}" | mail -s 'SysTrack resource alert' "$email"; then
            lines+=('Alert accepted by local mail command.')
        else
            lines+=('Alert mail handoff failed.')
            status=3
        fi
    elif (( status == 0 )); then
        lines+=('All resource usage levels are within limits.')
    fi

    printf -v report '%s\n' "${lines[@]}"
    report=${report%$'\n'}
    if ! append_log "$log_file" "$report"; then
        error "Could not write log: $log_file"
        status=1
    fi
    printf '%s\n' "$report" || return 1
    return "$status"
}

main() {
    local email='' cpu_limit=80 ram_limit=80 disk_limit=80 log_file=${HOME:+$HOME/SysTrack.log}
    local option tool
    export LC_ALL=C
    set -o pipefail

    while (($#)); do
        option=$1
        case $option in
            -h|--help) usage; return ;;
            --email|--cpu-limit|--ram-limit|--disk-limit|--log)
                if (($# < 2)) || [[ -z $2 ]]; then error "Missing value for $option"; return 2; fi
                case $option in
                    --email)
                        if ! valid_email "$2"; then error 'Invalid email address'; return 2; fi
                        email=$2 ;;
                    --log) log_file=$2 ;;
                    *)
                        if ! valid_limit "$2"; then error "$option requires a percentage from 0 to 100"; return 2; fi
                        case $option in
                            --cpu-limit) cpu_limit=$2 ;;
                            --ram-limit) ram_limit=$2 ;;
                            --disk-limit) disk_limit=$2 ;;
                        esac ;;
                esac
                shift 2 ;;
            *) error "Unknown option: $option"; return 2 ;;
        esac
    done

    if [[ -z $log_file ]]; then error 'Set HOME or supply --log FILE'; return 2; fi
    for tool in awk date df flock ip mv sleep stat; do
        if ! command -v "$tool" > /dev/null; then error "Required command missing: $tool"; return 1; fi
    done
    if [[ -n $email ]] && ! command -v mail > /dev/null; then
        error 'Mail command required with --email'
        return 3
    fi
    run_report "$email" "$cpu_limit" "$ram_limit" "$disk_limit" "$log_file"
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    main "$@"
fi
