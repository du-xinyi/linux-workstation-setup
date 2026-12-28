"""验证 Codex 配置的合并、写入和失败保护，运行需要 Python 3.11+。"""

import os
from pathlib import Path
import subprocess
import tempfile
import tomllib
import unittest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
INSTALLER = SCRIPTS / "installers/install-ai-tools.sh"
HELPER = SCRIPTS / "helpers/configure_codex.py"
TEMPLATE = SCRIPTS.parent / "config/codex/config.toml"
CONFIG_ENV = {
    "CODEX_MODEL": "regression-main",
    "CODEX_REASONING": "high",
    "CODEX_CONTEXT_WINDOW": "320000",
    "CODEX_AUTO_COMPACT_TOKEN_LIMIT": "280000",
    "CODEX_SERVICE_TIER": "default",
    "CODEX_APPROVAL": "on-request",
    "CODEX_SANDBOX": "workspace-write",
    "CODEX_NETWORK": "enabled",
    "CODEX_MEMORIES": "enabled",
    "CODEX_AGENTS_ENABLED": "enabled",
    "CODEX_AGENTS_MAX_THREADS": "4",
    "CODEX_SUBAGENT_MODEL": "regression-subagent",
    "CODEX_SUBAGENT_REASONING": "medium",
    "CODEX_AGENTS_INTERRUPT_MESSAGE": "enabled",
    "CODEX_EXTRACT_MODEL": "regression-extract",
    "CODEX_CONSOLIDATION_MODEL": "regression-consolidation",
}


class CodexConfigTest(unittest.TestCase):
    def _configure(
        self, directory: str, *, installer: Path = INSTALLER, setup: str = "", **overrides: str,
    ) -> subprocess.CompletedProcess[str]:
        """只传入测试指定的环境变量，隔离宿主的 Codex 配置。"""
        env = {
            "PATH": os.defpath,
            "HOME": directory,
            "CODEX_HOME": directory,
            "TMPDIR": directory,
            **overrides,
        }
        runner = 'source "$1"\n' + setup + "\nconfigure_codex_base"
        return subprocess.run(
            ["bash", "-c", runner, "test", str(installer)],
            cwd=directory, env=env, capture_output=True, text=True,
        )

    def _check_config(self, original: str) -> None:
        tomllib.loads(original)
        with tempfile.TemporaryDirectory(prefix="ai-tools-config-test-") as directory:
            config = Path(directory) / "config.toml"
            config.write_text(original, encoding="utf-8")
            first = self._configure(directory, **CONFIG_ENV)
            self.assertEqual(first.returncode, 0, first.stderr)
            updated = config.read_text(encoding="utf-8")
            data = tomllib.loads(updated)
            self.assertEqual(data["model"], "regression-main")
            self.assertEqual(data["model_reasoning_effort"], "high")
            self.assertEqual(data["model_context_window"], 320000)
            self.assertEqual(data["model_auto_compact_token_limit"], 280000)
            self.assertEqual(data["service_tier"], "default")
            self.assertEqual(data["approval_policy"], "on-request")
            self.assertEqual(data["sandbox_mode"], "workspace-write")
            self.assertNotIn("network_access", data)
            self.assertIs(data["sandbox_workspace_write"]["network_access"], True)
            self.assertNotIn("multi_agent", data["features"])
            self.assertIs(data["features"]["memories"], True)
            agents = data["agents"]
            self.assertIs(agents["enabled"], True)
            self.assertEqual(agents["max_concurrent_threads_per_session"], 4)
            self.assertNotIn("max_threads", agents)
            self.assertEqual(agents["default_subagent_model"], "regression-subagent")
            self.assertEqual(agents["default_subagent_reasoning_effort"], "medium")
            self.assertIs(agents["interrupt_message"], True)
            self.assertEqual(data["memories"]["extract_model"], "regression-extract")
            self.assertEqual(data["memories"]["consolidation_model"], "regression-consolidation")
            if original:
                self.assertNotIn("added top-level", first.stdout)
                self.assertEqual(data["custom"], "keep-root")
                self.assertEqual(agents["review"], {"description": "keep-role"})
                self.assertEqual(data["memories"]["max_rollout_age_days"], 15)
                self.assertEqual(data["mcp_servers"]["example"]["url"], "https://example.com/mcp")
                self.assertIn("# keep-comment\n", updated)
            backup = config.with_suffix(".toml.bak")
            self.assertEqual(backup.read_text(encoding="utf-8"), original)
            before = (config.stat().st_ino, backup.stat().st_ino)
            second = self._configure(directory, **CONFIG_ENV)
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertEqual(config.read_text(encoding="utf-8"), updated)
            self.assertEqual(backup.read_text(encoding="utf-8"), original)
            self.assertEqual((config.stat().st_ino, backup.stat().st_ino), before)

    def _run(self, original: str, **overrides: str) -> tuple[subprocess.CompletedProcess[str], str]:
        """用独立测试数据验证合并规则，不依赖用户在仓库模板中选择的默认值。"""
        template = 'model = "fixture"\n[features]\nmemories = true\n[agents]\nenabled = true\n'
        with tempfile.TemporaryDirectory(prefix="ai-tools-config-test-") as directory:
            installer = self._standalone(directory, template)
            config = Path(directory) / "config.toml"
            config.write_text(original, encoding="utf-8")
            result = self._configure(directory, installer=installer, **overrides)
            return result, config.read_text(encoding="utf-8")

    def test_empty_config(self) -> None:
        """空配置仍能生成有效且可重复更新的 TOML。"""
        self._check_config("")

    def _standalone(self, directory: str, template: str) -> Path:
        """构造脱离仓库的三文件安装目录。"""
        scripts = Path(directory) / "AI tools"
        scripts.mkdir()
        for source in (INSTALLER, HELPER):
            (scripts / source.name).write_bytes(source.read_bytes())
        (scripts / TEMPLATE.name).write_text(template, encoding="utf-8")
        return scripts / INSTALLER.name

    def test_standalone_installer(self) -> None:
        """从安装器所在目录读取自定义模板，初装保留注释，环境变量可单独覆盖。"""
        template = """# my settings
model = "personal" # keep
model_reasoning_effort = "persistent"
[features]
memories = false
[agents]
max_concurrent_threads_per_session = 3
[memories]
extract_model = "custom-extract"
"""
        with tempfile.TemporaryDirectory() as directory:
            installer = self._standalone(directory, template)
            result = self._configure(
                directory, installer=installer, CODEX_HOME="-custom home", CODEX_MODEL="standalone",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            config = Path(directory) / "-custom home/config.toml"
            self.assertEqual(config.read_text(), template.replace('"personal"', '"standalone"'))
            self.assertEqual(installer.with_name(TEMPLATE.name).read_text(), template)

    def test_template_fills_gaps_on_reinstall(self) -> None:
        """新模板只补缺失值。已有值、旧键和显式覆盖分别走对应的优先级。"""
        template = """model = "template-model"
model_context_window = 400000
model_auto_compact_token_limit = 360000
service_tier = "flex"
[features]
memories = false
[agents]
enabled = false
max_concurrent_threads_per_session = 5
default_subagent_model = "template-subagent"
"""
        original = """model = "local-model" # personal
model_auto_compact_token_limit = 200000
[features]
memories = true
[agents]
max_threads = 2
[projects.example]
trust_level = "trusted"
"""
        with tempfile.TemporaryDirectory() as directory:
            installer = self._standalone(directory, template)
            config = Path(directory) / "config.toml"
            config.write_text(original)
            result = self._configure(
                directory, installer=installer, CODEX_MODEL="", CODEX_SERVICE_TIER="priority",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            data = tomllib.loads(config.read_text())
            self.assertEqual(data["model"], "local-model")
            self.assertEqual(data["model_context_window"], 400000)
            self.assertEqual(data["model_auto_compact_token_limit"], 200000)
            self.assertEqual(data["service_tier"], "priority")
            self.assertEqual(data["features"], {"memories": True})
            self.assertIs(data["agents"]["enabled"], False)
            self.assertEqual(data["agents"]["max_concurrent_threads_per_session"], 2)
            self.assertEqual(data["agents"]["default_subagent_model"], "template-subagent")
            self.assertEqual(data["projects"], {"example": {"trust_level": "trusted"}})
            self.assertIn("# personal", config.read_text())
            self.assertEqual(config.with_suffix(".toml.bak").read_text(), original)
            before = config.stat().st_ino
            again = self._configure(directory, installer=installer)
            self.assertEqual(again.returncode, 0, again.stderr)
            self.assertEqual(config.stat().st_ino, before)

    def test_invalid_template_keeps_existing_file(self) -> None:
        """模板拼写、语法和类型错误都要指出来源，不能改写已有配置。"""
        for invalid in (
            'model = [', 'model = ""', 'model_reasoning_effort = "bogus"',
            'model_context_window = "872000"', 'model_auto_compact_token_limit = 0',
            'service_tier = "ultrafast"', 'features.memories = "false"',
            'agents.max_concurrent_threads_per_session = true',
            'agents.max_concurrent_threads_per_session = 0', 'agents.enabeld = true',
            'modle = "typo"', 'agents = false',
        ):
            with self.subTest(invalid=invalid), tempfile.TemporaryDirectory() as directory:
                installer = self._standalone(directory, invalid)
                config = Path(directory) / "config.toml"
                original = 'model = "local-model"\n'
                config.write_text(original)
                result = self._configure(directory, installer=installer, CODEX_MODEL="override")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(str(installer.with_name(TEMPLATE.name)), result.stderr)
                self.assertEqual(config.read_text(), original)
                self.assertFalse(config.with_suffix(".toml.bak").exists())

    def test_check_only(self) -> None:
        """单独检查模板不依赖用户配置，也不创建任何安装文件。"""
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "config.toml"
            config.write_text("invalid user config")
            template = Path(directory) / "custom.toml"
            template.write_text('agents.enabled = "yes"')
            for arguments, success in (([], True), (["--template", str(template)], False)):
                result = subprocess.run(
                    ["/usr/bin/python3", "-I", str(HELPER), "--check", *arguments],
                    cwd=directory, capture_output=True, text=True,
                    env={"HOME": directory, "CODEX_HOME": directory, "PATH": os.defpath},
                )
                self.assertEqual(result.returncode == 0, success, result.stderr)
                if success:
                    self.assertIn(str(TEMPLATE), result.stdout)
                else:
                    self.assertIn("agents.enabled", result.stderr)
            self.assertEqual(config.read_text(), "invalid user config")
            self.assertCountEqual(Path(directory).iterdir(), [config, template])

    def test_missing_file_stops_before_install(self) -> None:
        """缺少辅助程序或模板时，在调用安装命令之前给出缺失路径。"""
        for missing in (HELPER, TEMPLATE):
            with self.subTest(missing=missing.name), tempfile.TemporaryDirectory() as directory:
                installer = self._standalone(directory, TEMPLATE.read_text())
                path = installer.with_name(missing.name)
                path.unlink()
                # 即使预检失效，测试进程也找不到 sudo、APT 或 npm。
                commands = Path(directory) / "bin"
                commands.mkdir()
                (commands / "dirname").symlink_to("/usr/bin/dirname")
                result = subprocess.run(
                    ["/bin/bash", str(installer)], cwd=directory,
                    env={"PATH": str(commands), "HOME": directory},
                    capture_output=True, text=True,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(str(path), result.stderr)
                self.assertCountEqual(Path(directory).iterdir(), [installer.parent, commands])

    def test_first_install(self) -> None:
        """初装直接沿用仓库模板的排版与注释，新文件仅当前用户可读写。"""
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "config.toml"
            result = self._configure(directory)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(config.stat().st_mode & 0o777, 0o600)
            self.assertFalse(config.with_suffix(".toml.bak").exists())
            self.assertEqual(config.read_bytes(), TEMPLATE.read_bytes())

    def test_reinstall_preserves_existing_settings(self) -> None:
        """已有值（包括 false）优先于初装默认值，空环境变量不触发覆盖。"""
        original = """model = 'custom-main' # keep
model_reasoning_effort = "persistent"
service_tier = "priority"
approval_policy = "on-request"
sandbox_mode = "workspace-write"
[sandbox_workspace_write]
network_access = false
[features]
multi_agent = false
memories = false
[agents]
enabled = false
max_concurrent_threads_per_session = 2
default_subagent_model = "custom-subagent"
default_subagent_reasoning_effort = "low"
interrupt_message = false
"""
        result, updated = self._run(original, CODEX_MODEL="", CODEX_SANDBOX="")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(updated, original)

        result, updated = self._run(original, CODEX_SUBAGENT_MODEL="different")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(updated, original.replace('"custom-subagent"', '"different"'))

    def test_migrate_legacy_keys(self) -> None:
        """旧键保留原值，已有新键时以新键为准。"""
        for both in (False, True):
            with self.subTest(both=both):
                original = 'network_access = "disabled"\n[agents]\nmax_threads = 3\n'
                if both:
                    original += (
                        "max_concurrent_threads_per_session = 2\n"
                        "[sandbox_workspace_write]\nnetwork_access = true\n"
                    )
                result, updated = self._run(original)
                self.assertEqual(result.returncode, 0, result.stderr)
                data = tomllib.loads(updated)
                self.assertNotIn("network_access", data)
                self.assertIs(data["sandbox_workspace_write"]["network_access"], both)
                self.assertNotIn("max_threads", data["agents"])
                threads = data["agents"]["max_concurrent_threads_per_session"]
                self.assertEqual(threads, 2 if both else 3)

    def test_dotted_and_inline_tables(self) -> None:
        """补齐点分键和行内表，不重复声明表或覆盖自定义角色。"""
        original = (
            '"features".multi_agent = true\n'
            '"features".memories = false\n'
            "sandbox_workspace_write.network_access = false\n"
            'agents = { max_threads = 2, review = { description = "a, b }" } } # roles\n'
            "[mcp_servers.example]\n"
            'args = [\n  "features.memories",\n  "[agents]",\n]\n'
        )
        result, updated = self._run(original, CODEX_NETWORK="enabled")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = tomllib.loads(updated)
        self.assertEqual(data["features"], {"memories": False})
        self.assertIs(data["sandbox_workspace_write"]["network_access"], True)
        self.assertEqual(data["agents"]["review"], {"description": "a, b }"})
        self.assertEqual(data["agents"]["max_concurrent_threads_per_session"], 2)
        self.assertNotIn("max_threads", data["agents"])
        self.assertIn("# roles", updated)
        self.assertTrue(updated.endswith(original[original.index("[mcp_servers.example]"):]))
        result, again = self._run(updated)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(again, updated)

    def test_successive_backups(self) -> None:
        """每次实际变更保留独立备份，配置和备份维持原权限。"""
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "config.toml"
            original = b'model = "original"\r\n# preserve\r\n'
            config.write_bytes(original)
            config.chmod(0o640)
            first = self._configure(directory, CODEX_MODEL="one")
            self.assertEqual(first.returncode, 0, first.stderr)
            previous = config.read_bytes()
            self.assertNotIn(b"\n", previous.replace(b"\r\n", b""))
            second = self._configure(directory, CODEX_MODEL="two")
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertEqual(config.with_suffix(".toml.bak").read_bytes(), original)
            self.assertEqual(config.with_suffix(".toml.bak.1").read_bytes(), previous)
            self.assertEqual(tomllib.loads(config.read_text())["model"], "two")
            for path in Path(directory).iterdir():
                self.assertEqual(path.stat().st_mode & 0o777, 0o640)

    def test_multiline_instructions(self) -> None:
        """多行字符串里的键名和表头只是指令内容。"""
        for quote in ('"""', "'''"):
            with self.subTest(quote=quote):
                instructions = (
                    f"developer_instructions = {quote}\n"
                    'model = "example"\n[Scope]\n[agents]\nenabled = true\n'
                    f"{quote}\n"
                )
                original = instructions + 'model = "old" # main\n[features]\nmemories = false\n'
                result, updated = self._run(
                    original, CODEX_MODEL="new", CODEX_AGENTS_ENABLED="disabled",
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(instructions, updated)
                self.assertIn("# main", updated)
                data = tomllib.loads(updated)
                self.assertEqual(data["model"], "new")
                self.assertIs(data["features"]["memories"], False)
                self.assertIs(data["agents"]["enabled"], False)

    def test_invalid_options(self) -> None:
        """枚举必须整项匹配，非法参数不应改动已有文件。"""
        original = 'model = "preserve"\n'
        for key, value in (
            ("CODEX_APPROVAL", "on-request never"),
            ("CODEX_SANDBOX", "read-only workspace-write"),
            ("CODEX_REASONING", "low medium"),
            ("CODEX_CONTEXT_WINDOW", "872K"),
            ("CODEX_AUTO_COMPACT_TOKEN_LIMIT", "-1"),
            ("CODEX_SUBAGENT_REASONING", "high xhigh"),
            ("CODEX_SERVICE_TIER", "priority flex"),
            ("CODEX_SERVICE_TIER", "ultrafast"),
            ("CODEX_AGENTS_MAX_THREADS", "0"),
            ("CODEX_AGENTS_MAX_THREADS", str(2**63)),
            ("CODEX_MEMORIES", "off"),
            ("CODEX_MODEL", 'bad"model'),
        ):
            with self.subTest(key=key, value=value):
                result, updated = self._run(original, **{key: value})
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(f"Invalid {key}", result.stderr)
                self.assertEqual(updated, original)

    def test_preserves_files_on_failure(self) -> None:
        """解析失败、写入超限或备份目标异常都不覆盖原文件或旧备份。"""
        for failure in ("parse", "write", "backup"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as directory:
                config = Path(directory) / "config.toml"
                backup = config.with_suffix(".toml.bak")
                original = "model = [" if failure == "parse" else 'model = "old"\n'
                config.write_text(original, encoding="utf-8")
                if failure == "backup":
                    backup.mkdir()
                else:
                    backup.write_bytes(b"older")
                if failure == "write":
                    # 子进程限制为 32 KiB，真实写入时触发 EFBIG。
                    result = self._configure(
                        directory, setup="trap '' XFSZ; ulimit -f 32", CODEX_MODEL="x" * 40000,
                    )
                else:
                    result = self._configure(directory, CODEX_MODEL="changed")
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(config.read_text(encoding="utf-8"), original)
                if failure == "backup":
                    self.assertEqual(list(backup.iterdir()), [])
                else:
                    self.assertEqual(backup.read_bytes(), b"older")
                self.assertCountEqual(Path(directory).iterdir(), [config, backup])

    def test_rejects_symlinks(self) -> None:
        """配置和备份都不能通过符号链接覆盖其他文件。"""
        for name in ("config.toml", "config.toml.bak"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                target = Path(directory) / "target"
                target.write_bytes(b"# preserve\n")
                link = Path(directory) / name
                link.symlink_to(target)
                config = Path(directory) / "config.toml"
                if config != link:
                    config.write_bytes(b"# original\n")
                original = config.read_bytes()
                result = self._configure(directory, CODEX_MODEL="changed")
                self.assertNotEqual(result.returncode, 0)
                self.assertTrue(link.is_symlink())
                self.assertEqual(target.read_bytes(), b"# preserve\n")
                self.assertEqual(config.read_bytes(), original)

    def test_memory_models_unset(self) -> None:
        """未设置记忆模型时不创建 [memories] 表，已有的记忆配置保持不变。"""
        unset = {"CODEX_EXTRACT_MODEL": "", "CODEX_CONSOLIDATION_MODEL": ""}
        result, updated = self._run("", **unset)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("memories", tomllib.loads(updated))
        self.assertIn("features and agents synchronized", result.stdout)

        original = '[memories]\nextract_model = "custom-extract"\nmax_rollout_age_days = 15\n'
        result, updated = self._run(original, **unset)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            tomllib.loads(updated)["memories"],
            {"extract_model": "custom-extract", "max_rollout_age_days": 15},
        )

    def test_memory_model_partial(self) -> None:
        """只设置一个记忆模型时只写入该键。"""
        result, updated = self._run(
            "", CODEX_EXTRACT_MODEL="", CODEX_CONSOLIDATION_MODEL="only-consolidation",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            tomllib.loads(updated)["memories"], {"consolidation_model": "only-consolidation"},
        )

    def test_service_tier_choices(self) -> None:
        """服务等级接受 default/priority/flex 与旧写法 fast，拒绝其他值。"""
        for tier in ("default", "priority", "flex", "fast"):
            with self.subTest(tier=tier):
                result, updated = self._run("", CODEX_SERVICE_TIER=tier)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(tomllib.loads(updated)["service_tier"], tier)
        result, updated = self._run("", CODEX_SERVICE_TIER="turbo")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Invalid CODEX_SERVICE_TIER", result.stderr)
        self.assertEqual(updated, "")

    def test_reasoning_choices(self) -> None:
        """拒绝 none 与 minimal，主、子模型可显式设置 persistent。"""
        for name in ("CODEX_REASONING", "CODEX_SUBAGENT_REASONING"):
            for effort in ("none", "minimal"):
                with self.subTest(name=name, effort=effort):
                    result, updated = self._run("", **{name: effort})
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(f"Invalid {name}", result.stderr)
                    self.assertEqual(updated, "")
        for effort in ("low", "medium", "high", "xhigh", "max", "ultra", "persistent"):
            with self.subTest(effort=effort):
                result, updated = self._run(
                    "", CODEX_REASONING=effort, CODEX_SUBAGENT_REASONING=effort,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                data = tomllib.loads(updated)
                self.assertEqual(data["model_reasoning_effort"], effort)
                self.assertEqual(data["agents"]["default_subagent_reasoning_effort"], effort)

    def test_key_spellings(self) -> None:
        """三种键名写法和并发数旧别名均能原位更新。"""
        for quote in ("", '"', "'"):
            for thread_key in ("max_threads", "max_concurrent_threads_per_session"):
                with self.subTest(quote=quote, thread_key=thread_key):
                    q = quote
                    self._check_config(f"""# keep-comment
{q}model{q} = "old-model"
{q}model_reasoning_effort{q} = "low"
{q}model_context_window{q} = 128000
{q}model_auto_compact_token_limit{q} = 100000
{q}service_tier{q} = "fast"
{q}approval_policy{q} = "never"
{q}sandbox_mode{q} = "read-only"
{q}network_access{q} = "disabled"
custom = "keep-root"

[{q}features{q}]
{q}multi_agent{q} = true
{q}memories{q} = false

[{q}agents{q}]
{q}enabled{q} = false
{q}{thread_key}{q} = 1
{q}default_subagent_model{q} = "old-subagent"
{q}default_subagent_reasoning_effort{q} = "low"
{q}interrupt_message{q} = false

[agents.review]
description = "keep-role"

[{q}memories{q}]
{q}extract_model{q} = "old-extract"
{q}consolidation_model{q} = "old-consolidation"
max_rollout_age_days = 15

[{q}sandbox_workspace_write{q}]
{q}network_access{q} = false

[mcp_servers.example]
url = "https://example.com/mcp"
""")


if __name__ == "__main__":
    unittest.main()
