"""验证 C/C++ 工具链检查：编译失败时返回失败，跳过的部分不参与检查。"""

import subprocess
import unittest

from sandbox import SandboxTestCase


# 模拟编译器：在 -o 指定的位置生成可执行文件。
COMPILER = r'''
while [ "$#" -gt 0 ]; do
    if [ "$1" = -o ]; then printf '#!/bin/sh\necho OK\n' >"$2"; chmod +x "$2"; fi
    shift
done
'''
BAREMETAL = ("riscv64-unknown-elf-gcc", "arm-none-eabi-gcc")


class VerifyToolchainTest(SandboxTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.stub("gcc", "clang", "cmake", "ninja", "ccache", "gdb")
        self.stub("file", body='echo "ELF 64-bit LSB pie executable, ARM aarch64"')
        self.stub("g++", "aarch64-linux-gnu-g++", *BAREMETAL, body=COMPILER)

    def _verify(self, **env: str) -> subprocess.CompletedProcess[str]:
        return self.source("cpp", "host_arch=amd64; targets=(amd64 arm64); verify_toolchain", **env)

    def test_working_toolchain(self) -> None:
        result = self._verify()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("FAILED", result.stdout)
        # RISC-V 的 C 库头文件只能通过 picolibc 的 specs 找到，缺少该参数时检查必定失败。
        self.assertIn("--specs=picolibc.specs", self.calls(BAREMETAL[0])[0])

    def test_failures_are_reported(self) -> None:
        """任一编译失败都返回非零，并继续检查其余目标。"""
        for compiler in ("g++", "aarch64-linux-gnu-g++", *BAREMETAL):
            with self.subTest(compiler=compiler):
                self.stub(compiler, body="exit 1")
                result = self._verify()
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout.count("FAILED"), 1, result.stdout)
                self.assertIn("Toolchain verification failed", result.stderr)
                self.stub(compiler, body=COMPILER)

    def test_broken_executable_is_reported(self) -> None:
        """本机程序能编译但不能运行，同样算失败。"""
        self.stub("g++", body=COMPILER.replace("echo OK", "exit 1"))
        result = self._verify()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("run:FAILED", result.stdout)

    def test_missing_tool_is_reported(self) -> None:
        code = "verify_failed=0; check_tool missing no-such-command; echo \"failed=$verify_failed\""
        self.assertIn("failed=1", self.source("cpp", code).stdout)

    def test_skipped_baremetal_is_not_checked(self) -> None:
        """CPP_BAREMETAL=0 时没有安装裸机编译器，不应视为失败。"""
        self.stub(*BAREMETAL, body="exit 127")
        result = self._verify(CPP_BAREMETAL="0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Bare-metal", result.stdout)


if __name__ == "__main__":
    unittest.main()
