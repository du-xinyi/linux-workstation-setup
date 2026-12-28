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


# 这里只维护安装器支持的键、环境变量和取值约束。默认值统一来自 config/codex/config.toml。
_MAX_INTEGER = 2**63 - 1
_REASONING = ("low", "medium", "high", "xhigh", "max", "ultra", "persistent")
_THREADS = "max_concurrent_threads_per_session"
_OPTIONS = {
    "": {
        "model": ("CODEX_MODEL", str),
        "model_reasoning_effort": ("CODEX_REASONING", _REASONING),
        "model_context_window": ("CODEX_CONTEXT_WINDOW", int),
        "model_auto_compact_token_limit": ("CODEX_AUTO_COMPACT_TOKEN_LIMIT", int),
        "service_tier": ("CODEX_SERVICE_TIER", ("default", "priority", "flex", "fast")),
        "approval_policy": ("CODEX_APPROVAL", ("on-request", "never")),
        "sandbox_mode": ("CODEX_SANDBOX", ("read-only", "workspace-write", "danger-full-access")),
    },
    "sandbox_workspace_write": {
        "network_access": ("CODEX_NETWORK", bool),
    },
    "features": {
        "memories": ("CODEX_MEMORIES", bool),
    },
    "agents": {
        "enabled": ("CODEX_AGENTS_ENABLED", bool),
        _THREADS: ("CODEX_AGENTS_MAX_THREADS", int),
        "default_subagent_model": ("CODEX_SUBAGENT_MODEL", str),
        "default_subagent_reasoning_effort": ("CODEX_SUBAGENT_REASONING", _REASONING),
        "interrupt_message": ("CODEX_AGENTS_INTERRUPT_MESSAGE", bool),
    },
    "memories": {
        "extract_model": ("CODEX_EXTRACT_MODEL", str),
        "consolidation_model": ("CODEX_CONSOLIDATION_MODEL", str),
    },
}


def _value(name: str, value: object, kind: type | tuple[str, ...], *, env: bool = False) -> object:
    """模板使用 TOML 原生类型，只有环境变量需要从文本转换。"""
    if isinstance(kind, tuple):
        if value not in kind:
            raise ValueError(f"Invalid {name} (expected one of: {', '.join(kind)})")
    elif kind is bool:
        if env:
            if value not in ("enabled", "disabled"):
                raise ValueError(f"Invalid {name} (expected enabled or disabled)")
            return value == "enabled"
        if not isinstance(value, bool):
            raise ValueError(f"Invalid {name} (expected true or false)")
    elif kind is int:
        if env and isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,18}", value):
            value = int(value)
        if type(value) is not int or not 1 <= value <= _MAX_INTEGER:
            raise ValueError(f"Invalid {name} (expected an integer in 1..{_MAX_INTEGER})")
    elif not isinstance(value, str) or not value.strip() or re.search(r'["\\\r\n]', value):
        raise ValueError(
            f"Invalid {name} (expected a model name without quotes, backslashes or newlines)"
        )
    return value


def _load_template(path: Path) -> tuple[str, dict]:
    """检查整份模板，避免拼错键名或类型后安装器仍然报告成功。"""
    try:
        text = path.read_bytes().decode("utf-8")
        defaults = tomllib.loads(text)
        for key, value in defaults.items():
            if key in _OPTIONS[""]:
                _value(key, value, _OPTIONS[""][key][1])
            elif key and key in _OPTIONS and isinstance(value, dict):
                for field, item in value.items():
                    if field not in _OPTIONS[key]:
                        raise ValueError(f"Unknown option: {key}.{field}")
                    _value(f"{key}.{field}", item, _OPTIONS[key][field][1])
            else:
                raise ValueError(f"Unknown option or invalid table: {key}")
    except ValueError as error:
        raise ValueError(f"Invalid Codex template {path}: {error}") from error
    return text, defaults


def _merge(config: dict, defaults: dict) -> dict[str, dict]:
    """按非空环境变量、已有值、模板的优先级合并，记录需要改写的键。"""
    changes: dict[str, dict] = {}

    def table(section: str) -> dict:
        target = config.setdefault(section, {}) if section else config
        if not isinstance(target, dict):
            raise ValueError(f"Expected a TOML table for [{section}]")
        return target

    # 旧键只在没有正式键或显式覆盖时提供值。无法安全迁移时保留原文件。
    def migrate(section: str, key: str, dest: str, new_key: str, name: str) -> None:
        if section and section not in config:
            return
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
        elif type(value) is not int or not 1 <= value <= _MAX_INTEGER:
            raise ValueError("Invalid legacy agents.max_threads")
        table(dest)[new_key] = value
        changes.setdefault(dest, {})[new_key] = value

    migrate("", "network_access", "sandbox_workspace_write", "network_access", "CODEX_NETWORK")
    migrate("agents", "max_threads", "agents", _THREADS, "CODEX_AGENTS_MAX_THREADS")
    # 旧模板显式开启的 V1 回退已是默认行为。保留 false，避免重新启用用户关闭的回退。
    if "features" in config and table("features").get("multi_agent") is True:
        del config["features"]["multi_agent"]
        changes.setdefault("features", {})["multi_agent"] = None

    for section, options in _OPTIONS.items():
        fallback = defaults.get(section, {}) if section else defaults
        for key, (name, kind) in options.items():
            raw = os.environ.get(name)
            if raw:
                value = _value(name, raw, kind, env=True)
            elif key in fallback and key not in table(section):
                value = fallback[key]
            else:
                continue
            target = table(section)
            if type(target.get(key)) is not type(value) or target.get(key) != value:
                target[key] = value
                changes.setdefault(section, {})[key] = value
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


def _toml(value: object) -> str:
    """输出标量、数组或行内表。标量和字符串数组的 JSON 写法同样是合法的 TOML。"""
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{key} = {_toml(item)}" for key, item in value.items()) + " }"
    return json.dumps(value, ensure_ascii=False)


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
                f"{key} = {_toml(value)}"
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


def _replace_file(path: Path, original: bytes | None, updated: str) -> None:
    """同一文件系统内先完成写入和备份，再原子替换。original 为 None 表示新建，失败时临时目录自动清理。"""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    mode = 0o600 if original is None else stat.S_IMODE(path.stat().st_mode)
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=".codex-config-") as directory:
        staged = Path(directory) / path.name
        _write(staged, updated.encode("utf-8"), mode)
        if original is not None:
            saved = Path(directory) / "original"
            _write(saved, original, mode)
            print(f"Codex config backup -> {_backup(path, saved)}")
        staged.replace(path)


def _check_target(path: Path) -> None:
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"Codex config is not a regular file: {path}")


def _add_mcp_server(path: Path, name: str, url: str) -> None:
    """补充缺失的远程 MCP 服务。已有同名服务时保留用户的设置，不论其类型和参数。"""
    _check_target(path)
    original = path.read_bytes() if path.exists() else None
    text = (original or b"").decode("utf-8")
    config = tomllib.loads(text, parse_float=str)
    servers = config.setdefault("mcp_servers", {})
    if not isinstance(servers, dict):
        raise ValueError("Expected a TOML table for [mcp_servers]")
    if name in servers:
        print(f"Codex MCP server already configured: {name}")
        return
    servers[name] = {"url": url}
    updated = _render(text, {f"mcp_servers.{name}": {"url": url}})
    try:
        merged = tomllib.loads(updated, parse_float=str)
    except tomllib.TOMLDecodeError:
        # 行内表 mcp_servers = {...} 不能再追加子表，改为写入表内。
        updated = _render(text, {"mcp_servers": {name: {"url": url}}})
        merged = tomllib.loads(updated, parse_float=str)
    if merged != config:
        raise ValueError("TOML update did not match the expected configuration")
    _replace_file(path, original, updated)
    print(f"Codex MCP server added: {name} ({url})")


def _configure(path: Path, template: Path) -> None:
    _check_target(path)
    exists = path.exists()
    if exists and path.samefile(template):
        raise ValueError(f"Codex template and target must be different files: {path}")
    template_text, defaults = _load_template(template)
    original = path.read_bytes() if exists else b""
    # 初装连同模板的注释和排版一起保留。已有配置只在原文上改动相关键。
    original_text = original.decode("utf-8")
    text = original_text or template_text
    # 不改写浮点数，按原文比较，避免非受管键中的 nan 导致两次解析结果永不相等。
    config = tomllib.loads(text, parse_float=str)
    original_keys = set(config) if original else set()
    changes = _merge(config, defaults)
    if not changes and exists and text == original_text:
        print(f"Codex config already up to date: {path}")
        return

    added = [key for key in _OPTIONS[""] if key in config and key not in original_keys]
    summary = f"added top-level: {' '.join(added)}" if added else "base"
    written = changes if original else config
    sections = [key for key in _OPTIONS if key and key in written]
    if sections:
        summary += f"; {' and '.join(sections)} synchronized"
    updated = _render(text, changes) if changes else text
    if tomllib.loads(updated, parse_float=str) != config:
        raise ValueError("TOML update did not match the expected configuration")

    _replace_file(path, original if exists else None, updated)
    print(f"Codex config -> {path} ({summary})")


def main() -> None:
    """从 TOML 模板补齐用户配置，允许安装器通过环境变量覆盖指定项。"""
    directory = Path(__file__).resolve().parent
    template = directory / "config.toml"
    if directory.parts[-2:] == ("scripts", "helpers"):
        template = directory.parent.parent / "config/codex/config.toml"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", type=Path, default=template, help="指定其他 TOML 模板")
    parser.add_argument("--add-mcp", nargs=2, metavar=("NAME", "URL"),
                        help="只在目标文件中补充缺失的远程 MCP 服务，不合并模板")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check", action="store_true", help="只检查模板，不读写用户配置")
    action.add_argument("config", nargs="?", type=Path, help="目标 config.toml 文件路径")
    args = parser.parse_args()
    try:
        if args.check:
            _load_template(args.template)
            print(f"Codex template OK: {args.template}")
        elif args.add_mcp:
            _add_mcp_server(args.config, *args.add_mcp)
        else:
            _configure(args.config, args.template)
    except (OSError, ValueError) as error:
        operation = "check Codex template" if args.check else "update Codex config"
        sys.exit(f"Failed to {operation}: {error}")


if __name__ == "__main__":
    main()
