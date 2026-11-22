"""验证 daemon.json 合并：只管理日志与镜像加速键，保留其他配置。"""

import json
from pathlib import Path
import subprocess
import tempfile
import unittest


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


if __name__ == "__main__":
    unittest.main()
