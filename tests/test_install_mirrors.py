"""验证 APT 换源规则和写入用户目录的 pip、Conda 配置。"""

from pathlib import Path
import subprocess
import tempfile
import unittest

from sandbox import SandboxTestCase


INSTALLER = Path(__file__).resolve().parents[1] / "scripts/installers/install-mirrors.sh"
MIRROR = "https://mirrors.tuna.tsinghua.edu.cn"

# 在临时目录中运行 configure_apt：sudo 直接执行命令，源文件列表来自参数。
RUNNER = r'''
source "$1"
shift
sudo() { "$@"; }
collect_apt_source_files() { printf '%s\n' "${SOURCE_FILES[@]}"; }
SOURCE_FILES=("$@")
configure_apt
'''


class AptMirrorTest(unittest.TestCase):
    def _configure(self, files: dict[str, str]) -> tuple[dict[str, str], str]:
        """写入源文件并执行一次换源，返回换源后的内容与脚本输出。"""
        with tempfile.TemporaryDirectory(prefix="mirrors-test-") as directory:
            paths = []
            for name, content in files.items():
                path = Path(directory) / name
                path.write_text(content, encoding="utf-8")
                paths.append(str(path))
            result = subprocess.run(
                ["bash", "-c", RUNNER, "test", str(INSTALLER), *paths],
                capture_output=True, text=True, check=True,
            )
            updated = {Path(p).name: Path(p).read_text(encoding="utf-8") for p in paths}
            return updated, result.stdout

    def _assert_rewritten(self, original: str, expected: str) -> None:
        updated, _ = self._configure({"ubuntu.sources": original})
        self.assertEqual(updated["ubuntu.sources"], expected)

    def test_ubuntu_archive_and_country_subdomain(self) -> None:
        """archive 与 cn.archive 等国家子域名均替换，并升级为 HTTPS。"""
        self._assert_rewritten(
            "URIs: http://archive.ubuntu.com/ubuntu/\n"
            "URIs: http://cn.archive.ubuntu.com/ubuntu/\n"
            "URIs: https://us.archive.ubuntu.com/ubuntu/\n",
            f"URIs: {MIRROR}/ubuntu/\n" * 3,
        )

    def test_security_ports_and_debian(self) -> None:
        """security、ports 与 Debian 官方源替换域名，路径保持不变。"""
        self._assert_rewritten(
            "URIs: http://security.ubuntu.com/ubuntu/\n"
            "URIs: http://ports.ubuntu.com/ubuntu-ports/\n"
            "deb http://deb.debian.org/debian bookworm main\n"
            "deb http://security.debian.org/debian-security bookworm-security main\n",
            f"URIs: {MIRROR}/ubuntu/\n"
            f"URIs: {MIRROR}/ubuntu-ports/\n"
            f"deb {MIRROR}/debian bookworm main\n"
            f"deb {MIRROR}/debian-security bookworm-security main\n",
        )

    def test_multiple_uris_on_one_line(self) -> None:
        """deb822 同一行的多个 URI 全部替换。"""
        self._assert_rewritten(
            "URIs: http://archive.ubuntu.com/ubuntu/ http://security.ubuntu.com/ubuntu/\n",
            f"URIs: {MIRROR}/ubuntu/ {MIRROR}/ubuntu/\n",
        )

    def test_similar_domains_are_untouched(self) -> None:
        """前后缀相似的域名和第三方源不被误改，且报告为 unchanged。"""
        content = (
            "deb http://fakearchive.ubuntu.com/ubuntu noble main\n"
            "deb http://archive.ubuntu.com.example.org/ubuntu noble main\n"
            "deb http://xarchive.ubuntu.com/ubuntu noble main\n"
            "deb [signed-by=/etc/apt/keyrings/nodesource.gpg] https://deb.nodesource.com/node_24.x nodistro main\n"
        )
        updated, output = self._configure({"third-party.list": content})
        self.assertEqual(updated["third-party.list"], content)
        self.assertIn("unchanged", output)
        self.assertNotIn("updated", output)

    def test_idempotent(self) -> None:
        """已换源的文件再次运行保持不变，并报告为 unchanged。"""
        mirrored = f"URIs: {MIRROR}/ubuntu/\n"
        updated, output = self._configure({"ubuntu.sources": mirrored})
        self.assertEqual(updated["ubuntu.sources"], mirrored)
        self.assertIn("unchanged", output)

    def test_reports_only_changed_files(self) -> None:
        """多个文件中只有包含官方域名的文件报告为 updated。"""
        _, output = self._configure({
            "ubuntu.sources": "URIs: http://archive.ubuntu.com/ubuntu/\n",
            "nodesource.list": "deb https://deb.nodesource.com/node_24.x nodistro main\n",
        })
        lines = {line.split()[-1].rsplit("/", 1)[-1]: line.split()[0] for line in output.splitlines()}
        self.assertEqual(lines, {"ubuntu.sources": "updated", "nodesource.list": "unchanged"})


class UserConfigTest(SandboxTestCase):
    def test_conda_uses_current_key(self) -> None:
        """只写入 auto_activate。与旧名 auto_activate_base 并存时 conda 会拒绝运行。"""
        result = self.source("mirrors", "configure_conda")
        self.assertEqual(result.returncode, 0, result.stderr)
        condarc = (self.home / ".condarc").read_text(encoding="utf-8")
        self.assertIn("auto_activate: false\n", condarc)
        self.assertNotIn("auto_activate_base", condarc)

    def test_pip_verifies_certificates(self) -> None:
        """trusted-host 会关闭证书校验，镜像站证书有效，不应设置。"""
        self.stub("pip")
        result = self.source("mirrors", "configure_pip")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            (self.home / ".config/pip/pip.conf").read_text(encoding="utf-8"),
            "[global]\nindex-url = https://pypi.tuna.tsinghua.edu.cn/simple\n",
        )

    def test_pip_follows_xdg_config_home(self) -> None:
        """设置 XDG_CONFIG_HOME 后 pip 不再读取 ~/.config。"""
        self.stub("pip")
        result = self.source("mirrors", "configure_pip", XDG_CONFIG_HOME=str(self.root / "xdg"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.root / "xdg/pip/pip.conf").is_file())
        self.assertFalse((self.home / ".config").exists())


if __name__ == "__main__":
    unittest.main()
