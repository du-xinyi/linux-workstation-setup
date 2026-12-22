"""验证 Extras 的 Hardinfo2 安装包查找、失败处理和 7-Zip 插件包名选择。"""

import json
import subprocess
import unittest

from sandbox import SandboxTestCase


def release(tag: str, *assets: str) -> dict:
    base = f"https://github.com/hardinfo2/hardinfo2/releases/download/{tag}"
    return {"tag_name": tag, "assets": [{"name": name, "browser_download_url": f"{base}/{name}"} for name in assets]}


# 与上游一致：最新的正式版没有安装包，只有最近的预发布版提供；旧包已被删除。
RELEASES = [
    release("release-2.3.7"),
    release(
        "release-2.3.6",
        "hardinfo2_2.3.6-Kubuntu-24.04_amd64.deb",
        "hardinfo2_2.3.6-Ubuntu-24.04_amd64.deb",
        "hardinfo2_2.3.6-Ubuntu-24.04_aarch64.deb",
        "hardinfo2_2.3.6-DebianGNULinux-12_amd64.deb",
    ),
    release("release-2.3.0pre", "hardinfo2_2.3.0-Ubuntu-24.04_amd64.deb"),
]


class Hardinfo2Test(SandboxTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.stub_apt_packages()
        self.releases = self.root / "releases.json"
        self.releases.write_text(json.dumps(RELEASES), encoding="utf-8")
        # 查询发布列表时返回 releases.json，下载安装包时创建空文件。
        self.stub("curl", body=f'''
            for arg; do
                case "$arg" in https://api.github.com/*) exec cat "{self.releases}" ;; esac
            done
            while [ "$1" != -o ]; do shift; done
            : >"$2"
        ''')
        self.stub("dpkg", body="echo amd64")
        self.stub("dpkg-deb", body='case "$3" in Package) echo hardinfo2 ;; *) echo amd64 ;; esac')

    def _install_hardinfo2(self, system: str = "ubuntu", version: str = "24.04") -> tuple[int, str]:
        result = self.source(
            "extras", 'ID="$1" VERSION_ID="$2"; if install_hardinfo2; then exit 0; else exit 1; fi', system, version,
        )
        return result.returncode, result.stderr

    def _downloads(self) -> list[str]:
        return [call.split()[-1] for call in self.calls("curl") if " -o " in call]

    def test_finds_latest_available_package(self) -> None:
        """跳过没有安装包的正式版，按系统和架构精确匹配，不误选 Kubuntu 版本。"""
        self.assertEqual(self._install_hardinfo2(), (0, ""))
        self.assertEqual(self._downloads(), [RELEASES[1]["assets"][1]["browser_download_url"]])
        self.assertRegex(self.calls("sudo")[-1], r"^sudo apt-get install -y /tmp/hardinfo2\.\w+/hardinfo2\.deb$")

    def test_debian_and_arm64(self) -> None:
        self.assertEqual(self._install_hardinfo2("debian", "12")[0], 0)
        self.stub("dpkg", body="echo arm64")
        self.stub("dpkg-deb", body='case "$3" in Package) echo hardinfo2 ;; *) echo arm64 ;; esac')
        self.assertEqual(self._install_hardinfo2()[0], 0)
        self.assertEqual([url.rsplit("/", 1)[-1] for url in self._downloads()], [
            "hardinfo2_2.3.6-DebianGNULinux-12_amd64.deb", "hardinfo2_2.3.6-Ubuntu-24.04_aarch64.deb",
        ])

    def test_prefers_distribution_package(self) -> None:
        """软件源已提供时不访问上游。"""
        self.stub_apt_packages("hardinfo2")
        self.assertEqual(self._install_hardinfo2("ubuntu", "26.04"), (0, ""))
        self.assertEqual(self.calls("curl"), [])
        self.assertEqual(self.calls("sudo"), ["sudo apt-get install -y hardinfo2"])

    def test_failures_are_reported(self) -> None:
        """没有匹配的包、查询失败、下载失败或包内容不符时返回失败，且不调用 APT。"""
        cases = {
            "no match": lambda: self.releases.write_text(json.dumps(RELEASES[:1]), encoding="utf-8"),
            "bad response": lambda: self.releases.write_text('{"message": "rate limited"}', encoding="utf-8"),
            "wrong package": lambda: self.stub("dpkg-deb", body="echo unexpected"),
            "download error": lambda: self.stub("curl", body=(
                f'case "$*" in *api.github.com*) cat "{self.releases}" ;; *) exit 22 ;; esac')),
            "query error": lambda: self.stub("curl", body="exit 22"),
        }
        for name, prepare in cases.items():
            with self.subTest(name):
                self.releases.write_text(json.dumps(RELEASES), encoding="utf-8")
                prepare()
                self.assertEqual(self._install_hardinfo2()[0], 1)
                self.assertEqual(self.calls("sudo"), [])

    def _install_without_hardinfo2(self, **env: str) -> subprocess.CompletedProcess[str]:
        """运行完整安装，上游没有可用的 Hardinfo2，本机只留有它的配置文件。"""
        self.stub("curl", body='''
            case "$*" in *hardinfo2*) echo "curl: (22) 404" >&2; exit 22 ;; esac
            while [ "$1" != -o ]; do shift; done
            : >"$2"
        ''')
        self.stub("dpkg-deb", body='case "$3" in Package) echo tabby-terminal ;; *) echo amd64 ;; esac')
        self.stub("flatpak", body="echo x86_64")
        self.stub("install")
        self.stub("dpkg-query", body='case "$*" in *hardinfo2) echo config-files ;; *) echo installed ;; esac')
        result = self.install("extras", EXTRAS_RAPL_READABLE="0", **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def test_failure_does_not_stop_other_applications(self) -> None:
        """Hardinfo2 不可用时给出警告，仍安装后面的 Tabby 和 Flatpak 应用，并在末尾如实列出。"""
        result = self._install_without_hardinfo2()
        self.assertIn("Warning: Hardinfo2 was not installed", result.stderr)
        self.assertRegex(result.stdout, r"Hardinfo2 +MISSING\n")
        self.assertRegex(result.stdout, r"Tabby +installed\n")
        self.assertTrue([call for call in self.calls("sudo apt-get install") if call.endswith("/tabby.deb")])
        self.assertTrue([call for call in self.calls("flatpak install") if "CloudCompare" in call])

    def test_index_is_refreshed_before_first_install(self) -> None:
        """单独运行时先刷新索引，全新系统才能找到软件包；all 模式只在添加 PPA 后刷新。"""
        self._install_without_hardinfo2()
        apt = self.calls("sudo apt-get ")
        self.assertEqual(apt[0], "sudo apt-get update")
        self.assertEqual(apt.count("sudo apt-get update"), 2)
        before = len(self.calls())
        self._install_without_hardinfo2(SKIP_APT_UPDATE="1")
        calls = self.calls()[before:]
        self.assertEqual(calls.count("sudo apt-get update"), 1)
        ppa = next(index for index, call in enumerate(calls) if "add-apt-repository" in call)
        self.assertGreater(calls.index("sudo apt-get update"), ppa)


class RarPluginTest(SandboxTestCase):
    def test_package_name_follows_release(self) -> None:
        """Ubuntu 22.04 只有 p7zip-rar，24.04 两者都有，26.04 只有 7zip-rar。"""
        for available, expected in (
            (["p7zip-rar"], "p7zip-rar"),
            (["p7zip-rar", "7zip-rar"], "7zip-rar"),
            (["7zip-rar"], "7zip-rar"),
        ):
            with self.subTest(available=available):
                self.stub_apt_packages(*available)
                self.assertEqual(self.source("extras", "select_rar_plugin").stdout, f"{expected}\n")


if __name__ == "__main__":
    unittest.main()
