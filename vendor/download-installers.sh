#!/usr/bin/env bash

set -Eeuo pipefail

readonly VENDOR_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# Miniconda 按本机架构选择安装器；文件名与 install-python-tools.sh 保持一致。
case "$(uname -m)" in
    x86_64|amd64)  miniconda_arch=x86_64 ;;
    aarch64|arm64) miniconda_arch=aarch64 ;;
    *)             miniconda_arch="" ;;
esac
readonly MINICONDA_FILE="Miniconda3-latest-Linux-${miniconda_arch:-unsupported}.sh"
readonly RUSTUP_URL="${RUSTUP_URL:-https://sh.rustup.rs}"
readonly MINICONDA_URL="${MINICONDA_URL:-https://repo.anaconda.com/miniconda/$MINICONDA_FILE}"
readonly RUSTUP_INSTALLER="$VENDOR_DIR/rustup-init.sh"
readonly MINICONDA_INSTALLER="$VENDOR_DIR/$MINICONDA_FILE"

# 不传参数等价于 all
targets=()
for target in "${@:-all}"; do
    case "$target" in
        all) targets+=(rust miniconda) ;;
        *)   targets+=("$target") ;;
    esac
done

# 下载完成后再替换目标文件；在子 shell 中运行，失败时由 EXIT trap 清理临时文件。
download_file() (
    url="$1"
    destination="$2"

    tmp="$(mktemp "${destination}.tmp.XXXXXX")"
    trap 'rm -f -- "$tmp"' EXIT
    curl -fL --retry 3 --retry-delay 2 --connect-timeout 20 -o "$tmp" "$url"
    chmod 755 "$tmp"
    mv -f "$tmp" "$destination"
)

if ! command -v curl >/dev/null 2>&1; then
    echo "curl was not found. Install curl first." >&2
    exit 1
fi

for target in "${targets[@]}"; do
    case "$target" in
        rust)
            echo "Downloading Rust installer:"
            echo "  $RUSTUP_URL"
            download_file "$RUSTUP_URL" "$RUSTUP_INSTALLER"
            ;;
        miniconda)
            if [ -z "$miniconda_arch" ]; then
                echo "Miniconda installer is not available for architecture: $(uname -m)" >&2
                exit 1
            fi
            echo "Downloading Miniconda installer:"
            echo "  $MINICONDA_URL"
            download_file "$MINICONDA_URL" "$MINICONDA_INSTALLER"
            ;;
        *)
            echo "Unknown installer target: $target" >&2
            echo "Usage: ./vendor/download-installers.sh [rust|miniconda|all]..." >&2
            exit 2
            ;;
    esac
done

echo
echo "Downloaded installers:"
for target in "${targets[@]}"; do
    case "$target" in
        rust)      printf '  %s\n' "$RUSTUP_INSTALLER" ;;
        miniconda) printf '  %s\n' "$MINICONDA_INSTALLER" ;;
    esac
done
