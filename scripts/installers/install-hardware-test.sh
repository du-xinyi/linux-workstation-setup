#!/usr/bin/env bash

# 安装硬件压测与诊断工具，并启用 rasdaemon 记录 ECC/MCE 等硬件错误。
# 只安装和启用服务，不自动运行任何压测。

set -Eeuo pipefail

trap 'echo "Error: command failed at line ${LINENO}." >&2' ERR

readonly ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck disable=SC1091
. "$ROOT_DIR/scripts/lib/common.sh"

readonly SETUP_STEP_TOTAL=4

# stressapptest：内存/总线压测；stress-ng：CPU、内存、缓存、IO 综合压测；
# memtester：运行中的系统内检测内存；fio：磁盘性能测试；rasdaemon：记录硬件错误。
# mcelog 已由 rasdaemon 取代，edac-utils 的功能由 ras-mc-ctl 覆盖，均不安装。
readonly -a HARDWARE_TEST_PKGS=(
    stressapptest
    stress-ng
    memtester
    fio
    rasdaemon
)

if [ "$#" -gt 0 ]; then
    echo "Usage: ./setup.sh hardware-test" >&2
    exit 2
fi
require_non_root "./setup.sh hardware-test"
require_debian_like
require_sudo

apt_get_update_step 1

print_step 2 "Installing stress test and diagnostic tools"
sudo apt-get install -y "${HARDWARE_TEST_PKGS[@]}"

print_step 3 "Enabling rasdaemon"
# 容器或 chroot 等未以 systemd 启动的环境无法管理服务，仅提示不中断安装
if [ -d /run/systemd/system ]; then
    sudo systemctl enable --now rasdaemon.service
else
    echo "systemd is not running; skipping rasdaemon.service. Start it manually on the target system."
fi

print_step 4 "Checking the installation"
missing=0
for pkg in "${HARDWARE_TEST_PKGS[@]}"; do
    if version="$(dpkg-query -W -f='${Version}' "$pkg" 2>/dev/null)"; then
        printf '  %-16s %s\n' "$pkg" "$version"
    else
        printf '  %-16s %s\n' "$pkg" "MISSING"
        missing=1
    fi
done
if [ "$missing" -ne 0 ]; then
    echo "Some packages are missing." >&2
    exit 1
fi
if [ -d /run/systemd/system ]; then
    printf '  %-16s %s\n' "rasdaemon" "$(systemctl is-active rasdaemon.service || true)"
fi
# 没有 ECC 内存或 EDAC 驱动未加载时返回非零，属于正常情况；MCE 等错误仍会记录
if ! ras-mc-ctl --status; then
    echo "  EDAC drivers are not loaded (common without ECC memory); MCE and other events are still recorded."
fi

echo
echo "======================================"
echo "Installation complete"
echo "======================================"
echo "Examples:"
echo "  stressapptest -s 3600 -M <MB>        # memory/bus stress test for one hour"
echo "  stress-ng --cpu 0 --vm 2 -t 10m      # CPU and memory stress test for ten minutes"
echo "  sudo ras-mc-ctl --summary            # summary of recorded hardware errors"
