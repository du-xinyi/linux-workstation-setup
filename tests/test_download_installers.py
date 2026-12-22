"""验证 vendor/download-installers.sh 的失败清理和运行位置。"""

from pathlib import Path
import subprocess
import unittest

from sandbox import SandboxTestCase


class DownloadInstallersTest(SandboxTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.vendor: Path = self.copy_repo() / "vendor"
        self.stub("uname", body="echo x86_64")
        self.stub("curl", body='''
            while [ "$1" != -o ]; do shift; done
            echo "partial" >"$2"
            case "$3" in *missing*) exit 22 ;; esac
        ''')

    def _download(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        """在 vendor/ 内以 bash <文件名> 的方式运行，此时 $0 不含路径。"""
        return self.bash('cd "$1"; shift; bash download-installers.sh "$@"', self.vendor, *args, **env)

    def _files(self) -> list[str]:
        return sorted(path.name for path in self.vendor.iterdir() if path.name != "download-installers.sh")

    def test_downloads_all(self) -> None:
        """不传参数或传入 all 时下载全部安装器。"""
        for args in ([], ["all"]):
            with self.subTest(args=args):
                result = self._download(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self._files(), ["Miniconda3-latest-Linux-x86_64.sh", "rustup-init.sh"])
                for name in self._files():
                    (self.vendor / name).unlink()

    def test_failed_download_leaves_no_files(self) -> None:
        """下载失败时返回失败，删除临时文件并保留以前下载的安装器。"""
        self.assertNotEqual(self._download("rust", RUSTUP_URL="https://example.com/missing").returncode, 0)
        self.assertEqual(self._files(), [])
        (self.vendor / "rustup-init.sh").write_text("previous\n", encoding="utf-8")
        self.assertNotEqual(self._download("rust", RUSTUP_URL="https://example.com/missing").returncode, 0)
        self.assertEqual(self._files(), ["rustup-init.sh"])
        self.assertEqual((self.vendor / "rustup-init.sh").read_text(encoding="utf-8"), "previous\n")

    def test_unknown_target(self) -> None:
        result = self._download("unknown")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self._files(), [])


if __name__ == "__main__":
    unittest.main()
