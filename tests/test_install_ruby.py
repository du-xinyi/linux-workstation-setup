"""验证 rbenv 初始化只写入一次。"""

import unittest

from sandbox import SandboxTestCase


class RbenvInitTest(SandboxTestCase):
    def _configure(self, **env: str) -> str:
        """连续运行三次，返回 Shell 配置。"""
        rc = self.home / ".zshrc"
        for _ in range(3):
            result = self.source("ruby", 'configure_rbenv_init zsh "$1"', rc, **env)
            self.assertEqual(result.returncode, 0, result.stderr)
        return rc.read_text(encoding="utf-8")

    def test_default_root(self) -> None:
        """默认目录的命令带引号（rbenv" init），也要识别为已配置。"""
        self.assertEqual(
            self._configure(),
            '\n# Ruby version manager: rbenv\neval "$("$HOME/.rbenv/bin/rbenv" init - --no-rehash zsh)"\n',
        )

    def test_custom_root(self) -> None:
        content = self._configure(RBENV_ROOT="/opt/rbenv")
        self.assertEqual(content.count("rbenv init"), 1)
        self.assertEqual(content.count("export RBENV_ROOT=/opt/rbenv\n"), 1)

    def test_existing_user_line(self) -> None:
        """用户已按官方文档配置时不再添加。"""
        original = 'eval "$(rbenv init - zsh)"\n'
        (self.home / ".zshrc").write_text(original, encoding="utf-8")
        self.assertEqual(self._configure(), original)


if __name__ == "__main__":
    unittest.main()
