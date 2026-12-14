#!/usr/bin/python3
"""合并 Codex 的受管配置，保留自定义指令、注释和其他 TOML 表。"""

from __future__ import annotations

import argparse
import io
import itertools
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
from typing import Iterator

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib


def _merge(config: dict) -> dict[str, dict]:
    """按非空环境变量、已有值、初装默认值的优先级合并，记录需要改写的键。"""
    changes: dict[str, dict] = {}
    # Codex 读取 TOML 整数时使用有符号 64 位范围。
    max_integer = 2**63 - 1

    def table(section: str) -> dict:
        target = config.setdefault(section, {}) if section else config
        if not isinstance(target, dict):
            raise ValueError(f"Expected a TOML table for [{section}]")
        return target

    def option(
        section: str, key: str, name: str, default: object = None, choices: tuple = (),
    ) -> None:
        raw = os.environ.get(name)
        if not raw and (default is None or key in table(section)):
            return
        value = default
        if raw:
            if choices:
                if raw not in choices:
                    raise ValueError(f"Invalid {name} (expected one of: {', '.join(choices)})")
                value = raw
            elif isinstance(default, bool):
                if raw not in ("enabled", "disabled"):
                    raise ValueError(f"Invalid {name} (expected enabled or disabled)")
                value = raw == "enabled"
            elif isinstance(default, int):
                if not re.fullmatch(r"[1-9][0-9]{0,18}", raw) or int(raw) > max_integer:
                    raise ValueError(f"Invalid {name} (expected an integer in 1..{max_integer})")
                value = int(raw)
            else:
                if re.search(r'["\\\r\n]', raw):
                    raise ValueError(f"Invalid {name} (quotes, backslashes or newlines)")
                value = raw
        target = table(section)
        if type(target.get(key)) is not type(value) or target.get(key) != value:
            target[key] = value
            changes.setdefault(section, {})[key] = value

    # 旧键只在没有正式键或显式覆盖时提供值。无法安全迁移时保留原文件。
    def migrate(section: str, key: str, dest: str, new_key: str, name: str) -> None:
        source = table(section)
        if key not in source:
            return
        value = source.pop(key)
        changes.setdefault(section, {})[key] = None
        if new_key in table(dest) or os.environ.get(name):
            return
        if key == "network_access":
            if value in ("enabled", "disabled"):
                value = value == "enabled"
            if not isinstance(value, bool):
                raise ValueError("Invalid legacy network_access")
        elif type(value) is not int or not 1 <= value <= max_integer:
            raise ValueError("Invalid legacy agents.max_threads")
        table(dest)[new_key] = value
        changes.setdefault(dest, {})[new_key] = value

    reasoning = ("low", "medium", "high", "xhigh", "max", "ultra", "persistent")
    threads = "max_concurrent_threads_per_session"
    option("", "model", "CODEX_MODEL", "gpt-6.3-astra")
    option("", "model_reasoning_effort", "CODEX_REASONING", "high", reasoning)
    option("", "service_tier", "CODEX_SERVICE_TIER", "default",
           ("default", "priority", "flex", "fast"))
    option("", "approval_policy", "CODEX_APPROVAL", "never", ("on-request", "never"))
    option("", "sandbox_mode", "CODEX_SANDBOX", "danger-full-access",
           ("read-only", "workspace-write", "danger-full-access"))
    migrate("", "network_access", "sandbox_workspace_write", "network_access", "CODEX_NETWORK")
    option("sandbox_workspace_write", "network_access", "CODEX_NETWORK", True)
    option("features", "multi_agent", "CODEX_MULTI_AGENT", True)
    option("features", "memories", "CODEX_MEMORIES", True)
    option("agents", "enabled", "CODEX_AGENTS_ENABLED", True)
    migrate("agents", "max_threads", "agents", threads, "CODEX_AGENTS_MAX_THREADS")
    option("agents", threads, "CODEX_AGENTS_MAX_THREADS", 6)
    option("agents", "default_subagent_model", "CODEX_SUBAGENT_MODEL", "gpt-6.3-astra")
    option("agents", "default_subagent_reasoning_effort", "CODEX_SUBAGENT_REASONING",
           "medium", reasoning)
    option("agents", "interrupt_message", "CODEX_AGENTS_INTERRUPT_MESSAGE", True)
    option("memories", "extract_model", "CODEX_EXTRACT_MODEL")
    option("memories", "consolidation_model", "CODEX_CONSOLIDATION_MODEL")
    return changes


def _statements(text: str) -> Iterator[tuple[str, dict]]:
    """完整文件已通过校验。按可独立解析的语句分组，避免把多行值内部的文本当作键或表头。"""
    pending = ""
    for line in io.StringIO(text):
        pending += line
        # 多行值只能在闭合引号、数组或行内表后结束，避免逐行重解析长指令。
        if len(pending) > len(line) and not any(end in line for end in ('"""', "'''", "]", "}")):
            continue
        try:
            fields = tomllib.loads(pending)
        except tomllib.TOMLDecodeError:
            continue
        yield pending, fields
        pending = ""
    if pending:
        raise ValueError("Cannot safely split TOML statements")


def _replace(statement: str, value: object) -> str:
    """只替换受管标量的值，保留键的引号、缩进和行尾注释。"""
    end = statement.rstrip("\r\n")
    # 带引号的值本身可能含 #，只在其前面的语句完整时将 # 视为注释。
    for match in re.finditer("#", end):
        prefix = end[:match.start()]
        try:
            tomllib.loads(prefix)
        except tomllib.TOMLDecodeError:
            continue
        end = prefix
        break
    suffix = statement[len(end.rstrip()):]
    if value is None:
        return suffix.lstrip(" \t") if "#" in suffix else ""
    left, _, right = statement.partition("=")
    spaces = right[:len(right) - len(right.lstrip(" \t"))]
    return left + "=" + spaces + json.dumps(value, ensure_ascii=False) + suffix


def _inline(statement: str, changes: dict) -> str:
    """行内表不能另起同名表。只在完整键值对之后切分，跳过嵌套值内的逗号和花括号。"""
    start = statement.index("{") + 1
    prefix = statement[:start]
    entries = []
    for marker in re.finditer(r"[,}]", statement):
        entry = statement[start:marker.start()].strip()
        try:
            fields = tomllib.loads(entry)
        except tomllib.TOMLDecodeError:
            continue
        if fields:
            key = next(iter(fields))
            if key in changes:
                entry = _replace(entry, changes.pop(key))
            if entry:
                entries.append(entry)
        if marker.group() == "}":
            entries.extend(
                f"{key} = {json.dumps(value, ensure_ascii=False)}"
                for key, value in changes.items() if value is not None
            )
            return prefix + " " + ", ".join(entries) + " " + statement[marker.start():]
        start = marker.end()
    raise ValueError("Cannot safely update inline TOML table")


def _render(text: str, changes: dict[str, dict]) -> str:
    """按原有表的位置补键，新增表追加到末尾。"""
    newline = "\r\n" if "\r\n" in text else "\n"
    output: list[str] = []
    dotted: dict[str, dict] = {}
    section: str | None = ""

    def append_keys(name: str | None, header: bool = False) -> None:
        if name is None:
            return
        pending = changes.pop(name, {})
        if name == "":
            for group, fields in dotted.items():
                pending.update({f"{group}.{key}": value for key, value in fields.items()})
        if not pending:
            return
        if output and not output[-1].endswith("\n"):
            output.append(newline)
        if header:
            if output and output[-1].strip():
                output.append(newline)
            output.append(f"[{name}]" + newline)
        for key, value in pending.items():
            if value is not None:
                output.append(f"{key} = {json.dumps(value, ensure_ascii=False)}" + newline)

    for statement, fields in _statements(text):
        if statement.lstrip().startswith("["):
            append_keys(section)
            name = next(iter(fields))
            # 仅管理单层表，忽略 [agents.review] 和数组表等独立作用域。
            section = name if name and fields[name] == {} else None
        elif fields and section is not None:
            key = next(iter(fields))
            group = key and (key in changes or key in dotted)
            if section == "" and group and isinstance(fields[key], dict):
                if "." in statement.partition("=")[0]:
                    if key not in dotted:
                        dotted[key] = changes.pop(key)
                    field = next(iter(fields[key]))
                    if field in dotted[key]:
                        statement = _replace(statement, dotted[key].pop(field))
                else:
                    statement = _inline(statement, changes.pop(key))
            elif key in changes.get(section, {}):
                statement = _replace(statement, changes[section].pop(key))
        if statement:
            output.append(statement)
    append_keys(section)
    for name in list(changes):
        append_keys(name, header=True)
    return "".join(output)


def _write(path: Path, content: bytes, mode: int) -> None:
    with path.open("wb") as stream:
        stream.write(content)
        stream.flush()
        os.fchmod(stream.fileno(), mode)
        os.fsync(stream.fileno())


def _backup(path: Path, saved: Path) -> Path:
    """原子创建独立备份，不覆盖以前的备份或符号链接。"""
    for index in itertools.count():
        backup = path.with_name(path.name + (f".bak.{index}" if index else ".bak"))
        try:
            os.link(saved, backup)
            return backup
        except FileExistsError:
            if backup.is_symlink() or not backup.is_file():
                raise ValueError(f"Codex backup is not a regular file: {backup}")


def _configure(path: Path) -> None:
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"Codex config is not a regular file: {path}")
    exists = path.exists()
    original = path.read_bytes() if exists else b""
    text = original.decode("utf-8")
    # 不改写浮点数，按原文比较，避免非受管键中的 nan 导致两次解析结果永不相等。
    config = tomllib.loads(text, parse_float=str)
    original_keys = set(config)
    changes = _merge(config)
    if not changes:
        print(f"Codex config already up to date: {path}")
        return

    added = [key for key in changes.get("", {}) if key not in original_keys]
    summary = f"added top-level: {' '.join(added)};" if added else "base,"
    synced = "features, agents and memories" if "memories" in changes else "features and agents"
    updated = _render(text, changes)
    if tomllib.loads(updated, parse_float=str) != config:
        raise ValueError("TOML update did not match the expected configuration")

    # 同一文件系统内先完成写入和备份，再原子替换。失败时临时目录自动清理。
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    mode = stat.S_IMODE(path.stat().st_mode) if exists else 0o600
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=".codex-config-") as directory:
        staged = Path(directory) / path.name
        _write(staged, updated.encode("utf-8"), mode)
        if exists:
            saved = Path(directory) / "original"
            _write(saved, original, mode)
            backup = _backup(path, saved)
            print(f"Codex config backup -> {backup}")
        staged.replace(path)
    print(f"Codex config -> {path} ({summary} {synced} synchronized)")


def main() -> None:
    """校验目标路径参数，按安装器的环境变量合并配置。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, help="Codex config.toml 文件路径")
    args = parser.parse_args()
    try:
        _configure(args.config)
    except (OSError, ValueError) as error:
        sys.exit(f"Failed to update Codex config: {error}")


if __name__ == "__main__":
    main()
