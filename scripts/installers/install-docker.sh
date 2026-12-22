#!/usr/bin/env bash

# 通过清华 TUNA 镜像的 Docker CE APT 源安装 Docker Engine、Buildx 与 Compose 插件，
# 写入 daemon.json 日志轮转配置，启用服务并将当前用户加入 docker 组。
# 会卸载与 Docker CE 冲突的发行版软件包（docker.io、containerd、runc 等）；
# 使用 apt-get remove 而非 purge，/var/lib/docker 中的镜像、容器和卷会保留。

set -Eeuo pipefail

trap 'echo "Error: command failed at line ${LINENO}." >&2' ERR

readonly ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck disable=SC1091
. "$ROOT_DIR/scripts/lib/common.sh"

readonly SETUP_STEP_TOTAL=8

# 与 install-mirrors.sh 一致，固定使用清华 TUNA 镜像
readonly DOCKER_MIRROR_BASE="https://mirrors.tuna.tsinghua.edu.cn/docker-ce/linux"
# Docker 官方发布密钥指纹，用于校验镜像站提供的密钥
readonly DOCKER_KEY_FINGERPRINT="9DC858229FC7DD38854AE2D88D81803C0EBFCD88"
readonly KEYRING_DIR="/etc/apt/keyrings"
readonly DOCKER_KEYRING="$KEYRING_DIR/docker.asc"
readonly DOCKER_SOURCES="/etc/apt/sources.list.d/docker.sources"
readonly DOCKER_DAEMON_JSON="/etc/docker/daemon.json"

# 以下参数可通过同名环境变量覆盖
# 是否将当前用户加入 docker 组（1 加入，0 跳过）；docker 组成员等同 root 权限
readonly DOCKER_ADD_USER="${DOCKER_ADD_USER:-1}"
# 镜像加速地址，空格分隔；默认不配置
readonly DOCKER_REGISTRY_MIRRORS="${DOCKER_REGISTRY_MIRRORS:-}"
# json-file 日志轮转参数
readonly DOCKER_LOG_MAX_SIZE="${DOCKER_LOG_MAX_SIZE:-10m}"
readonly DOCKER_LOG_MAX_FILE="${DOCKER_LOG_MAX_FILE:-3}"

readonly -a DOCKER_PKGS=(
    docker-ce
    docker-ce-cli
    containerd.io
    docker-buildx-plugin
    docker-compose-plugin
)

# Docker 官方文档列出的冲突包
readonly -a CONFLICTING_PKGS=(
    docker.io
    docker-doc
    docker-compose
    docker-compose-v2
    podman-docker
    containerd
    runc
)

# 卸载已安装的冲突包，未安装时不调用 apt。
remove_conflicting_packages() {
    local pkg
    local installed=()

    for pkg in "${CONFLICTING_PKGS[@]}"; do
        if pkg_installed "$pkg"; then
            installed+=("$pkg")
        fi
    done

    if [ "${#installed[@]}" -eq 0 ]; then
        echo "  No conflicting packages installed."
        return
    fi

    printf '  Removing: %s\n' "${installed[*]}"
    echo "  Images, containers, and volumes in /var/lib/docker are kept."
    # 先停止旧包的 socket 与服务：docker.socket 若在运行中被新包的单元文件替换，
    # systemd 会丢失监听描述符，导致新 dockerd 因 "no sockets found" 启动失败。
    stop_docker_units
    sudo apt-get remove -y "${installed[@]}"
}

# 停止已加载的 Docker 相关 systemd 单元；单元不存在时忽略。
stop_docker_units() {
    local unit

    for unit in docker.socket docker.service containerd.service; do
        if systemctl list-unit-files "$unit" >/dev/null 2>&1 &&
           systemctl is-active --quiet "$unit"; then
            sudo systemctl stop "$unit"
        fi
    done
}

# 重新加载单元文件并清除失败计数，按 socket → 服务的顺序重启，
# 确保 dockerd 拿到新 docker.socket 传入的监听描述符。
restart_docker_units() {
    sudo systemctl daemon-reload
    sudo systemctl reset-failed docker.socket docker.service containerd.service 2>/dev/null || true
    sudo systemctl enable containerd.service docker.socket docker.service
    sudo systemctl restart containerd.service
    sudo systemctl restart docker.socket
    sudo systemctl restart docker.service
}

# 输出已安装 Docker 包的状态与版本，用于判断安装步骤是否改动了软件包。
docker_package_state() {
    dpkg-query -W -f='${Package} ${db:Status-Status} ${Version}\n' "${DOCKER_PKGS[@]}" 2>/dev/null || true
}

# 确保服务使用当前安装的软件包运行；参数为安装前的软件包状态。
# 软件包未变化且服务正常时不重启，避免重复安装中断运行中的容器。
ensure_docker_running() {
    if [ "$(docker_package_state)" = "$1" ] && systemctl is-active --quiet docker.service; then
        echo "  Docker packages are unchanged and the service is running; not restarting it."
        sudo systemctl enable containerd.service docker.socket docker.service
    else
        restart_docker_units
    fi
}

# 确认密钥文件只包含一把主密钥，且指纹与预期一致；参数为文件路径和指纹。
# APT 的 Signed-By 信任文件内的全部密钥，只检查是否包含官方指纹会放过附带的其他密钥。
key_matches_fingerprint() {
    local primary_fingerprints

    primary_fingerprints="$(gpg --show-keys --with-colons "$1" 2>/dev/null |
        awk -F: '$1 == "pub" { primary = 1 } primary && $1 == "fpr" { print $10; primary = 0 }')"
    [ "$primary_fingerprints" = "$2" ]
}

# 下载镜像站密钥并核对指纹，确认是 Docker 官方签名密钥后再安装。
install_docker_key() (
    tmpdir="$(mktemp -d)"
    trap 'rm -rf -- "$tmpdir"' EXIT

    curl -fsSL --retry 3 --connect-timeout 15 --max-time 120 \
        -o "$tmpdir/docker.asc" "$DOCKER_MIRROR_BASE/$ID/gpg"
    if ! key_matches_fingerprint "$tmpdir/docker.asc" "$DOCKER_KEY_FINGERPRINT"; then
        echo "Docker signing key fingerprint mismatch; refusing to install it." >&2
        exit 1
    fi

    sudo install -d -m 0755 "$KEYRING_DIR"
    sudo install -m 0644 "$tmpdir/docker.asc" "$DOCKER_KEYRING"
)

# 写入 deb822 格式源；Ubuntu 衍生版优先使用 UBUNTU_CODENAME。
write_docker_sources() {
    local codename="${UBUNTU_CODENAME:-${VERSION_CODENAME:-}}"

    if [ -z "$codename" ]; then
        echo "Unable to determine the distribution codename from /etc/os-release." >&2
        exit 1
    fi

    sudo tee "$DOCKER_SOURCES" >/dev/null <<EOF
Types: deb
URIs: $DOCKER_MIRROR_BASE/$ID
Suites: $codename
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: $DOCKER_KEYRING
EOF
    printf '  wrote      %s (%s %s)\n' "$DOCKER_SOURCES" "$ID" "$codename"
}

# 合并 daemon.json 内容：参数依次为源文件、输出文件、单个日志大小、日志文件数、
# 空格分隔的镜像加速地址。只管理 log-driver、log-opts 与 registry-mirrors，保留其他键；
# 镜像加速地址为空时保留已有的 registry-mirrors。源文件为空视为 {}。
merge_daemon_json() {
    /usr/bin/python3 - "$@" <<'PY'
import json
import sys

src, dst, max_size, max_file, mirrors = sys.argv[1:6]
with open(src, encoding="utf-8") as f:
    text = f.read().strip()
try:
    config = json.loads(text) if text else {}
except json.JSONDecodeError as error:
    sys.exit(f"daemon.json is not valid JSON: {error}")
if not isinstance(config, dict):
    sys.exit("daemon.json must contain a JSON object")
log_opts = config.get("log-opts", {})
if not isinstance(log_opts, dict):
    sys.exit("daemon.json log-opts must be a JSON object")

config["log-driver"] = "json-file"
config["log-opts"] = {**log_opts, "max-size": max_size, "max-file": max_file}
if mirrors.split():
    config["registry-mirrors"] = mirrors.split()

with open(dst, "w", encoding="utf-8") as f:
    json.dump(config, f, ensure_ascii=False, indent=2)
    f.write("\n")
PY
}

# 更新 /etc/docker/daemon.json：通过 dockerd --validate 校验后再替换，
# 内容未变化时不重启服务。
configure_daemon() (
    tmpdir="$(mktemp -d)"
    trap 'rm -rf -- "$tmpdir"' EXIT

    if sudo test -f "$DOCKER_DAEMON_JSON"; then
        sudo cat "$DOCKER_DAEMON_JSON" >"$tmpdir/current.json"
    else
        printf '{}\n' >"$tmpdir/current.json"
    fi

    merge_daemon_json "$tmpdir/current.json" "$tmpdir/daemon.json" \
        "$DOCKER_LOG_MAX_SIZE" "$DOCKER_LOG_MAX_FILE" "$DOCKER_REGISTRY_MIRRORS"

    if cmp -s "$tmpdir/current.json" "$tmpdir/daemon.json"; then
        echo "  $DOCKER_DAEMON_JSON is already up to date."
        return
    fi

    sudo dockerd --validate --config-file "$tmpdir/daemon.json"
    sudo install -d -m 0755 "$(dirname "$DOCKER_DAEMON_JSON")"
    sudo install -m 0644 "$tmpdir/daemon.json" "$DOCKER_DAEMON_JSON"
    printf '  wrote      %s\n' "$DOCKER_DAEMON_JSON"
    sudo systemctl restart docker
)

# 被 source 时只提供函数定义，供 tests/ 调用，不执行安装流程。
if [[ "${BASH_SOURCE[0]}" != "$0" ]]; then
    return 0
fi

echo "======================================"
echo " Docker Engine Installer (Tsinghua TUNA docker-ce mirror)"
echo "======================================"

require_non_root "./setup.sh docker"
require_debian_like
require_sudo "sudo was not found. Install it and grant sudo access to the current user."

if [ "$#" -ne 0 ]; then
    echo "This installer takes no arguments; configure it with DOCKER_* environment variables." >&2
    exit 2
fi
case "$DOCKER_ADD_USER" in
    0|1) ;;
    *) echo "DOCKER_ADD_USER must be 0 or 1." >&2; exit 2 ;;
esac
if [[ ! "$DOCKER_LOG_MAX_FILE" =~ ^[1-9][0-9]*$ ]]; then
    echo "DOCKER_LOG_MAX_FILE must be a positive integer." >&2
    exit 2
fi
if [[ ! "$DOCKER_LOG_MAX_SIZE" =~ ^[1-9][0-9]*[kmg]$ ]]; then
    echo "DOCKER_LOG_MAX_SIZE must look like 10m, 512k, or 1g." >&2
    exit 2
fi

apt_get_update_step 1

print_step 2 "Installing base dependencies"
sudo apt-get install -y ca-certificates curl gnupg python3

print_step 3 "Removing conflicting distribution packages"
remove_conflicting_packages

print_step 4 "Adding the Docker CE APT repository"
install_docker_key
write_docker_sources
# 刚添加了新源，即使 setup.sh 已统一更新过索引，也需要重新刷新
sudo apt-get update

print_step 5 "Installing Docker Engine, Buildx, and Compose"
docker_packages_before="$(docker_package_state)"
sudo apt-get install -y "${DOCKER_PKGS[@]}"
# enable --now 不会重启已在运行的单元，升级或替换旧包后需显式重启
ensure_docker_running "$docker_packages_before"

print_step 6 "Configuring the Docker daemon"
configure_daemon

print_step 7 "Configuring docker group membership"
login_user="$(id -un)"
if [ "$DOCKER_ADD_USER" = "0" ]; then
    echo "  DOCKER_ADD_USER=0; skipping. Use sudo to run docker commands."
elif id -nG "$login_user" | tr ' ' '\n' | grep -Fqx docker; then
    echo "  $login_user is already in the docker group."
else
    sudo usermod -aG docker "$login_user"
    echo "  Added $login_user to the docker group (root-equivalent access)."
    echo "  Log out and back in, or run 'newgrp docker', for it to take effect."
fi

print_step 8 "Checking Docker"
# 先赋值再输出：printf 参数中的命令替换失败不会触发 set -e
server_version="$(sudo docker version --format '{{.Server.Version}}')"
buildx_version="$(docker buildx version)"
compose_version="$(docker compose version --short)"
service_state="$(systemctl is-active docker)"
storage_driver="$(sudo docker info --format '{{.Driver}}')"
printf '  %-16s %s\n' "Docker" "$server_version"
printf '  %-16s %s\n' "Buildx" "${buildx_version%%$'\n'*}"
printf '  %-16s %s\n' "Compose" "$compose_version"
printf '  %-16s %s\n' "Service" "$service_state"
printf '  %-16s %s\n' "Storage driver" "$storage_driver"

echo
echo "======================================"
echo " Installation complete"
echo "======================================"
echo "Docker Hub pulls do not use a mirror by default; set DOCKER_REGISTRY_MIRRORS if needed."
echo "Test with: docker run --rm hello-world"
