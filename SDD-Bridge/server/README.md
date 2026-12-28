# 服务器接入 ｜ 隔离交换服务与已有 CodeAgent

此目录部署在服务器交换区。网关账号不应拥有产品源码读取权限。工具所在目录和配置交由管理员维护。已有 CodeAgent 只需拿到本目录下 skills/sdd-codeagent 中的行为指引与下面的服务契约，无须持有主机登录凭据。

## 1　服务端组件与最少配置

- Python 3.10+，HTTP 模式只用标准库。MCP 模式在工作进程的独立环境运行 `python -m pip install -r requirements-mcp.txt`。不要把服务令牌放在主机、SSH 命令或仓库中。
- 选择 server.http.example.json 或 server.mcp.example.json 复制为 server.json。按实情填写 project、station、targets、store、outbox、agent。相对路径按配置文件所在目录解析。推荐 store 为仅交换服务可读写的本地持久目录，outbox 为受信构建发布程序写入、工作进程只读的独立交换目录。两者均应与源码和脚本目录分离。数据库首次使用会绑定项目和站点。
- 使用服务管理器将 CODEAGENT_TOKEN 仅注入工作进程。样例传递 Bearer 令牌。如使用已鉴权的本机反向代理，可移除 token_env。除回环地址外，示例限制为 HTTPS 并使用平台证书校验。自签发环境配置受信根证书。
- 每个项目与站点使用独立受限账户、独立密钥和独立存储。账号只能访问该站点。ssh 入口只启动 rpc，不能运行 worker、inspect、release 或任意命令。管理端由受控人员单独操作。当前样例通过部署策略分权，未实现应用内多用户 RBAC。

## 2　SSH 入口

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
python gateway.py tick
python gateway.py worker
```

使用另一管理会话核对状态、来源、制品摘要、真实目标及可外发内容。不得自动对所有任务运行 release。reject 拒绝放行。此处展示两个互斥决策。

```text
python gateway.py jobs
python gateway.py inspect win-b01
python gateway.py release win-b01
python gateway.py reject other-job
```

manual 是默认策略。CodeAgent 的 ready 或 answered 先变为 review，审核前主机看不到答复或制品。只有上游已具备独立的可信发布和答复审查时，才考虑 `"publication":"trusted-release"`。这会对两个类型都跳过本地审核。内置文本过滤仅拒绝部分明显代码和敏感信息，无法独立保证保密。

## 5　恢复与运行约束

- 当提交超时或协议响应异常时，主机看到 uncertain，工作进程打印有限错误类型。先用 ID 核对上游，不能直接重发。如果有仍在执行的旧进程，先确定它已经停止，再执行下列操作。
- 把经核实的上游结果写入服务端私有 JSON 文件，例如 `{"state":"pending","ticket":"job-42"}`。用 `python gateway.py reconcile win-b01 confirmed.json` 恢复，或按真实结果写 failed、ready、answered、accepted。该命令不会再次请求开发。ready 仍会按正常路径校验、进入发布策略。
- 需上线前增加存储配额、超时与保留策略、访问审计和监控，隔离网关与审批权限。reject 的制品不会再通过网关下发，文件需按保留策略清理。数据库内保存请求和映射信息，备份同样需保护。当前实现单文件、整包重传、单工作进程串行投递，不支持分片续传或分布式调度。
