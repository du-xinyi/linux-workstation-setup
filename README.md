# Linux Workstation Setup

目录按配置模板、安装流程、辅助程序和公共函数划分：

```text
.
├── setup.sh                       # 统一入口（组件表 COMPONENT_TABLE）
├── .github/workflows/ci.yml       # 语法检查、ShellCheck 与单元测试
├── config/
│   └── codex/
│       ├── config.toml            # Codex 个人设置模板
│       └── AGENTS.md              # Codex 和 OpenCode 共用的全局工作规范模板
├── scripts/                       # 自定义安装与配置脚本
│   ├── installers/               # 各组件安装入口
│   │   ├── install-ai-tools.sh
│   │   ├── install-cpp.sh
│   │   ├── install-design-libs.sh
│   │   ├── install-docker.sh
│   │   ├── install-extras.sh
│   │   ├── install-fcitx5-rime.sh
│   │   ├── install-fonts.sh
│   │   ├── install-hardware-test.sh
│   │   ├── install-git.sh
│   │   ├── install-hugging-face.sh
│   │   ├── install-mirrors.sh
│   │   ├── install-nodejs.sh
│   │   ├── install-python.sh
│   │   ├── install-python-tools.sh
│   │   ├── install-ruby.sh
│   │   ├── install-rust.sh
│   │   ├── install-simulators.sh
│   │   └── install-zsh.sh
│   ├── helpers/                  # 安装和运行时使用的辅助程序
│   │   ├── configure_codex.py    # 合并、校验和备份 Codex 配置
│   │   └── system_status.py      # indicator-sysmonitor 自定义状态采集
│   └── lib/
│       ├── common.sh              # 公共函数统一加载入口
│       ├── runtime.sh             # 进度输出与运行环境检查
│       ├── apt.sh                 # APT 包索引更新与查询
│       ├── shell.sh               # Shell 名称与配置文件选择
│       └── files.sh               # 用户配置文件的备份与替换
├── tests/                         # 回归测试，sandbox.py 提供隔离环境和桩命令
└── vendor/                        # 本地上游安装器目录
    ├── README.md
    └── download-installers.sh     # 下载上游安装器
```

## 使用

安装脚本通过 `. "$ROOT_DIR/scripts/lib/common.sh"` 加载公共函数。
`common.sh` 按顺序加载运行环境、APT、Shell 和文件模块；APT 模块依赖运行环境模块的
`print_step`。公共库不主动修改 Shell 选项或 trap，`SETUP_STEP_TOTAL` 由调用方设置。
安装入口统一使用 `./setup.sh <组件>`，也可直接运行 `scripts/installers/install-*.sh`。

查看组件：

```bash
./setup.sh list
```

安装全部组件：

```bash
./setup.sh
# 或
./setup.sh all
```

安装全部组件，并在某个组件失败后继续安装后续组件：

```bash
./setup.sh all --continue-on-error
```

安装全部组件，但跳过指定组件：

```bash
./setup.sh all --skip ruby,python-tools
```

这两个选项前的 `all` 可以省略，如 `./setup.sh --skip ruby`。

安装组件：

```bash
./setup.sh mirrors
./setup.sh git
./setup.sh npm
./setup.sh ai-tools
./setup.sh design-libs
./setup.sh fcitx5-rime
./setup.sh fonts
./setup.sh zsh
./setup.sh ruby
./setup.sh rust
./setup.sh cpp
./setup.sh docker
./setup.sh python
./setup.sh python-tools
./setup.sh hugging-face
./setup.sh simulators
./setup.sh extras
./setup.sh hardware-test
```

Fcitx 5 安装脚本会清空框架层的启用/禁用、临时切换、输入法轮换和分组切换快捷键。
保留 `Up` / `Down` 翻页、`Shift+Tab` / `Tab` 选择候选词及 `Ctrl+Alt+P` 切换预编辑。
Rime 自身的 Shift 中英文切换设置不变；输入法分组与其他行为设置保留。
重复安装会重新应用这些快捷键；当前会话已运行 fcitx5 时自动重载配置。
Rime 目录中的 `rime_ice.custom.yaml`（模糊音）与 `default.custom.yaml`（方案与候选数）由脚本生成，
在文件末尾追加的规则会在重复安装时保留；其他修改会先备份为 `.bak` 再替换。
雾凇拼音通过 Plum 的旧模式（`plum_legacy=1`）安装，重复安装会直接更新词库和方案文件；
Plum 2.0 默认的 `rime-cli` 会拒绝覆盖此前安装的文件。
脚本保留 `im-config -n fcitx5`，同时在 `${XDG_CONFIG_HOME:-~/.config}/autostart/`
写入 `org.fcitx.Fcitx5.desktop`，登录时执行 `/usr/bin/fcitx5 -d`。
“启动应用程序”中可查看名为 **Fcitx 5** 的自启项；可注销后重新登录，
通过 `pgrep -a -x fcitx5` 验证进程是否自动启动。

统一入口会将组件名之后的参数原样传递给对应安装器。运行
`./setup.sh help` 可查看完整帮助。不指定组件时会按开发环境优先的顺序安装全部组件：
Mirrors、Git、Fonts、Zsh、Node.js/npm、AI Tools、Design Libs、Rust、Ruby、C/C++、Docker、Python、Python Tools（Miniconda/uv）、Hugging Face、Simulators、Extras、Hardware Test、Fcitx 5 Rime。Mirrors
排在最前，使后续组件的包下载直接走国内镜像；由于 Zsh 脚本会生成 `~/.zshrc`，它会在
Node.js、Rust、Ruby、C/C++ 和 Python Tools 之前运行，避免后续写入的 Shell 配置被覆盖。Rust 会在
Ruby 之前安装，Ruby 构建时会优先加载 rustup 管理的 Cargo 环境。`all` 模式会先统一运行一次
`apt-get update`，然后让各组件跳过自己的重复包索引更新；当 Mirrors 未被 `--skip` 跳过时，
这次预更新会交给 Mirrors 组件（它先换源再刷新索引，避免用官方源做无谓的首次更新）；
Node.js 添加 NodeSource 仓库后仍会再次刷新包索引。

Mirrors 脚本将 apt、pip、uv 与 conda 的软件源统一配置为清华 TUNA，仅保留清华源，
不再支持 `MIRROR_PROVIDER` 或单项镜像地址环境变量覆盖。运行 `./setup.sh mirrors`
即可配置；全量安装也会自动执行。

- **apt**：扫描 `/etc/apt/sources.list` 与 `/etc/apt/sources.list.d/` 下的 `*.list`、
  `*.sources`（含 Ubuntu 24.04 / Debian 12 的 deb822 格式），将 `archive.ubuntu.com`
  （含 `cn.archive.ubuntu.com` 等国家子域名）、`security.ubuntu.com`、`ports.ubuntu.com`
  （arm64 等架构）、`deb.debian.org`、`security.debian.org` 替换为镜像域名并升级为
  HTTPS，路径保持不变；换源后执行一次 `apt-get update`。脚本可重复运行且幂等，
  不含官方域名的源文件（如第三方仓库）保持不变。
- **pip**：写入 `${XDG_CONFIG_HOME:-$HOME/.config}/pip/pip.conf`（XDG 标准位置）。
- **uv**：写入 `${XDG_CONFIG_HOME:-$HOME/.config}/uv/uv.toml`，使用 `[[index]]` 和
  `default = true` 将清华 PyPI 镜像设为默认索引，适用于 `uv pip`、`uv sync`、`uv run`
  和 `uvx`；uv 尚未安装时也可提前配置。配置格式参考
  [uv 官方文档](https://docs.astral.sh/uv/configuration/files/)和
  [清华 PyPI 镜像说明](https://mirrors.tuna.tsinghua.edu.cn/help/pypi/)。
- **conda**：写入 `~/.condarc`，镜像化 `defaults` 的 `main`/`r` 渠道，并把 `conda-forge`、
  `pytorch` 指向镜像；若 conda 已安装，会清空索引缓存。conda 尚未安装时配置同样写入，
  待 Miniconda 安装后即生效。

pip、uv、conda 的上述配置文件由脚本重写，已有自定义配置请先备份。
uv 的项目配置、环境变量或命令行参数仍可覆盖用户级镜像设置。

Git 脚本通过系统 apt 源安装 `git`、`ca-certificates` 和 `openssh-client`，支持 HTTPS
与 SSH 访问远程仓库，安装后输出 Git 版本。可单独运行 `./setup.sh git` 或
`./scripts/installers/install-git.sh`；全量安装时在 Mirrors 之后运行。
脚本会将当前用户的全局 `credential.helper` 设置为 `store`，替换已有的全局凭据助手配置。
使用 HTTPS 仓库地址时，首次认证输入用户名和访问令牌（Token），认证成功后 Git 会保存凭据，
后续自动复用。凭据以明文保存，通常位于 `~/.git-credentials`，请勿提交或共享该文件；
Token 过期或撤销后需要重新认证。

字体脚本默认安装 DejaVu、Liberation、Fira Code、JetBrains Mono、Cascadia
Code、Noto（含扩展、等宽、CJK 和彩色 Emoji）、Carlito、Caladea，以及用于
LaTeX 和数学排版的 Latin Modern 与 STIX。可以使用以空格分隔的
`FONT_PACKAGES` 环境变量覆盖默认包列表。软件源没有 Cascadia Code 时（如 Debian 12）自动跳过该字体。

Zsh 脚本安装 Oh My Zsh 和语法高亮插件，并生成基础 Shell 与历史记录配置。
已有的 `~/.zshrc` 以脚本生成的内容开头时保持不变，其他组件或用户追加在末尾的配置会保留；
否则先备份为 `~/.zshrc.bak`（已存在时依次为 `.bak.1`、`.bak.2`）再替换，需要的旧配置可从备份中找回，
各组件的 PATH 与初始化配置也可通过重新运行对应组件恢复。插件列表中还包含
`conda-zsh-completion`（来自 `conda-incubator/conda-zsh-completion`），为
`conda` 提供 Tab 补全（子命令、环境名、包名）。该插件在 `conda init` 注册的
`conda` 函数上同样生效；conda 未安装时仅在按 Tab 时返回空，不影响 Shell 启动。

Zsh 组件同时安装 [ShellCheck](https://www.shellcheck.net)，用于检查 sh/bash 脚本（不支持 Zsh 语法）。
本地可按 CI 规则检查本仓库：

```bash
shellcheck -x -S error setup.sh scripts/lib/*.sh scripts/installers/*.sh vendor/download-installers.sh
```

`install-python-tools.sh` 安装 Miniconda 和 uv，统一入口为 `./setup.sh python-tools`。
保留 `miniconda`、`conda` 作为组件别名，也支持在 `--skip` 中使用这些别名。
脚本会在 Miniconda 安装成功后设置 `auto_activate: false`，避免启动
Shell 时自动进入 base 环境，并根据当前 Shell 运行对应的 `conda init`。不传
参数时默认以非交互方式安装到 `$HOME/miniconda3`；安装器按本机架构选择 x86_64 或 aarch64 版本；如果该目录已存在，则自动
使用更新模式，便于重复运行。`vendor/` 中的安装器不比已安装的 conda 新时跳过更新，避免降级；
需要新版本时可先重新下载安装器，或运行 `conda update -n base conda`。
旧版换源脚本在 `~/.condarc` 中写入的 `auto_activate_base` 会被移除，它与 `auto_activate` 并存时 conda 会报错退出。
该组件还安装 uv/uvx，使用 [uv 官方独立安装器](https://docs.astral.sh/uv/configuration/installer/)，
默认安装到 `$HOME/.local/bin`，通过 `UV_INSTALL_DIR` 可指定其他绝对路径。
目标目录已有可执行的 `uv` 和 `uvx` 时复用，否则重新下载安装；下载需要 curl 或 wget。
uv 独立于 Conda 环境，脚本会添加其命令路径，并在安装结束验证 Conda、uv 和 uvx 的版本。

```bash
./setup.sh python-tools
# 自定义 uv 和 Miniconda 的安装目录
UV_INSTALL_DIR="$HOME/tools/uv" ./setup.sh python-tools -b -p "$HOME/tools/miniconda3"
```

Node.js、AI Tools、Rust、Ruby、Python Tools、Hugging Face 和 Simulators 安装脚本会将各自的 PATH 与初始化配置
写入当前用户登录 Shell 的配置文件：Zsh 使用 `~/.zshrc`，Bash 使用 `~/.bashrc`，
其他 Shell 回退到 `~/.profile`。登录 Shell 从账户数据库（`getent passwd`）读取，
因此 `./setup.sh all` 中 Zsh 组件执行 `chsh` 后，后续组件会写入 `~/.zshrc`。如需修改默认目录，仍可向官方安装器传入
`-p` 参数。

Rust 和 Python Tools 组件依赖 `vendor/` 中的上游安装器。安装器不存在时，对应
组件会自动从官方地址下载。也可以提前手动下载：

```bash
./vendor/download-installers.sh
./vendor/download-installers.sh rust
./vendor/download-installers.sh miniconda
```

Hugging Face 由独立的 `hugging-face` 组件安装，别名为 `hf` 和 `huggingface`。
脚本使用 uv 将 `huggingface_hub` 安装到隔离的工具环境，提供官方
[`hf` CLI](https://huggingface.co/docs/huggingface_hub/guides/cli)，重复运行会升级到最新版本。
先运行 `./setup.sh python-tools` 安装 uv；`all` 模式已按此依赖顺序执行，
可用 `--skip hugging-face` 跳过。独立运行时也支持 PATH 中已有的 uv，
或通过 `UV_INSTALL_DIR` 指定其目录。

```bash
./setup.sh hugging-face
# 也可运行 ./setup.sh hf 或 ./scripts/installers/install-hugging-face.sh
# 打开新终端后：
hf --help
hf auth login
hf download gpt2 config.json
```

脚本会将 uv 工具命令目录加入当前 Shell 的配置文件，并执行 `hf version` 与
`hf --help` 验证；不自动登录或下载模型。Python 项目如需导入 `huggingface_hub`，
仍需在项目自己的环境中安装该依赖。

仿真器由独立的 `simulators` 组件安装，目前仅包含 MuJoCo，支持 `mujoco` 别名。
`all` 模式包含此组件，可用 `--skip simulators` 或 `--skip mujoco` 跳过。
脚本面向 Debian/Ubuntu 的 amd64、arm64，默认安装 MuJoCo `3.15.0`。
从 [官方 Release](https://github.com/google-deepmind/mujoco/releases) 下载对应架构的
Linux `.tar.gz` 和 `.sha256`，校验通过后使用 sudo 安装到 `/opt/mujoco`，不创建版本子目录。
包内包含原生 `simulate` 查看器、动态库、开发头文件及示例模型，不依赖 Python 环境。
重复运行会重新下载、校验并更新固定安装目录内的文件。

脚本通过 APT 安装下载、解压和桌面渲染依赖，直接使用官方 `simulate` 查看器，
传入模型路径时加载指定模型；查看器需要桌面会话。
安装末尾通过包内 `testspeed` 执行 100 次物理步进验证，不要求显示服务器。

环境配置写入当前用户登录 Shell 配置文件（Zsh 为 `~/.zshrc`）中的 MuJoCo 配置块，重复运行会更新该配置块。
配置包含 `/opt/mujoco/bin` 的 `PATH` 和指向 `/opt/mujoco` 的 `MUJOCO_DIR`；
同时移除旧版 `mujoco/env.sh` 的加载入口。
原生程序通过自身相对路径加载引擎库。

```bash
./setup.sh simulators
# 也可运行 ./setup.sh mujoco 或 ./scripts/installers/install-simulators.sh
source ~/.zshrc  # Bash 登录 Shell 为 ~/.bashrc
simulate "$MUJOCO_DIR/model/humanoid/humanoid.xml"
simulate /path/to/model.xml

# 可覆盖版本与安装目录（目录必须为绝对路径）
MUJOCO_VERSION=3.15.0 MUJOCO_INSTALL_ROOT=/opt/mujoco ./setup.sh simulators
```

C/C++ 项目可使用 `$MUJOCO_DIR/include` 中的头文件和 `$MUJOCO_DIR/lib` 中的动态库。
Python 项目按需在自己的 Conda/venv 中执行 `pip install mujoco`；本脚本不创建 venv，
也不提供 `mujoco-python` 入口。

Extras 脚本安装常用拓展程序：

- **bubblewrap** — 非特权容器运行时，为 Flatpak 提供沙箱隔离，并配置内核 user namespaces 及 AppArmor 豁免
- **Hardinfo2** — 系统硬件信息与基准测试工具（apt；软件源未提供时，如 Ubuntu 22.04/24.04，从
  [官方 Release](https://github.com/hardinfo2/hardinfo2/releases) 查找最新的安装包，找不到或下载失败时给出警告并继续安装其他程序）
- **Tabby** — 多标签 SSH、串口终端与 SFTP 客户端；从
  [官方 Release](https://github.com/Eugeny/tabby/releases/tag/v1.0.235) 下载 DEB 后由 APT 安装依赖。
  默认版本为 `1.0.235`，支持 amd64、arm64、armhf，可通过 `TABBY_VERSION` 指定其他版本
  （例如 `TABBY_VERSION=1.0.235 ./setup.sh extras`）。不添加 Tabby 软件源，后续升级需指定新版本重跑。
- **System Monitor** — GNOME 系统资源监控器（apt）
- **indicator-sysmonitor** — 顶栏显示 CPU/内存/网络等指标的指示器（`ppa:fossfreedom/indicator-sysmonitor`）
- **ubuntu-restricted-extras** — 多媒体编解码器、微软字体等受限组件（apt，预接受 EULA）
- **VLC** — 多媒体播放器（apt）
- **lm-sensors / nvme-cli / smartmontools** — 硬件温度、NVMe 与磁盘健康监控（apt）
- **net-tools** — 经典网络工具（apt）
- **GParted / Baobab / ncdu** — 分区、磁盘用量分析与目录占用分析（apt）
- **p7zip-full / 7zip-rar / unrar** — 压缩归档支持（apt；Ubuntu 22.04 使用旧包名 `p7zip-rar`）
- **Blueman** — 蓝牙设备管理器（apt）
- **Flameshot** — 截图工具（apt）
- **GNOME Tweaks** — GNOME 高级设置工具（apt）
- **GNOME Shell Extension Manager** — 浏览与管理 GNOME 扩展（apt）
- **curl** — 命令行 HTTP 客户端（apt）
- **wget** — 命令行下载工具（apt）
- **Pinta** — 轻量图像编辑器（Flatpak）
- **CloudCompare** — 3D 点云与网格查看、处理工具（Flatpak；Flathub 仅提供 x86_64 构建，其他架构自动跳过）
- **Mission Center / Loupe** — 现代系统资源监控器与图片查看器（Flatpak）

Extras 会将 `scripts/helpers/system_status.py` 安装到
`~/.local/lib/indicator-sysmonitor/system_status.py`，并配置 indicator-sysmonitor
每 3 秒显示一行：`CPU 6% 33°C 20W · RAM 54% │ GPU 10% 54°C 72W · VRAM 25%`。
CPU 组依次为占用率、温度、封装功耗，末尾 `RAM` 为内存占用率；GPU 组依次为占用率、温度、功耗，
末尾 `VRAM` 为显存容量占用率。
采集使用系统 Python 与 `python3-psutil`，每次只调用一次 `nvidia-smi` 查询 GPU 0。
需要已安装 NVIDIA 驱动；缺失或不可用的指标显示 `N/A`。CPU 温度支持 Intel
`coretemp` 与 AMD `k10temp`。
CPU 功耗根据 [Linux powercap](https://docs.kernel.org/power/powercap/powercap.html)
中 `package-0` 的 RAPL 能量差计算，复用 CPU 占用率的 0.2 秒采样窗口；
接口不存在或当前用户无读取权限时显示 `N/A`。GPU 功耗读取 `nvidia-smi` 的 `power.draw`。

较新的内核为缓解 RAPL 功耗侧信道攻击（PLATYPUS，CVE-2020-8694），默认只允许 root 读取
`energy_uj`，此时 CPU 功耗显示 `N/A`。Extras 默认写入 `/etc/udev/rules.d/99-powercap.rules`，
使所有用户可读 RAPL 能量计数，立即对现有设备生效并在开机后自动重新应用，状态栏因此默认显示
CPU 功耗。这会让本机的其他用户和进程也能读取功耗数据，重新引入上述侧信道风险；多用户或共享
机器上可设置 `EXTRAS_RAPL_READABLE=0` 跳过，此时不修改权限，也不会删除已有规则。

```bash
# 不放开 RAPL 读取权限
EXTRAS_RAPL_READABLE=0 ./setup.sh extras
```

配置写入 `~/.indicator-sysmonitor.json`，
保留其他传感器，并在 `${XDG_CONFIG_HOME:-~/.config}/autostart/` 创建登录自启项；
重复安装会重新应用上述显示格式、刷新间隔和自启设置。
安装后启动或重启 indicator-sysmonitor 生效，也可单独运行采集脚本检查输出：

```bash
/usr/bin/python3 ~/.local/lib/indicator-sysmonitor/system_status.py
```

Hardware Test 由独立的 `hardware-test` 组件安装（别名 `stress`、`ras`），可用 `--skip hardware-test` 跳过。
脚本通过 APT 安装以下工具，并启用 `rasdaemon.service`；不会自动运行任何压测：

- **stressapptest** — 内存与总线压测，适合暴露内存和内存控制器的不稳定
- **stress-ng** — CPU、内存、缓存、IO 等综合压力测试
- **memtester** — 在运行中的系统内检测内存
- **fio** — 磁盘性能测试
- **rasdaemon** — 记录 ECC 内存错误（EDAC）、CPU 机器检查异常（MCE）等硬件错误

`mcelog` 在新版 Ubuntu 中已由 rasdaemon 取代，`edac-utils` 的功能由 `ras-mc-ctl` 覆盖，均不安装。
`lm-sensors`、`smartmontools`、`nvme-cli` 已由 Extras 安装。没有 ECC 内存或 EDAC 驱动未加载时，
`ras-mc-ctl --status` 会报告驱动未加载，属于正常情况，MCE 等错误仍会记录。
未以 systemd 启动的环境（如容器）会跳过启用服务。

```bash
./setup.sh hardware-test
stressapptest -s 3600 -M 8192        # 压测 8 GiB 内存 1 小时，结尾输出 PASS/FAIL
stress-ng --cpu 0 --vm 2 -t 10m      # 所有 CPU 核心加 2 个内存进程，压测 10 分钟
sudo ras-mc-ctl --summary            # 查看已记录的硬件错误汇总
sudo ras-mc-ctl --errors             # 查看错误明细
```

Ruby 脚本通过 Git 安装 rbenv 和 ruby-build，默认自动选择 Ruby 3.4 维护分支
中的最新补丁版，并根据当前 Shell 写入 rbenv 初始化配置。可通过
`RUBY_SERIES`、`RUBY_VERSION` 和 `RBENV_ROOT` 覆盖默认分支、Ruby 版本与安装
目录。正式版构建时默认使用 `--with-baseruby=no`，不借用已安装的 Ruby，避免升级同系列版本时失败；
可通过 `RUBY_CONFIGURE_OPTS` 追加或覆盖编译选项。

C/C++ 脚本安装一套完整的构建环境，覆盖 Linux 用户态（amd64/arm64/armhf/riscv64）与裸机/嵌入式（RISC-V、ARM Cortex-M）两类目标：

- **本机工具链**：`build-essential`（gcc/g++/make）、`cmake`、`ninja-build`、
  `pkg-config`、`ccache`、`binutils`。
- **clang 工具链**：`clang`、`clang-format`、`clang-tidy`、`clangd`、`lld`。
- **调试与静态分析**：`gdb-multiarch`（替代普通 gdb，可调试任意架构）、`valgrind`、`cppcheck`。
- **本机常用开发库**：`libboost-all-dev`（完整 Boost 开发库）、`zlib1g-dev`、`libssl-dev`、
  `libcurl4-openssl-dev`、`nlohmann-json3-dev`、
  `libfmt-dev`、`libspdlog-dev`、`libsqlite3-dev`、`libeigen3-dev`、`libgtest-dev`/`libgmock-dev`、
  `catch2`、`libxml2-dev`、`libyaml-cpp-dev`、`libbenchmark-dev`、`liblz4-dev`、`libzstd-dev`。
  设 `CPP_COMMON_LIBS=0` 可跳过。
- **Linux 交叉工具链**：为目标架构列表中与主机不同的每个架构安装 `binutils-<triplet>`、
  `gcc-<triplet>`、`g++-<triplet>`（如 `aarch64-linux-gnu-g++`、`riscv64-linux-gnu-g++`、
  `arm-linux-gnueabihf-g++`），并随依赖拉入对应架构的 `libc6-dev-<arch>-cross` 与
  `libstdc++-dev`（即完整 sysroot）；主机架构使用本机 gcc/g++，不重复安装交叉包。
- **裸机/嵌入式工具链**：`gcc-riscv64-unknown-elf`（+ `binutils`、`picolibc`，且自带
  `riscv64-unknown-elf-g++`）、`gcc-arm-none-eabi`（+ `binutils`、`libnewlib`、
  `libstdc++-arm-none-eabi-newlib`）。设 `CPP_BAREMETAL=0` 可跳过。
- **验证**：安装末尾会对每个 Linux 目标架构编译一段 C++ 并用 `file` 确认产物架构，再对裸机
  编译器用 `-c` 编译目标文件做冒烟测试（裸机完整链接需启动代码与链接脚本，故仅编译不链接）。
  缺少工具或任一编译失败时，列出全部结果后返回非零退出码。

默认 Linux 目标架构为 `amd64 arm64 armhf riscv64`，可通过 `CPP_TARGETS` 环境变量覆盖（空格分隔的
dpkg 架构名，支持 `amd64`/`arm64`/`armhf`/`riscv64`）。例如仅装 arm64 交叉：

```bash
CPP_TARGETS="amd64 arm64" ./setup.sh cpp
```

Docker 脚本通过清华 TUNA 的 `docker-ce` 镜像源安装 Docker Engine，可运行 `./setup.sh docker`
或 `./scripts/installers/install-docker.sh`；`all` 模式在 C/C++ 之后运行，可用 `--skip docker` 跳过。

- **冲突包**：按 Docker 官方文档卸载已安装的 `docker.io`、`docker-doc`、`docker-compose`、
  `docker-compose-v2`、`podman-docker`、`containerd`、`runc`。使用 `apt-get remove`，
  `/var/lib/docker` 中已有的镜像、容器和卷会保留。
- **APT 源**：从镜像站下载签名密钥，确认其中只有 Docker 官方主密钥（指纹
  `9DC8 5822 9FC7 DD38 854A E2D8 8D81 803C 0EBF CD88`）后写入 `/etc/apt/keyrings/docker.asc`，
  并以 deb822 格式写入 `/etc/apt/sources.list.d/docker.sources`（Ubuntu 衍生版使用 `UBUNTU_CODENAME`）。
- **软件包**：`docker-ce`、`docker-ce-cli`、`containerd.io`、`docker-buildx-plugin`、
  `docker-compose-plugin`，安装后启用并启动 `docker` 与 `containerd` 服务。
  重复安装时软件包没有变化且服务正常则不重启，不影响运行中的容器。
- **daemon.json**：合并更新 `/etc/docker/daemon.json`，只管理 `log-driver`、`log-opts` 与
  `registry-mirrors`，保留其他已有配置；新配置经 `dockerd --validate` 校验后才替换，内容变化时重启服务。
  默认启用 json-file 日志轮转（`DOCKER_LOG_MAX_SIZE=10m`、`DOCKER_LOG_MAX_FILE=3`）。
- **docker 组**：默认将当前用户加入 `docker` 组，重新登录或运行 `newgrp docker` 后无需 sudo。
  docker 组成员等同 root 权限；设 `DOCKER_ADD_USER=0` 可跳过。
- **镜像加速**：Docker Hub 拉取默认不配置加速地址；需要时用空格分隔的 `DOCKER_REGISTRY_MIRRORS`
  指定，已有的 `registry-mirrors` 在未设置该变量时保持不变。

```bash
./setup.sh docker
# 配置镜像加速并跳过 docker 组
DOCKER_REGISTRY_MIRRORS="https://mirror.example.com" DOCKER_ADD_USER=0 ./setup.sh docker
```

Python 脚本通过 APT 安装系统 Python 与常用开发包，可运行 `./setup.sh python` 或
`./scripts/installers/install-python.sh`。`all` 模式会包含此组件，可用 `--skip python` 跳过。

- **基础工具**：`python3`、`python3-pip`、`python3-venv`、`python3-dev`、
  `python3-setuptools`、`python3-wheel`。
- **网络与解析**：`python3-requests`、`python3-aiohttp`、`python3-yaml`、`python3-bs4`、`python3-lxml`。
- **数据与图像**：`python3-numpy`、`python3-scipy`、`python3-pandas`、`python3-matplotlib`、
  `python3-pil`（Pillow）、`python3-openpyxl`。
- **命令行与系统信息**：`python3-tqdm`、`python3-rich`、`python3-click`、`python3-psutil`。
- **测试与交互**：`python3-pytest`、`python3-pytest-cov`、`python3-ipython`。

包版本由当前 Debian/Ubuntu 软件源决定，Ubuntu 需启用 `universe`。
安装结束会检查所有包的安装状态，并输出 `/usr/bin/python3` 的版本；检查失败时返回非零退出码。
这些包供系统 Python 使用，Conda 和普通 venv 默认不会继承。需要在 venv 中使用系统包时，
可运行 `/usr/bin/python3 -m venv --system-site-packages .venv`。

Node.js/npm 脚本会通过 NodeSource 源安装 Node.js 与 npm，并全局安装前端工具链
（pnpm、yarn、typescript、eslint、prettier），同时通过 GitHub 官方 apt 源安装 `gh`（GitHub CLI）。

设计用色彩库由独立的 `design-libs` 组件安装（别名 `design`），需先装好 `npm` 组件，
可用 `--skip design-libs` 跳过。脚本通过 npm 全局安装
[Radix Colors](https://www.radix-ui.com/colors)（`@radix-ui/colors`，色板）、
[Leonardo](https://leonardocolor.io)（`@adobe/leonardo-contrast-colors`，按目标对比度生成配色）
和 [Color.js](https://colorjs.io)（`colorjs.io`，色彩空间转换与色差计算），重复运行会升级到最新版本。
它们都没有命令行入口，文件位于 `$(npm root -g)/<包名>`；全局安装便于查阅和本地引用，
项目中使用仍应执行 `npm install <包名>` 加入依赖。

AI 工具由独立的 `ai-tools` 组件安装，需先装好 `npm` 组件。脚本依次安装基础依赖、
Codex/ast-grep、Claude Code 和 OpenCode，再配置 Codex 和两端共享的工作规范、注册 MCP、安装 CC Switch 并验证环境。
`@openai/codex@latest` 与 `@ast-grep/cli@latest` 由 npm 全局安装
（`@ast-grep/cli` 提供 `ast-grep` 命令；脚本会删除其已弃用的 `sg` 别名，避免遮蔽系统的 `/usr/bin/sg`），OpenCode 由官方安装脚本
`https://opencode.ai/v2/install` 安装到 `~/.opencode/bin`，PATH 由本脚本写入登录 Shell 的配置文件。

脚本为 OpenCode 和 Codex 注册两个 MCP 服务器，只新增缺失项，不覆盖已有配置。Context7 用远程
`https://mcp.context7.com/mcp`，Playwright 用本地 stdio `npx -y @playwright/mcp@latest`，两者均可直接使用，无需登录。

- **OpenCode**：通过 `opencode mcp add --global` 写入全局 `opencode.json[c]` 的 `mcp` 段，保留 JSONC 注释。
  项目目录中的 `opencode.json` 不受影响，也不视为已完成全局配置。
- **Codex**：Playwright 用 `codex mcp add` 注册。该命令添加 Context7 时会打开浏览器等待登录，因此 Context7 直接写入
  `config.toml` 的 `[mcp_servers.context7]`，修改前备份原文件。如需登录 Context7 账号，运行 `codex mcp login context7`。

Claude Code 也由 `ai-tools` 组件通过[官方原生安装器](https://code.claude.com/docs/en/setup)
`curl -fsSL https://claude.ai/install.sh | bash` 安装，命令位于 `~/.local/bin/claude`。
脚本会将 `~/.local/bin` 加入当前进程的 PATH，并在当前登录 Shell 对应的配置文件中
补充 PATH 配置（重复运行不会重复追加相同配置），随后检查 `claude --version`。
运行 `./setup.sh ai-tools` 安装；完成后打开新终端，执行 `claude` 并按提示登录。

`ai-tools` 同时安装 [CC Switch](https://github.com/farion1231/cc-switch) 桌面应用。每次运行通过
GitHub `releases/latest` 的重定向解析最新正式版，不固定版本号。脚本按 amd64 / arm64 架构下载
该版本的官方 DEB，校验包名和架构后交由 APT 安装依赖，并在退出时清理临时文件。
CC Switch 需要 glibc 2.35+ 和 WebKitGTK 4.1（如 Ubuntu 22.04+ / Debian 12+）。
安装后可从应用菜单启动，或在桌面会话运行 `cc-switch`。

### 自定义 Codex 配置

**新机器的默认值**集中在 [config/codex/config.toml](config/codex/config.toml)。
按文件里的中文注释修改主模型、推理强度、上下文窗口、自动压缩阈值、权限和子代理设置。
运行 `./setup.sh ai-tools` 时，安装器会读取模板，初装会保留注释和排版。

修改后可在仓库根目录检查 TOML 语法、字段名和取值。这条命令只读模板，不安装软件或访问个人配置。

```bash
/usr/bin/python3 -I scripts/helpers/configure_codex.py --check
```

**已安装的机器**直接编辑 `${CODEX_HOME:-$HOME/.codex}/config.toml`。
重装按 **非空环境变量 > 本机已有值 > 仓库模板** 取值。修改模板只影响初装和缺失项，
已有的自定义设置及关闭的功能会保留。模板中注释掉的键不会补写，仍可用环境变量单独设置。

脱离仓库运行时，把 `install-ai-tools.sh`、[configure_codex.py](scripts/helpers/configure_codex.py)
和模板 `config.toml` 放在同一目录，并与目标配置目录分开。缺少文件时会在安装前退出。

模板支持下表中的设置。布尔值在 TOML 中写成 `true` 或 `false`，对应环境变量使用
`enabled` 或 `disabled`。上下文窗口和自动压缩阈值以 token 为单位，和并发数一样使用正整数。
模型名不能包含双引号、反斜杠或换行。
模型和推理档位的实际可用性以当前客户端和账户为准。

| 模板中的配置项 | 覆盖该项的环境变量 |
|---|---|
| `model` | `CODEX_MODEL` |
| `model_reasoning_effort` | `CODEX_REASONING` |
| `model_context_window` | `CODEX_CONTEXT_WINDOW` |
| `model_auto_compact_token_limit` | `CODEX_AUTO_COMPACT_TOKEN_LIMIT` |
| `service_tier` | `CODEX_SERVICE_TIER` |
| `approval_policy` | `CODEX_APPROVAL` |
| `sandbox_mode` | `CODEX_SANDBOX` |
| `sandbox_workspace_write.network_access` | `CODEX_NETWORK` |
| `features.memories` | `CODEX_MEMORIES` |
| `agents.enabled` | `CODEX_AGENTS_ENABLED` |
| `agents.max_concurrent_threads_per_session` | `CODEX_AGENTS_MAX_THREADS` |
| `agents.default_subagent_model` | `CODEX_SUBAGENT_MODEL` |
| `agents.default_subagent_reasoning_effort` | `CODEX_SUBAGENT_REASONING` |
| `agents.interrupt_message` | `CODEX_AGENTS_INTERRUPT_MESSAGE` |
| `memories.extract_model` | `CODEX_EXTRACT_MODEL` |
| `memories.consolidation_model` | `CODEX_CONSOLIDATION_MODEL` |

**初装默认不启用沙箱，也不请求命令审批**。Codex 可以在当前用户权限内直接执行命令、读写文件，
仅适合可信的个人工作站。如需限制写入范围并启用按需审批，可运行以下命令。

```bash
CODEX_APPROVAL=on-request CODEX_SANDBOX=workspace-write ./setup.sh ai-tools
```

顶层 `network_access` 会迁移到 `[sandbox_workspace_write]`，只在 `workspace-write` 模式下生效。
`[agents]` 里的 `max_threads` 会迁移为 `max_concurrent_threads_per_session`。
新旧键同时存在时优先使用新键。自定义指令、代理角色和其他配置会保留。

用 `agents.enabled` 或 `CODEX_AGENTS_ENABLED` 控制子代理。重装时，安装器会移除旧模板中的
`features.multi_agent = true`，保留显式设置的 `false`，以免重新启用 V1 回退。

脚本用系统 Python 的 `tomllib` 校验模板、原文件和合并结果。系统 Python 低于 3.11 时，
独立检查需要 `python3-tomli`，安装器会通过 APT 补装。基础配置无变化时跳过写入和备份。
有变化时先写临时文件，将已有配置依次备份为 `config.toml.bak`、`config.toml.bak.1` 等，
再原子替换原文件。校验、写入或备份失败时停止，保留原文件。

### Codex 与 OpenCode 共用全局工作规范

`ai-tools` 使用 [config/codex/AGENTS.md](config/codex/AGENTS.md) 作为安装模板。
两端共用本机文件中的 Git 授权、验证和协作规则，各自的模型及权限配置仍由各工具管理。

- Codex 主文件默认为 `~/.codex/AGENTS.md`，设置 `CODEX_HOME` 后使用该目录。首次安装复制模板，已有文件保留，内容不同时提示用 `diff -u` 比较。
- OpenCode 默认在 `~/.config/opencode/AGENTS.md` 创建指向主文件的软链接。设置 `OPENCODE_CONFIG_DIR` 时优先使用该目录，否则使用 `${XDG_CONFIG_HOME:-$HOME/.config}/opencode`。
- 重跑时保留正确的链接。已有独立文件、指向其他位置的链接或失效链接时，安装器保留原路径并提示核对，不自动接管。没有可读的 Codex 主文件时跳过链接。

修改本机规则时编辑 Codex 主文件。更新仓库模板后，已安装的机器需比较并合入需要的改动。
切换 `CODEX_HOME` 后请核对链接目标。Codex 的 `AGENTS.override.md` 可覆盖其默认规则，项目级约束仍放在各项目的 `AGENTS.md` 中。

## 维护约定

- `config/codex/` 中的 `config.toml` 维护安装默认值，`AGENTS.md` 维护全局协作规范。
- `vendor/` 用于保存上游发布的原始安装器。安装器文件不提交到 Git 仓库，
  通过 `vendor/download-installers.sh` 下载。
- `scripts/installers/` 保存各组件的安装流程、默认配置和对官方安装器的封装。
- `scripts/helpers/configure_codex.py` 负责校验模板、解析环境变量和合并已有配置，
  `--add-mcp` 用于补充缺失的远程 MCP 服务。
- `scripts/lib/` 保存系统检查、步骤输出、APT 更新、Shell 配置选择和配置文件备份等公共函数，
  通过 `common.sh` 统一加载。
- 组件信息集中在 `setup.sh` 顶部的 `COMPONENT_TABLE`（标准名、安装脚本、别名、是否需要 APT
  索引、说明），表中顺序即 `all` 模式的安装顺序；帮助、`list`、别名解析、`--skip` 与命令分派
  均由该表生成。新增组件时只需在表中加一行，并更新本文件的目录说明。
- 别名既可用于 `--skip`，也可直接作为组件名运行（如 `./setup.sh c++`、`./setup.sh hf`）。
- 修改脚本后运行 `python3 -m unittest discover -s tests`。测试使用临时 HOME，`tests/sandbox.py` 用桩命令代替
  sudo、APT 和下载等操作，不访问网络，也不修改系统；新增测试可继承其中的 `SandboxTestCase`。
  `install-ai-tools.sh`、`install-cpp.sh`、`install-docker.sh`、`install-extras.sh`、`install-mirrors.sh`、
  `install-python-tools.sh`、`install-ruby.sh` 被 source 时只定义函数、不执行安装，供测试调用；GitHub Actions
  （`.github/workflows/ci.yml`）会执行 Bash 语法检查、ShellCheck（error 级别）、单元测试和入口冒烟测试。
