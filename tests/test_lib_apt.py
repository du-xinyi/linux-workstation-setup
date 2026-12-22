"""验证公共库对软件包状态和软件源的判断。"""

import unittest

from sandbox import REPO, SandboxTestCase


class PackageStateTest(SandboxTestCase):
    def _check(self, function: str) -> bool:
        return self.bash(f'. "$1"; {function} demo', REPO / "scripts/lib/apt.sh").returncode == 0

    def test_pkg_installed(self) -> None:
        """只看实际安装状态：已卸载但保留配置的包不算，固定了版本的包仍算。"""
        for states, expected in (
            ("install installed", True),
            ("hold installed", True),
            ("deinstall config-files", False),
            ("install half-configured", False),
            # 同名包的其他架构只剩配置文件，本机架构已安装。
            ("deinstall config-files\\ninstall installed", True),
        ):
            with self.subTest(states=states):
                # 只响应 db:Status-Status，输出每行的第二列。
                self.stub("dpkg-query", body=f'''
                    [[ "$*" == *db:Status-Status* ]] || exit 2
                    printf '{states}\\n' | cut -d' ' -f2
                ''')
                self.assertIs(self._check("pkg_installed"), expected)

    def test_unknown_package(self) -> None:
        self.stub("dpkg-query", body="echo 'no packages found' >&2; exit 1")
        self.assertFalse(self._check("pkg_installed"))

    def test_apt_has_package(self) -> None:
        self.stub_apt_packages("demo")
        self.assertTrue(self._check("apt_has_package"))
        self.stub_apt_packages("other")
        self.assertFalse(self._check("apt_has_package"))


if __name__ == "__main__":
    unittest.main()
