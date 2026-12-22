"""验证字体安装：发行版没有 Cascadia Code 时跳过该包。"""

import unittest

from sandbox import SandboxTestCase


class FontPackagesTest(SandboxTestCase):
    def _packages(self, **env: str) -> list[str]:
        """运行安装脚本，返回交给 APT 的包。"""
        self.stub("fc-cache", "fc-list")
        result = self.install("fonts", SKIP_APT_UPDATE="1", **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return self.calls("sudo apt-get install -y")[-1].split()[4:]

    def test_unavailable_cascadia_code_is_skipped(self) -> None:
        """Debian 12 没有 fonts-cascadia-code，其余字体照常安装。"""
        self.stub_apt_packages()
        without = self._packages()
        self.stub_apt_packages("fonts-cascadia-code")
        with_cascadia = self._packages()
        self.assertIn("fonts-cascadia-code", with_cascadia)
        self.assertEqual(without, [name for name in with_cascadia if name != "fonts-cascadia-code"])

    def test_custom_list_is_passed_through(self) -> None:
        """用户指定的其他包即使查不到也交给 APT 报错，不静默跳过。"""
        self.stub_apt_packages()
        self.assertEqual(self._packages(FONT_PACKAGES="fontconfig fonts-typo"), ["fontconfig", "fonts-typo"])


if __name__ == "__main__":
    unittest.main()
