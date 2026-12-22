"""验证 Docker 安装器的签名密钥校验、服务重启条件和 daemon.json 合并。"""

import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from sandbox import SandboxTestCase


INSTALLER = Path(__file__).resolve().parents[1] / "scripts/installers/install-docker.sh"
RUNNER = 'source "$1"; shift; merge_daemon_json "$@"'


class DaemonJsonMergeTest(unittest.TestCase):
    def _merge(
        self, original: str, mirrors: str = "", max_size: str = "10m", max_file: str = "3",
    ) -> subprocess.CompletedProcess[str]:
        """合并一次并返回进程结果；成功时输出写入 self.output。"""
        with tempfile.TemporaryDirectory(prefix="docker-test-") as directory:
            src = Path(directory) / "current.json"
            dst = Path(directory) / "daemon.json"
            src.write_text(original, encoding="utf-8")
            result = subprocess.run(
                ["bash", "-c", RUNNER, "test", str(INSTALLER),
                 str(src), str(dst), max_size, max_file, mirrors],
                capture_output=True, text=True,
            )
            self.output = dst.read_text(encoding="utf-8") if dst.exists() else ""
            return result

    def _merged(self, original: str, **kwargs: str) -> dict:
        result = self._merge(original, **kwargs)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(self.output)

    def test_empty_file(self) -> None:
        """空文件视为 {}，写入日志轮转配置且不添加镜像加速。"""
        self.assertEqual(self._merged(""), {
            "log-driver": "json-file",
            "log-opts": {"max-size": "10m", "max-file": "3"},
        })

    def test_preserves_unmanaged_keys(self) -> None:
        """data-root、自定义 runtime 等非托管键原样保留，非 ASCII 字符不转义。"""
        original = {
            "data-root": "/data/docker",
            "runtimes": {"nvidia": {"path": "nvidia-container-runtime"}},
            "labels": ["owner=工作站"],
        }
        merged = self._merged(json.dumps(original))
        for key, value in original.items():
            self.assertEqual(merged[key], value)
        self.assertIn("工作站", self.output)

    def test_log_opts_merge(self) -> None:
        """覆盖 max-size/max-file，保留 log-opts 中的其他选项。"""
        merged = self._merged(
            '{"log-driver": "journald", "log-opts": {"max-size": "1m", "labels": "app"}}',
            max_size="20m", max_file="5",
        )
        self.assertEqual(merged["log-driver"], "json-file")
        self.assertEqual(merged["log-opts"], {"max-size": "20m", "labels": "app", "max-file": "5"})

    def test_registry_mirrors(self) -> None:
        """设置镜像加速时替换为空格分隔的列表；未设置时保留已有列表。"""
        existing = '{"registry-mirrors": ["https://old.example.com"]}'
        self.assertEqual(
            self._merged(existing, mirrors="https://a.example.com  https://b.example.com")["registry-mirrors"],
            ["https://a.example.com", "https://b.example.com"],
        )
        self.assertEqual(self._merged(existing)["registry-mirrors"], ["https://old.example.com"])
        self.assertNotIn("registry-mirrors", self._merged("{}", mirrors="   "))

    def test_idempotent(self) -> None:
        """对合并结果再次合并得到逐字节相同的输出，安装器据此跳过重启。"""
        self._merged('{"data-root": "/data/docker"}', mirrors="https://m.example.com")
        first = self.output
        self._merged(first, mirrors="https://m.example.com")
        self.assertEqual(self.output, first)
        self.assertTrue(first.endswith("}\n"))

    def test_rejects_invalid_input(self) -> None:
        """非对象、非法 JSON 或非对象的 log-opts 均失败，且不生成输出文件。"""
        for original, message in (
            ("[1, 2]", "must contain a JSON object"),
            ("{not json", "is not valid JSON"),
            ('{"log-opts": "max-size=10m"}', "log-opts must be a JSON object"),
        ):
            with self.subTest(original=original):
                result = self._merge(original)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertEqual(self.output, "")


class SigningKeyTest(SandboxTestCase):
    OFFICIAL = "9DC858229FC7DD38854AE2D88D81803C0EBFCD88"
    SUBKEY = "D3306A018370199E527AE7997EA0A9C3F273FCD8"
    OTHER = "0123456789ABCDEF0123456789ABCDEF01234567"

    def _accepts(self, *keys: tuple[str, ...]) -> bool:
        """每个参数是一把密钥的主密钥和子密钥指纹，按 gpg --with-colons 的格式输出。"""
        lines = []
        for primary, *subkeys in keys:
            lines += ["pub:-:4096:1:::::::scESC::", f"fpr:::::::::{primary}:", "uid:-::::::::Docker Release::"]
            for subkey in subkeys:
                lines += ["sub:-:4096:1:::::::s::", f"fpr:::::::::{subkey}:"]
        self.stub("gpg", body="cat <<'EOF'\n" + "\n".join(lines) + "\nEOF")
        code = 'key_matches_fingerprint docker.asc "$DOCKER_KEY_FINGERPRINT" && echo accepted || echo rejected'
        return self.source("docker", code).stdout == "accepted\n"

    def test_official_key(self) -> None:
        self.assertTrue(self._accepts((self.OFFICIAL, self.SUBKEY)))

    def test_extra_key_is_rejected(self) -> None:
        """APT 信任文件中的全部密钥，附带其他主密钥时即使包含官方密钥也要拒绝。"""
        official, other = (self.OFFICIAL, self.SUBKEY), (self.OTHER,)
        self.assertFalse(self._accepts(official, other))
        self.assertFalse(self._accepts(other, official))

    def test_wrong_or_unreadable_key_is_rejected(self) -> None:
        """官方指纹只作为子密钥出现，或 gpg 没有输出时同样拒绝。"""
        self.assertFalse(self._accepts((self.OTHER,)))
        self.assertFalse(self._accepts((self.OTHER, self.OFFICIAL)))
        self.assertFalse(self._accepts())


class RestartTest(SandboxTestCase):
    def _restarts(self, before: str, after: str, active: bool = True) -> bool:
        """参数为安装前后的 docker-ce 版本以及服务是否在运行。"""
        self.stub("systemctl", body=f"exit {0 if active else 3}")
        self.stub("dpkg-query", body='echo "docker-ce installed $VERSION"')
        code = 'state="$(VERSION="$1" docker_package_state)"; export VERSION="$2"; ensure_docker_running "$state"'
        count = len(self.calls("sudo systemctl restart"))
        result = self.source("docker", code, before, after)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.calls("sudo systemctl enable"))
        return len(self.calls("sudo systemctl restart")) > count

    def test_unchanged_packages_keep_containers_running(self) -> None:
        """重复安装时软件包没有变化，重启会中断运行中的容器。"""
        self.assertFalse(self._restarts("29.10.2", "29.10.2"))

    def test_restarts_when_needed(self) -> None:
        """升级后或服务未运行时仍需重启。"""
        self.assertTrue(self._restarts("29.10.1", "29.10.2"))
        self.assertTrue(self._restarts("29.10.2", "29.10.2", active=False))


if __name__ == "__main__":
    unittest.main()
