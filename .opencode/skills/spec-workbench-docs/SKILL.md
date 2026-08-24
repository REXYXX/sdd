---
name: spec-workbench-docs
description: 使用 spec-workbench MCP 在实时工作台中编写、修改和验证需求 Markdown，并以原子操作创建或更新流程图、UML 时序图与 UML 类图。用户要求通过 OpenCode 绘制需求文档、维护图表或同步网页内容时使用。
---

# Spec Workbench 文档绘制

通过 `spec-workbench` MCP 操作实时需求工作台。MCP 工具在 OpenCode 中通常显示为 `spec-workbench_<tool-name>`。

## 工作流程

### 新建 Agent 设计文档（必须优先执行）

Agent 生成一份新的需求或设计文档时，第一步必须调用 `spec_create`，不要先调用
`document_read`、`document_insert`、`diagram_create` 或任何不带 `spec_path` 的旧版工具。
这样可以确保 Markdown、流程图、UML 时序图和 UML 类图都属于同一份 `specs/*.md` 文档，
不会误写到默认工作区文档。

1. `spec_create({path, markdown?})` 创建独立文档，记录返回的 `path` 和 `metadata.revision`。
2. 需要读取或交给其它 Agent 时调用 `spec_read({path})`，以返回的 `metadata.revision` 作为最新版本。
3. 所有图表工具都传入同一个 `spec_path`，并把上一次响应中的 `metadata.revision`
   作为 `base_revision`：
   - `diagram_create/list/rename/delete` 管理图表实例；
   - 流程图使用 `flow_node_*` 与 `flow_edge_*`；
   - UML 时序图使用 `sequence_participant_*` 与 `sequence_message_*`；
   - UML 类图使用 `class_entity_*` 与 `class_relation_*`。
4. 图表编辑完成后调用 `diagram_commit({spec_path, base_revision, ...})`，
   将该实例首次插入或更新到同一份文档的 Markdown。每次写操作都会递增 revision。
5. 最后再次调用 `spec_read({path})`，确认 Markdown 与结构化图表都在目标文档中。

### 编辑已有文档

先调用 `spec_read` 获取目标文档和 revision，再使用带 `spec_path` 的工具继续编辑。
只有用户明确要求修改当前默认工作区时，才使用旧版 `document_*` 或不带 `spec_path`
的图表工具。

若需要具体参数、枚举或组合顺序，读取 [references/mcp-tools.md](references/mcp-tools.md)。

## 操作约束

- 工具调用会立即修改用户正在查看的工作台，不要把破坏性调用当作试探。
- 始终使用工具返回的实例、节点、消息、类和关系 ID，不要猜测 ID。
- 新文档的图表操作必须带 `spec_path`；不要让图表工具回退到默认工作区。
- 每次修改都使用最新 `metadata.revision` 作为 `base_revision`；遇到
  `SPEC_REVISION_CONFLICT` 时先 `spec_read`，再基于新 revision 重试。
- 修改已有图表时先 `diagram_list`，复用实例并在修改后 `diagram_commit`；不要创建重复实例或重复插入 Mermaid。
- `document_replace` 使用字符偏移。执行前必须重新 `document_read`，并确保 `0 <= start <= end <= length`。
- 除非用户明确要求，不删除文档内容、图表实例或图表元素。
- 表格、标题、引用、代码块、列表和链接直接生成 Markdown，再通过文档工具写入；不存在也不需要大而全的文档渲染工具。
- 图表语义、消息类型或更新目标不明确时先询问用户，不自行替换业务含义。
- 不在文件系统中绕过 MCP 修改工作台文档。

## 完成标准

- Markdown 在目标 `spec_read` 中可见且结构完整。
- 图表实例能在带相同 `spec_path` 的 `diagram_list` 中查询到。
- 已提交图表由 `spec-diagram` 标记包围，后续提交返回更新而不是二次插入。
- 向用户简要说明改动的文档内容、图表实例名称及验证结果。
