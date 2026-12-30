"""验证 Codex 全局规则的保留策略和 OpenCode 共享链接"""

import os
import subprocess
from pathlib import Path

from sandbox import REPO, SandboxTestCase


class SharedInstructionsTest(SandboxTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.template = REPO / "config/codex/AGENTS.md"
        self.codex = self.home / ".codex/AGENTS.md"
        self.opencode = self.home / ".config/opencode/AGENTS.md"

    def _install(self, **env: str) -> subprocess.CompletedProcess[str]:
        return self.source("ai-tools", "install_agent_instructions", **env)

    def _check_shared(self, primary: Path, link: Path) -> None:
        self.assertTrue(primary.is_file())
        self.assertTrue(link.is_symlink())
        self.assertTrue(link.samefile(primary))

    def test_fresh_install_and_repeat(self) -> None:
        """实际安装后重复运行，保留主文件与链接，主文件更新后两端一致"""
        first = self._install()
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(self.codex.read_bytes(), self.template.read_bytes())
        self._check_shared(self.codex, self.opencode)
        before = self.codex.stat().st_ino, self.opencode.lstat().st_ino
        second = self._install()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(before, (self.codex.stat().st_ino, self.opencode.lstat().st_ino))
        replacement = self.codex.with_suffix(".new")
        replacement.write_text("新版规则\n", encoding="utf-8")
        replacement.replace(self.codex)
        self.assertEqual(self.opencode.read_text(encoding="utf-8"), "新版规则\n")

    def test_existing_codex_customization_becomes_the_source(self) -> None:
        """已有个人规则优先于仓库模板"""
        self.codex.parent.mkdir()
        self.codex.write_bytes(b"custom\n")
        result = self._install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self._check_shared(self.codex, self.opencode)
        self.assertEqual(self.opencode.read_bytes(), b"custom\n")
        self.assertIn("diff -u", result.stdout)

    def test_independent_opencode_file_is_never_replaced(self) -> None:
        """内容相同的独立文件也不能改成链接"""
        self.opencode.parent.mkdir(parents=True)
        for original in (b"personal\n", self.template.read_bytes()):
            with self.subTest(same_as_template=original == self.template.read_bytes()):
                self.opencode.write_bytes(original)
                result = self._install()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse(self.opencode.is_symlink())
                self.assertEqual(self.opencode.read_bytes(), original)
                self.assertIn(str(self.opencode), result.stdout + result.stderr)
                if original != self.template.read_bytes():
                    self.assertIn("diff -u", result.stderr)

    def test_other_link_and_broken_link_keep_their_targets(self) -> None:
        """已有链接即使失效或指向同内容的另一份文件，也原样保留"""
        self.opencode.parent.mkdir(parents=True)
        other = self.root / "other instructions"
        self.opencode.symlink_to(other)
        for exists in (False, True):
            with self.subTest(exists=exists):
                if exists:
                    other.write_bytes(self.template.read_bytes())
                result = self._install()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.opencode.readlink(), other)
                self.assertIn(str(other), result.stdout + result.stderr)
                self.assertEqual(other.exists(), exists)
                if exists:
                    self.assertEqual(other.read_bytes(), self.template.read_bytes())

    def test_existing_relative_link_is_not_rewritten(self) -> None:
        """相对路径能指向主文件时不必改成绝对路径"""
        self.opencode.parent.mkdir(parents=True)
        relative = Path("../../.codex/AGENTS.md")
        self.opencode.symlink_to(relative)
        result = self._install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self._check_shared(self.codex, self.opencode)
        self.assertEqual(self.opencode.readlink(), relative)

    def test_unusable_config_directory_fails_without_overwriting(self) -> None:
        """无法创建链接时返回失败，保留占用目录路径的文件"""
        self.opencode.parent.parent.mkdir()
        self.opencode.parent.write_bytes(b"keep\n")
        result = self._install()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(str(self.opencode.parent), result.stderr)
        self.assertEqual(self.opencode.parent.read_bytes(), b"keep\n")
        self.assertNotIn("instructions linked", result.stdout)

    def test_broken_codex_link_does_not_create_a_second_broken_link(self) -> None:
        """主文件不可用时不覆盖原链接，也不创建指向它的链接"""
        self.codex.parent.mkdir()
        self.codex.symlink_to("missing")
        result = self._install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.codex.readlink(), Path("missing"))
        self.assertFalse(self.opencode.is_symlink())
        self.assertFalse(self.opencode.exists())
        self.assertIn(str(self.codex), result.stderr)

    def test_custom_homes_and_xdg_fallback(self) -> None:
        """OpenCode 显式目录优先，XDG 目录下的其他文件不受影响"""
        codex_home = self.root / "codex home"
        xdg_home = self.root / "config home"
        custom = self.root / "OpenCode profiles" / "main"
        env = {"CODEX_HOME": str(codex_home), "XDG_CONFIG_HOME": str(xdg_home)}
        primary = codex_home / "AGENTS.md"
        fallback = xdg_home / "opencode/AGENTS.md"
        first = self._install(**env, OPENCODE_CONFIG_DIR=str(custom))
        self.assertEqual(first.returncode, 0, first.stderr)
        self._check_shared(primary, custom / "AGENTS.md")
        self.assertFalse(fallback.is_symlink())
        second = self._install(**env)
        self.assertEqual(second.returncode, 0, second.stderr)
        self._check_shared(primary, fallback)
        self.assertFalse(self.codex.exists())
        self.assertFalse(self.opencode.is_symlink())

    def test_relative_codex_home_resolves_from_installer_directory(self) -> None:
        """相对配置路径以安装器调用目录为基准，支持空格和前导短横线"""
        result = self._install(CODEX_HOME="-custom home")
        self.assertEqual(result.returncode, 0, result.stderr)
        self._check_shared(self.root / "-custom home/AGENTS.md", self.opencode)

    def test_standalone_without_template_or_primary_does_not_link(self) -> None:
        """没有仓库模板也没有主文件时跳过共享"""
        script = self.copy_repo() / "scripts/installers/install-ai-tools.sh"
        result = self.bash('source "$1"; install_agent_instructions', script)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.codex.exists())
        self.assertFalse(self.opencode.is_symlink())
        self.assertIn("template", result.stderr)

    def test_unreadable_template_leaves_no_partial_file_and_can_retry(self) -> None:
        """首次复制失败不能留下会被重试当作用户配置的空文件"""
        repo = self.copy_repo()
        script = repo / "scripts/installers/install-ai-tools.sh"
        template = repo / "config/codex/AGENTS.md"
        template.parent.mkdir(parents=True)
        template.write_bytes(self.template.read_bytes())
        template.chmod(0)
        if os.access(template, os.R_OK):
            self.skipTest("当前账户仍能读取无权限的文件")

        first = self.bash('source "$1"; install_agent_instructions', script)
        self.assertNotEqual(first.returncode, 0)
        self.assertFalse(self.codex.exists())
        self.assertFalse(self.opencode.is_symlink())

        template.chmod(0o600)
        retry = self.bash('source "$1"; install_agent_instructions', script)
        self.assertEqual(retry.returncode, 0, retry.stderr)
        self._check_shared(self.codex, self.opencode)
        self.assertEqual(self.opencode.read_bytes(), self.template.read_bytes())
