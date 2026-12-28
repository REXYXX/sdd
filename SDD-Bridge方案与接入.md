# SDD Bridge ｜ 远程开发与本机上机验证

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

**已经接好 CodeAgent**　启动目录有配置完成的 server.json 时，服务会自动投递给 HTTP 或 MCP，并沿用原审核策略。只有 IP 不能推断业务接口、工具名或令牌。未配置服务时，inbox 会等待服务器侧 Agent 主动处理。联通本身不会发起构建或执行程序。

参阅 服务器接入（工程包内 server/README.md） 和 本机接入（工程包内 host/README.md） 了解发布、上机、换机和进阶配置。原有系统 OpenSSH 模式仍可使用。

## 1　架构

```mermaid
flowchart LR
    subgraph H["验证主机 · 无产品源码"]
      HA["本机 Agent"] --> HC["本机 CLI / MCP"]
      HC --> R["本机批准的测试配置"]
      R --> N["Windows / Linux"]
      R --> E["设备测试程序 / 实机"]
      R --> L["原始日志仅本地保存"]
    end
    subgraph G["服务器 · 交换区"]
      GW["受限 SSH 入口"] <--> Q["SQLite 任务与状态"]
      W["收件箱 / 自动适配进程"] <--> Q
      PUB["发布复核"] --> O["已放行制品与答复"]
      O --> GW
    end
    subgraph S["源码区"]
      CA["现有 CodeAgent"] --> REPO["仓库 / 远端 UT / 构建机"]
      REPO --> P["按任务号导出单个制品"]
    end
    HC -->|"主机主动 SSH · 提问 / 任务 / 摘要"| GW
    GW -->|"同一连接返回状态、答复或二进制"| HC
    W <-->|"本地 CLI 或 HTTP / MCP"| CA
    P --> PUB
    W --> PUB
```

| 边界 | 有权做什么 | 不授予的能力 |
|---|---|---|
| 验证主机 | 保存公开规格、用例、授权制品和本地证据，决定是否运行与回传 | 读仓库、浏览服务器文件、取得远程服务令牌 |
| 交换服务 | 限定项目和站点，登记任务、调用受信接口、暂存与发布、校验反馈关联 | 直接修改源码、执行来自主机的命令、回传内部对话 |
| 远端 CodeAgent | 读取指定版本，开发、编译、做 UT、解释产品行为 | 控制本机 Shell、指定本机可执行命令或任意读取主机日志 |
| 发布岗位或可信流水线 | 审核答复、版本与制品，决定放行或拒绝 | 把未审核的代码和编译日志直接交给主机 |

每个“项目 × 站点”使用独立 SSH 身份、配置、SQLite 数据库和导出目录。一个站点代表一个可信实验室或主机，站内可有多个 target。当前实现的隔离单位是站点，同站点内的身份可按已知 ID 访问同一任务空间。跨团队共享需要额外的逐任务权限控制。

**为什么保留队列**　SSH 只处理短交互或单次下载，开发和编译由服务器持续处理。主机断网不会让已接单的编译依赖 SSH 会话。初期单机、单工作进程可以用 SQLite。多服务器、高并发或大量大包时，保留相同接口，把存储换成带租约的任务服务和制品库。

## 2　三条独立流程

1. **问答**　`ask` 可独立发起，也可引用已登记的构建或验证批次。远端按对应版本只读定位，返回可公开的行为说明、已知条件与建议验证动作。答复是数据，不是执行指令。代码修复需要新建构建任务。
2. **开发和编译**　`build` 带唯一任务号、目标平台和验收条件。适配器发给已有服务，长任务用 ticket 查询。远端将最终产物写入约定目录，网关拍快照，审核通过后本机按 ID 拉取。主机先核对版本、平台、长度和 SHA-256，再单独决定是否运行。
3. **上机和反馈**　本机按配置执行，用例的输入、断言和运行程序由本机维护。原始日志仅存本机。`report` 预览摘要，`feedback` 上传结构化结果。仅确认接收不会开修复任务。发现问题可带批次号追问，需要改码时用新 ID 引用旧批次再跑回归。

### 一个可追溯的例子

```text
win-b01   Windows x64 构建，远端保存任务与版本的对应关系
win-r01   运行 win-b01，关联制品摘要、站点、测试配置摘要、用例结果
win-q01   引用 win-r01 询问错误含义，远端核对 win-b01 的实现
win-b02   授权修复后另开构建，引用 win-r01 并写明验收条件
win-r02   在同一配置下重测 win-b02，对比失败用例和完整回归
```

每个目标平台使用独立构建 ID。服务端保存父子关系，远端服务也应保留 id 到仓库版本、构建参数和 ticket 的映射。不要用“最新包”代替具体 ID。相同 ID 和相同内容重发返回原状态，同 ID 不同内容拒绝。批次号在报告上传后也是反馈事件号。

## 3　状态和异常处理

| 状态 | 含义与下一步 |
|---|---|
| queued / dispatching | 网关已登记 / 适配进程正在提交，暂不重复创建任务 |
| waiting | 上游已有 ticket，工作进程定期查询，主机只需查询本地事件号 |
| review | 等待服务器侧发布审核。此时主机不能获取草稿或制品 |
| ready / answered | 允许拉取制品 / 允许读取审核后的答复 |
| accepted | 现有服务已接收反馈，不表示缺陷已修复 |
| failed | 明确失败或审核拒绝。查看服务端受限记录后决定是否另起任务 |
| uncertain | 无法确定提交或查询的结果。按原 ID 与上游核对，不自动重发可能有副作用的操作 |

工作进程中断可能留下 dispatching。确认旧进程已停止且上游行为已核实后，再由服务端 reconcile。下载中断可按同一 ID 重新下载。主机在临时文件完成校验后才替换缓存，运行前再次核对。测试进程超时或设备不可用记为 incomplete，剩余项可被跳过。主机自身意外断电时，该批次目录可能没有完整报告。先检查实机状态，再决定是否以新批次运行。

## 4　多环境怎么接入

| target 示例 | 构建责任 | 验证入口 |
|---|---|---|
| windows-x64 | 远端 Windows 构建节点或兼容工具链，输出 app.exe | Windows 主机 native |
| linux-x64 / linux-arm64 | 远端原生或交叉编译，输出 app | 匹配架构的 Linux 主机 native |
| board-m4-v1 | 远端按具体硬件版本生成 firmware.bin | 已授权的本地 harness 调用受管设备测试程序 |
| DLL / SO | 构建端提供 app.dll 或 app.so，新增固定目标名 | 本机受信加载器作为 harness，由它处理 ABI、依赖和复位 |

本机控制程序可在 Windows 上验证外接设备。runner_host 表示执行测试程序的机器，target 表示被测产物。native 需要两者一致。设备场景应由本地程序独占锁定设备、核对型号、管理烧录授权、超时后的停机与复位，当前示例不直接操作硬件。

## 5　源码边界与投产条件

- 只给主机一个专用 SSH 身份。建议由服务器为其固定网关入口并关闭转发，服务账号不能读取源码、Git 元数据、构建缓存和调试资料。配置例和依据见 服务器接入（工程包内 server/README.md）。
- 网关仅接收 ping、submit、status、fetch 四种请求。无任意文件路径、远程命令、仓库搜索或通用 SFTP 接口。二进制经 SSH 的标准输出原样传输。主机不需要监听端口或配置反向 SSH。
- 真实服务将只读问答、开发构建、接收反馈分配给不同授权策略。自由文本不能决定工作目录、运行命令、工具或审批范围。原始回复不直接透传。默认人工放行，内容过滤不能替代审查。若内部平台没有发布审核，保留 manual。
- 二进制可能含符号、路径和字符串。构建发布流水线应按项目要求清除调试资料、检查嵌入信息并验签。SSH 与摘要校验无法证明制品本身可信，也不保证从二进制中无法推断实现。强保密要求下应把运行放到受管设备或隔离实验室，主机只取测试报告。
- 运行下载程序应使用隔离、低权限的验证环境，限制网络、磁盘与进程树，避免让被测程序读到 SSH 私钥或改写证据。示例没有实现 OS 沙箱、硬件互斥、制品签名体系或独立审批身份系统。直连内置 smoke 需要显式调用 run，传统模式的示例配置默认禁用。

## 6　怎么试点

1. 先做直连配对、doctor 与只读问答。需要自动投递时再配置业务适配器。
2. 选一个无设备副作用的已知构建，跑通发布、取包、校验。再启用一组已知结果的上机用例，分别得到通过、断言失败、环境不完整三种结果。
3. 审核摘要后回传，确认 CodeAgent 能按批次找到原构建。演练答疑、授权修复、发新包和回归。最后接入第二种平台和实机授权，不同时铺开。
4. 用 本机 Skill（工程包内 host/skills/sdd-host/SKILL.md） 和 远端 Skill（工程包内 server/skills/sdd-codeagent/SKILL.md） 固定操作顺序。已有 C/C++ 七个 Skill 继续用于远端开发，本机只需公开契约和适用的黑盒用例。

### 本次验证边界

已用 Windows x64 原生客户端和 WSL2 Ubuntu 22.04 x64 服务器做跨系统回环验证，实际下载并执行了 Linux 上交叉编译的 Windows 程序。HTTP、MCP 自动投递使用模拟服务。尚未验证两台物理机之间的内网路由、真实 CodeAgent、ARM 或目标板。复现步骤见 验证说明（工程包内 tests/README.md）。


---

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


---

# Linux 服务端

在 server 目录执行以下命令，填 **Windows 测试机的 IP**。直接运行 `bash start.sh` 也可以按提示填 IP。

```bash
bash start.sh 10.0.0.11
```

需要 Python 3.10+、venv 和 pip，目录需可写。启动脚本自动创建 .venv。Linux x64 离线包包含常规 CPython 3.10–3.14、glibc 2.28+ 的直连依赖。Git 源码版从已配置的包源安装。手动安装过依赖的环境也可直接运行 `python3 gateway.py start 10.0.0.11`。

### 给 Windows 交付制品

先查看任务的 target。Windows x64 需交付 x64 的 .exe，ARM64 按任务指定的目标构建。可选用项目已有的 Windows 构建机或 Linux 交叉工具链。发布会校验 PE 签名、CPU 类型和 EXE/DLL 标志，字段说明见 [Microsoft PE 格式](https://learn.microsoft.com/en-us/windows/win32/debug/pe-format)。这些检查不能证明运行时 DLL 已齐备。当前每个构建传输一个文件，应提前准备运行时依赖。

### 连接与重启

保持窗口打开。服务端自动选择回到测试机的网卡，打印测试机要执行的完整命令、服务器指纹和一次性配对码。两端核对指纹后，把 **8 位码** 输入测试机的 connect 提示。无需操作系统 SSH 登录账号，无需改 22 端口、authorized_keys 或 sshd_config。此入口只处理配对、查询绑定信息和 Bridge 请求，不开放任意命令或 SFTP。

- 默认使用 TCP 8022，一个实例接收一个来源 IP 和一把已配对的主机公钥。指定新端口可加 `--port 8122`。服务器重启用 `bash start.sh`，回车复用原 IP。同一测试机换 IP 时传入新的 IP 即可。
- 配对码 5 分钟内有效，最多尝试 5 次。过期或中断时停止未完成配对的服务并重新启动。更换测试机时先停旧服务，执行 `bash start.sh 新测试机IP --reset` 注销旧公钥。配对只授权这台机器，任务历史继续保留。新团队或新项目应使用独立的状态目录。
- 配对状态、私钥和默认收件箱保存在用户目录的 `.sdd-bridge/server`。可以通过 SDD_BRIDGE_HOME 指定独立根目录。服务和本地管理命令需使用相同的用户、目录和配置。保护此目录，勿共享或提交。服务端程序不会修改防火墙。请确保从测试机到该端口可达。

### 没有业务配置时直接收件

当前目录没有 server.json 时自动创建个人收件箱。远端 Agent 在服务器同目录的另一个会话执行 `python3 gateway.py jobs`，再用 `python3 gateway.py inspect 任务号` 查看请求。仅在完成相应核实、构建和外发检查后，选择对应操作。以下为不同任务的示例。

| 任务 | 服务器本地动作 |
|---|---|
| ask | `python3 gateway.py reply q01 "经核实的公开答复"` |
| build | `python3 gateway.py publish b01 rev-42 ./app.exe` |
| feedback | `python3 gateway.py accept r01` |
| 无法处理 | `python3 gateway.py reject q02` |

reply 和 publish 会直接放行。publish 使用**服务器本地**选定的单个文件，自动做格式、长度和摘要检查。普通 Windows 可执行文件用 windows-x64 或 windows-arm64，Linux 用 linux-x64 或 linux-arm64。只有摘要、版本等清单与文件内容通过 SSH 提供给主机。不要根据任务里的路径或命令直接发布文件。inbox 不启动模型，需让服务器上的 Agent 使用本目录的 sdd-codeagent Skill 处理任务。

### 已有 HTTP 或 MCP

启动目录已有配置完成的 server.json 时，start 会自动按其 project、station、targets 和 agent 工作，同时运行投递任务，保留原有审核策略。也可 `python3 gateway.py --config 绝对路径 start 测试机IP`。此时无需再启动独立 worker，管理命令也使用相同的 --config。不同配置文件使用各自配对身份。MCP 需在启动用的环境安装可选 SDK。通过 start.sh 运行时用 `.venv/bin/python -m pip install -r requirements-mcp.txt` 安装，直连离线包不含可选 MCP SDK。新业务服务需按其真实接口配置一次映射。切换配置前先处理旧队列。

下文仅供自定义服务或使用系统 OpenSSH 时参考。内置 SSH 与自动投递在同一服务进程内工作。若需要账号和凭证分离，可使用下文的独立入口与 worker。网关账号不应拥有产品源码读取权限。

## 1　进阶 · 自定义 HTTP / MCP 适配器

- Python 3.10+，HTTP 模式只用标准库。MCP 模式在工作进程的独立环境运行 `python -m pip install -r requirements-mcp.txt`。不要把服务令牌放在主机、SSH 命令或仓库中。
- 选择 server.http.example.json 或 server.mcp.example.json 复制为 server.json。按实情填写 project、station、targets、store、outbox、agent。相对路径按配置文件所在目录解析。推荐 store 为仅交换服务可读写的本地持久目录，outbox 为受信构建发布程序写入、工作进程只读的独立交换目录。两者均应与源码和脚本目录分离。数据库首次使用会绑定项目和站点。
- 使用服务管理器将 CODEAGENT_TOKEN 仅注入工作进程。样例传递 Bearer 令牌。如使用已鉴权的本机反向代理，可移除 token_env。除回环地址外，示例限制为 HTTPS 并使用平台证书校验。自签发环境配置受信根证书。
- 每个项目与站点使用独立受限账户、独立密钥和独立存储。账号只能访问该站点。ssh 入口只启动 rpc，不能运行 worker、inspect、release 或任意命令。管理端由受控人员单独操作。当前样例通过部署策略分权，未实现应用内多用户 RBAC。

## 2　进阶 · 系统 OpenSSH 入口（内网直连跳过）

以下为 Linux OpenSSH 示例。网关账号专用密钥的 authorized_keys 记录将整行固定到绝对路径。将公钥部分替换为管理员审核的主机公钥。请勿复制任何私钥到服务器。部署时确保可执行文件、Python 模块和配置不可由入口用户替换。

```text
restrict,command="/opt/sdd/venv/bin/python -B -E -s /opt/sdd/server/gateway.py --config /etc/sdd/station-a.json rpc" ssh-ed25519 REPLACE_WITH_PUBLIC_KEY station-a
```

若该账号还有其他认证路径，应由管理员对专用账号应用统一策略，避免其他凭据获取交互式 Shell。可在已有 sshd_config 经审核的 Match 块使用以下约定。选择与现有服务器兼容的配置，先通过管理员既有变更流程验证。示例程序不会修改 sshd、密钥、端口或防火墙。

```text
Match User sdd_station_a
    AuthenticationMethods publickey
    ForceCommand /opt/sdd/venv/bin/python -B -E -s /opt/sdd/server/gateway.py --config /etc/sdd/station-a.json rpc
    DisableForwarding yes
    PermitTTY no
    PermitUserRC no
```

入口忽略 SSH_ORIGINAL_COMMAND。主机只发送固定命令名 sdd-bridge-v1，请求数据走标准输入，禁止把问题正文拼进 Shell。网关每连接只解析一个不超过 64 KiB 的 JSON 行，返回一行 JSON，只有 fetch 成功后再发送二进制流。不能在标准输出打印欢迎信息或日志。ForceCommand 本身不关闭所有转发，按部署方式同时限制转发。[OpenSSH 密钥选项](https://man.openbsd.org/sshd.8#AUTHORIZED_KEYS_FILE_FORMAT) · [ForceCommand](https://man.openbsd.org/sshd_config.5#ForceCommand)

## 3　适配已有 HTTP / MCP

工作进程只配四个动作。对外使用项目已有的鉴权、服务端工具授权、任务隔离和请求去重。HTTP 用固定 URL 的 POST JSON，MCP 用官方 Python SDK 的 Streamable HTTP 客户端调用固定工具，优先取 structuredContent，也接收单段 JSON 文本。客户端不会调用上游返回的任意工具名或地址。[MCP 工具结果](https://modelcontextprotocol.io/specification/2025-11-25/server/tools#structured-content) · [Python SDK](https://github.com/modelcontextprotocol/python-sdk)

| 动作 | 发送内容 | 规范化响应 |
|---|---|---|
| build | id、project、station、target、text、ref 与 related | 完成时 `{"state":"ready","revision":"r42"}` |
| ask | id、project、station、text、ref 与 related | `{"state":"answered","answer":"可公开行为说明"}` |
| feedback | id 为批次号，ref 为构建号。含 station、target、sha256、suite、suite_sha256、cases、verdict、related | 持久化后 `{"state":"accepted"}` |
| poll | 已保存的 ticket、原 id、project 等 | 返回原动作终态或 pending |

各动作可返回 `{"state":"pending","ticket":"job-42"}`，明确失败返回 `{"state":"failed"}`。轮询时若仍在进行，可省略原有 ticket。若现有平台是独立的对话服务和 CI，建议由一层小型适配接口协调“开发完成 → CI 成功 → 导出完成”，最后才返回 ready。模型声称已编译不能代替流水线结果。

**参数与字段映射**　示例站点、接口、工具名均为占位值。agent.routes 中各动作的 args 是本地配置模板。`"$"` 表示整个请求对象，`"$text"`、`"$related.request"` 按点号引用字段，普通值原样传递。无关联时 related 为 null，存在关联时含上一个事件的 request 和公开 result。完整请求另含 kind 与 ticket。适配层只会将一层关联数据传给上游，跨多次问答的追溯需要服务按 ID 查历史。

例如一个已有 HTTP 服务接收 requestId 与 prompt，结果位于 data 内。把 routes.ask 调成如下结构。

```json
{
  "url":"https://codeagent.example.invalid/v1/explain",
  "args":{"requestId":"$id","prompt":"$text","project":"$project","context":"$related"},
  "result_path":"data",
  "fields":{"state":"phase","answer":"public.summary","ticket":"jobId"},
  "states":{"DONE":"answered","RUNNING":"pending","ERROR":"failed"}
}
```

MCP 可将此动作的 url 换成 `"tool":"现有工具名"`，共用 agent.url。fields 和 states 可以在 agent 设默认值，单个路由提供时整张映射表替换默认表。poll 接口要能区分最终的 ready、answered、accepted。若上游使用 GET 路径参数、专用签名、旧式 SSE、长连接对话或非 JSON 结果，则需修改 adapters.py 或添加现有平台的转换层。未假定已兼容这些私有协议。

## 4　制品交接与发布

上游在 `outbox/<构建号>/<固定文件名>` 准备最终产物。目录配置属于本站点，主机请求不能指定任意路径。例 `release/demo-station-a/win-b01/app.exe`。同一 ID 只接受同一请求。先完成工具链、UT、敏感信息和发布检查，再原子放入目录并返回 ready。gateway 截取单文件快照，默认上限 128 MiB。Windows 和 Linux 程序检查 MZ 或 ELF 文件头，此检查不能替代架构、签名、版本与内容审查。

工作进程运行在源码区之外。以下示例默认当前目录有 server.json。配置不在当前目录时，在子命令前增加 `--config /etc/sdd/station-a.json`。SSH 入口与工作进程必须对应同一项目存储。首次联调可每次执行 tick 处理一个就绪操作，生产运行时使用服务管理器托管 worker。

```text
python3 gateway.py tick
python3 gateway.py worker
```

使用另一管理会话核对状态、来源、制品摘要、真实目标及可外发内容。不得自动对所有任务运行 release。reject 拒绝放行。此处展示两个互斥决策。

```text
python3 gateway.py jobs
python3 gateway.py inspect win-b01
python3 gateway.py release win-b01
python3 gateway.py reject other-job
```

manual 是默认策略。CodeAgent 的 ready 或 answered 先变为 review，审核前主机看不到答复或制品。只有上游已具备独立的可信发布和答复审查时，才考虑 `"publication":"trusted-release"`。这会对两个类型都跳过本地审核。内置文本过滤仅拒绝部分明显代码和敏感信息，无法独立保证保密。

## 5　恢复与运行约束

- 当提交超时或协议响应异常时，主机看到 uncertain，工作进程打印有限错误类型。先用 ID 核对上游，不能直接重发。如果有仍在执行的旧进程，先确定它已经停止，再执行下列操作。
- 把经核实的上游结果写入服务端私有 JSON 文件，例如 `{"state":"pending","ticket":"job-42"}`。用 `python3 gateway.py reconcile win-b01 confirmed.json` 恢复，或按真实结果写 failed、ready、answered、accepted。该命令不会再次请求开发。ready 仍会按正常路径校验、进入发布策略。
- 需上线前增加存储配额、超时与保留策略、访问审计和监控，隔离网关与审批权限。reject 的制品不会再通过网关下发，文件需按保留策略清理。数据库内保存请求和映射信息，备份同样需保护。当前实现单文件、整包重传、单工作进程串行投递，不支持分片续传或分布式调度。


---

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
