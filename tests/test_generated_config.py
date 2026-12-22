"""验证安装脚本生成的 Zsh 与 Rime 配置：保留追加的内容，替换前备份。"""

from pathlib import Path
import unittest

from sandbox import REPO, SandboxTestCase


class WriteGeneratedConfigTest(SandboxTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.directory = self.root / "config"
        self.directory.mkdir()
        self.target = self.directory / "app.conf"

    def _write(self, content: str) -> None:
        result = self.bash(
            '. "$1"; printf %s "$2" | write_generated_config "$3"', REPO / "scripts/lib/files.sh", content, self.target,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def _files(self) -> dict[str, str]:
        """返回目录中的全部文件，同时确认没有遗留临时文件。"""
        return {path.name: path.read_text(encoding="utf-8") for path in self.directory.iterdir()}

    def test_new_file(self) -> None:
        self._write("a=1\n")
        self.assertEqual(self._files(), {"app.conf": "a=1\n"})

    def test_appended_content_is_kept(self) -> None:
        """现有文件以生成的内容开头时不改动。"""
        self.target.write_text("a=1\n# 其他组件\nb=2\n", encoding="utf-8")
        self._write("a=1\n")
        self.assertEqual(self._files(), {"app.conf": "a=1\n# 其他组件\nb=2\n"})

    def test_changed_file_is_backed_up(self) -> None:
        """内容不同则备份后替换，多次替换不覆盖以前的备份。"""
        self.target.write_text("custom\n", encoding="utf-8")
        self._write("a=1\n")
        self._write("a=2\n")
        self.assertEqual(self._files(), {"app.conf": "a=2\n", "app.conf.bak": "custom\n", "app.conf.bak.1": "a=1\n"})

    def test_truncated_file_is_replaced(self) -> None:
        """现有文件只有生成内容的前半部分，不能视为最新。"""
        self.target.write_text("a=1\n", encoding="utf-8")
        self._write("a=1\nb=2\n")
        self.assertEqual(self._files(), {"app.conf": "a=1\nb=2\n", "app.conf.bak": "a=1\n"})


class ZshTest(SandboxTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.stub("git", "zsh", "shellcheck")
        self.zshrc = self.home / ".zshrc"

    def _install(self) -> str:
        """桩 zsh 不在 /etc/shells 中，脚本写完 .zshrc 后会在切换登录 Shell 时停止。"""
        result = self.install("zsh")
        self.assertIn("not listed in /etc/shells", result.stderr)
        return self.zshrc.read_text(encoding="utf-8")

    def test_reinstall_keeps_other_components(self) -> None:
        """重复安装时保留 Conda、npm 等组件在 .zshrc 末尾追加的配置。"""
        generated = self._install()
        self.assertIn("oh-my-zsh.sh", generated)
        installed = generated + '\n# npm 全局命令\nexport PATH="$HOME/.local/npm/bin:$PATH"\n'
        self.zshrc.write_text(installed, encoding="utf-8")
        self.assertEqual(self._install(), installed)
        self.assertEqual([path.name for path in self.home.glob(".zshrc*")], [".zshrc"])

    def test_existing_zshrc_is_backed_up(self) -> None:
        self.zshrc.write_text("alias ll='ls -l'\n", encoding="utf-8")
        self.assertIn("oh-my-zsh.sh", self._install())
        self.assertEqual((self.home / ".zshrc.bak").read_text(encoding="utf-8"), "alias ll='ls -l'\n")


class RimeTest(SandboxTestCase):
    FILES = ("rime_ice.custom.yaml", "default.custom.yaml")

    def setUp(self) -> None:
        super().setUp()
        self.stub("git", "im-config")
        self.stub("fcitx5-remote", body="exit 1")
        plum = self.home / ".local/share/plum"
        (plum / ".git").mkdir(parents=True)
        (plum / "rime-install").write_text("", encoding="utf-8")
        self.rime = self.home / ".local/share/fcitx5/rime"

    def _install(self) -> dict[str, str]:
        result = self.install("fcitx5-rime")
        self.assertEqual(result.returncode, 0, result.stderr)
        return {path.name: path.read_text(encoding="utf-8") for path in self.rime.iterdir()}

    def test_existing_dictionaries_can_be_updated(self) -> None:
        """使用 Plum 旧模式；默认的 rime-cli 拒绝覆盖以前安装的词库。"""
        (self.home / ".local/share/plum/rime-install").write_text(
            '[ "${plum_legacy:-}" = 1 ] || exit 1\necho "$1" >"$rime_dir/recipe"\n', encoding="utf-8",
        )
        self.assertEqual(self._install()["recipe"], "iDvel/rime-ice\n")

    def test_custom_settings_are_backed_up(self) -> None:
        """用户自己的 custom.yaml 先备份再替换。"""
        self.rime.mkdir(parents=True)
        for name in self.FILES:
            (self.rime / name).write_text(f"patch: {{}}  # {name}\n", encoding="utf-8")
        files = self._install()
        self.assertEqual(sorted(files), sorted([*self.FILES, *(f"{name}.bak" for name in self.FILES)]))
        for name in self.FILES:
            self.assertEqual(files[f"{name}.bak"], f"patch: {{}}  # {name}\n")
        self.assertIn("schema: rime_ice", files["default.custom.yaml"])

    def test_reinstall_keeps_appended_rules(self) -> None:
        """重复安装保留用户追加的规则，也不产生多余的备份。"""
        self._install()
        path: Path = self.rime / "default.custom.yaml"
        with path.open("a", encoding="utf-8") as stream:
            stream.write("  switcher/hotkeys: [F4]\n")
        files = self._install()
        self.assertEqual(sorted(files), sorted(self.FILES))
        self.assertTrue(files["default.custom.yaml"].endswith("  switcher/hotkeys: [F4]\n"))


if __name__ == "__main__":
    unittest.main()
