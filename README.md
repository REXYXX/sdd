# Spec

一个单机单用户的自由 Markdown 需求设计工作台。编辑器默认保持空白，右侧实时渲染 Markdown 和 Mermaid，并支持 Agent 通过 MCP Streamable HTTP 持续推送内容。

## 编辑器

工具栏提供以下快捷插入：

- 一级标题与二级标题
- 标注引用
- 代码块
- Markdown 表格
- Mermaid 流程图
- UML 时序图
- 粗体与链接

点击快捷入口后，模板会插入当前光标位置并选中待填写内容。`Ctrl/Command + Enter` 可以演示逐步流式预览。

点击“流程图”或“时序图”会打开独立的全屏绘图画布：

- 流程图支持开始/结束、处理、判断、数据、文档和便签节点。
- 节点支持拖动、连接、属性编辑、删除和画布缩放。
- UML 时序图支持参与者生命线、可拖拽的同步/异步消息和自调用消息。
- 将消息工具拖到某条生命线可创建自调用；拖动消息两端的圆点可改为连接其它参与者，拖动消息线可调整垂直顺序。
- 完成后点击“插入 Markdown”，画布会生成 Mermaid 代码并插入原编辑器光标位置。

## 运行网站

```bash
python3 -m http.server 4173
```

访问 `http://localhost:4173`。

## 启动 MCP 服务

```bash
python3 mcp_server.py
```

MCP Endpoint 为 `http://127.0.0.1:8765/mcp`。客户端请求 `tools/call` 时将 `Accept` 设置为 `text/event-stream`，服务会先发送进度片段，最后发送完整 JSON-RPC 结果。

网页通过 `http://127.0.0.1:8765/events` 接收同一份生成事件，并将 Agent 内容持续写入编辑器和预览。

## Agent 交接

需求文档保存在工程根目录的 `specs/` 下，Markdown 与图表结构分别保存为：

```text
specs/auth/login.md
specs/auth/login.md.workbench.json
```

MCP 提供可组合的文档与图表协作工具：

- `spec_list`：列出文档树和目录下的文档。
- `spec_read`：读取 Markdown、流程图/UML 结构和文档元数据。
- `spec_create`：创建一个新的独立文档，不会修改默认工作区文档；如果路径已存在会拒绝覆盖。
- `spec_update`：创建或更新文档；可带 `base_revision` 做并发保护。
- `spec_handoff`：从需求文档提取标题、章节、验收标准、待确认问题和图表摘要，生成交给下一个 Agent 的上下文；传入 `target_path` 时还会保存为交接 JSON。
- `diagram_create/list/...`：流程图、UML 时序图和 UML 类图工具；传入 `spec_path` 后，图表结构和 Mermaid 会写入对应文档，而不是默认工作区。

推荐工作流：

```text
需求 Agent → spec_create(specs/auth/login.md)
          → diagram_create(spec_path=specs/auth/login.md, base_revision=1, mode=flow)
          → flow_node_add(..., spec_path=specs/auth/login.md, base_revision=2)
          → diagram_commit(..., spec_path=specs/auth/login.md, base_revision=3)
          → spec_handoff(to_agent=design-agent)
设计 Agent → spec_read / spec_handoff.context
          → spec_update(specs/auth/design.md)
实现 Agent → spec_read(specs/auth/design.md)
```

`spec_update` 返回的 `metadata.revision` 是当前文档 revision。后续更新带上这个值作为 `base_revision`，如果其它 Agent 已经更新文档，服务会返回 `SPEC_REVISION_CONFLICT`，要求先重新读取。
