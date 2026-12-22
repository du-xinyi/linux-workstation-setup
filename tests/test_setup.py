"""验证 setup.sh 的 all 模式和选项解析，以及 README 中的组件列表。"""

import subprocess
import unittest

from sandbox import REPO, SandboxTestCase


class AllModeTest(SandboxTestCase):
    def setUp(self) -> None:
        """保留真实的 mirrors 安装器，其余替换为只记录执行顺序的桩。"""
        super().setUp()
        self.stub("pip", "conda")
        self.repo = self.copy_repo()
        for path in (self.repo / "scripts/installers").glob("install-*.sh"):
            if path.name != "install-mirrors.sh":
                path.write_text('#!/bin/bash\necho "${0##*/}" >>"$CALLS"\n', encoding="utf-8")

    def _setup(self, *args: str) -> subprocess.CompletedProcess[str]:
        return self.bash('"$@"', self.repo / "setup.sh", *args)

    def _assert_index_refreshed_first(self) -> None:
        """索引只刷新一次，且早于第一个需要 APT 的组件。"""
        calls = self.calls()
        self.assertEqual(calls.count("sudo apt-get update"), 1, calls)
        self.assertLess(calls.index("sudo apt-get update"), calls.index("install-git.sh"))

    def test_mirrors_refreshes_index(self) -> None:
        """入口把刷新交给 mirrors，后者不能因 SKIP_APT_UPDATE=1 而跳过。"""
        result = self._setup("all")
        self.assertEqual(result.returncode, 0, result.stderr)
        self._assert_index_refreshed_first()

    def test_refreshes_index_without_mirrors(self) -> None:
        """跳过 mirrors 时由入口刷新。"""
        result = self._setup("all", "--skip", "mirrors")
        self.assertEqual(result.returncode, 0, result.stderr)
        self._assert_index_refreshed_first()

    def test_options_without_all(self) -> None:
        """用法说明中 all 可省略，直接给出选项时按 all 处理。"""
        for args in (["--skip", "zsh,rust"], ["--skip=zsh,rust"], ["--continue-on-error", "--skip", "zsh,rust"]):
            with self.subTest(args=args):
                before = len(self.calls())
                result = self._setup(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                calls = self.calls()[before:]
                self.assertIn("install-git.sh", calls)
                self.assertNotIn("install-zsh.sh", calls)
                self.assertNotIn("install-rust.sh", calls)

    def test_unknown_option_is_rejected(self) -> None:
        """未知选项不会被当作 all。"""
        result = self._setup("--no-such-option")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.calls(), [])


class ReadmeTest(unittest.TestCase):
    def test_lists_every_component(self) -> None:
        """README 的组件命令与组件表一致，新增组件时需同步更新。"""
        result = subprocess.run([REPO / "setup.sh", "list"], capture_output=True, text=True, check=True)
        commands = (REPO / "README.md").read_text(encoding="utf-8").split("安装组件：\n\n```bash\n")[1].split("```")[0]
        expected = [f"./setup.sh {name}" for name in result.stdout.split() if name != "all"]
        self.assertEqual(sorted(commands.splitlines()), sorted(expected))


if __name__ == "__main__":
    unittest.main()
