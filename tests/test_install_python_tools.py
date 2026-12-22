"""验证 Miniconda 的重复安装：清理 .condarc 的旧键，且不降级已安装的 conda。"""

from pathlib import Path
import platform
import subprocess
import unittest

from sandbox import SandboxTestCase


# 模拟官方安装器：记录参数和运行时的 .condarc，并在 -p 指定的目录创建 conda。
FAKE_INSTALLER = r'''#!/bin/sh
# NAME:  Miniconda3
# VER:   py314_26.7.1-1
echo "installer $*" >>"$CALLS"
cp "$HOME/.condarc" "$HOME/condarc-seen-by-installer" 2>/dev/null
while [ "$1" != -p ]; do shift; done
mkdir -p "$2/bin"
cp "$FAKE_CONDA" "$2/bin/conda"
'''
# config --set 与真实 conda 一致：只写入新键，不处理旧键。
FAKE_CONDA = r'''
case "$1 $2" in
    "--version ") echo "conda ${CONDA_VERSION:-26.7.1}" ;;
    "config --set") sed -i "/^$3:/d" "$HOME/.condarc"; echo "$3: $4" >>"$HOME/.condarc" ;;
esac
'''
LEGACY_CONDARC = "auto_activate_base: false\nchannels:\n  - defaults\nshow_channel_urls: true\n"


class CondaReinstallTest(SandboxTestCase):
    def setUp(self) -> None:
        super().setUp()
        arch = {"arm64": "aarch64", "amd64": "x86_64"}.get(platform.machine(), platform.machine())
        self.repo = self.copy_repo()
        (self.repo / f"vendor/Miniconda3-latest-Linux-{arch}.sh").write_text(FAKE_INSTALLER, encoding="utf-8")
        self.stub("conda", body=FAKE_CONDA)
        self.condarc = self.home / ".condarc"
        self.condarc.write_text("channels:\n  - defaults\n", encoding="utf-8")
        # 已有 uv 时脚本直接复用，不会下载。
        uv_dir = self.home / ".local/bin"
        uv_dir.mkdir(parents=True)
        for name in ("uv", "uvx"):
            (uv_dir / name).write_text("#!/bin/sh\n", encoding="utf-8")
            (uv_dir / name).chmod(0o755)

    def _install(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        result = self.install("python-tools", *args, repo=self.repo, FAKE_CONDA=str(self.bin / "conda"), **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def _preinstall_conda(self) -> Path:
        conda = self.home / "miniconda3/bin/conda"
        conda.parent.mkdir(parents=True)
        conda.write_bytes((self.bin / "conda").read_bytes())
        conda.chmod(0o755)
        return conda

    def _keys(self) -> list[str]:
        """返回 .condarc 中的自动激活设置。两个键并存时真实的 conda 会拒绝运行。"""
        return [line for line in self.condarc.read_text(encoding="utf-8").splitlines() if "auto_activate" in line]

    def test_after_mirrors(self) -> None:
        """先换源再安装 Conda（all 模式的顺序），只保留一个自动激活设置。"""
        result = self.source("mirrors", "configure_conda")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self._keys(), ["auto_activate: false"])
        self._install()
        self.assertEqual(self._keys(), ["auto_activate: false"])

    def test_legacy_key_is_removed(self) -> None:
        """修复旧版脚本留下的 .condarc，其他设置不变。安装器也会读取该文件，需在它运行前清理。"""
        for original in (LEGACY_CONDARC, LEGACY_CONDARC + "auto_activate: false\n"):
            with self.subTest(original=original):
                self.condarc.write_text(original, encoding="utf-8")
                self._install()
                self.assertEqual(self._keys(), ["auto_activate: false"])
                self.assertIn("channels:\n  - defaults\nshow_channel_urls: true\n",
                              self.condarc.read_text(encoding="utf-8"))
        seen = (self.home / "condarc-seen-by-installer").read_text(encoding="utf-8")
        self.assertNotIn("auto_activate_base", seen)

    def test_update_never_downgrades(self) -> None:
        """只有安装器自带的版本更新时才执行更新。"""
        self._preinstall_conda()
        for version, updated in (("26.11.0", False), ("26.7.1", False), ("25.1.1", True)):
            with self.subTest(version=version):
                before = len(self.calls("installer"))
                self._install(CONDA_VERSION=version)
                installs = self.calls("installer")[before:]
                self.assertEqual(len(installs), int(updated))
                if updated:
                    self.assertTrue(installs[0].endswith(" -u"), installs)

    def test_explicit_arguments_always_run_installer(self) -> None:
        """用户传入安装器参数时按要求执行，不比较版本。"""
        self._preinstall_conda()
        prefix = str(self.home / "miniconda3")
        self._install("-b", "-u", "-p", prefix, CONDA_VERSION="26.11.0")
        self.assertEqual(self.calls("installer"), [f"installer -b -u -p {prefix}"])

    def test_first_install(self) -> None:
        """首次安装不带更新参数。"""
        self._install()
        self.assertEqual(self.calls("installer"), [f"installer -b -p {self.home}/miniconda3 -c"])


if __name__ == "__main__":
    unittest.main()
