#!/usr/bin/env bash

# APT 包索引更新与查询;由 common.sh 先加载 runtime.sh

# 参数为步骤编号；SKIP_APT_UPDATE=1 表示统一入口已完成更新。
# sudo/apt-get 的失败状态直接传回调用方，避免忽略索引更新失败。
apt_get_update_step() {
    local number="$1"

    print_step "$number" "Updating package indexes"
    if [ "${SKIP_APT_UPDATE:-0}" = "1" ]; then
        echo "Package indexes already updated by setup.sh; skipping."
        return
    fi

    sudo apt-get update
}

# 判断软件源是否提供指定的包，须在索引更新后调用。
# 不使用 apt-cache show：虚拟包和仅本机已安装的包也会返回成功。
apt_has_package() {
    [ -n "$(apt-cache madison "$1" 2>/dev/null)" ]
}

# 判断本机是否已安装指定的包；已卸载但保留配置文件的包不算，用 apt-mark hold 固定版本的包算已安装。
pkg_installed() {
    dpkg-query -W -f='${db:Status-Status}\n' "$1" 2>/dev/null | grep -Fxq installed
}
