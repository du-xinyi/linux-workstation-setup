#!/usr/bin/env bash

# 安装 AI 工具、CC Switch，并配置 MCP、Codex 和全局协作规范；需要预先安装 Node.js/npm。

set -Eeuo pipefail

trap 'echo "Error: command failed at line ${LINENO}." >&2' ERR

# 独立运行时，安装脚本、配置工具和 TOML 模板放在同一目录。
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ -f "$SCRIPT_DIR/../../scripts/lib/common.sh" ]]; then
    ROOT_DIR="$(cd -- "$SCRIPT_DIR/../.." && pwd)"
    CODEX_CONFIG_HELPER="$ROOT_DIR/scripts/helpers/configure_codex.py"
    CODEX_CONFIG_TEMPLATE="$ROOT_DIR/config/codex/config.toml"
    # shellcheck disable=SC1091
    . "$ROOT_DIR/scripts/lib/common.sh"
else
    ROOT_DIR=""
    CODEX_CONFIG_HELPER="$SCRIPT_DIR/configure_codex.py"
    CODEX_CONFIG_TEMPLATE="$SCRIPT_DIR/config.toml"
    require_non_root() {
        if (( EUID == 0 )); then
            echo "Please run as a normal user, not root: $1" >&2
            return 1
        fi
    }
    require_debian_like() {
        if ! command -v apt-get >/dev/null 2>&1 || ! command -v dpkg >/dev/null 2>&1; then
            echo "This installer requires Ubuntu/Debian with APT and dpkg." >&2
            return 1
        fi
    }
    require_sudo() {
        if ! command -v sudo >/dev/null 2>&1; then
            echo "${1:-sudo was not found.}" >&2
            return 1
        fi
    }
    # 与 scripts/lib/shell.sh 一致：优先读取账户数据库中的登录 Shell
    select_shell_rc() {
        local shell_path
        shell_path="$(getent passwd "$(id -un)" 2>/dev/null | cut -d: -f7)" || shell_path=""
        case "${shell_path:-${SHELL:-}}" in
            */zsh)  printf '%s\n' "$HOME/.zshrc" ;;
            */bash) printf '%s\n' "$HOME/.bashrc" ;;
            *)      printf '%s\n' "$HOME/.profile" ;;
        esac
    }
    print_step() { printf '\n[%s/%s] %s\n' "$1" "$SETUP_STEP_TOTAL" "$2"; }
    apt_get_update_step() {
        print_step "$1" "Updating APT package index"
        sudo apt-get update
    }
fi
readonly ROOT_DIR CODEX_CONFIG_HELPER CODEX_CONFIG_TEMPLATE
readonly SETUP_STEP_TOTAL=9

# MCP 服务器
# 无需鉴权的 MCP 端点
readonly MCP_CONTEXT7_URL="https://mcp.context7.com/mcp"
readonly MCP_PLAYWRIGHT_SPEC="@playwright/mcp@latest"
readonly OPENCODE_BIN="${OPENCODE_BIN:-$HOME/.opencode/bin/opencode}"

# 使用官方原生安装器，并让后续终端能找到用户目录中的命令。
install_claude_code() {
    local shell_rc
    local path_line='export PATH="$HOME/.local/bin:$PATH"'

    curl -fsSL https://claude.ai/install.sh | bash

    shell_rc="$(select_shell_rc)"
    touch "$shell_rc"
    if ! grep -Fqx "$path_line" "$shell_rc"; then
        printf '\n# Claude Code\n%s\n' "$path_line" >> "$shell_rc"
    fi
    export PATH="$HOME/.local/bin:$PATH"
}

# 官方脚本按 $SHELL 选择配置文件，而 setup.sh all 刚切换登录 Shell 时该变量仍是旧值，
# 因此禁用其 PATH 修改，由这里写入登录 Shell 的配置。
install_opencode() {
    local shell_rc

    curl -fsSL https://opencode.ai/v2/install | bash -s -- --no-modify-path

    shell_rc="$(select_shell_rc)"
    touch "$shell_rc"
    # 官方脚本写入的是展开后的绝对路径，只匹配目录名以识别已有配置
    if ! grep -Fq '/.opencode/bin' "$shell_rc"; then
        printf '\n# OpenCode\nexport PATH="$HOME/.opencode/bin:$PATH"\n' >> "$shell_rc"
    fi
}

# 解析最新正式版后下载官方 DEB，由 APT 处理依赖；退出时清理临时文件。
install_cc_switch() (
    arch="$(dpkg --print-architecture)"
    case "$arch" in
        amd64) asset_arch=x86_64 ;;
        arm64) asset_arch=arm64 ;;
        *) echo "No CC Switch DEB configured for architecture: $arch" >&2; exit 1 ;;
    esac

    # 使用网页重定向获取 tag，无需 GitHub API 凭据或配额。
    release_base="https://github.com/farion1231/cc-switch/releases"
    release_url="$(curl -fLsS --retry 3 --connect-timeout 15 --max-time 120 \
        -o /dev/null -w '%{url_effective}' "$release_base/latest")"
    release_tag="${release_url##*/}"
    if [[ ! "$release_tag" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
        echo "Unable to resolve the latest CC Switch release: $release_url" >&2
        exit 1
    fi
    echo "Latest CC Switch release: $release_tag"

    tmpdir="$(mktemp -d /tmp/cc-switch.XXXXXX)"
    trap 'rm -rf -- "$tmpdir"' EXIT
    deb="$tmpdir/cc-switch.deb"
    url="$release_base/download/$release_tag/CC-Switch-${release_tag}-Linux-${asset_arch}.deb"
    curl -fL --retry 3 --connect-timeout 15 --max-time 600 -o "$deb" "$url"
    if [ "$(dpkg-deb -f "$deb" Package)" != "cc-switch" ] ||
       [ "$(dpkg-deb -f "$deb" Architecture)" != "$arch" ]; then
        echo "Downloaded CC Switch package has an unexpected name or architecture." >&2
        exit 1
    fi
    # APT 的 _apt 用户需要读取临时目录内的安装包。
    chmod 755 "$tmpdir"
    chmod 644 "$deb"
    sudo apt-get install -y "$deb"
)

# 输出 OpenCode 全局配置中的 MCP 服务名，每行一个。
# debug config 输出各配置文件组成的数组；在 $HOME 下执行，避免包含当前目录的项目级配置。
# 格式不符时报错，不当作“未配置”处理：mcp add 会覆盖已有的同名服务。
list_opencode_mcp() {
    (cd -- "$HOME" && "$OPENCODE_BIN" debug config) |
        jq -r 'if type == "array" then .[] | .info.mcp.servers? // {} | keys[]
               else error("unexpected output from opencode debug config") end'
}

# 仅在全局配置中注册尚不存在的 MCP 服务。
configure_opencode_mcp() {
    local configured

    if ! configured="$(list_opencode_mcp)"; then
        echo "Failed to read the OpenCode configuration." >&2
        return 1
    fi

    if grep -Fxq context7 <<<"$configured"; then
        echo "OpenCode MCP server already configured: context7"
    else
        "$OPENCODE_BIN" mcp add context7 --global --url "$MCP_CONTEXT7_URL"
    fi

    if grep -Fxq playwright <<<"$configured"; then
        echo "OpenCode MCP server already configured: playwright"
    else
        "$OPENCODE_BIN" mcp add playwright --global -- npx -y "$MCP_PLAYWRIGHT_SPEC"
    fi
}

# 使用隔离模式的系统 Python，避免受 Conda 和用户安装包影响。
configure_codex_base() {
    /usr/bin/python3 -I "$CODEX_CONFIG_HELPER" --template "$CODEX_CONFIG_TEMPLATE" \
        -- "${CODEX_HOME:-$HOME/.codex}/config.toml"
}

# 仅注册尚不存在的 MCP 服务。Context7 可匿名使用，但 codex mcp add 写入后会打开浏览器
# 等待 OAuth 登录，无人操作时约 5 分钟后失败，因此直接补充配置。
configure_codex_mcp() {
    /usr/bin/python3 -I "$CODEX_CONFIG_HELPER" --add-mcp context7 "$MCP_CONTEXT7_URL" \
        -- "${CODEX_HOME:-$HOME/.codex}/config.toml"
    # 服务器尚未注册时 codex mcp get 会返回非零状态
    codex mcp get playwright >/dev/null 2>&1 \
        || codex mcp add playwright -- npx -y "$MCP_PLAYWRIGHT_SPEC"
}

# 从仓库模板安装全局协作规范；默认遵循 CODEX_HOME，并保留已有文件。
install_codex_agent_instructions() {
    local source="$ROOT_DIR/config/codex/AGENTS.md"
    local target="${1:-${CODEX_HOME:-$HOME/.codex}/AGENTS.md}"

    if [ ! -f "$source" ]; then
        echo "Repository AGENTS.md template not found; skipping: $source" >&2
        return 0
    fi

    if [ -e "$target" ] || [ -L "$target" ]; then
        if cmp -s -- "$source" "$target"; then
            echo "Codex instructions already up to date: $target"
        else
            echo "Codex instructions differ from the repository template; keeping existing: $target"
            printf 'Compare with: diff -u -- %q %q\n' "$target" "$source"
        fi
    else
        mkdir -p "$(dirname "$target")"
        cp -- "$source" "$target"
        echo "Codex instructions installed: $target"
    fi
}

if [[ "${BASH_SOURCE[0]}" != "$0" ]]; then
    return 0
fi

for file in "$CODEX_CONFIG_HELPER" "$CODEX_CONFIG_TEMPLATE"; do
    if [[ ! -f "$file" || ! -r "$file" ]]; then
        echo "Cannot read required Codex file: $file" >&2
        echo "Use the full repository or place configure_codex.py and config.toml next to install-ai-tools.sh." >&2
        exit 1
    fi
done

echo "======================================"
echo " Ubuntu/Debian AI Tools Installer (Codex / Claude Code / OpenCode / ast-grep / CC Switch)"
echo "======================================"

require_non_root "./setup.sh ai-tools"
require_debian_like
require_sudo "sudo was not found. Install it and grant sudo access to the current user."

# Codex 与 ast-grep 通过 npm 全局安装，依赖已配置好的 npm 前缀
if ! command -v npm >/dev/null 2>&1; then
    echo "npm was not found. Run './setup.sh npm' first." >&2
    exit 1
fi
if ! command -v npx >/dev/null 2>&1; then
    echo "npx was not found. Check your Node.js/npm installation." >&2
    exit 1
fi
NPM_PREFIX_BIN="$(npm config get prefix)/bin"
export PATH="$NPM_PREFIX_BIN:$PATH"

apt_get_update_step 1

print_step 2 "Installing base dependencies"
sudo apt-get install -y \
    ca-certificates \
    curl \
    jq \
    python3
# 较旧的系统 Python 尚未内置 tomllib。
python_version="$(/usr/bin/python3 -I --version)"
if dpkg --compare-versions "${python_version#Python }" lt 3.11; then
    sudo apt-get install -y python3-tomli
fi

print_step 3 "Installing Codex and ast-grep"
npm install -g --allow-scripts=@ast-grep/cli \
    @openai/codex@latest \
    @ast-grep/cli@latest

# @ast-grep/cli 另提供已弃用的 sg 别名，会遮蔽系统的 /usr/bin/sg（切换用户组）；
# 仅删除指向 @ast-grep/cli 的链接，每次 npm 重新安装后都需要再次清理。
ast_grep_sg="$NPM_PREFIX_BIN/sg"
if [ -L "$ast_grep_sg" ] && [[ "$(readlink "$ast_grep_sg")" == *"/@ast-grep/cli/"* ]]; then
    rm -f -- "$ast_grep_sg"
    echo "Removed the ast-grep 'sg' alias; use 'ast-grep' instead."
fi
hash -r

print_step 4 "Installing Claude Code"
install_claude_code

print_step 5 "Installing OpenCode"
install_opencode

# 注册 MCP 也会写 config.toml，先合并基础配置并备份原文件。
print_step 6 "Configuring Codex"
configure_codex_base
install_codex_agent_instructions

# Context7 与 Playwright 均无需凭据
print_step 7 "Installing MCP servers: Context7 / Playwright"
configure_opencode_mcp
configure_codex_mcp

print_step 8 "Installing the latest CC Switch release"
install_cc_switch

print_step 9 "Checking the environment"
printf 'Codex:      '; codex --version || true
printf 'Claude Code: '; "$HOME/.local/bin/claude" --version
printf 'OpenCode:   '; "$OPENCODE_BIN" --version || true
printf 'ast-grep:   '; ast-grep --version || true
printf 'CC Switch:  '; dpkg-query -W -f='${Version}\n' cc-switch

echo
echo "======================================"
echo "Installation complete"
echo "======================================"
echo "Open a new terminal and run 'claude' to sign in and get started."
echo "Launch CC Switch from the application menu or run 'cc-switch' in a desktop session."
