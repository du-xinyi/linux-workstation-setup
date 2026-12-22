#!/usr/bin/env bash

# 用户配置文件的备份与替换

# 复制为 <路径>.bak，已存在时依次使用 .bak.1、.bak.2，不覆盖以前的备份。
backup_file() {
    local path="$1"
    local backup="$path.bak"
    local index=0

    while [ -e "$backup" ] || [ -L "$backup" ]; do
        index=$((index + 1))
        backup="$path.bak.$index"
    done
    cp -p -- "$path" "$backup"
    printf 'Backup: %s -> %s\n' "$path" "$backup"
}

# 用标准输入的内容替换参数指定的配置文件。
# 现有文件以相同内容开头时不改动，保留其他组件或用户在后面追加的设置；否则先备份再替换。
write_generated_config() (
    target="$1"
    tmp="$(mktemp "$target.tmp.XXXXXX")"
    trap 'rm -f -- "$tmp"' EXIT
    cat > "$tmp"

    if [ -f "$target" ] && cmp -s -n "$(stat -c %s "$tmp")" "$tmp" "$target"; then
        echo "Already up to date: $target"
        exit
    fi
    if [ -e "$target" ]; then
        backup_file "$target"
    fi
    chmod 644 "$tmp"
    mv -f -- "$tmp" "$target"
)
