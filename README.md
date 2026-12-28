# SDD

[C/C++ 规格驱动开发](C-Cpp-SDD/README.md) 提供六个阶段的开发 Skill、总控、模板和测试示例。[SDD Bridge](SDD-Bridge/README.md) 让服务器负责开发编译，测试机负责上机验证。测试机只需 host 目录。

## Linux 服务器与 Windows 测试机直连

两端填**对方的 IP**。下面假设 Windows 是 10.0.0.11，Linux 是 10.0.0.22。Windows 需要能访问 Linux 的 TCP 8022 端口。

| 顺序 | 位置 | 操作 |
|---|---|---|
| 1 | Linux 的 server 目录 | 执行 `bash start.sh 10.0.0.11`，保持终端运行 |
| 2 | Windows 的 host 目录 | 双击 `connect.cmd` 输入 10.0.0.22，或用 PowerShell 执行 `.\connect.cmd 10.0.0.22` |
| 3 | Windows 测试机 | 核对两端 SSH 指纹后输入 Linux 显示的 8 位配对码，看到 `"connected":true` 即成功 |

两端需要 Python 3.10+、venv 和 pip。启动脚本自动创建独立的 .venv。x64 离线包随附直连依赖，适用于常规 64 位 CPython 3.10–3.14 和 glibc 2.28+ 的 x86_64 Linux。Git 源码首次启动时从已配置的 Python 包源安装依赖。

之后 Linux 运行 `bash start.sh`，回车复用原 IP。Windows 用 `.\host.cmd doctor` 查看状态。无需改系统 sshd、SSH 配置或手填 JSON。

### 验证通信

测试机执行 `.\host.cmd ask q01 "程序支持离线启动吗？"`。默认 inbox 模式下，服务器 Agent 在 server 目录另开终端运行 `python3 gateway.py inspect q01`，核实后用 `python3 gateway.py reply q01 "核实后的公开答复"` 发布。测试机用 `.\host.cmd status q01` 查看。

### 验证构建

在 Windows 上用 `.\host.cmd build b01 "构建启动测试程序"`。省略目标时，CLI 和 MCP 按测试机系统与架构选择目标。例中 Windows x64 对应 windows-x64。Linux 端需使用项目的 Windows 交叉工具链或 Windows 构建节点，再用 `python3 gateway.py publish b01 rev-1 ./app.exe` 发布经审核的制品。

等状态为 ready 后，Windows 执行 `.\host.cmd fetch b01`。确认程序可信且适合无参数执行后，运行 `.\host.cmd run b01 smoke r01`。核对 `.\host.cmd report r01`，再用 `.\host.cmd feedback r01` 回传。服务器查看 `python3 gateway.py inspect r01`，登记后执行 `python3 gateway.py accept r01`。以上是默认收件箱示例，已配置 HTTP/MCP 的服务由适配器处理。

更多配置见 [Linux 服务端](SDD-Bridge/server/README.md) 和 [Windows 主机](SDD-Bridge/host/README.md)。
