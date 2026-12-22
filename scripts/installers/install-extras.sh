#!/usr/bin/env bash

# 安装桌面辅助应用并配置状态监控；包含 PPA、Flatpak 和系统内核参数修改。
# 当前包列表及 PPA 面向 Ubuntu，需在桌面用户身份下运行。
# 默认写入 udev 规则允许普通用户读取 RAPL 功耗计数，EXTRAS_RAPL_READABLE=0 可跳过。

set -Eeuo pipefail

trap 'echo "Error: command failed at line ${LINENO}." >&2' ERR

readonly ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck disable=SC1091
. "$ROOT_DIR/scripts/lib/common.sh"

readonly SETUP_STEP_TOTAL=13
# 固定默认版本以便重复安装；可通过环境变量选择其他官方发布版本。
readonly TABBY_VERSION="${TABBY_VERSION:-1.0.235}"
# 是否允许普通用户读取 RAPL 能量计数以显示 CPU 功耗（1 开启，0 跳过）；
# 内核默认仅 root 可读以缓解 PLATYPUS 侧信道；本项目面向单用户工作站，默认开启
readonly EXTRAS_RAPL_READABLE="${EXTRAS_RAPL_READABLE:-1}"
readonly RAPL_UDEV_RULE="/etc/udev/rules.d/99-powercap.rules"
readonly HARDINFO2_RELEASES_API="https://api.github.com/repos/hardinfo2/hardinfo2/releases"

# 查询 apt 包安装状态，用于安装后的验证
check_pkg() { pkg_installed "$1" && echo "installed" || echo "MISSING"; }

# 通过 flatpak info 查询 Flatpak 应用安装状态，用于安装后的验证
check_fp() { flatpak info "$1" >/dev/null 2>&1 && echo "installed" || echo "MISSING"; }

# 使用自定义传感器显示完整一行，保留其他传感器并开启登录自启。
configure_sysmonitor() {
    local status_script="$HOME/.local/lib/indicator-sysmonitor/system_status.py"
    install -Dm755 "$ROOT_DIR/scripts/helpers/system_status.py" "$status_script"
    /usr/bin/python3 - "$status_script" <<'PY'
import json
from pathlib import Path
import shlex
import sys

config_path = Path.home() / ".indicator-sysmonitor.json"
config = json.loads(config_path.read_text()) if config_path.exists() else {}
config["on_startup"] = True
config.setdefault("sensors", {})["workstation_status"] = [
    "CPU / NVIDIA GPU status",
    shlex.join(["/usr/bin/python3", sys.argv[1]]),
]
config["custom_text"] = "{workstation_status}"
config["interval"] = 3
config_path.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n")
PY
    install -Dm644 /usr/share/applications/indicator-sysmonitor.desktop \
        "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/indicator-sysmonitor.desktop"
}

# 写入 udev 规则使 intel-rapl 能量计数对所有用户可读，并对已存在的设备立即触发。
configure_rapl_permissions() {
    local rule='SUBSYSTEM=="powercap", KERNEL=="intel-rapl*", RUN+="/usr/bin/chmod a+r /sys/%p/energy_uj"'

    if [ "$EXTRAS_RAPL_READABLE" != "1" ]; then
        echo "  EXTRAS_RAPL_READABLE=0; leaving RAPL energy counters root-only."
        return
    fi
    if [ -z "$(compgen -G '/sys/class/powercap/intel-rapl*')" ]; then
        echo "  No intel-rapl powercap devices found; skipping."
        return
    fi

    if sudo test -f "$RAPL_UDEV_RULE" && [ "$(sudo cat "$RAPL_UDEV_RULE")" = "$rule" ]; then
        echo "  $RAPL_UDEV_RULE is already up to date."
    else
        printf '%s\n' "$rule" | sudo tee "$RAPL_UDEV_RULE" >/dev/null
        sudo chmod 0644 "$RAPL_UDEV_RULE"
        printf '  wrote      %s\n' "$RAPL_UDEV_RULE"
    fi
    sudo udevadm control --reload-rules
    sudo udevadm trigger --subsystem-match=powercap --action=change
}

# 输出上游最新的 Hardinfo2 安装包地址；参数为文件名中的平台，如 Ubuntu-24.04_amd64。
# 上游只保留最近一个预发布版的安装包，旧包会被删除，因此从发布列表查找，不固定版本号。
find_hardinfo2_deb() {
    curl -fsSL --retry 3 --connect-timeout 15 --max-time 60 "$HARDINFO2_RELEASES_API" |
        /usr/bin/python3 -I -c '
import json
import re
import sys

platform = sys.argv[1]
name = re.compile(rf"hardinfo2_[0-9.]+-{re.escape(platform)}\.deb")
for release in json.load(sys.stdin):
    for asset in release["assets"]:
        if name.fullmatch(asset["name"]):
            print(asset["browser_download_url"])
            sys.exit()
sys.exit(f"No upstream Hardinfo2 package found for {platform}.")
' "$1"
}

# 软件源提供 hardinfo2 时直接安装，否则（如 Ubuntu 22.04/24.04、Debian 12）使用上游的预编译包。
# 调用方用 if 判断结果，此时 set -e 不生效，因此逐步检查失败。
install_hardinfo2() (
    if apt_has_package hardinfo2; then
        sudo apt-get install -y hardinfo2
        exit
    fi

    case "${ID:-}" in
        ubuntu) platform="Ubuntu-${VERSION_ID:-}" ;;
        *)      platform="DebianGNULinux-${VERSION_ID:-}" ;;
    esac
    arch="$(dpkg --print-architecture)"
    case "$arch" in
        arm64) asset_arch=aarch64 ;;
        *)     asset_arch="$arch" ;;
    esac
    url="$(find_hardinfo2_deb "${platform}_${asset_arch}")" || exit 1

    # 子 shell 的 EXIT trap 确保下载或安装失败时也清理临时文件。
    tmpdir="$(mktemp -d /tmp/hardinfo2.XXXXXX)" || exit 1
    trap 'rm -rf -- "$tmpdir"' EXIT
    deb="$tmpdir/hardinfo2.deb"
    curl -fL --retry 3 --connect-timeout 15 --max-time 300 -o "$deb" "$url" || exit 1
    if [ "$(dpkg-deb -f "$deb" Package)" != "hardinfo2" ] ||
       [ "$(dpkg-deb -f "$deb" Architecture)" != "$arch" ]; then
        echo "Downloaded Hardinfo2 package has an unexpected name or architecture." >&2
        exit 1
    fi
    # 允许 APT 的 _apt 用户读取安装包，并由 APT 处理依赖。
    chmod 755 "$tmpdir" && chmod 644 "$deb" && sudo apt-get install -y "$deb"
)

# 从官方 Release 下载对应架构的 DEB，由 APT 安装依赖；退出时清理下载文件。
install_tabby() (
    if [[ ! "$TABBY_VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
        echo "TABBY_VERSION must be a version number such as 1.0.235." >&2
        exit 1
    fi
    arch="$(dpkg --print-architecture)"
    case "$arch" in
        amd64) asset_arch=x64 ;;
        arm64) asset_arch=arm64 ;;
        armhf) asset_arch=armv7l ;;
        *) echo "No Tabby DEB configured for architecture: $arch" >&2; exit 1 ;;
    esac

    tmpdir="$(mktemp -d /tmp/tabby.XXXXXX)"
    trap 'rm -rf -- "$tmpdir"' EXIT
    deb="$tmpdir/tabby.deb"
    url="https://github.com/Eugeny/tabby/releases/download/v${TABBY_VERSION}/tabby-${TABBY_VERSION}-linux-${asset_arch}.deb"
    curl -fL --retry 3 --connect-timeout 15 --max-time 600 -o "$deb" "$url"
    if [ "$(dpkg-deb -f "$deb" Package)" != "tabby-terminal" ] ||
       [ "$(dpkg-deb -f "$deb" Architecture)" != "$arch" ]; then
        echo "Downloaded Tabby package has an unexpected name or architecture." >&2
        exit 1
    fi
    # APT 的 _apt 用户需要读取临时目录内的安装包。
    chmod 755 "$tmpdir"
    chmod 644 "$deb"
    sudo apt-get install -y "$deb"
)

# 点云与网格处理工具；Flathub 版本比 Ubuntu 软件源更新，但只发布 x86_64 构建。
install_cloudcompare() {
    if [ "$(flatpak --default-arch)" != "x86_64" ]; then
        echo "  Flathub has no CloudCompare build for $(flatpak --default-arch); skipping."
        return
    fi
    flatpak install -y flathub org.cloudcompare.CloudCompare
}

# 内核不支持该参数或当前值已是目标值时跳过；仅在需要变更时写入持久配置并立即应用
apply_sysctl() {
    local key="$1"
    local value="$2"
    local conf="$3"
    local current

    if ! current="$(sysctl -n "$key" 2>/dev/null)"; then
        echo "  $key not available on this kernel; skipping."
        return
    fi
    if [ "$current" = "$value" ]; then
        echo "  $key already $value; skipping."
        return
    fi
    sudo tee "$conf" <<<"$key = $value" >/dev/null
    sudo sysctl -w "$key=$value"
}

# 7-Zip 的 RAR 插件包名：Ubuntu 22.04 只有 p7zip-rar，26.04 起只有 7zip-rar
select_rar_plugin() {
    if apt_has_package 7zip-rar; then
        echo 7zip-rar
    else
        echo p7zip-rar
    fi
}

# 被 source 时只提供函数定义，供 tests/ 调用，不执行安装流程。
if [[ "${BASH_SOURCE[0]}" != "$0" ]]; then
    return 0
fi

echo "======================================"
echo " Extras Installer"
echo "======================================"

require_non_root "./scripts/installers/install-extras.sh"
case "$EXTRAS_RAPL_READABLE" in
    0|1) ;;
    *) echo "EXTRAS_RAPL_READABLE must be 0 or 1." >&2; exit 2 ;;
esac
require_debian_like
require_sudo

apt_get_update_step 1

# 安装后续步骤所需依赖
print_step 2 "Installing dependencies"
sudo apt-get install -y bubblewrap software-properties-common flatpak gnome-software-plugin-flatpak

# indicator-sysmonitor 在顶栏显示 CPU/内存/网络等指标，仅在 PPA 中提供
print_step 3 "Adding indicator-sysmonitor PPA"
sudo add-apt-repository -y ppa:fossfreedom/indicator-sysmonitor

# 添加 Flathub 作为 Flatpak 应用来源
print_step 4 "Adding Flathub remote"
flatpak remote-add --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo

# 刚添加了 PPA，即使 setup.sh 已统一更新过索引，也需要重新刷新
print_step 5 "Updating package indexes for the PPA"
sudo apt-get update

# ubuntu-restricted-extras 会拉入 ttf-mscorefonts-installer，需预先接受微软字体 EULA 避免交互式卡住
print_step 6 "Installing apt extras"
echo ttf-mscorefonts-installer msttcorefonts/accepted-mscorefonts-eula select true | sudo debconf-set-selections
rar_plugin="$(select_rar_plugin)"
sudo apt-get install -y \
    baobab \
    blueman \
    curl \
    flameshot \
    gnome-shell-extension-manager \
    gnome-system-monitor \
    gnome-tweaks \
    gparted \
    indicator-sysmonitor \
    lm-sensors \
    ncdu \
    net-tools \
    nvme-cli \
    p7zip-full \
    "$rar_plugin" \
    python3-psutil \
    smartmontools \
    ubuntu-restricted-extras \
    unrar \
    vlc \
    wget

configure_sysmonitor

print_step 7 "Installing Hardinfo2"
# 上游可能随时移除安装包，失败时提示并继续安装其余应用
if ! install_hardinfo2; then
    echo "Warning: Hardinfo2 was not installed; continuing with the remaining extras." >&2
fi

print_step 8 "Installing Tabby"
install_tabby

# 使用 Flatpak 安装桌面应用，获取独立运行环境或更新版本
print_step 9 "Installing Mission Center, Loupe, and Pinta"
flatpak install -y flathub \
    io.missioncenter.MissionCenter \
    org.gnome.Loupe \
    com.github.PintaProject.Pinta

# Flathub 仅提供 x86_64 构建的 CloudCompare，其他架构跳过而不中断安装
print_step 10 "Installing CloudCompare"
install_cloudcompare

# bubblewrap 和 Flatpak 依赖非特权用户命名空间，需启用并解除 AppArmor 对其的限制
print_step 11 "Configuring unprivileged user namespaces"
apply_sysctl kernel.unprivileged_userns_clone 1 /etc/sysctl.d/99-userns.conf
apply_sysctl kernel.apparmor_restrict_unprivileged_userns 0 /etc/sysctl.d/99-apparmor-userns.conf

print_step 12 "Configuring CPU power readings for the status indicator"
configure_rapl_permissions

print_step 13 "Checking installed extras"
printf '  %-24s %s\n' "bubblewrap" "$(check_pkg bubblewrap)"
printf '  %-24s %s\n' "flatpak" "$(check_pkg flatpak)"
printf '  %-24s %s\n' "curl" "$(check_pkg curl)"
printf '  %-24s %s\n' "wget" "$(check_pkg wget)"
printf '  %-24s %s\n' "net-tools" "$(check_pkg net-tools)"
printf '  %-24s %s\n' "Hardinfo2" "$(check_pkg hardinfo2)"
printf '  %-24s %s\n' "Tabby" "$(check_pkg tabby-terminal)"
printf '  %-24s %s\n' "lm-sensors" "$(check_pkg lm-sensors)"
printf '  %-24s %s\n' "nvme-cli" "$(check_pkg nvme-cli)"
printf '  %-24s %s\n' "smartmontools" "$(check_pkg smartmontools)"
printf '  %-24s %s\n' "System Monitor" "$(check_pkg gnome-system-monitor)"
printf '  %-24s %s\n' "indicator-sysmonitor" "$(check_pkg indicator-sysmonitor)"
printf '  %-24s %s\n' "Blueman" "$(check_pkg blueman)"
printf '  %-24s %s\n' "VLC" "$(check_pkg vlc)"
printf '  %-24s %s\n' "ubuntu-restricted-extras" "$(check_pkg ubuntu-restricted-extras)"
printf '  %-24s %s\n' "GParted" "$(check_pkg gparted)"
printf '  %-24s %s\n' "Baobab" "$(check_pkg baobab)"
printf '  %-24s %s\n' "ncdu" "$(check_pkg ncdu)"
printf '  %-24s %s\n' "p7zip-full" "$(check_pkg p7zip-full)"
printf '  %-24s %s\n' "$rar_plugin" "$(check_pkg "$rar_plugin")"
printf '  %-24s %s\n' "unrar" "$(check_pkg unrar)"
printf '  %-24s %s\n' "Flameshot" "$(check_pkg flameshot)"
printf '  %-24s %s\n' "GNOME Tweaks" "$(check_pkg gnome-tweaks)"
printf '  %-24s %s\n' "GNOME Ext. Manager" "$(check_pkg gnome-shell-extension-manager)"
printf '  %-24s %s\n' "Mission Center" "$(check_fp io.missioncenter.MissionCenter)"
printf '  %-24s %s\n' "Loupe" "$(check_fp org.gnome.Loupe)"
printf '  %-24s %s\n' "Pinta" "$(check_fp com.github.PintaProject.Pinta)"
printf '  %-24s %s\n' "CloudCompare" "$(check_fp org.cloudcompare.CloudCompare)"

echo
echo "======================================"
echo "Installation complete"
echo "======================================"
echo "A reboot is recommended to ensure the kernel parameters persist."
echo "Start or restart indicator-sysmonitor to load the CPU/GPU display configuration."
