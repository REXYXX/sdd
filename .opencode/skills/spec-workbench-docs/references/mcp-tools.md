# Spec Workbench MCP 工具参考

## 文档工具

### 新建文档优先规则

新 Agent 开始生成需求设计时，必须先调用：

```json
{"name":"spec_create","arguments":{"path":"specs/order-flow.md","markdown":"# 订单流程\n"}}
```

后续所有图表调用都必须携带：

- `spec_path`：`spec_create` 或 `spec_read` 返回的文档路径；
- `base_revision`：最近一次响应中的 `metadata.revision`。

每次写操作都会产生新的 revision。调用前先使用上一次写操作返回的 revision；
遇到 `SPEC_REVISION_CONFLICT` 时，先 `spec_read`，不要覆盖其它 Agent 的更新。

### `document_read`

无参数。返回当前 `markdown` 和字符 `length`。

### `document_insert`

- `content`：必填，原始 Markdown。
- `position`：可选字符位置；省略时追加到末尾。

需要章节间距时，在 `content` 中显式包含换行。表格直接生成标准 Markdown 表格后插入。

### `document_replace`

- `content`：必填，替换后的原始 Markdown。
- `start`、`end`：必填字符范围，左闭右开。

先重新读取文档并计算范围，不要沿用旧响应的偏移。

## 图表实例工具

### `diagram_list`

- `mode`：可选，`flow`、`sequence` 或 `class`。省略时返回全部实例。
- `spec_path`：新文档场景必填；指定要查看的 `specs/*.md`。

### `diagram_create`

- `mode`：必填，`flow`、`sequence` 或 `class`。
- `name`：可选。使用能表达业务目的的名称。
- `spec_path`、`base_revision`：新文档场景必填。

### `diagram_rename`

- `mode`、`instance_id`、`name`：必填。
- `spec_path`、`base_revision`：编辑指定文档时必填。

### `diagram_delete`

- `mode`、`instance_id`：必填。仅在用户明确要求时调用。
- `spec_path`、`base_revision`：编辑指定文档时必填。

### `diagram_commit`

- `mode`、`instance_id`：必填。
- `position`：可选，首次插入 Markdown 的字符位置；省略时追加。
- `spec_path`、`base_revision`：新文档或已有指定文档场景必填。

相同实例再次提交会根据 `spec-diagram` 标记更新原位置。每批图表编辑完成后提交一次即可。

## 流程图工具

### 节点

- `flow_node_add`：`instance_id`、`type`、`label` 必填；`x`、`y` 可选。
- `flow_node_update`：`instance_id`、`node_id` 必填；提供要修改的 `type`、`label`、`x`、`y`。
- `flow_node_delete`：`instance_id`、`node_id` 必填，同时删除关联连线。

节点 `type`：`terminal`、`process`、`decision`、`data`、`document`、`note`。

### 连线

- `flow_edge_add`：`instance_id`、`from`、`to` 必填；`label`、`direction` 可选。
- `flow_edge_update`：`instance_id`、`edge_id` 必填；提供要修改的字段。
- `flow_edge_delete`：`instance_id`、`edge_id` 必填。

`direction` 可为 `forward`、`reverse`、`both`、`none`，默认 `forward`。创建节点时提供有间隔的坐标；纵向流程使用相同 `x`、递增 `y`，横向流程使用递增 `x`、相近 `y`。

### 流程图组合

1. `diagram_list({spec_path, mode: "flow", base_revision})`，决定复用还是创建实例。
2. `diagram_create({spec_path, base_revision, mode: "flow", name: "审批流程"})`。
3. 添加节点并记录返回的节点 ID。
4. 使用真实节点 ID 添加连线。
5. `diagram_commit({spec_path, base_revision, mode: "flow", instance_id})`。
6. 用 `spec_read({path: spec_path})` 与 `diagram_list({spec_path})` 验证。

## UML 时序图工具

### 参与者

- `sequence_participant_add`：`instance_id`、`label` 必填；`x` 可选。
- `sequence_participant_update`：`instance_id`、`participant_id` 必填；`label`、`x` 可选。
- `sequence_participant_delete`：`instance_id`、`participant_id` 必填，同时删除关联消息。

参与者按从左到右递增的 `x` 排列，建议间隔约 180–240。

### 消息

- `sequence_message_add`：`instance_id`、`from`、`to` 必填；`label`、`type`、`y` 可选。
- `sequence_message_update`：`instance_id`、`message_id` 必填；其余字段按需提供。
- `sequence_message_delete`：`instance_id`、`message_id` 必填。

消息 `type` 为 `sync`、`async` 或 `return`。消息按 `y` 从上到下排序，建议相隔约 60–80。自调用的 `from` 与 `to` 使用同一参与者 ID。返回消息端点与对应调用相反，类型为 `return`；成对的调用与返回会生成激活块。

### 时序图组合

1. `diagram_list({spec_path, mode: "sequence", base_revision})`，决定复用还是创建实例。
2. `diagram_create({spec_path, base_revision, mode: "sequence", name: "登录时序"})`。
3. 添加参与者并记录返回的参与者 ID。
4. 按时间顺序添加同步、异步、自调用和返回消息。
5. `diagram_commit({spec_path, base_revision, mode: "sequence", instance_id})`。
6. 用 `spec_read({path: spec_path})` 与 `diagram_list({spec_path})` 验证。

## UML 类图工具

### 类

- `class_entity_add`：`instance_id`、`label` 必填；`attributes`、`methods`、`x`、`y` 可选。
- `class_entity_update`：`instance_id`、`class_id` 必填；其余字段按需提供。
- `class_entity_delete`：`instance_id`、`class_id` 必填，同时删除关联关系。

`attributes` 与 `methods` 都是字符串数组。成员建议携带 UML 可见性，例如 `+id: String`、`-passwordHash: String`、`+save(): void`。类按网格摆放，横向间隔建议约 280–320，纵向间隔约 190–240。

### 关系

- `class_relation_add`：`instance_id`、`from`、`to`、`type` 必填；`label` 可选。
- `class_relation_update`：`instance_id`、`relation_id` 必填；其余字段按需提供。
- `class_relation_delete`：`instance_id`、`relation_id` 必填。

关系 `type` 为 `association`、`inheritance`、`aggregation`、`composition` 或 `dependency`。继承关系中 `from` 是子类、`to` 是父类；聚合与组合中 `from` 是整体、`to` 是部分。

### 类图组合

1. `diagram_list({spec_path, mode: "class", base_revision})`，决定复用还是创建实例。
2. `diagram_create({spec_path, base_revision, mode: "class", name: "领域类图"})`。
3. 添加类并记录返回的类 ID。
4. 使用真实类 ID 添加关系。
5. `diagram_commit({spec_path, base_revision, mode: "class", instance_id})`。
6. 用 `spec_read({path: spec_path})` 与 `diagram_list({spec_path})` 验证。

## 常见失败处理

- MCP 不可用：报告 `spec-workbench` 未连接，建议检查 `opencode mcp list` 与 `http://127.0.0.1:8765/mcp`，不要改用文件写入冒充成功。
- 找不到实例或元素：重新 `diagram_list` 获取真实 ID。
- 连线或消息端点不存在：先补齐节点或参与者，再重试一次。
- 字符范围错误：重新 `document_read` 并重新计算范围，只重试一次。
- Mermaid 重复：检查是否复用了同一 `instance_id`，并只调用 `diagram_commit`。
