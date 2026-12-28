# 联调与验收记录

本目录属于开发验证包，产品测试主机只需要独立的 host 包。所有指令从完整工程的根目录执行。测试不会连接真实 CodeAgent。保持默认 Python 断言开启，不要使用 -O 运行。

## 1　无网络单元测试

```text
python -B -X utf8 tests/test_contract.py -v
```

覆盖同 ID 重试及冲突、站点隔离、拒绝 Shell 与额外路径、答复审核与内部字段过滤、反馈与制品绑定、重复用例和空套件、未知状态不重复开发、适配器参数映射和明显格式错误的制品。

## 2　真实 SSH 回环加模拟服务

在隔离 Python 环境安装测试依赖。还需 OpenSSH 客户端、CMake 和 C 编译器。测试只绑定 127.0.0.1，使用临时身份和临时 known_hosts。Windows 上仅对本次测试生成的私钥限制 ACL，未修改用户的常用密钥。测试服务器使用 AsyncSSH 模拟受限入口，本机使用 OpenSSH 客户端。

```text
python -m pip install -r tests/requirements.txt
cmake -S tests/demo -B build-demo -DCMAKE_BUILD_TYPE=Release
cmake --build build-demo --config Release
```

Visual Studio 多配置生成器对应的命令如下。

```text
python -B -X utf8 tests/loopback.py http build-demo/Release/probe.exe
python -B -X utf8 tests/loopback.py mcp build-demo/Release/probe.exe
python -B -X utf8 tests/direct_loopback.py build-demo/Release/probe.exe
python -B -X utf8 tests/direct_loopback.py build-demo/Release/probe.exe --mode http
python -B -X utf8 tests/direct_loopback.py build-demo/Release/probe.exe --mode mcp
```

direct_loopback 使用实际的 start 与 connect 命令、临时用户目录、临时端口。默认用 inbox，不需要预写任何 JSON，覆盖输入错误配对码、拒绝重复配对、禁止其他命令、提问答复、发布下载、运行和反馈、MCP 无配置调用、重启免输码、服务器密钥变化和重新配对。另两种模式启动模拟服务，覆盖现有配置自动识别项目和站点、自动投递与回传。测试码由测试进程通过标准输入交给客户端，不记录在命令行。

Linux x64 单配置生成器可将二进制路径替换为 build-demo/probe。测试脚本目前只适配 Windows x64 和 Linux x64。真实运行器可另外配置 ARM 和外接设备。不要传入来源不明的程序，测试会执行该文件。

## 3　Windows 与 Linux 联调

在 WSL2 Ubuntu 22.04 x86_64 和 Windows x64 之间通过回环地址运行两端独立安装包。Linux 侧用 Zig 0.13.0 的 `zig cc -target x86_64-windows-gnu -O2 -s tests/demo/probe.c -o app.exe` 交叉编译，再用 `gcc tests/demo/probe.c -o linux-probe` 构造错误平台的对照样本。两端设置 PIP_NO_INDEX=1，使用临时用户状态和空虚拟环境目录。

1. Linux 运行 `bash start.sh 127.0.0.1 --port 任选空闲端口`。Windows 用 `.\connect.cmd 127.0.0.1 --port 同一端口` 配对。仅在支持跨系统回环的环境使用此地址。物理双机应填对方的内网 IP。
2. 依照工程首页的顺序，用问答核对中文，省略 target 请求构建。Linux 用 inspect 确认收到 windows-x64。
3. 发布 linux-probe 应返回 NOT_PE。向原任务发布 app.exe，Windows 用 fetch 下载并对比字节。显式执行 smoke，检查退出码 0 和 pass，再回传，最终状态应为 accepted。

上述步骤已在 Windows Python 3.13 和 Ubuntu Python 3.10 通过。跨机器防火墙和真实项目运行时依赖尚需在使用环境核实。

### 已执行的验收

本机 Windows x64、Python 3.13、MSVC Release、OpenSSH 客户端。HTTP 和 MCP 后端均为测试替身。测试替身复用预先编译的真实 C 程序模拟发布，不调用真实代码生成模型。

| 检查项 | 实际观察 |
|---|---|
| 离线契约检查 | 原有协议 9 项、配对 4 项、Windows 制品 2 项，共 15 项通过 |
| 内网直连 | inbox 模式通过配对、问答、传包、验证、反馈、重启重连和换钥测试。模拟 HTTP、MCP 自动投递通过 |
| 两种服务的完整链路 | build → pending → poll → review → release → fetch → run → feedback → ask → answer 均通过 |
| 文件正确性 | 原始二进制逐字节相等。对传输和本地文件分别造错，检测失败且旧缓存未被错误下载覆盖 |
| 同 ID 提交与反馈 | 服务只接到一次 build 和一次 feedback，内容变化被拒绝 |
| 本地执行 | 成功用例通过，错误预期即使退出码 0 仍判失败。超时后续用例标跳过 |
| 设备程序替身 | 退出 125 映射为环境故障，不记业务失败 |
| 答复边界 | 审核前不可见，发布后无额外 trace 字段。明显源码片段未放行 |
| 状态恢复 | 上游无法确认时保持 uncertain，无自动重复提交，核实结果后 reconcile 可恢复 |
| 本地 stdio MCP | 默认 3 个只读工具和显式开放后的 8 个工具均通过发现检查，执行了状态、报告、问答及本机验证调用 |

## 4　上线前需使用真实环境补证

- SSH 服务端实际强制命令、账号无法读仓库、不能转发或打开 SFTP、不同站点互相不可见。
- 服务鉴权、工具名、请求映射、异步工单、同请求去重、版本与发布物确实对应。
- 主机验签、受限执行账户、资源限额、日志脱敏、原始日志保留和清理策略。
- 设备身份、独占锁、断电与恢复、异常停止、测试后安全复位。
- 大包超时、主机断线和重启、交换目录故障、发布拒绝以及权限变更后的复测。
