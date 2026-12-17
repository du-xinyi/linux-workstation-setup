#!/usr/bin/env bash

# 通过 npm 全局安装设计用色彩库（Radix Colors、Leonardo、Color.js）；需要预先安装 Node.js/npm。
# 这些库没有命令行入口，全局安装便于查阅和本地引用，项目中使用仍需单独加入依赖。

set -Eeuo pipefail

trap 'echo "Error: command failed at line ${LINENO}." >&2' ERR

readonly ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck disable=SC1091
. "$ROOT_DIR/scripts/lib/common.sh"

readonly SETUP_STEP_TOTAL=2

# 均为纯 JS/CSS 包，不需要放行生命周期脚本
readonly DESIGN_LIB_PACKAGES=(
    @radix-ui/colors
    @adobe/leonardo-contrast-colors
    colorjs.io
)

if [ "$#" -gt 0 ]; then
    echo "Usage: ./setup.sh design-libs" >&2
    exit 2
fi
require_non_root "./setup.sh design-libs"

if ! command -v npm >/dev/null 2>&1; then
    echo "npm was not found. Run './setup.sh npm' first." >&2
    exit 1
fi

print_step 1 "Installing design color libraries"
npm install -g "${DESIGN_LIB_PACKAGES[@]}"

print_step 2 "Checking design color libraries"
npm_root="$(npm root -g)"
for pkg in "${DESIGN_LIB_PACKAGES[@]}"; do
    printf '%-32s ' "$pkg"
    node -p "require(process.argv[1]).version" "$npm_root/$pkg/package.json"
done

echo
echo "Libraries installed under: $npm_root"
echo "Add them to a project with: npm install <package>"
