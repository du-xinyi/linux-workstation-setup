"""验证升级 npm 后使用新版本完成后续安装。"""

import unittest

from sandbox import SandboxTestCase


class NpmUpgradeTest(SandboxTestCase):
    def test_uses_upgraded_npm(self) -> None:
        """Bash 会缓存系统 npm 的路径，升级后需清除缓存才会使用用户目录中的新版本。"""
        self.stub("curl", "gpg", "node", "pnpm", "yarn", "tsc", "eslint", "prettier", "gh")
        self.stub("npm", body=r'''
            case "$*" in
                "install -g npm@"*)
                    mkdir -p "$HOME/.local/npm/bin"
                    printf '#!/bin/bash\necho "new npm $*" >>"$CALLS"\n[ "$1" != -v ] || echo 12.0.0\n' \
                        >"$HOME/.local/npm/bin/npm"
                    chmod +x "$HOME/.local/npm/bin/npm"
                    ;;
                -v) echo 11.0.0 ;;
            esac
        ''')
        result = self.install("nodejs")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"npm: +12\.0\.0\n")
        self.assertTrue(self.calls("new npm install -g --allow-scripts=yarn"))


if __name__ == "__main__":
    unittest.main()
