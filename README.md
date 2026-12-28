# SDD

[C/C++ 规格驱动开发](C-Cpp-SDD/README.md) 提供六个阶段的开发 Skill、总控、模板和测试示例。[SDD Bridge](SDD-Bridge/README.md) 让服务器负责开发编译，测试机负责上机验证。测试机只需 host 目录。

## 内网直连

两端准备 Python 3.10+，在各自目录中执行一次 `python -m pip install -r requirements.txt`。示例中服务器是 10.0.0.22，测试机是 10.0.0.11。**每端都填对方的 IP**。

| 顺序 | 目录 | Windows 双击 | 命令行 |
|---|---|---|---|
| ① 服务器 | [SDD-Bridge/server](SDD-Bridge/server/README.md) | start.cmd | `python gateway.py start 10.0.0.11` |
| ② 测试机 | [SDD-Bridge/host](SDD-Bridge/host/README.md) | connect.cmd | `python host.py connect 10.0.0.22` |

保持服务器窗口打开。核对两边指纹，在测试机输入服务器显示的 8 位配对码。看到 `"connected":true` 就已接通。默认端口 TCP 8022。重启后服务器运行 `python gateway.py start`，测试机可直接执行 `python host.py doctor`。

首次试用可直接在测试机运行 `python host.py ask q01 "程序支持离线运行吗？"`。默认 inbox 模式下，服务器 Agent 在另一个终端运行 `python gateway.py inspect q01` 核对问题，再用 `python gateway.py reply q01 "已核实的公开答复"` 发布。测试机执行 `python host.py status q01` 查看结果。要自动调度已有 HTTP/MCP 服务，按[服务端说明](SDD-Bridge/server/README.md)配置业务接口。
