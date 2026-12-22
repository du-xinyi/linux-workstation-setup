"""验证 MuJoCo 安装包的可执行文件检查。"""

import hashlib
import io
import subprocess
import tarfile
import unittest

from sandbox import SandboxTestCase


FILES = {
    "bin/simulate": "#!/bin/sh\n",
    "bin/testspeed": '#!/bin/sh\necho "Time per step: 1 us"\n',
    "lib/libmujoco.so": "",
    "include/mujoco/mujoco.h": "",
    "model/humanoid/humanoid.xml": "",
}


class MujocoReleaseTest(SandboxTestCase):
    def _install(self, *not_executable: str) -> subprocess.CompletedProcess[str]:
        """用本地生成的安装包代替下载，not_executable 中的文件没有执行权限。"""
        self.target = self.root / "mujoco"
        for arch in ("x86_64", "aarch64"):
            archive = self.root / f"mujoco-3.15.0-linux-{arch}.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                for name, content in FILES.items():
                    info = tarfile.TarInfo(f"mujoco-3.15.0/{name}")
                    info.size = len(content)
                    info.mode = 0o755 if name.startswith("bin/") and name not in not_executable else 0o644
                    tar.addfile(info, io.BytesIO(content.encode()))
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            archive.with_name(archive.name + ".sha256").write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
        self.stub("curl", body=f'''
            while [ "$1" != -o ]; do shift; done
            cp "{self.root}/${{3##*/}}" "$2"
        ''')
        self.stub("sudo", body='[ "$1" = apt-get ] || exec "$@"')
        return self.install("simulators", MUJOCO_VERSION="3.15.0", MUJOCO_INSTALL_ROOT=str(self.target))

    def test_valid_release(self) -> None:
        result = self._install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.target / "bin/simulate").is_file())

    def test_non_executable_program_is_rejected(self) -> None:
        """任一程序不可执行都应在写入安装目录前停止。"""
        for name in ("bin/simulate", "bin/testspeed"):
            with self.subTest(name):
                result = self._install(name)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(f"not executable: {name}", result.stderr)
                self.assertFalse(self.target.exists())


if __name__ == "__main__":
    unittest.main()
