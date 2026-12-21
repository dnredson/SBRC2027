#!/usr/bin/env bash
# Read-only bench preflight (no sudo, no writes on the devices, no storage operations).
# Usage: scripts/preflight.sh <ros-ssh-target> <jetson-ssh-target>   (targets from the local inventory)
set -u
ROS=${1:?ros ssh target}; JET=${2:?jetson ssh target}
SSH="ssh -o BatchMode=yes -o ConnectTimeout=8 -o LogLevel=ERROR"
PAT='freshbind|e05_collect|worker\.py|agent\.py|loadgen|truth\.py|reqgen|controller\.py|campaign\.py'

echo "### ros"
$SSH "$ROS" bash -s <<'EOF'
echo "date=$(date -Is)"; echo "uptime=$(uptime -p)"; echo "load=$(cut -d' ' -f1-3 /proc/loadavg)"
echo "temp_c=$(awk '{print $1/1000}' /sys/class/thermal/thermal_zone0/temp)"
echo "throttled=$(vcgencmd get_throttled 2>/dev/null | cut -d= -f2)"
echo "root_mount=$(findmnt -no SOURCE,FSTYPE,OPTIONS /)"
echo "mmc_ro=$(cat /sys/block/mmcblk0/ro 2>/dev/null)"
echo "ext4_errors=$(cat /sys/fs/ext4/mmcblk0p2/errors_count 2>/dev/null)"
echo "kernel_io_errors_this_boot=$(journalctl -k -b 0 --no-pager 2>/dev/null | grep -ciE 'i/o error|mmc.*(error|timeout)|ext4-fs error')"
echo "undervoltage_msgs_this_boot=$(journalctl -k -b 0 --no-pager 2>/dev/null | grep -ci 'under-voltage')"
echo "disk_use=$(df -h / | tail -1 | tr -s ' ')"
echo "ntp=$(timedatectl show -p NTPSynchronized --value 2>/dev/null) svc=$(systemctl is-active systemd-timesyncd chrony 2>/dev/null | tr '\n' ',')"
echo "last_boots:"; journalctl --list-boots --no-pager 2>/dev/null | tail -4
EOF
echo "ros_freshbind_procs=$($SSH "$ROS" "pgrep -af '$PAT' | grep -vc pgrep")"

echo "### jetson"
$SSH "$JET" bash -s <<'EOF'
echo "date=$(date -Is)"; echo "uptime=$(uptime -p)"; echo "load=$(cut -d' ' -f1-3 /proc/loadavg)"
echo "nvpmodel_mode=$(cat /var/lib/nvpmodel/status 2>/dev/null)"
echo "online_cpus=$(cat /sys/devices/system/cpu/online)"
echo "cpu0_max_khz=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_max_freq 2>/dev/null)"
echo "temps_c=$(for z in /sys/class/thermal/thermal_zone*/temp; do awk '{printf "%.1f ", $1/1000}' $z; done)"
echo "root_mount=$(findmnt -no SOURCE,FSTYPE,OPTIONS /)"
echo "disk_use=$(df -h / | tail -1 | tr -s ' ')"
echo "kernel_io_errors_this_boot=$(dmesg 2>/dev/null | grep -ciE 'i/o error|ext4-fs error')"
echo "ntp=$(timedatectl 2>/dev/null | grep -i 'synchronized' | tr -s ' ')"
EOF
echo "jetson_freshbind_procs=$($SSH "$JET" "pgrep -af '$PAT' | grep -vc pgrep")"

echo "### luffyub"
echo "date=$(date -Is)"; echo "load=$(cut -d' ' -f1-3 /proc/loadavg)"; echo "nproc=$(nproc)"
echo "governor=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null)"
echo "freshbind_procs=$(pgrep -af "$PAT" | grep -v pgrep | grep -vc 'tmux')"
echo "top_cpu:"; ps -eo pcpu,comm --sort=-pcpu | head -6
echo "chrony_tracking:"; chronyc tracking 2>/dev/null | grep -E 'Reference|Stratum|System time|Leap'
echo "chrony_allow_conf=$(ls /etc/chrony/conf.d/ 2>/dev/null | tr '\n' ' ')"
echo "udp123_listen=$(ss -ulnH 'sport = :123' 2>/dev/null | wc -l)"
