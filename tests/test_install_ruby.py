"""验证 rbenv 初始化只写入一次，以及 Ruby 的构建选项。"""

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


class InstallRubyTest(SandboxTestCase):
    def _options(self, version: str, **env: str) -> str:
        """返回安装指定版本时传给 ruby-build 的 configure 选项。"""
        self.stub("rbenv", body='echo "$RUBY_CONFIGURE_OPTS"')
        root = self.root / "rbenv"
        (root / "bin").mkdir(parents=True, exist_ok=True)
        (self.bin / "rbenv").replace(root / "bin/rbenv")
        result = self.source("ruby", 'install_ruby "$1"', version, RBENV_ROOT=str(root), **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls("rbenv ")[-1], f"rbenv install --skip-existing {version}")
        return result.stdout.strip()

    def test_release_does_not_use_existing_ruby(self) -> None:
        """升级同系列版本时，不借用已安装的 Ruby 构建。"""
        self.assertEqual(self._options("3.4.13"), "--with-baseruby=no")

    def test_user_options_come_last(self) -> None:
        self.assertEqual(
            self._options("3.4.13", RUBY_CONFIGURE_OPTS="--disable-yjit"), "--with-baseruby=no --disable-yjit",
        )

    def test_dev_version_keeps_existing_ruby(self) -> None:
        self.assertEqual(self._options("3.4-dev"), "")


if __name__ == "__main__":
    unittest.main()
