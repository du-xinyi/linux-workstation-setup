"""验证 OpenCode 与 Codex 的 MCP 注册，以及 OpenCode 的 PATH 配置。"""

import json
import subprocess
import tomllib
import unittest

from sandbox import SandboxTestCase


CONTEXT7 = {"type": "remote", "url": "https://mcp.context7.com/mcp"}
CONTEXT7_URL = CONTEXT7["url"]
PLAYWRIGHT = "npx -y @playwright/mcp@latest"


class OpenCodeMcpTest(SandboxTestCase):
    def _configure(self, config: object) -> subprocess.CompletedProcess[str]:
        """config 是 opencode debug config 的输出。"""
        output = self.root / "debug-config.json"
        output.write_text(json.dumps(config), encoding="utf-8")
        self.stub("opencode", body=f'echo "cwd $PWD" >>"$CALLS"\n[ "$1" != debug ] || cat "{output}"')
        return self.source("ai-tools", "configure_opencode_mcp", OPENCODE_BIN=str(self.bin / "opencode"))

    def _document(self, **servers: object) -> list[dict]:
        """OpenCode 2 按配置文件输出数组，没有 MCP 的条目不含 mcp 字段。"""
        path = f"{self.home}/.config/opencode"
        return [
            {"type": "document", "path": f"{path}/opencode.json", "info": {"mcp": {"servers": servers}}},
            {"type": "document", "path": f"{path}/opencode.jsonc", "info": {"theme": "dark"}},
            {"type": "directory", "path": path},
        ]

    def test_registers_missing_servers_globally(self) -> None:
        """写入全局配置。不带 --global 时 mcp add 会写到当前目录的 opencode.json。"""
        result = self._configure([])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls("opencode mcp"), [
            f"opencode mcp add context7 --global --url {CONTEXT7_URL}",
            f"opencode mcp add playwright --global -- {PLAYWRIGHT}",
        ])

    def test_keeps_existing_servers(self) -> None:
        """mcp add 会覆盖同名服务，已有配置（例如带自定义请求头）不能重复添加。"""
        context7 = {**CONTEXT7, "headers": {"X-Key": "value"}}
        self.assertEqual(self._configure(self._document(context7=context7, playwright={})).returncode, 0)
        self.assertEqual(self.calls("opencode mcp"), [])
        self.assertEqual(self._configure(self._document(context7=context7)).returncode, 0)
        self.assertEqual(self.calls("opencode mcp"), [f"opencode mcp add playwright --global -- {PLAYWRIGHT}"])

    def test_reads_config_outside_the_project(self) -> None:
        """在 HOME 下读取，不把当前目录的项目级配置算作全局配置。"""
        self._configure([])
        self.assertEqual(self.calls()[:2], ["opencode debug config", f"cwd {self.home}"])

    def test_unexpected_format_changes_nothing(self) -> None:
        """无法识别输出时报错，不当作没有配置而覆盖已有服务。"""
        result = self._configure({"mcp": {"context7": CONTEXT7}})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Failed to read the OpenCode configuration", result.stderr)
        self.assertEqual(self.calls("opencode mcp"), [])


class OpenCodePathTest(SandboxTestCase):
    LINE = 'export PATH="$HOME/.opencode/bin:$PATH"'

    def setUp(self) -> None:
        super().setUp()
        # 模拟官方安装脚本，只记录收到的参数。
        self.stub("curl", body="""echo 'echo "installer $*" >>"$CALLS"'""")
        self.zshrc = self.home / ".zshrc"

    def _install(self) -> None:
        # 登录 Shell 已切换为 Zsh，而当前进程的 $SHELL 仍是旧值。
        self.stub("getent", body='echo "tester:x:1000:1000::$HOME:/usr/bin/zsh"')
        result = self.source("ai-tools", "install_opencode", SHELL="/bin/bash")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_path_goes_to_login_shell(self) -> None:
        """写入登录 Shell 的配置且不重复，官方脚本不再自行选择配置文件。"""
        self._install()
        self._install()
        self.assertEqual(self.calls("installer"), ["installer --no-modify-path"] * 2)
        self.assertEqual(self.zshrc.read_text(encoding="utf-8").count(self.LINE), 1)
        self.assertFalse((self.home / ".bashrc").exists())

    def test_recognizes_line_from_official_installer(self) -> None:
        """官方脚本以前写入的是展开后的绝对路径。"""
        original = f"export PATH={self.home}/.opencode/bin:$PATH\n"
        self.zshrc.write_text(original, encoding="utf-8")
        self._install()
        self.assertEqual(self.zshrc.read_text(encoding="utf-8"), original)


class CodexMcpTest(SandboxTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.config = self.home / ".codex/config.toml"
        self.config.parent.mkdir()
        self.stub("codex", body='[ "$2" != get ]')

    def _configure(self) -> subprocess.CompletedProcess[str]:
        return self.source("ai-tools", "configure_codex_mcp")

    def _added(self, original: str) -> str:
        """补充 Context7 并确认其他设置不变，返回新的文件内容。"""
        self.config.write_text(original, encoding="utf-8")
        result = self._configure()
        self.assertEqual(result.returncode, 0, result.stderr)
        updated = self.config.read_text(encoding="utf-8")
        expected = tomllib.loads(original)
        expected.setdefault("mcp_servers", {})["context7"] = {"url": CONTEXT7_URL}
        self.assertEqual(tomllib.loads(updated), expected)
        return updated

    def test_context7_does_not_wait_for_login(self) -> None:
        """codex mcp add 会等待浏览器登录，Context7 直接写入配置；Playwright 不受影响。"""
        updated = self._added('model = "gpt"  # 注释\n')
        self.assertEqual(updated, f'model = "gpt"  # 注释\n\n[mcp_servers.context7]\nurl = "{CONTEXT7_URL}"\n')
        self.assertEqual(self.calls("codex mcp add"), [f"codex mcp add playwright -- {PLAYWRIGHT}"])

    def test_existing_tables(self) -> None:
        """已有的 mcp_servers 可以是子表、点号键、空表或行内表，也可能没有末尾换行。"""
        for original in (
            "",
            '[mcp_servers.other]\ncommand = "other"\nargs = ["-y"]\n\n[mcp_servers.other.env]\nKEY = "a # b"',
            'mcp_servers.other.url = "https://example.com/mcp"\n\n[features]\nmemories = true\n',
            "[mcp_servers]\n",
            "mcp_servers = {}\n",
            'mcp_servers = { other = { url = "https://example.com/mcp" } }  # 行内表\nmodel = "gpt"\n',
        ):
            with self.subTest(original=original):
                self._added(original)

    def test_existing_server_is_kept(self) -> None:
        """已有 Context7 时不改动，不论是否登录或带有自定义设置。"""
        original = f'[mcp_servers.context7]\nurl = "{CONTEXT7_URL}"\nhttp_headers = {{ X-Key = "value" }}\n'
        self.config.write_text(original, encoding="utf-8")
        result = self._configure()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.config.read_text(encoding="utf-8"), original)
        self.assertEqual([path.name for path in self.config.parent.iterdir()], ["config.toml"])

    def test_backup_and_mode(self) -> None:
        """修改前备份原文件并保留权限，重复运行不再产生备份。"""
        self.config.write_text('model = "gpt"\n', encoding="utf-8")
        self.config.chmod(0o600)
        self._configure()
        self._configure()
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o600)
        self.assertEqual(sorted(path.name for path in self.config.parent.iterdir()), ["config.toml", "config.toml.bak"])
        self.assertEqual((self.config.parent / "config.toml.bak").read_text(encoding="utf-8"), 'model = "gpt"\n')

    def test_invalid_config_is_untouched(self) -> None:
        """无法解析原文件或类型不符时失败，且不改动文件。"""
        for original in ("model = \n", 'mcp_servers = "none"\n'):
            with self.subTest(original=original):
                self.config.write_text(original, encoding="utf-8")
                result = self._configure()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Failed to update Codex config", result.stderr)
                self.assertEqual(self.config.read_text(encoding="utf-8"), original)


if __name__ == "__main__":
    unittest.main()
