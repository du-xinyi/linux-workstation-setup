"""隔离运行安装脚本：使用临时 HOME 和 PATH，外部命令由桩代替，不访问网络，也不修改系统。"""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
INSTALLERS = REPO / "scripts/installers"

# 会访问网络、修改系统或影响桌面会话的命令。测试没有设置桩时直接失败，避免误用真实命令。
GUARDED_COMMANDS = (
    "codex", "conda", "curl", "docker", "dockerd", "fc-cache", "fcitx5-remote", "flatpak", "git",
    "gpg", "im-config", "npm", "npx", "opencode", "pip", "systemctl", "wget",
)


class SandboxTestCase(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory(prefix="setup-test-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.home = self.root / "home"
        self.bin = self.root / "bin"
        self.home.mkdir()
        self.bin.mkdir()
        self._log = self.root / "calls.log"
        self.stub(*GUARDED_COMMANDS, body='echo "unexpected command: $0 $*" >&2; exit 97')
        # sudo 只记录参数。读完管道输入，避免上游命令收到 SIGPIPE。
        self.stub("sudo", body="if [ -p /dev/stdin ]; then cat >/dev/null; fi")
        # 固定登录 Shell，使结果与运行测试的账户无关。
        self.stub("getent", body='echo "tester:x:1000:1000::$HOME:/bin/bash"')

    def stub(self, *names: str, body: str = "") -> None:
        """创建桩命令：记录命令行后执行 body。重复调用会替换之前的桩。"""
        for name in names:
            path = self.bin / name
            path.write_text(f'#!/bin/bash\necho "{name} $*" >>"$CALLS"\n{body}\n', encoding="utf-8")
            path.chmod(0o755)

    def stub_apt_packages(self, *names: str) -> None:
        """设置软件源提供的包，即 apt-cache madison 能查到的包。"""
        cases = "".join(f'{name}) echo "{name} | 1.0 | https://example.com stable/main" ;;\n' for name in names)
        self.stub("apt-cache", body=f'case "$2" in\n{cases}esac')

    def calls(self, prefix: str = "") -> list[str]:
        """按执行顺序返回桩命令的调用记录，可按前缀筛选。"""
        lines = self._log.read_text(encoding="utf-8").splitlines() if self._log.exists() else []
        return [line for line in lines if line.startswith(prefix)]

    def bash(self, script: str, *args: object, **env: str) -> subprocess.CompletedProcess[str]:
        """在隔离环境中执行 Bash 代码，args 依次为 $1、$2 等位置参数。"""
        return subprocess.run(
            ["bash", "-c", script, "test", *map(str, args)],
            cwd=self.root, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60,
            env={
                "HOME": str(self.home),
                "PATH": f"{self.bin}:/usr/bin:/bin",
                "TMPDIR": str(self.root),
                "LANG": "C.UTF-8",
                "CALLS": str(self._log),
                **env,
            },
        )

    def source(self, name: str, code: str, *args: object, **env: str) -> subprocess.CompletedProcess[str]:
        """加载安装脚本的函数定义后执行 code，不运行安装流程。"""
        return self.bash(f'source "$1"; shift; {code}', INSTALLERS / f"install-{name}.sh", *args, **env)

    def install(
        self, name: str, *args: object, repo: Path = REPO, **env: str,
    ) -> subprocess.CompletedProcess[str]:
        """运行完整的安装脚本。"""
        if os.geteuid() == 0:
            self.skipTest("安装脚本拒绝以 root 身份运行")
        return self.bash('"$@"', repo / f"scripts/installers/install-{name}.sh", *args, **env)

    def copy_repo(self) -> Path:
        """复制脚本到临时目录，供需要替换安装器或 vendor/ 内容的测试使用。"""
        repo = self.root / "repo"
        shutil.copytree(REPO / "scripts", repo / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        (repo / "vendor").mkdir()
        shutil.copy2(REPO / "vendor/download-installers.sh", repo / "vendor")
        shutil.copy2(REPO / "setup.sh", repo)
        return repo
