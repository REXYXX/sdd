# Windows 测试机

先在 Linux 启动服务。Windows 解压后进入 host 目录，**双击 connect.cmd，输入 Linux 服务器 IP**。也可以在本目录的 PowerShell 执行 `.\connect.cmd 10.0.0.22`。

请准备 64 位 Python 3.10+，含 venv 和 pip。首次启动自动创建 .venv。Windows x64 离线包包含常规 CPython 3.10–3.14 的直连依赖。Git 源码版使用本机配置的 Python 包源。无需安装 OpenSSH 客户端。已自行准备环境时可直接用 `python host.py connect 10.0.0.22`。

核对两端的 SSH 指纹，匹配后在本机终端输入 8 位配对码。成功会显示 `"connected":true` 和平台列表。之后同一用户运行 `.\host.cmd doctor` 即可，不再输入密码。内置 SSH 客户端只使用本应用的身份，配对后校验已保存的服务器公钥。[AsyncSSH 主机公钥接口](https://asyncssh.readthedocs.io/en/latest/api.html#asyncssh.get_server_host_key)

**怎样使用**　doctor 返回 inbox 时由服务器侧 Agent 主动收件。返回 http 或 mcp 时由相应适配器处理。先试 `.\host.cmd ask q01 "启动需要哪些条件？"`，之后用 `.\host.cmd status q01` 查答复。

如获准验证一个能无参数启动的程序，可用以下操作。省略 target 时自动使用 Windows 测试机的 runner_host。需要交叉目标或外接设备时，仍可在构建号后指定 target。逐条执行，到 ready 才能下载，确认程序可信且允许执行后再 run。

```powershell
.\host.cmd build b01 "构建无参数可启动的验证程序"
.\host.cmd status b01
.\host.cmd fetch b01
.\host.cmd run b01 smoke r01
.\host.cmd report r01
.\host.cmd feedback r01
```

内置 smoke 只验证本机程序无参数、空输入时能在 10 秒内退出且退出码为 0。它不证明业务验收通过，不会自行启动下载的程序。设备烧录、参数和业务断言按第 3 节另配。自定义 profiles 可写入用户目录下的 `.sdd-bridge/host/host.json`，同一服务器重连保留设置。CLI 与 MCP 均按显式 --config、个人配对、当前目录 host.json 的顺序选择配置。配对完成后同用户启动 agent_mcp.py 可省略 --config 及其路径。

**连接异常**　确认服务器窗口仍在运行，双方填写对方 IP，TCP 8022 可达。自选端口时两端都追加 `--port 端口号`。服务器变更 IP 时重新 connect。公钥变更会停止连接，先向服务器管理员核实，确认换机后用 `.\host.cmd connect 新IP --reset` 重新配对。不要把配对码或私钥给 Agent，也不要把 .sdd-bridge 提交到 Git。

## 1　进阶 · 原有系统 OpenSSH 配置（直连跳过）

复制 host.example.json 为 host.json。将 ssh-config.example 的内容合并到本机批准的 OpenSSH 客户端配置，或在 host.json 中设置 `"ssh_config":"本地配置文件路径"`。替换服务器名称、账号、密钥路径和别名。由管理员通过可信渠道提供主机指纹并提前核对 known_hosts。本客户端固定开启严格主机密钥校验和非交互认证。[OpenSSH 客户端选项](https://man.openbsd.org/ssh_config.5#StrictHostKeyChecking)

- project 和 station 必须与网关绑定一致。alias 为 SSH 别名。标识符使用小写英文字母开头，之后只用小写字母、数字或短横线，最长 48 字符。避免系统保留名。
- workspace 相对 host.json 解析。预留制品、测试副本和日志空间。不同站点不能共享同一工作目录。ssh_timeout 为单次连接和传输的秒数。
- 先执行 `python host.py doctor`。它验证 SSH 和交换区身份，并列出可用目标与本机配置。它不验证上游模型是否在线，后续用一个非敏感问题联调。

## 2　命令行演练

每个命令的标准输出为一个 JSON 对象。例中 ID 只用于演示。询问、构建和反馈的 status 都要等相应终态，不能把 queued 当作已完成。等待预算可取每 10 秒查询一次、至多 30 次，长任务保留原编号稍后接续。

```text
python host.py doctor
python host.py ask q01 "启动时需要满足哪些外部条件？"
python host.py status q01

python host.py build win-b01 windows-x64 "按验收规则 R01 构建 Windows x64 验证包"
python host.py status win-b01
python host.py fetch win-b01

python host.py run win-b01 windows-smoke win-r01
python host.py report win-r01
python host.py feedback win-r01
python host.py status win-r01

python host.py ask win-q02 "B01 输入 LEFT，预期 LEFT 5，实测 LEFT 4。该版本是否保留旧状态？" --ref win-r01
python host.py status win-q02
```

仅在确认需要开发修复后才提交新任务。例如 `python host.py build win-b02 windows-x64 "修正 R01，保留重试语义" --ref win-r01`。新构建、新问题和新批次各用唯一 ID。遇到连接中断先按原 ID 查状态，重发时保持内容一致。

CLI 的 run 和 report 退出码 0 表示测试通过，3 表示断言失败，4 表示不完整。命令或通信错误通常为 2。其余命令退出 0 只表示请求成功，仍要查看 state。MCP 调用检查 verdict 和 isError。

## 3　本地测试配置

先在隔离环境确认制品来源和运行权限，核对真实测试用例后再将对应 profile 的 enabled 改为 true。示例的 LEFT 是上一套 C++ 名额预留样例，接入真实项目时替换为自己的公开输入和预期。

- native 直接运行缓存制品的测试副本，要求本机系统和 CPU 与 target 匹配。每条用例启动新进程，连续状态测试把多行输入放在同一用例的 stdin 内。
- harness 执行本地预装的 runner 绝对路径。第一个参数为制品副本路径，后续是该用例在本机配置的 args。副本统一命名 payload.bin。平台适配、设备锁定与安全复位由这个受信程序承担。默认退出 125 表示设备或环境不可用，可通过 infra_exit 改写。不可用或超时后停止后续用例。
- 每条用例给出 id、exit 或 stdout，另可配 stderr、stdin、args、timeout。默认退出 0，文本以 UTF-8 精确比较，输出 CRLF 归一为 LF，单个比较流最大 64 KiB。只保留少量环境变量，额外环境依赖由本机 env 配置，勿写入密钥。若使用外部测试框架，由 harness 验证实际执行数量并拒绝空套件。
- 报告在 `workspace/项目/站点/runs/批次/feedback.json`。外发字段仅包括 ID、关联构建、目标、站点、制品与套件摘要、用例编号、状态、耗时、退出码和总判定。原始输出在同级 logs 下。若需提供期望和实际差异，用 ask 加已审核的最小描述，不直接传原始日志。
- 本机执行器没有提供系统级隔离，只负责启动和等待直接子进程。使用专用测试机或受控虚拟机，隔离 SSH 凭据，限制后代进程与磁盘占用。嵌入式测试涉及刷写、复位时须按设备授权单独操作。

## 4　Agent 接入二选一

**已有命令执行能力**　将 skills/sdd-host 放到主机 Agent 支持的技能目录，或让模型直接读取其中的 SKILL.md，并告诉它 host.py、host.json 所在位置。可在脚本名后、子命令前传 `--config 绝对路径`。

> 请用 $sdd-host 先查网关状态。仅下载已发布的 win-b01，核对目标与制品摘要，不运行、不回传。

**已有 MCP 客户端**　使用独立 Python 环境安装 `python -m pip install -r requirements-mcp.txt`。按 mcp.example.json 取 command 和 args，替换成本机解释器和脚本的绝对路径，外层配置按客户端格式适配。服务使用 stdio，不监听本地端口。

不指定 --enable 时只注册 sdd_doctor、sdd_status、sdd_report。示例配置额外开放 ask 和 fetch。要开放某个动作，逐项附加 `--enable build`、`--enable run`、`--enable feedback` 等。开启 run 后仍须通过本地配置检查。MCP 工具显隐不能限制拥有直接 Shell 权限的 Agent，应同时在运行环境中落实权限边界。
