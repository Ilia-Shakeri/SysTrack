#!/usr/bin/env bash

readonly CRON_PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

usage() {
    cat <<'EOF'
Usage: SysTrack.sh [options]
       SysTrack.sh --install-cron [options]
       SysTrack.sh --remove-cron
       SysTrack.sh --menu [--config FILE | --no-config]
       SysTrack.sh --history --history-db FILE

Print one Linux resource report and append it to the log.

  --email ADDRESS          Send alerts to this address when a limit is exceeded
  --cpu-limit PERCENT      CPU limit (default 80)
  --ram-limit PERCENT      RAM limit (default 80)
  --disk-limit PERCENT     Per-filesystem limit (default 80)
  --log FILE               Log path (default ~/SysTrack.log)
  --config FILE            Read settings from FILE
  --no-config              Skip loading saved settings
  --format text|json       Choose the terminal output format
  --scope host|cgroup      Measure CPU and RAM against host or cgroup v2 limits
  --history-db FILE        Store each report in a SQLite file
  --history                Summarize the last 24 hours in that file
  --alert-state FILE       Track repeat alerts and recovery in a SQLite file
  --alert-cooldown SEC     Wait before repeating an alert (default 3600)
  --prometheus-file FILE   Write a Node Exporter .prom textfile
  --install-cron           Install or update the twice-daily cron job
  --remove-cron            Remove the managed cron job
  --menu                   Open the Whiptail terminal menu
  --doctor                 Check local setup without running a report
  --support-report FILE    Save a redacted diagnostics report
  -h, --help               Show this help
  --version                Print the installed version

Exit codes: 0 complete, 1 metric or log failure, 2 usage error,
            3 mail handoff failed, 4 cron update failed.
EOF
}

error() {
    printf 'SysTrack: %s\n' "$1" >&2
}

show_version() {
    local launcher version=development
    if IFS= read -r -d '' launcher < <(realpath -ez -- "${BASH_SOURCE[0]}") &&
        [[ -r ${launcher%/*}/VERSION ]]; then
        read -r version < "${launcher%/*}/VERSION" || version=development
    fi
    printf 'SysTrack %s\n' "$version"
}

valid_limit() {
    [[ $1 =~ ^([0-9]{1,2}(\.[0-9]{1,2})?|100(\.0{1,2})?)$ ]]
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

run_bounded() {
    timeout -k 1s "$@"
}

collect_disks() {
    local output status=0
    output=$(run_bounded 5s df -kl --output=size,used,pcent,target -x tmpfs -x devtmpfs -x squashfs -x iso9660) || status=1
    awk '
        NR == 1 { next }
        $1 == "0" && $2 == "0" && $3 == "-" { next }
        {
            if ($1 !~ /^[0-9]+$/ || $2 !~ /^[0-9]+$/ || $3 !~ /^[0-9]+%$/ || NF < 4) {
                invalid = 1
                next
            }
            total = $1; used = $2; percent = $3
            sub(/^[[:space:]]*[0-9]+[[:space:]]+[0-9]+[[:space:]]+[0-9]+%[[:space:]]+/, "")
            printf "%s\t%s\t%s\t%s\n", percent, total, used, $0
            found = 1
        }
        END { if (!found || invalid) exit 1 }
    ' <<< "$output" || return 1
    return "$status"
}

default_interface() {
    run_bounded 2s ip -o "$@" route show default | awk '
        !found {
            for (i = 1; i < NF; i++) {
                if ($i == "dev") {
                    print $(i+1)
                    found = 1
                    break
                }
            }
        }
    '
}

network_fields() {
    local net_root=$1 interface rx tx
    interface=$(default_interface) || return 1
    if [[ -z $interface ]]; then
        interface=$(default_interface -6) || return 1
    fi
    if [[ -z $interface ]]; then
        return 0
    fi
    [[ $interface != */* && $interface != . && $interface != .. ]] || return 1
    read -r rx < "$net_root/$interface/statistics/rx_bytes" &&
        read -r tx < "$net_root/$interface/statistics/tx_bytes" || return 1
    [[ $rx =~ ^[0-9]+$ && $tx =~ ^[0-9]+$ ]] || return 1
    printf '%s\t%s\t%s\n' "$interface" "$rx" "$tx"
}

format_network() {
    local interface=$1 rx=$2 tx=$3
    if [[ -z $interface ]]; then
        printf 'No default interface\n'
        return 0
    fi
    printf '%s, ' "$interface"
    awk -v rx="$rx" -v tx="$tx" 'BEGIN {
        printf "received %.2f MiB, sent %.2f MiB (cumulative)\n", rx/1048576, tx/1048576
    }'
}

collect_uptime() {
    awk 'NR == 1 && $1 ~ /^[0-9]+([.][0-9]+)?$/ {
        printf "%.0f\n", int($1)
        found = 1
    } END { if (!found) exit 1 }' "$1"
}

format_uptime() {
    local seconds=$1
    printf '%dd %02dh %02dm %02ds\n' "$((seconds/86400))" "$((seconds/3600%24))" \
        "$((seconds/60%60))" "$((seconds%60))"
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
    local separator=''
    umask 077

    regular_or_missing "$lock_file" || return 1
    exec {lock_fd}>> "$lock_file" || return 1
    flock -x -w 10 "$lock_fd" || return 1
    regular_or_missing "$log_file" || return 1
    if [[ -f $log_file ]]; then
        size=$(stat -c %s -- "$log_file") || return 1
    fi
    if (( size )) && ! tail -c 2 -- "$log_file" | cmp -s - <(printf '\n\n'); then
        separator=$'\n\n'
    fi
    if (( record_size > max_size )); then
        error 'Report is too large for the log'
        return 1
    fi
    if (( size > max_size - record_size - ${#separator} )); then
        rotate_log "$log_file" || return 1
        separator=''
        size=0
    fi
    if ! printf '%s%s\n\n' "$separator" "$report" >> "$log_file"; then
        if [[ -f $log_file ]]; then truncate -s "$size" -- "$log_file" || return 1; fi
        return 1
    fi
)

run_data() {
    local launcher
    IFS= read -r -d '' launcher < <(realpath -ez -- "${BASH_SOURCE[0]}") || return 1
    python3 -B "${launcher%/*}/lib/systrack_data.py" "$@"
}

run_report() {
    local email=$1 cpu_limit=$2 ram_limit=$3 disk_limit=$4 log_file=$5
    local format=${6:-text} history_db=${7:-} alert_state=${8:-} cooldown=${9:-3600}
    local prometheus_file=${10:-} scope=${11:-host} started=$SECONDS scoped
    local timestamp cpu ram disks usage total used mount report json alarm
    local network interface='' rx='' tx='' uptime disk_complete=1 network_state=ok
    local metric_status=0 mail_status=0 mail_result=disabled log_written=1 exit_code
    local -a lines alerts=() observations=()
    timestamp=$(date -u '+%Y-%m-%dT%H:%M:%SZ') || return 1
    lines=("SysTrack report $timestamp")

    if [[ $scope == cgroup ]]; then
        lines+=('CPU and RAM scope: cgroup v2')
        if scoped=$(run_data cgroup); then IFS='|' read -r cpu ram <<< "$scoped"; else cpu=''; ram=''; fi
    else
        cpu=$(collect_cpu /proc/stat) || cpu=''
        ram=$(collect_ram /proc/meminfo) || ram=''
    fi

    if [[ -n $cpu ]]; then
        lines+=("CPU Usage: $cpu%")
        alarm=''
        if is_over "$cpu" "$cpu_limit"; then
            alarm="CPU usage $cpu% exceeds $cpu_limit%."
            alerts+=("$alarm")
        fi
        observations+=('CPU usage' "$alarm")
    else
        cpu=''
        lines+=('CPU Usage: Unavailable')
        metric_status=1
    fi

    if [[ -n $ram ]]; then
        lines+=("RAM Usage: $ram%")
        alarm=''
        if is_over "$ram" "$ram_limit"; then
            alarm="RAM usage $ram% exceeds $ram_limit%."
            alerts+=("$alarm")
        fi
        observations+=('RAM usage' "$alarm")
    else
        ram=''
        lines+=('RAM Usage: Unavailable')
        metric_status=1
    fi

    lines+=('Disk Usage (KiB):')
    if ! disks=$(collect_disks); then
        lines+=('  Some filesystem usage is unavailable.')
        metric_status=1
        disk_complete=0
    fi
    if [[ -n $disks ]]; then
        while IFS=$'\t' read -r usage total used mount; do
            lines+=("  $mount: $usage ($used / $total)")
            alarm=''
            if is_over "$usage" "$disk_limit"; then
                alarm="Disk usage for $mount is $usage and exceeds $disk_limit%."
                alerts+=("$alarm")
            fi
            observations+=("Disk usage for $mount" "$alarm")
        done <<< "$disks"
    fi

    if network=$(network_fields /sys/class/net); then
        IFS=$'\t' read -r interface rx tx <<< "$network"
        if [[ -z $interface ]]; then network_state=no_default_interface; fi
        lines+=("Network Usage: $(format_network "$interface" "$rx" "$tx")")
    else
        network_state=unavailable
        lines+=('Network Usage: Unavailable')
        metric_status=1
    fi

    if uptime=$(collect_uptime /proc/uptime); then
        lines+=("Uptime: $(format_uptime "$uptime")")
    else
        uptime=''
        lines+=('Uptime: Unavailable')
        metric_status=1
    fi

    if (( metric_status )); then error 'One or more metrics are unavailable'; fi
    lines+=("${alerts[@]}")
    if [[ -n $email ]]; then mail_result=not_needed; fi
    if [[ -n $email ]] && ! command -v mail > /dev/null; then
        lines+=('Alert mail unavailable: required mail command missing.')
        mail_result=unavailable
        mail_status=3
    elif [[ -n $alert_state ]]; then
        if mail_result=$(printf '%s\0' "$timestamp" "${observations[@]}" |
            run_data alerts "$alert_state" "$email" "$cooldown"); then
            case $mail_result in
                accepted) lines+=('Alert or recovery accepted by local mail command.') ;;
                cooldown) lines+=('Repeat alert suppressed by cooldown.') ;;
            esac
        else
            lines+=('Stateful alert handoff failed.')
            mail_result=failed
            mail_status=3
        fi
    elif ((${#alerts[@]})); then
        if [[ -z $email ]]; then
            lines+=('Alert email disabled.')
        elif printf '%s\n' "${alerts[@]}" | run_bounded 15s mail -s 'SysTrack resource alert' "$email" >&2; then
            lines+=('Alert accepted by local mail command.')
            mail_result=accepted
        else
            lines+=('Alert mail handoff failed.')
            mail_result=failed
            mail_status=3
        fi
    fi
    if (( ! metric_status && ! ${#alerts[@]} )); then
        lines+=('All resource usage levels are within limits.')
    fi

    printf -v report '%s\n' "${lines[@]}"
    report=${report%$'\n'}
    if ! append_log "$log_file" "$report"; then
        error "Could not write log: $log_file"
        metric_status=1
        log_written=0
    fi
    exit_code=$mail_status
    if (( metric_status )); then exit_code=1; fi
    if [[ $format == json || -n $history_db || -n $prometheus_file ]]; then
        if ! json=$(printf '%s\0' "$timestamp" "$cpu" "$ram" "$disks" "$disk_complete" \
            "$network_state" "$interface" "$rx" "$tx" "$uptime" "$cpu_limit" "$ram_limit" \
            "$disk_limit" "$mail_result" "$log_written" "$exit_code" "$((SECONDS - started))" "$scope" "${alerts[@]}" |
            run_data report "$history_db" "$prometheus_file"); then
            exit_code=1
        fi
    fi
    if [[ $format == json ]]; then
        if [[ -z $json ]]; then error 'Could not write the JSON report'; return 1; fi
        printf '%s\n' "$json" || return 1
    else
        printf '%s\n' "$report" || return 1
    fi
    return "$exit_code"
}

cron_entry() {
    local argument arguments='' shell_command
    for argument in "$@"; do
        # Cron treats raw percent signs as line breaks. Encode them for Bash.
        argument=${argument//\\/\\\\}
        argument=${argument//\'/\\\'}
        argument=${argument//%/\\x25}
        argument=${argument//$'\n'/\\n}
        argument=${argument//$'\r'/\\r}
        arguments+=" \$'$argument'"
    done
    shell_command="PATH=$CRON_PATH; export PATH; exec /bin/bash$arguments > /dev/null"
    # Quote the entire Bash command for cron's default shell.
    shell_command=${shell_command//\'/\'\\\'\'}
    printf "0 */12 * * * /bin/bash -c '%s' # SysTrack managed\n" "$shell_command"
}

manage_cron() (
    local mode=$1 entry=$2 lock_file=$HOME/.systrack-cron.lock lock_fd
    local work current updated diagnostic status line
    local managed_pattern='^[[:space:]]*([0-9*/,-]+[[:space:]]+){5}/bin/bash[[:space:]]+-c[[:space:]]'
    umask 077

    regular_or_missing "$lock_file" || return 1
    exec {lock_fd}>> "$lock_file" || return 1
    flock -x -w 10 "$lock_fd" || return 1

    work=$(mktemp -d) || return 1
    trap 'rm -f -- "$work/current" "$work/updated" "$work/error"; rmdir -- "$work"' EXIT
    current=$work/current
    updated=$work/updated
    if crontab -l > "$current" 2> "$work/error"; then
        :
    else
        status=$?
        diagnostic=$(< "$work/error")
        if [[ $status != 1 || -s $current || $diagnostic != 'no crontab for '* ]]; then
            error "Could not read crontab: $diagnostic"
            return 1
        fi
    fi

    {
        # Put the managed command before user settings such as SHELL.
        if [[ $mode == install ]]; then
            printf '%s\n' "$entry" || return 1
        fi
        while IFS= read -r line || [[ -n $line ]]; do
            if [[ $line =~ $managed_pattern && $line == *' # SysTrack managed' ]]; then
                continue
            fi
            printf '%s\n' "$line" || return 1
        done < "$current"
    } > "$updated" || return 1

    cmp -s -- "$current" "$updated" && return 0
    [[ $? == 1 ]] || return 1
    crontab "$updated"
)

require_commands() {
    local tool
    for tool in "$@"; do
        if ! command -v "$tool" > /dev/null; then error "Required command missing: $tool"; return 1; fi
    done
}

doctor() {
    local log_file=$1 email=$2 config_state=$3
    local parent status=0 tool result last_report='' cron_state=unknown timer_state=unknown
    parent=$(dirname -- "$log_file") || return 1
    printf 'SysTrack doctor\nSettings: %s\n' "$config_state"
    for tool in awk cmp date df flock ip mv sleep stat tail timeout truncate; do
        if ! command -v "$tool" > /dev/null; then
            printf 'Tool missing: %s\n' "$tool"
            status=1
        fi
    done
    if [[ -n $log_file && -d $parent && -w $parent && -x $parent ]] &&
        regular_or_missing "$log_file" && regular_or_missing "$log_file.lock" &&
        [[ ! -e $log_file || -w $log_file ]] && [[ ! -e $log_file.lock || -w $log_file.lock ]]; then
        printf 'Log destination: ready\n'
        if [[ -f $log_file && -r $log_file ]]; then
            last_report=$(tail -c 65536 -- "$log_file" 2>/dev/null | awk '
                /^SysTrack report [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9]Z$/ {
                    stamp = $3
                }
                END {if (stamp != "") print stamp}
            ') || last_report=''
        fi
    else
        printf 'Log destination: blocked\n'
        status=1
    fi
    printf 'Last report in log: %s\n' "${last_report:-none}"
    if [[ -z $email ]]; then
        printf 'Mail: disabled\n'
    elif command -v mail > /dev/null; then
        printf 'Mail: tool found; delivery unchecked\n'
    else
        printf 'Mail: required tool missing\n'
        status=1
    fi
    if command -v timeout > /dev/null; then
        if command -v crontab > /dev/null; then
            if result=$(timeout -k 1s 2s crontab -l 2>&1); then
                cron_state=absent
                if [[ $result == *' # SysTrack managed'* ]]; then cron_state=present; fi
            elif [[ $result == 'no crontab for '* ]]; then cron_state=absent
            fi
        fi
        if command -v systemctl > /dev/null &&
            result=$(timeout -k 1s 2s systemctl --user show systrack.timer -p ActiveState --value 2>/dev/null); then
            case $result in active|inactive|failed|activating|deactivating) timer_state=$result ;; esac
        fi
    fi
    printf 'Managed cron: %s\nUser timer: %s\n' "$cron_state" "$timer_state"
    if [[ $cron_state == present && $timer_state == active ]]; then
        printf 'Schedule conflict: cron and user timer both active\n'
        status=1
    fi
    return "$status"
}

menu_dialog() {
    whiptail --title SysTrack "$@" 3>&1 1>&2 2>&3
}

valid_setting() {
    case $1 in
        email) [[ -z $2 ]] || valid_email "$2" ;;
        log) [[ -n $2 ]] ;;
        cpu-limit|ram-limit|disk-limit) valid_limit "$2" ;;
        *) return 1 ;;
    esac
}

read_config() {
    local file=$1 line key value line_number=0
    local -n loaded_settings=$2
    local pattern='^[[:blank:]]*([a-z-]+)=(.*)$'
    if [[ ! -f $file || ! -r $file ]]; then error "Could not read config: $file"; return 1; fi
    while IFS= read -r line || [[ -n $line ]]; do
        ((line_number += 1))
        line=${line%$'\r'}
        if [[ $line =~ ^[[:blank:]]*($|#) ]]; then continue; fi
        if [[ $line =~ $pattern ]]; then
            key=${BASH_REMATCH[1]}
            value=${BASH_REMATCH[2]}
            if valid_setting "$key" "$value"; then
                # Return settings via the caller's array.
                # shellcheck disable=SC2034
                loaded_settings["$key"]=$value
                continue
            fi
        fi
        error "Invalid setting in $file at line $line_number"
        return 1
    done < "$file"
}

save_config() (
    local file=$1 folder temporary field
    local -n menu_settings=$2
    umask 077
    [[ -n $file ]] && regular_or_missing "$file" || return 1
    folder=$(dirname -- "$file") && mkdir -p -- "$folder" || return 1
    temporary=$(mktemp -- "$folder/.systrack.XXXXXX") || return 1
    trap 'rm -f -- "$temporary"' EXIT
    for field in cpu-limit ram-limit disk-limit email log; do
        [[ ${menu_settings[$field]} != *$'\n'* && ${menu_settings[$field]} != *$'\r'* ]] || return 1
        printf '%s=%s\n' "$field" "${menu_settings[$field]}" || return 1
    done > "$temporary"
    mv -fT -- "$temporary" "$file"
)

run_menu() (
    local config_file=$1 work choice field input status
    local -A values=([cpu-limit]=$2 [ram-limit]=$3 [disk-limit]=$4 [email]=$5 [log]=$6)
    local -a options
    work=$(mktemp -d) || return 1
    trap 'rm -f -- "$work/report"; rmdir -- "$work"' EXIT

    while choice=$(menu_dialog --menu 'Choose an action' 18 68 7 \
        report 'Run a report now' latest 'View the last saved report' \
        settings 'Edit report settings' save 'Save settings to a file' install 'Install or update the cron job' \
        remove 'Remove the cron job' exit 'Quit'); do
        options=(--no-config)
        for field in cpu-limit ram-limit disk-limit email log; do
            if [[ -n ${values[$field]} ]]; then options+=("--$field" "${values[$field]}"); fi
        done
        case $choice in
            report|install|remove)
                status=0
                case $choice in
                    report) main "${options[@]}" > "$work/report" 2>&1 || status=$? ;;
                    install) main --install-cron "${options[@]}" > "$work/report" 2>&1 || status=$? ;;
                    remove)
                        menu_dialog --yesno 'Remove the managed cron job?' 8 55 || continue
                        main --remove-cron > "$work/report" 2>&1 || status=$? ;;
                esac
                if ((status)); then printf '\nExit status: %s\n' "$status" >> "$work/report"; fi
                menu_dialog --scrolltext --textbox "$work/report" 20 72 || true ;;
            latest)
                if [[ -f ${values[log]} ]] &&
                    awk '/^SysTrack report / { report = "" } { report = report $0 ORS } END { printf "%s", report }' \
                        < "${values[log]}" > "$work/report" && [[ -s $work/report ]]; then
                    menu_dialog --scrolltext --textbox "$work/report" 20 72 || true
                else
                    menu_dialog --msgbox 'No saved report found for this log.' 8 55 || true
                fi ;;
            settings)
                field=$(menu_dialog --menu 'Change a setting for this session' 16 62 5 \
                    cpu-limit 'CPU limit' ram-limit 'RAM limit' disk-limit 'Disk limit' \
                    email 'Alert email (blank disables)' log 'Log path') || continue
                case $field in cpu-limit|ram-limit|disk-limit|email|log) ;; *) continue ;; esac
                input=$(menu_dialog --inputbox "$field" 9 62 "${values[$field]}") || continue
                if ! valid_setting "$field" "$input"; then
                    menu_dialog --msgbox 'Invalid setting.' 8 50 || true
                    continue
                fi
                values[$field]=$input ;;
            save)
                if [[ -z $config_file ]]; then
                    menu_dialog --msgbox 'Settings file is disabled for this session.' 8 60 || true
                elif menu_dialog --yesno "Save settings to $config_file?" 9 70; then
                    if save_config "$config_file" values; then
                        menu_dialog --msgbox 'Settings saved.' 8 50 || true
                    else
                        menu_dialog --msgbox 'Could not save settings.' 8 50 || true
                    fi
                fi ;;
            exit) return 0 ;;
        esac
    done
    return 0
)

main() {
    local email='' cpu_limit=80 ram_limit=80 disk_limit=80 log_file=${HOME:+$HOME/SysTrack.log}
    local config_root=${XDG_CONFIG_HOME:-${HOME:+$HOME/.config}} config_file config_explicit=0 config_state=defaults
    local option key mode=report settings=0 script_path entry='' log_directory format=text history_db=''
    local alert_state='' cooldown=3600 cooldown_set=0 prometheus_file='' scope=host support_file=''
    local report_path=$PATH
    local -a cron_options
    local -A saved=() overrides=()
    export LC_ALL=C
    set -o pipefail
    config_file=${config_root:+$config_root/systrack/config}

    while (($#)); do
        option=$1
        case $option in
            -h|--help) usage; return ;;
            --version) show_version; return ;;
            --install-cron|--remove-cron|--menu|--history|--doctor)
                if [[ $mode != report ]]; then error 'Choose one action'; return 2; fi
                case $option in
                    --install-cron) mode=install ;;
                    --remove-cron) mode=remove ;;
                    --menu) mode=menu ;;
                    --history) mode=history ;;
                    --doctor) mode=doctor ;;
                esac
                shift ;;
            --config)
                if (($# < 2)) || [[ -z $2 ]]; then error 'Missing file for --config'; return 2; fi
                config_file=$2
                config_explicit=1
                shift 2 ;;
            --no-config) config_file=''; config_explicit=0; shift ;;
            --support-report)
                if [[ $mode != report ]] || (($# < 2)) || [[ -z $2 ]]; then
                    error '--support-report requires a file and no other action'
                    return 2
                fi
                mode=support
                support_file=$2
                shift 2 ;;
            --format)
                if [[ ${2:-} != text && ${2:-} != json ]]; then
                    error '--format requires text or json'
                    return 2
                fi
                format=$2
                ((settings += 1))
                shift 2 ;;
            --scope)
                if [[ ${2:-} != host && ${2:-} != cgroup ]]; then
                    error '--scope requires host or cgroup'
                    return 2
                fi
                scope=$2
                ((settings += 1))
                shift 2 ;;
            --history-db)
                if (($# < 2)) || [[ -z $2 ]]; then error 'Missing file for --history-db'; return 2; fi
                history_db=$2
                shift 2 ;;
            --alert-state)
                if (($# < 2)) || [[ -z $2 ]]; then error 'Missing file for --alert-state'; return 2; fi
                alert_state=$2
                ((settings += 1))
                shift 2 ;;
            --alert-cooldown)
                if [[ ! ${2:-} =~ ^(0|[1-9][0-9]{0,5})$ ]] || (( $2 > 604800 )); then
                    error '--alert-cooldown requires seconds from 0 to 604800'
                    return 2
                fi
                cooldown=$2
                cooldown_set=1
                ((settings += 1))
                shift 2 ;;
            --prometheus-file)
                if (($# < 2)) || [[ $2 != *.prom || ${2##*/} == .* ]]; then
                    error '--prometheus-file requires a visible .prom file'
                    return 2
                fi
                prometheus_file=$2
                ((settings += 1))
                shift 2 ;;
            --email|--cpu-limit|--ram-limit|--disk-limit|--log)
                key=${option#--}
                if (($# < 2)) || ! valid_setting "$key" "$2"; then
                    error "Invalid or missing value for $option"
                    return 2
                fi
                overrides[$key]=$2
                ((settings += 1))
                shift 2 ;;
            *) error "Unknown option: $option"; return 2 ;;
        esac
    done

    if [[ $mode == history ]]; then
        if [[ -z $history_db || $settings != 0 ]]; then
            error '--history requires --history-db FILE and takes no report options'
            return 2
        fi
        require_commands python3 realpath || return 1
        run_data history "$history_db"
        return
    fi
    if [[ $mode == remove && ( $settings != 0 || -n $history_db ) ]]; then
        error '--remove-cron takes no report options'
        return 2
    fi
    if [[ $mode != remove && -n $config_file ]] &&
        [[ $config_explicit == 1 || -e $config_file || -L $config_file ]]; then
        if [[ $mode == doctor || $mode == support ]]; then
            if ! read_config "$config_file" saved 2>/dev/null; then
                error 'Saved settings are unreadable or invalid'
                return 2
            fi
        else
            read_config "$config_file" saved || return 2
        fi
        config_state=loaded
    fi
    for key in "${!overrides[@]}"; do
        saved[$key]=${overrides[$key]}
    done
    email=${saved[email]-}
    cpu_limit=${saved[cpu-limit]-80}
    ram_limit=${saved[ram-limit]-80}
    disk_limit=${saved[disk-limit]-80}
    log_file=${saved[log]-$log_file}

    if [[ $mode == doctor ]]; then
        doctor "$log_file" "$email" "$config_state"
        return
    fi
    if [[ $mode == support ]]; then
        require_commands python3 realpath || return 1
        { doctor "$log_file" "$email" "$config_state" || true; } |
            run_data support "$support_file" "$log_file"
        return
    fi

    if [[ -n $alert_state && -z $email || -z $alert_state && $cooldown_set == 1 ]]; then
        error '--alert-state requires email and --alert-cooldown requires --alert-state'
        return 2
    fi

    if [[ $mode == menu ]]; then
        if [[ $format != text || -n $history_db || -n $alert_state || -n $prometheus_file || $scope != host ]]; then
            error '--menu uses standard text reports'
            return 2
        fi
        if [[ ! -t 0 || ! -t 2 ]]; then error '--menu requires a terminal'; return 2; fi
        if [[ -z $log_file ]]; then error 'Set HOME or supply --log FILE'; return 2; fi
        require_commands awk dirname mkdir mktemp mv rm rmdir whiptail || return 1
        run_menu "$config_file" "$cpu_limit" "$ram_limit" "$disk_limit" "$email" "$log_file"
        return
    fi
    if [[ $mode != remove ]]; then
        if [[ -z $log_file ]]; then error 'Set HOME or supply --log FILE'; return 2; fi
        if [[ $mode == install ]]; then report_path=$CRON_PATH; fi
        PATH=$report_path require_commands awk cmp date df flock ip mv sleep stat tail timeout truncate || return 1
        if [[ $format == json || -n $history_db || -n $alert_state || -n $prometheus_file || $scope != host ]]; then
            PATH=$report_path require_commands python3 realpath || return 1
        fi
    fi

    if [[ $mode != report ]]; then
        if [[ -z ${HOME:-} ]]; then error 'Set HOME to manage cron'; return 2; fi
        require_commands cmp crontab flock mktemp rm rmdir || return 4
        if [[ $mode == install ]]; then
            if [[ -n $email ]] && ! PATH=$CRON_PATH command -v mail > /dev/null; then
                error 'Mail command must be on the standard system path for cron'
                return 3
            fi
            require_commands realpath || return 4
            if [[ ! -x /bin/bash ]] ||
                ! IFS= read -r -d '' script_path < <(realpath -ez -- "${BASH_SOURCE[0]}"); then
                error 'Could not resolve the script path for cron'
                return 4
            fi
            if [[ $log_file != /* ]]; then log_file=$PWD/$log_file; fi
            log_directory=${log_file%/*}
            if [[ ! -d ${log_directory:-/} || ! -w ${log_directory:-/} || ! -x ${log_directory:-/} ]] ||
                ! regular_or_missing "$log_file" || ! regular_or_missing "$log_file.lock"; then
                error "Invalid log path for cron: $log_file"
                return 4
            fi
            cron_options=(--no-config --cpu-limit "$cpu_limit" --ram-limit "$ram_limit" --disk-limit "$disk_limit" --log "$log_file")
            if [[ $format == json ]]; then cron_options+=(--format json); fi
            if [[ $scope != host ]]; then cron_options+=(--scope "$scope"); fi
            if [[ -n $history_db ]]; then
                if [[ $history_db != /* ]]; then history_db=$PWD/$history_db; fi
                cron_options+=(--history-db "$history_db")
            fi
            if [[ -n $alert_state ]]; then
                if [[ $alert_state != /* ]]; then alert_state=$PWD/$alert_state; fi
                cron_options+=(--alert-state "$alert_state" --alert-cooldown "$cooldown")
            fi
            if [[ -n $prometheus_file ]]; then
                if [[ $prometheus_file != /* ]]; then prometheus_file=$PWD/$prometheus_file; fi
                cron_options+=(--prometheus-file "$prometheus_file")
            fi
            if [[ -n $email ]]; then cron_options+=(--email "$email"); fi
            entry=$(cron_entry "$script_path" "${cron_options[@]}") || return 4
        fi
        if ! manage_cron "$mode" "$entry"; then error 'Could not update crontab'; return 4; fi
        if [[ $mode == install ]]; then
            printf 'SysTrack cron job set for midnight and noon.\n'
        else
            printf 'SysTrack cron job absent.\n'
        fi
        return
    fi
    run_report "$email" "$cpu_limit" "$ram_limit" "$disk_limit" "$log_file" "$format" "$history_db" \
        "$alert_state" "$cooldown" "$prometheus_file" "$scope"
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    main "$@"
fi
