#!/usr/bin/env python3
"""Composable MCP tools for the single-user requirement workbench."""
import json
import os
import queue
import threading
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HOST, PORT = "127.0.0.1", 8765
PROTOCOL_VERSION = "2025-06-18"
STATE_LOCK = threading.RLock()
SUBSCRIBERS = set()
SUBSCRIBERS_LOCK = threading.Lock()
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(PROJECT_ROOT, ".spec-workbench-state.json")
SPECS_DIR = os.path.join(PROJECT_ROOT, "specs")


class SpecRevisionConflict(ValueError):
    """Raised when an agent updates a stale document revision."""


def load_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as handle:
            value = json.load(handle)
        return {"markdown": value.get("markdown"), "diagrams": {"flow": value.get("diagrams", {}).get("flow", []), "sequence": value.get("diagrams", {}).get("sequence", []), "class": value.get("diagrams", {}).get("class", [])}}
    except (OSError, ValueError, TypeError):
        return {"markdown": None, "diagrams": {"flow": [], "sequence": [], "class": []}}


STATE = load_state()


def ensure_specs_dir():
    os.makedirs(SPECS_DIR, exist_ok=True)


def safe_specs_path(value, allow_directory=False):
    """Resolve a user-facing specs path without allowing traversal outside specs/."""
    raw = str(value or "").replace("\\", "/").strip()
    if not raw:
        raise ValueError("specs 路径不能为空")
    if raw.startswith("/") or "\x00" in raw:
        raise ValueError("specs 路径无效")
    parts = [part for part in raw.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise ValueError("specs 路径不能包含 ..")
    # 接受用户在工作区根目录语境下常写的 `specs/foo.md`，内部统一保存为
    # specs/ 目录相对路径，避免意外生成 specs/specs/foo.md。
    if parts and parts[0].lower() == "specs":
        parts = parts[1:]
    if not parts:
        raise ValueError("specs 路径不能为空")
    relative = "/".join(parts)
    if not allow_directory and not relative.lower().endswith(".md"):
        relative += ".md"
    target = os.path.abspath(os.path.join(SPECS_DIR, *relative.split("/")))
    if os.path.commonpath([target, os.path.abspath(SPECS_DIR)]) != os.path.abspath(SPECS_DIR):
        raise ValueError("specs 路径无效")
    return target, relative


def specs_sidecar_path(markdown_path):
    return f"{markdown_path}.workbench.json"


def now_iso():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def read_spec_sidecar(markdown_path):
    try:
        with open(specs_sidecar_path(markdown_path), "r", encoding="utf-8") as handle:
            saved = json.load(handle)
        return saved if isinstance(saved, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def spec_metadata(markdown_path, relative_path=None, sidecar=None):
    stat = os.stat(markdown_path)
    relative = relative_path or os.path.relpath(markdown_path, SPECS_DIR).replace(os.sep, "/")
    saved = sidecar if sidecar is not None else read_spec_sidecar(markdown_path)
    return {
        "path": relative,
        "name": os.path.basename(relative),
        "directory": os.path.dirname(relative).replace(os.sep, "/"),
        "size": stat.st_size,
        "modified": stat.st_mtime,
        "revision": int(saved.get("revision", 1) or 1),
        "createdAt": saved.get("createdAt"),
        "updatedAt": saved.get("updatedAt"),
        "updatedBy": saved.get("updatedBy"),
    }


def specs_tree():
    ensure_specs_dir()

    def build(directory, relative_directory=""):
        entries = []
        try:
            names = sorted(os.listdir(directory), key=lambda item: (not os.path.isdir(os.path.join(directory, item)), item.lower()))
        except OSError:
            names = []
        for name in names:
            target = os.path.join(directory, name)
            relative = f"{relative_directory}/{name}".strip("/")
            if os.path.isdir(target):
                entries.append({"type": "directory", "name": name, "path": relative, "children": build(target, relative)})
            elif name.lower().endswith(".md"):
                entries.append({"type": "document", **spec_metadata(target, relative)})
        return entries

    return build(SPECS_DIR)


def flatten_spec_tree(nodes):
    documents = []
    for node in nodes:
        if node.get("type") == "document":
            documents.append(node)
        else:
            documents.extend(flatten_spec_tree(node.get("children", [])))
    return documents


def spec_list(path=None):
    tree = specs_tree()
    documents = flatten_spec_tree(tree)
    if path:
        _, normalized = safe_specs_path(path, allow_directory=True)
        prefix = normalized.rstrip("/") + "/"
        documents = [item for item in documents if item["path"] == normalized or item["path"].startswith(prefix)]
    return {"root": "specs", "tree": tree, "documents": documents, "count": len(documents)}


def read_spec_document(relative_path):
    markdown_path, normalized = safe_specs_path(relative_path)
    if not os.path.isfile(markdown_path):
        raise ValueError("找不到需求文档")
    with open(markdown_path, "r", encoding="utf-8") as handle:
        markdown = handle.read()
    diagrams = {"flow": [], "sequence": [], "class": []}
    active_instance_ids = {"flow": None, "sequence": None, "class": None}
    saved = read_spec_sidecar(markdown_path)
    diagrams = saved.get("diagrams", diagrams)
    active_instance_ids = saved.get("activeInstanceIds", active_instance_ids)
    return {
        "path": normalized,
        "markdown": markdown,
        "diagrams": diagrams,
        "activeInstanceIds": active_instance_ids,
        "metadata": spec_metadata(markdown_path, normalized, saved),
    }


def update_spec_document(args):
    markdown_path, normalized = safe_specs_path(args.get("path"))
    exists = os.path.isfile(markdown_path)
    current = read_spec_document(normalized) if exists else {
        "path": normalized,
        "markdown": "",
        "diagrams": {"flow": [], "sequence": [], "class": []},
        "activeInstanceIds": {"flow": None, "sequence": None, "class": None},
        "metadata": {"revision": 0},
    }
    payload = {
        "path": normalized,
        "markdown": args["markdown"] if "markdown" in args else current["markdown"],
        "diagrams": args["diagrams"] if "diagrams" in args else current["diagrams"],
        "activeInstanceIds": args["activeInstanceIds"] if "activeInstanceIds" in args else current["activeInstanceIds"],
        "base_revision": args.get("base_revision"),
        "updated_by": args.get("updated_by") or "agent",
    }
    saved = save_spec_document(payload)
    return {
        "path": saved["path"],
        "metadata": saved["metadata"],
        "markdown": payload["markdown"],
        "diagrams": payload["diagrams"],
        "activeInstanceIds": payload["activeInstanceIds"],
    }


def create_spec_document(args):
    markdown_path, normalized = safe_specs_path(args.get("path"))
    if os.path.exists(markdown_path) or os.path.exists(specs_sidecar_path(markdown_path)):
        raise ValueError(f"[SPEC_ALREADY_EXISTS] 文档已存在: {normalized}，请改用 spec_read/spec_update")
    payload = {
        "path": normalized,
        "markdown": str(args.get("markdown") or ""),
        "diagrams": args.get("diagrams") or {"flow": [], "sequence": [], "class": []},
        "activeInstanceIds": args.get("activeInstanceIds") or {"flow": None, "sequence": None, "class": None},
        "updated_by": args.get("updated_by") or "agent",
    }
    saved = save_spec_document(payload)
    return {
        "path": saved["path"],
        "metadata": saved["metadata"],
        "markdown": payload["markdown"],
        "diagrams": payload["diagrams"],
        "activeInstanceIds": payload["activeInstanceIds"],
        "next_step": {
            "tool": "spec_update",
            "arguments": {
                "path": saved["path"],
                "base_revision": saved["metadata"]["revision"],
            },
        },
    }


def extract_spec_context(document):
    markdown = document.get("markdown", "")
    title_match = next((line[2:].strip() for line in markdown.splitlines() if line.startswith("# ")), document["metadata"].get("name", "需求文档"))
    sections = []
    current = None
    for line in markdown.splitlines():
        heading = line.strip()
        if heading.startswith("## "):
            current = {"title": heading[3:].strip(), "content": []}
            sections.append(current)
        elif current is not None:
            current["content"].append(line)
    acceptance = []
    open_questions = []
    for section in sections:
        section_text = "\n".join(section["content"]).strip()
        lowered = section["title"].lower()
        if any(token in section["title"] for token in ("验收", "验收标准")) or "acceptance" in lowered:
            acceptance.append(section_text)
        if any(token in section["title"] for token in ("待确认", "开放问题", "问题")) or "question" in lowered:
            open_questions.append(section_text)
        section["content"] = section_text
    diagram_summary = {}
    for mode in ("flow", "sequence", "class"):
        instances = document.get("diagrams", {}).get(mode, []) or []
        diagram_summary[mode] = [
            {
                "id": instance.get("id"),
                "name": instance.get("name"),
                "counts": {
                    "nodes": len(instance.get("nodes", [])),
                    "edges": len(instance.get("edges", [])),
                    "participants": len(instance.get("participants", [])),
                    "messages": len(instance.get("messages", [])),
                    "classes": len(instance.get("classes", [])),
                    "relations": len(instance.get("relations", [])),
                },
            }
            for instance in instances
        ]
    return {
        "title": title_match,
        "requirements": markdown,
        "sections": sections,
        "acceptance_criteria": [item for item in acceptance if item],
        "open_questions": [item for item in open_questions if item],
        "diagrams": document.get("diagrams", {}),
        "diagram_summary": diagram_summary,
    }


def create_spec_handoff(args):
    source = read_spec_document(args["source"])
    handoff = {
        "handoff_id": f"handoff-{uuid.uuid4().hex[:12]}",
        "source": source["path"],
        "source_revision": source["metadata"].get("revision", 1),
        "from_agent": str(args.get("from_agent") or "requirement-agent"),
        "to_agent": str(args["to_agent"]),
        "objective": str(args["objective"]),
        "deliverables": [str(item) for item in args.get("deliverables", [])],
        "constraints": [str(item) for item in args.get("constraints", [])],
        "created_at": now_iso(),
        "context": extract_spec_context(source),
    }
    target_path = args.get("target_path")
    if target_path:
        target, normalized = safe_specs_path(target_path, allow_directory=True)
        if normalized.lower().endswith(".md"):
            raise ValueError("交接文件建议使用 .json 扩展名")
        os.makedirs(os.path.dirname(target), exist_ok=True)
        temporary = f"{target}.tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(handoff, handle, ensure_ascii=False, indent=2)
        os.replace(temporary, target)
        handoff["target_path"] = normalized
    return handoff


def save_spec_document(payload):
    ensure_specs_dir()
    markdown_path, normalized = safe_specs_path(payload.get("path") or payload.get("name") or "未命名需求.md")
    os.makedirs(os.path.dirname(markdown_path), exist_ok=True)
    previous = read_spec_sidecar(markdown_path) if os.path.isfile(markdown_path) else {}
    current_revision = int(previous.get("revision", 1) or 1) if os.path.isfile(markdown_path) else 0
    expected_revision = payload.get("base_revision")
    if expected_revision is not None and int(expected_revision) != current_revision:
        raise SpecRevisionConflict(f"[SPEC_REVISION_CONFLICT] 当前 revision 为 {current_revision}，但请求基于 {expected_revision}，请先调用 spec_read")
    markdown = str(payload.get("markdown") or "")
    temporary = f"{markdown_path}.tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        handle.write(markdown)
    os.replace(temporary, markdown_path)
    sidecar_payload = {
        "diagrams": payload.get("diagrams") or {"flow": [], "sequence": [], "class": []},
        "activeInstanceIds": payload.get("activeInstanceIds") or {"flow": None, "sequence": None, "class": None},
        "revision": current_revision + 1,
        "createdAt": previous.get("createdAt") or now_iso(),
        "updatedAt": now_iso(),
        "updatedBy": str(payload.get("updated_by") or "workbench"),
    }
    sidecar = specs_sidecar_path(markdown_path)
    sidecar_temporary = f"{sidecar}.tmp"
    with open(sidecar_temporary, "w", encoding="utf-8") as handle:
        json.dump(sidecar_payload, handle, ensure_ascii=False, indent=2)
    os.replace(sidecar_temporary, sidecar)
    return {"path": normalized, "metadata": spec_metadata(markdown_path, normalized, sidecar_payload)}


def persist_state():
    temporary = f"{STATE_FILE}.tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(STATE, handle, ensure_ascii=False, indent=2)
    os.replace(temporary, STATE_FILE)


def schema(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required)}


def prop_string():
    return {"type": "string"}


TOOLS = [
    {"name": "document_read", "description": "读取旧版默认工作区 Markdown；新 Agent 流程请优先使用 spec_read。", "inputSchema": schema({})},
    {"name": "document_insert", "description": "在旧版默认工作区 Markdown 的指定字符位置插入原文；新 Agent 流程请使用 spec_create/spec_update。", "inputSchema": schema({"content": prop_string(), "position": {"type": "integer", "minimum": 0}}, ("content",))},
    {"name": "document_replace", "description": "替换旧版默认工作区 Markdown 的字符范围；新 Agent 流程请使用 spec_create/spec_update。", "inputSchema": schema({"content": prop_string(), "start": {"type": "integer", "minimum": 0}, "end": {"type": "integer", "minimum": 0}}, ("content", "start", "end"))},
    {"name": "spec_list", "description": "列出 specs/ 下的需求文档和目录，支持按目录筛选。", "inputSchema": schema({"path": prop_string()})},
    {"name": "spec_read", "description": "读取指定需求文档的 Markdown、结构化图表和 revision 元数据。", "inputSchema": schema({"path": prop_string()}, ("path",))},
    {"name": "spec_create", "description": "在 specs/ 下创建一个新的独立需求文档；不会修改默认工作区文档，已存在路径会拒绝覆盖。", "inputSchema": schema({"path": prop_string(), "markdown": prop_string(), "diagrams": {"type": "object"}, "activeInstanceIds": {"type": "object"}, "updated_by": prop_string()}, ("path",))},
    {"name": "spec_update", "description": "创建或更新 specs/ 下的需求文档；支持 Markdown、结构化图表和 base_revision 并发保护。", "inputSchema": schema({"path": prop_string(), "markdown": prop_string(), "diagrams": {"type": "object"}, "activeInstanceIds": {"type": "object"}, "base_revision": {"type": "integer", "minimum": 0}, "updated_by": prop_string()}, ("path",))},
    {"name": "spec_handoff", "description": "从需求文档生成交给其它 Agent 的标准设计交接上下文，可选持久化为 handoff JSON。", "inputSchema": schema({"source": prop_string(), "from_agent": prop_string(), "to_agent": prop_string(), "objective": prop_string(), "deliverables": {"type": "array", "items": prop_string()}, "constraints": {"type": "array", "items": prop_string()}, "target_path": prop_string(), "updated_by": prop_string()}, ("source", "to_agent", "objective"))},
    {"name": "diagram_list", "description": "列出流程图、UML 时序图或 UML 类图实例及其结构化内容。", "inputSchema": schema({"mode": {"type": "string", "enum": ["flow", "sequence", "class"]}})},
    {"name": "diagram_create", "description": "创建一个空的流程图、UML 时序图或 UML 类图实例。", "inputSchema": schema({"mode": {"type": "string", "enum": ["flow", "sequence", "class"]}, "name": prop_string()}, ("mode",))},
    {"name": "diagram_rename", "description": "重命名图表实例。", "inputSchema": schema({"mode": {"type": "string", "enum": ["flow", "sequence", "class"]}, "instance_id": prop_string(), "name": prop_string()}, ("mode", "instance_id", "name"))},
    {"name": "diagram_delete", "description": "删除图表实例。", "inputSchema": schema({"mode": {"type": "string", "enum": ["flow", "sequence", "class"]}, "instance_id": prop_string()}, ("mode", "instance_id"))},
    {"name": "flow_node_add", "description": "向流程图实例添加节点。", "inputSchema": schema({"instance_id": prop_string(), "type": {"type": "string", "enum": ["terminal", "process", "decision", "data", "document", "note"]}, "label": prop_string(), "x": {"type": "number"}, "y": {"type": "number"}}, ("instance_id", "type", "label"))},
    {"name": "flow_node_update", "description": "更新流程图节点的名称、类型或位置。", "inputSchema": schema({"instance_id": prop_string(), "node_id": prop_string(), "type": prop_string(), "label": prop_string(), "x": {"type": "number"}, "y": {"type": "number"}}, ("instance_id", "node_id"))},
    {"name": "flow_node_delete", "description": "删除流程图节点及其关联连线。", "inputSchema": schema({"instance_id": prop_string(), "node_id": prop_string()}, ("instance_id", "node_id"))},
    {"name": "flow_edge_add", "description": "在流程图两个节点之间添加有方向连线。", "inputSchema": schema({"instance_id": prop_string(), "from": prop_string(), "to": prop_string(), "label": prop_string(), "direction": {"type": "string", "enum": ["forward", "reverse", "both", "none"]}}, ("instance_id", "from", "to"))},
    {"name": "flow_edge_update", "description": "更新流程图连线的标签、方向或端点。", "inputSchema": schema({"instance_id": prop_string(), "edge_id": prop_string(), "from": prop_string(), "to": prop_string(), "label": prop_string(), "direction": prop_string()}, ("instance_id", "edge_id"))},
    {"name": "flow_edge_delete", "description": "删除流程图连线。", "inputSchema": schema({"instance_id": prop_string(), "edge_id": prop_string()}, ("instance_id", "edge_id"))},
    {"name": "sequence_participant_add", "description": "向 UML 时序图添加参与者。", "inputSchema": schema({"instance_id": prop_string(), "label": prop_string(), "x": {"type": "number"}}, ("instance_id", "label"))},
    {"name": "sequence_participant_update", "description": "更新 UML 时序图参与者名称或位置。", "inputSchema": schema({"instance_id": prop_string(), "participant_id": prop_string(), "label": prop_string(), "x": {"type": "number"}}, ("instance_id", "participant_id"))},
    {"name": "sequence_participant_delete", "description": "删除 UML 时序图参与者及其消息。", "inputSchema": schema({"instance_id": prop_string(), "participant_id": prop_string()}, ("instance_id", "participant_id"))},
    {"name": "sequence_message_add", "description": "向 UML 时序图添加同步、异步、返回或自调用消息。", "inputSchema": schema({"instance_id": prop_string(), "from": prop_string(), "to": prop_string(), "label": prop_string(), "type": {"type": "string", "enum": ["sync", "async", "return"]}, "y": {"type": "number"}}, ("instance_id", "from", "to"))},
    {"name": "sequence_message_update", "description": "更新 UML 时序图消息的端点、说明、类型或纵向位置。", "inputSchema": schema({"instance_id": prop_string(), "message_id": prop_string(), "from": prop_string(), "to": prop_string(), "label": prop_string(), "type": prop_string(), "y": {"type": "number"}}, ("instance_id", "message_id"))},
    {"name": "sequence_message_delete", "description": "删除 UML 时序图消息。", "inputSchema": schema({"instance_id": prop_string(), "message_id": prop_string()}, ("instance_id", "message_id"))},
    {"name": "class_entity_add", "description": "向 UML 类图添加类及其属性和方法。", "inputSchema": schema({"instance_id": prop_string(), "label": prop_string(), "attributes": {"type": "array", "items": prop_string()}, "methods": {"type": "array", "items": prop_string()}, "x": {"type": "number"}, "y": {"type": "number"}}, ("instance_id", "label"))},
    {"name": "class_entity_update", "description": "更新 UML 类图中类的名称、属性、方法或位置。", "inputSchema": schema({"instance_id": prop_string(), "class_id": prop_string(), "label": prop_string(), "attributes": {"type": "array", "items": prop_string()}, "methods": {"type": "array", "items": prop_string()}, "x": {"type": "number"}, "y": {"type": "number"}}, ("instance_id", "class_id"))},
    {"name": "class_entity_delete", "description": "删除 UML 类及其关联关系。", "inputSchema": schema({"instance_id": prop_string(), "class_id": prop_string()}, ("instance_id", "class_id"))},
    {"name": "class_relation_add", "description": "在两个类之间添加关联、继承、聚合、组合或依赖关系。", "inputSchema": schema({"instance_id": prop_string(), "from": prop_string(), "to": prop_string(), "label": prop_string(), "type": {"type": "string", "enum": ["association", "inheritance", "aggregation", "composition", "dependency"]}}, ("instance_id", "from", "to", "type"))},
    {"name": "class_relation_update", "description": "更新 UML 类关系的端点、说明或类型。", "inputSchema": schema({"instance_id": prop_string(), "relation_id": prop_string(), "from": prop_string(), "to": prop_string(), "label": prop_string(), "type": {"type": "string", "enum": ["association", "inheritance", "aggregation", "composition", "dependency"]}}, ("instance_id", "relation_id"))},
    {"name": "class_relation_delete", "description": "删除 UML 类关系。", "inputSchema": schema({"instance_id": prop_string(), "relation_id": prop_string()}, ("instance_id", "relation_id"))},
    {"name": "diagram_commit", "description": "将指定图表实例渲染为 Mermaid，并首次插入或更新当前 Markdown。", "inputSchema": schema({"mode": {"type": "string", "enum": ["flow", "sequence", "class"]}, "instance_id": prop_string(), "position": {"type": "integer", "minimum": 0}}, ("mode", "instance_id"))},
]

DIAGRAM_TOOL_NAMES = {
    "diagram_list", "diagram_create", "diagram_rename", "diagram_delete",
    "flow_node_add", "flow_node_update", "flow_node_delete",
    "flow_edge_add", "flow_edge_update", "flow_edge_delete",
    "sequence_participant_add", "sequence_participant_update", "sequence_participant_delete",
    "sequence_message_add", "sequence_message_update", "sequence_message_delete",
    "class_entity_add", "class_entity_update", "class_entity_delete",
    "class_relation_add", "class_relation_update", "class_relation_delete",
    "diagram_commit",
}
for _tool in TOOLS:
    if _tool["name"] in DIAGRAM_TOOL_NAMES:
        _tool["inputSchema"]["properties"]["spec_path"] = prop_string()
        _tool["inputSchema"]["properties"]["base_revision"] = {"type": "integer", "minimum": 1}
        _tool["description"] += " 新建或编辑指定 specs 文档时必须传入 spec_path，并使用最新 metadata.revision 作为 base_revision；省略时仅操作旧版默认工作区。"


def rpc_result(request_id, result):
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def json_result(value):
    return {"content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False, indent=2)}], "structuredContent": value, "isError": False}


def error_result(message):
    return {"content": [{"type": "text", "text": message}], "isError": True}


def snapshot():
    with STATE_LOCK:
        normalize_state_layout()
        return json.loads(json.dumps(STATE, ensure_ascii=False))


def publish_state():
    message = {"event": "workbench_state", "state": snapshot()}
    publish_event(message)


def publish_event(message):
    with SUBSCRIBERS_LOCK:
        listeners = list(SUBSCRIBERS)
    for listener in listeners:
        listener.put(message)


def publish_specs_changed(path=None):
    publish_event({"event": "specs_changed", "path": path})


def require_mode(mode):
    if mode not in ("flow", "sequence", "class"):
        raise ValueError("mode 必须是 flow、sequence 或 class")


def find_instance(mode, instance_id):
    require_mode(mode)
    instance = next((item for item in STATE["diagrams"][mode] if item["id"] == instance_id), None)
    if not instance:
        raise ValueError(f"找不到图表实例: {mode}/{instance_id}")
    normalize_instance_layout(instance)
    return instance


def next_id(items, prefix):
    used = {item["id"] for item in items}
    number = 1
    while f"{prefix}{number}" in used:
        number += 1
    return f"{prefix}{number}"


def clean_label(value, fallback="未命名"):
    return str(value if value is not None else fallback).strip() or fallback


def clean_string_list(value):
    if not isinstance(value, list):
        raise ValueError("属性和方法必须是字符串数组")
    return [str(item).strip() for item in value if str(item).strip()]


def mermaid_label(value):
    return clean_label(value).replace('"', "'").replace("\n", " ").replace("\r", " ").replace("[", "").replace("]", "").replace("{", "").replace("}", "")


def flow_mermaid_label(value, max_chars=24):
    """Keep long flowchart labels readable in Mermaid nodes."""
    text = mermaid_label(value)
    chunks = []
    for line in text.split(" "):
        if not line:
            continue
        while len(line) > max_chars:
            chunks.append(line[:max_chars])
            line = line[max_chars:]
        if line:
            chunks.append(line)
    return "<br/>".join(chunks) if chunks else "未命名"


def normalize_instance_layout(instance):
    """Convert ordinal coordinates commonly emitted by agents to canvas pixels."""
    instance.setdefault("nodes", [])
    instance.setdefault("edges", [])
    instance.setdefault("participants", [])
    instance.setdefault("messages", [])
    instance.setdefault("classes", [])
    instance.setdefault("relations", [])
    participants = instance.get("participants", [])
    for index, participant in enumerate(participants):
        try: raw_x = float(participant.get("x", 0))
        except (TypeError, ValueError): raw_x = 0
        if raw_x < 40:
            participant["x"] = 90 + index * 230
    ordered_participants = sorted(participants, key=lambda item: float(item.get("x", 0) or 0))
    for index, participant in enumerate(ordered_participants):
        minimum_x = 90 if index == 0 else float(ordered_participants[index - 1].get("x", 90)) + 230
        participant["x"] = max(float(participant.get("x", minimum_x) or minimum_x), minimum_x)
    for index, message in enumerate(instance.get("messages", [])):
        try: raw_y = float(message.get("y", 0))
        except (TypeError, ValueError): raw_y = 0
        if raw_y < 130:
            message["y"] = 155 + index * 70
    for index, node in enumerate(instance.get("nodes", [])):
        try: raw_x, raw_y = float(node.get("x", 0)), float(node.get("y", 0))
        except (TypeError, ValueError): raw_x, raw_y = 0, 0
        if raw_x < 40:
            node["x"] = 90 + (index % 3) * 230
        if raw_y < 40:
            node["y"] = 80 + (index // 3) * 130
    for index, entity in enumerate(instance.get("classes", [])):
        try: raw_x, raw_y = float(entity.get("x", 0)), float(entity.get("y", 0))
        except (TypeError, ValueError): raw_x, raw_y = 0, 0
        if raw_x < 40:
            entity["x"] = 90 + (index % 3) * 300
        if raw_y < 40:
            entity["y"] = 80 + (index // 3) * 210
        entity.setdefault("attributes", [])
        entity.setdefault("methods", [])
    if instance.get("layoutDirection") != "tree":
        layout_class_entities_tree(instance)
        instance["layoutDirection"] = "tree"


def class_entity_size(entity):
    attributes = max(1, len(entity.get("attributes", [])))
    methods = max(1, len(entity.get("methods", [])))
    return 220, 42 + max(34, 14 + attributes * 15) + max(34, 14 + methods * 15)


def layout_class_entities_tree(instance):
    entities = instance.get("classes", [])
    relations = instance.get("relations", [])
    if not entities:
        return False
    by_id = {entity["id"]: entity for entity in entities}
    children = {entity["id"]: [] for entity in entities}
    parent_of = {}
    priority = {"inheritance": 0, "composition": 1, "aggregation": 2, "association": 3, "dependency": 4}
    ordered_relations = sorted(enumerate(relations), key=lambda item: (priority.get(item[1].get("type"), 5), item[0]))

    def would_cycle(parent, child):
        cursor = parent
        while cursor:
            if cursor == child:
                return True
            cursor = parent_of.get(cursor)
        return False

    for _, relation in ordered_relations:
        if relation.get("from") not in by_id or relation.get("to") not in by_id:
            continue
        if relation.get("type") == "inheritance":
            parent, child = relation["to"], relation["from"]
        else:
            parent, child = relation["from"], relation["to"]
        if parent == child or child in parent_of or would_cycle(parent, child):
            continue
        parent_of[child] = parent
        children[parent].append(child)

    roots = [entity["id"] for entity in entities if entity["id"] not in parent_of]
    width_gap, level_gap = 80, 90
    subtree_widths = {}

    def measure(node_id):
        own_width = class_entity_size(by_id[node_id])[0]
        descendants = children[node_id]
        child_width = sum(measure(child) for child in descendants) + max(0, len(descendants) - 1) * width_gap
        subtree_widths[node_id] = max(own_width, child_width)
        return subtree_widths[node_id]

    for root in roots:
        measure(root)
    depths = {}

    def visit_depth(node_id, depth):
        depths[node_id] = max(depths.get(node_id, 0), depth)
        for child in children[node_id]:
            visit_depth(child, depth + 1)

    for root in roots:
        visit_depth(root, 0)
    level_heights = []
    for entity in entities:
        depth = depths.get(entity["id"], 0)
        while len(level_heights) <= depth:
            level_heights.append(0)
        level_heights[depth] = max(level_heights[depth], class_entity_size(entity)[1])
    level_y = []
    y = 80
    for height in level_heights:
        level_y.append(y)
        y += height + level_gap

    def place(node_id, left):
        entity = by_id[node_id]
        descendants = children[node_id]
        own_width = class_entity_size(entity)[0]
        tree_width = subtree_widths[node_id]
        child_total = sum(subtree_widths[child] for child in descendants) + max(0, len(descendants) - 1) * width_gap
        if descendants:
            child_left = left + max(0, (tree_width - child_total) / 2)
            for child in descendants:
                place(child, child_left)
                child_left += subtree_widths[child] + width_gap
            first, last = by_id[descendants[0]], by_id[descendants[-1]]
            entity["x"] = ((first["x"] + class_entity_size(first)[0] / 2) + (last["x"] + class_entity_size(last)[0] / 2)) / 2 - own_width / 2
        else:
            entity["x"] = left + (tree_width - own_width) / 2
        entity["y"] = level_y[depths.get(node_id, 0)]

    left = 90
    for root in roots:
        place(root, left)
        left += subtree_widths[root] + width_gap
    return True


def normalize_state_layout():
    STATE.setdefault("diagrams", {})
    for mode in ("flow", "sequence", "class"):
        STATE["diagrams"].setdefault(mode, [])
        for instance in STATE["diagrams"][mode]:
            normalize_instance_layout(instance)


def flow_source(instance):
    lines = ["flowchart TD"]
    note_ids = []
    shapes = {"terminal": "([{label}])", "process": "[{label}]", "decision": "{{{label}}}", "data": "[/{label}/]", "document": '@{{ shape: doc, label: "{label}" }}', "note": '["{label}"]'}
    for node in instance["nodes"]:
        label = flow_mermaid_label(node.get("label"))
        lines.append(f"    {node['id']}" + shapes.get(node.get("type"), "[{label}]").format(label=label))
        if node.get("type") == "note": note_ids.append(node["id"])
    for edge in instance["edges"]:
        direction = edge.get("direction", "forward")
        label = f"|{mermaid_label(edge.get('label'))}|" if edge.get("label") else ""
        if direction == "reverse": lines.append(f"    {edge['to']} -->{label} {edge['from']}")
        elif direction == "both": lines.append(f"    {edge['from']} <--> {label} {edge['to']}")
        elif direction == "none": lines.append(f"    {edge['from']} ---{label} {edge['to']}")
        else: lines.append(f"    {edge['from']} -->{label} {edge['to']}")
    for node_id in note_ids: lines.append(f"    style {node_id} stroke-dasharray: 5 4")
    return "\n".join(lines)


def sequence_source(instance):
    lines = ['%%{init: {"sequence": {"actorMargin": 110, "width": 180, "messageMargin": 45}}}%%', "sequenceDiagram"]
    for participant in instance["participants"]: lines.append(f"    participant {participant['id']} as {mermaid_label(participant.get('label'))}")
    active = []
    ordered = sorted(enumerate(instance["messages"]), key=lambda item: (item[1].get("y", 155), item[0]))
    for _, message in ordered:
        arrow = "-)" if message.get("type") == "async" else "-->>" if message.get("type") == "return" else "->>"
        lines.append(f"    {message['from']}{arrow}{message['to']}: {mermaid_label(message.get('label'))}")
        if message.get("type") == "return":
            for index in range(len(active) - 1, -1, -1):
                call = active[index]
                if call["from"] == message["to"] and call["to"] == message["from"]:
                    lines.append(f"    deactivate {call['to']}")
                    if call["from"] != call["to"]: lines.append(f"    deactivate {call['from']}")
                    active.pop(index); break
        else:
            if message["from"] != message["to"]:
                lines.append(f"    activate {message['from']}"); active.append({"from": message["from"], "to": message["to"]})
            lines.append(f"    activate {message['to']}")
            if message["from"] == message["to"]: active.append({"from": message["from"], "to": message["to"]})
    for call in reversed(active):
        lines.append(f"    deactivate {call['to']}")
        if call["from"] != call["to"]: lines.append(f"    deactivate {call['from']}")
    return "\n".join(lines)


def class_source(instance):
    lines = ["classDiagram"]
    for entity in instance.get("classes", []):
        lines.append(f'    class {entity["id"]}["{mermaid_label(entity.get("label"))}"] {{')
        for member in entity.get("attributes", []):
            lines.append(f"        {str(member).replace(chr(10), ' ').replace(chr(13), ' ').replace('{', '').replace('}', '')}")
        for member in entity.get("methods", []):
            lines.append(f"        {str(member).replace(chr(10), ' ').replace(chr(13), ' ').replace('{', '').replace('}', '')}")
        lines.append("    }")
    syntax = {"association": "-->", "aggregation": "o--", "composition": "*--", "dependency": "..>"}
    for relation in instance.get("relations", []):
        label = f" : {mermaid_label(relation.get('label'))}" if relation.get("label") else ""
        if relation.get("type") == "inheritance":
            lines.append(f"    {relation['to']} <|-- {relation['from']}{label}")
        else:
            lines.append(f"    {relation['from']} {syntax.get(relation.get('type'), '-->')} {relation['to']}{label}")
    return "\n".join(lines)


def diagram_source(mode, instance):
    return flow_source(instance) if mode == "flow" else sequence_source(instance) if mode == "sequence" else class_source(instance)


def diagram_block(mode, instance):
    source = diagram_source(mode, instance)
    return f"<!-- spec-diagram:{mode}:{instance['id']} -->\n```mermaid\n{source}\n```\n<!-- /spec-diagram:{mode}:{instance['id']} -->"


def diagram_document_for_path(spec_path):
    if not spec_path:
        return None
    return read_spec_document(spec_path)


def persist_diagram_to_spec(spec_path, mode, instance, position=None, base_revision=None, updated_by="agent"):
    document = diagram_document_for_path(spec_path)
    current_revision = int(document["metadata"].get("revision", 1) or 1)
    if base_revision is not None and int(base_revision) != current_revision:
        raise SpecRevisionConflict(f"[SPEC_REVISION_CONFLICT] 当前 revision 为 {current_revision}，但请求基于 {base_revision}，请先调用 spec_read")
    instances = document["diagrams"].setdefault(mode, [])
    existing = next((item for item in instances if item.get("id") == instance.get("id")), None)
    if existing is None:
        instances.append(json.loads(json.dumps(instance, ensure_ascii=False)))
    else:
        existing.clear()
        existing.update(json.loads(json.dumps(instance, ensure_ascii=False)))
    block = diagram_block(mode, instance)
    markdown = document["markdown"] or ""
    start_marker = f"<!-- spec-diagram:{mode}:{instance['id']} -->"
    end_marker = f"<!-- /spec-diagram:{mode}:{instance['id']} -->"
    start = markdown.find(start_marker)
    end = markdown.find(end_marker, start + len(start_marker)) if start >= 0 else -1
    if start >= 0 and end >= 0:
        markdown = markdown[:start] + block + markdown[end + len(end_marker):]
        action = "updated"
    else:
        index = len(markdown) if position is None else max(0, min(int(position), len(markdown)))
        prefix = "\n\n" if index and not markdown[:index].endswith("\n") else ""
        markdown = markdown[:index] + prefix + block + "\n\n" + markdown[index:]
        action = "inserted"
    saved = save_spec_document({
        "path": spec_path,
        "markdown": markdown,
        "diagrams": document["diagrams"],
        "activeInstanceIds": document.get("activeInstanceIds"),
        "base_revision": current_revision,
        "updated_by": updated_by,
    })
    return {
        "action": action,
        "path": saved["path"],
        "metadata": saved["metadata"],
        "markdown": markdown,
        "mermaid": diagram_source(mode, instance),
    }


def remove_diagram_block(mode, instance_id):
    document = STATE["markdown"] or ""
    start_marker = f"<!-- spec-diagram:{mode}:{instance_id} -->"
    end_marker = f"<!-- /spec-diagram:{mode}:{instance_id} -->"
    start = document.find(start_marker)
    end = document.find(end_marker, start + len(start_marker)) if start >= 0 else -1
    if start < 0 or end < 0:
        return False
    STATE["markdown"] = document[:start] + document[end + len(end_marker):]
    return True


def commit_diagram(mode, instance, position=None):
    block = diagram_block(mode, instance); document = STATE["markdown"] or ""
    start_marker = f"<!-- spec-diagram:{mode}:{instance['id']} -->"; end_marker = f"<!-- /spec-diagram:{mode}:{instance['id']} -->"
    start = document.find(start_marker); end = document.find(end_marker, start + len(start_marker)) if start >= 0 else -1
    if start >= 0 and end >= 0:
        document = document[:start] + block + document[end + len(end_marker):]; action = "updated"
    else:
        index = len(document) if position is None else max(0, min(int(position), len(document)))
        prefix = "\n\n" if index and not document[:index].endswith("\n") else ""
        document = document[:index] + prefix + block + "\n\n" + document[index:]; action = "inserted"
    STATE["markdown"] = document
    return {"action": action, "markdown": document, "mermaid": diagram_source(mode, instance)}


def mutate_diagram(name, args):
    mode = args.get("mode", "flow")
    if name.startswith("flow_"): mode = "flow"
    if name.startswith("sequence_"): mode = "sequence"
    if name.startswith("class_"): mode = "class"
    instance = find_instance(mode, args["instance_id"])
    if name == "diagram_rename": instance["name"] = clean_label(args.get("name")); return {"instance": instance}
    if name == "diagram_delete":
        removed_from_markdown = remove_diagram_block(mode, args["instance_id"])
        STATE["diagrams"][mode].remove(instance)
        return {"deleted": args["instance_id"], "mode": mode, "markdown_updated": removed_from_markdown}
    if name == "flow_node_add":
        node = {"id": next_id(instance["nodes"], "N"), "type": args["type"], "label": clean_label(args.get("label")), "x": float(args.get("x", 90 + len(instance["nodes"]) * 24)), "y": float(args.get("y", 80 + len(instance["nodes"]) * 24))}; instance["nodes"].append(node); return {"node": node}
    if name == "flow_node_update":
        node = next((item for item in instance["nodes"] if item["id"] == args["node_id"]), None)
        if not node: raise ValueError("找不到流程图节点")
        for key in ("type", "label", "x", "y"):
            if key in args: node[key] = clean_label(args[key]) if key in ("type", "label") else float(args[key])
        return {"node": node}
    if name == "flow_node_delete":
        instance["nodes"] = [item for item in instance["nodes"] if item["id"] != args["node_id"]]; instance["edges"] = [item for item in instance["edges"] if item["from"] != args["node_id"] and item["to"] != args["node_id"]]; return {"deleted": args["node_id"]}
    if name == "flow_edge_add":
        node_ids = {item["id"] for item in instance["nodes"]}
        if args["from"] not in node_ids or args["to"] not in node_ids: raise ValueError("连线端点必须存在")
        edge = {"id": next_id(instance["edges"], "E"), "from": args["from"], "to": args["to"], "label": str(args.get("label", "")), "direction": args.get("direction", "forward")}; instance["edges"].append(edge); return {"edge": edge}
    if name == "flow_edge_update":
        edge = next((item for item in instance["edges"] if item["id"] == args["edge_id"]), None)
        if not edge: raise ValueError("找不到流程图连线")
        for key in ("from", "to", "label", "direction"):
            if key in args: edge[key] = args[key]
        return {"edge": edge}
    if name == "flow_edge_delete": instance["edges"] = [item for item in instance["edges"] if item["id"] != args["edge_id"]]; return {"deleted": args["edge_id"]}
    if name == "sequence_participant_add":
        participant = {"id": next_id(instance["participants"], "P"), "label": clean_label(args.get("label"), "参与者"), "x": float(args.get("x", 90 + len(instance["participants"]) * 220))}; instance["participants"].append(participant); return {"participant": participant}
    if name == "sequence_participant_update":
        participant = next((item for item in instance["participants"] if item["id"] == args["participant_id"]), None)
        if not participant: raise ValueError("找不到时序图参与者")
        if "label" in args: participant["label"] = clean_label(args["label"])
        if "x" in args: participant["x"] = float(args["x"])
        return {"participant": participant}
    if name == "sequence_participant_delete":
        instance["participants"] = [item for item in instance["participants"] if item["id"] != args["participant_id"]]; instance["messages"] = [item for item in instance["messages"] if item["from"] != args["participant_id"] and item["to"] != args["participant_id"]]; return {"deleted": args["participant_id"]}
    if name == "sequence_message_add":
        participant_ids = {item["id"] for item in instance["participants"]}
        if args["from"] not in participant_ids or args["to"] not in participant_ids: raise ValueError("消息端点必须存在")
        message = {"id": next_id(instance["messages"], "M"), "from": args["from"], "to": args["to"], "label": clean_label(args.get("label"), "消息"), "type": args.get("type", "sync"), "y": float(args.get("y", 155 + len(instance["messages"]) * 70))}; instance["messages"].append(message); return {"message": message}
    if name == "sequence_message_update":
        message = next((item for item in instance["messages"] if item["id"] == args["message_id"]), None)
        if not message: raise ValueError("找不到时序图消息")
        for key in ("from", "to", "label", "type", "y"):
            if key in args: message[key] = clean_label(args[key]) if key == "label" else (float(args[key]) if key == "y" else args[key])
        return {"message": message}
    if name == "sequence_message_delete": instance["messages"] = [item for item in instance["messages"] if item["id"] != args["message_id"]]; return {"deleted": args["message_id"]}
    if name == "class_entity_add":
        if instance.get("layoutDirection") == "tree":
            next_x = 90
            next_y = max((float(item.get("y", 80)) + class_entity_size(item)[1] for item in instance["classes"]), default=10) + 70
        else:
            next_x = float(args.get("x", 90 + (len(instance["classes"]) % 3) * 300))
            next_y = float(args.get("y", 80 + (len(instance["classes"]) // 3) * 210))
        entity = {"id": next_id(instance["classes"], "C"), "label": clean_label(args.get("label"), "类"), "attributes": clean_string_list(args.get("attributes", [])), "methods": clean_string_list(args.get("methods", [])), "x": next_x, "y": next_y}; instance["classes"].append(entity)
        if instance.get("layoutDirection") == "tree": layout_class_entities_tree(instance)
        return {"class": entity}
    if name == "class_entity_update":
        entity = next((item for item in instance["classes"] if item["id"] == args["class_id"]), None)
        if not entity: raise ValueError("找不到 UML 类")
        if "label" in args: entity["label"] = clean_label(args["label"])
        if "attributes" in args: entity["attributes"] = clean_string_list(args["attributes"])
        if "methods" in args: entity["methods"] = clean_string_list(args["methods"])
        if "x" in args: entity["x"] = float(args["x"])
        if "y" in args: entity["y"] = float(args["y"])
        if instance.get("layoutDirection") == "tree": layout_class_entities_tree(instance)
        return {"class": entity}
    if name == "class_entity_delete":
        instance["classes"] = [item for item in instance["classes"] if item["id"] != args["class_id"]]; instance["relations"] = [item for item in instance["relations"] if item["from"] != args["class_id"] and item["to"] != args["class_id"]]
        if instance.get("layoutDirection") == "tree": layout_class_entities_tree(instance)
        return {"deleted": args["class_id"]}
    if name == "class_relation_add":
        class_ids = {item["id"] for item in instance["classes"]}
        if args["from"] not in class_ids or args["to"] not in class_ids: raise ValueError("类关系端点必须存在")
        if args["from"] == args["to"]: raise ValueError("类关系不能连接自身")
        relation = {"id": next_id(instance["relations"], "R"), "from": args["from"], "to": args["to"], "label": str(args.get("label", "")).strip(), "type": args.get("type", "association")}; instance["relations"].append(relation)
        if instance.get("layoutDirection") == "tree": layout_class_entities_tree(instance)
        return {"relation": relation}
    if name == "class_relation_update":
        relation = next((item for item in instance["relations"] if item["id"] == args["relation_id"]), None)
        if not relation: raise ValueError("找不到 UML 类关系")
        class_ids = {item["id"] for item in instance["classes"]}
        for key in ("from", "to"):
            if key in args and args[key] not in class_ids: raise ValueError("类关系端点必须存在")
        for key in ("from", "to", "label", "type"):
            if key in args: relation[key] = str(args[key]).strip()
        if relation["from"] == relation["to"]: raise ValueError("类关系不能连接自身")
        if instance.get("layoutDirection") == "tree": layout_class_entities_tree(instance)
        return {"relation": relation}
    if name == "class_relation_delete":
        instance["relations"] = [item for item in instance["relations"] if item["id"] != args["relation_id"]]
        if instance.get("layoutDirection") == "tree": layout_class_entities_tree(instance)
        return {"deleted": args["relation_id"]}
    if name == "diagram_commit":
        result = commit_diagram(mode, instance, args.get("position")); return {"mode": mode, "instance_id": instance["id"], **result}
    raise ValueError(f"未知工具: {name}")


def mutate_spec_diagram(name, args):
    """在指定 specs 文档的 sidecar 中执行图表操作，不触碰默认工作区 STATE。"""
    spec_path = args.get("spec_path")
    document = read_spec_document(spec_path)
    mode = args.get("mode", "flow")
    if name.startswith("flow_"):
        mode = "flow"
    elif name.startswith("sequence_"):
        mode = "sequence"
    elif name.startswith("class_"):
        mode = "class"
    require_mode(mode)
    current_revision = int(document["metadata"].get("revision", 1) or 1)
    base_revision = args.get("base_revision")
    if base_revision is not None and int(base_revision) != current_revision:
        raise SpecRevisionConflict(
            f"[SPEC_REVISION_CONFLICT] 当前 revision 为 {current_revision}，但请求基于 {base_revision}，请先调用 spec_read"
        )

    if name == "diagram_list":
        if args.get("mode"):
            return {
                "path": document["path"],
                "metadata": document["metadata"],
                "mode": mode,
                "instances": document["diagrams"].get(mode, []),
            }
        return {
            "path": document["path"],
            "metadata": document["metadata"],
            "diagrams": document["diagrams"],
        }

    if name == "diagram_create":
        instances = document["diagrams"].setdefault(mode, [])
        instance_id = next_id(instances, f"{mode}-")
        number = len(instances) + 1
        mode_name = {"flow": "流程图", "sequence": "时序图", "class": "类图"}[mode]
        instance = {
            "id": instance_id,
            "name": clean_label(args.get("name"), f"{mode_name} {number}"),
            "nodes": [],
            "edges": [],
            "participants": [],
            "messages": [],
            "classes": [],
            "relations": [],
            "layoutDirection": "tree" if mode == "class" else None,
        }
        instances.append(instance)
        saved = save_spec_document(
            {
                "path": document["path"],
                "markdown": document["markdown"],
                "diagrams": document["diagrams"],
                "activeInstanceIds": document.get("activeInstanceIds"),
                "base_revision": current_revision,
                "updated_by": args.get("updated_by") or "agent",
            }
        )
        return {
            "path": saved["path"],
            "metadata": saved["metadata"],
            "mode": mode,
            "instance": instance,
        }

    # Reuse the mature diagram mutation logic against an isolated in-memory
    # document, then persist the result back to this spec file.
    state_backup = json.loads(json.dumps(STATE, ensure_ascii=False))
    STATE.clear()
    STATE.update(
        {
            "markdown": document["markdown"],
            "diagrams": json.loads(json.dumps(document["diagrams"], ensure_ascii=False)),
        }
    )
    clean_args = {
        key: value
        for key, value in args.items()
        if key not in ("spec_path", "base_revision", "updated_by")
    }
    try:
        result = mutate_diagram(name, clean_args)
        saved = save_spec_document(
            {
                "path": document["path"],
                "markdown": STATE["markdown"],
                "diagrams": STATE["diagrams"],
                "activeInstanceIds": document.get("activeInstanceIds"),
                "base_revision": current_revision,
                "updated_by": args.get("updated_by") or "agent",
            }
        )
        result.update({"path": saved["path"], "metadata": saved["metadata"]})
        return result
    finally:
        STATE.clear()
        STATE.update(state_backup)


def mutate_tool(name, args):
    with STATE_LOCK:
        if name in DIAGRAM_TOOL_NAMES and args.get("spec_path"):
            result = mutate_spec_diagram(name, args)
            publish_specs_changed(args.get("spec_path"))
            return result
        if name == "document_read": return {"markdown": STATE["markdown"] or "", "length": len(STATE["markdown"] or "")}
        if name == "document_insert":
            document = STATE["markdown"] or ""; position = max(0, min(int(args.get("position", len(document))), len(document))); STATE["markdown"] = document[:position] + str(args["content"]) + document[position:]; result = {"markdown": STATE["markdown"], "position": position}
        elif name == "document_replace":
            document = STATE["markdown"] or ""; start, end = int(args["start"]), int(args["end"])
            if start < 0 or end < start or end > len(document): raise ValueError("替换范围超出当前文档")
            STATE["markdown"] = document[:start] + str(args["content"]) + document[end:]; result = {"markdown": STATE["markdown"], "start": start, "end": end}
        elif name == "spec_list":
            return spec_list(args.get("path"))
        elif name == "spec_read":
            return read_spec_document(args["path"])
        elif name == "spec_create":
            result = create_spec_document(args)
        elif name == "spec_update":
            result = update_spec_document(args)
        elif name == "spec_handoff":
            result = create_spec_handoff(args)
        elif name == "diagram_list":
            mode = args.get("mode")
            if mode: require_mode(mode); return {"mode": mode, "instances": STATE["diagrams"][mode]}
            return {"diagrams": STATE["diagrams"]}
        elif name == "diagram_create":
            mode = args["mode"]; require_mode(mode); instance_id = next_id(STATE["diagrams"][mode], f"{mode}-"); number = len(STATE["diagrams"][mode]) + 1
            mode_name = {"flow": "流程图", "sequence": "时序图", "class": "类图"}[mode]
            instance = {"id": instance_id, "name": clean_label(args.get("name"), f"{mode_name} {number}"), "nodes": [], "edges": [], "participants": [], "messages": [], "classes": [], "relations": [], "layoutDirection": "tree" if mode == "class" else None}; STATE["diagrams"][mode].append(instance); result = {"mode": mode, "instance": instance}
        else: result = mutate_diagram(name, args)
        if name in ("spec_create", "spec_update", "spec_handoff"):
            publish_specs_changed(result.get("path") or result.get("target_path"))
        persist_state(); publish_state(); return result


class MCPHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def send_json(self, payload, status=200, session_id=None):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status); self.send_header("Content-Type", "application/json; charset=utf-8"); self.send_header("Content-Length", str(len(raw))); self.send_header("Access-Control-Allow-Origin", "*")
        if session_id: self.send_header("MCP-Session-Id", session_id)
        self.end_headers(); self.wfile.write(raw); self.wfile.flush()

    def do_OPTIONS(self):
        self.send_response(204); self.send_header("Access-Control-Allow-Origin", "*"); self.send_header("Access-Control-Allow-Headers", "content-type, mcp-session-id"); self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS"); self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/state": self.send_json({"initialized": STATE["markdown"] is not None, "state": snapshot()}); return
        if path == "/specs":
            self.send_json({"root": "specs", "tree": specs_tree()}); return
        if path == "/specs/document":
            try:
                relative = parse_qs(parsed.query).get("path", [""])[0]
                self.send_json(read_spec_document(relative)); return
            except (OSError, ValueError) as exc:
                self.send_json({"error": str(exc)}, 404); return
        if path != "/events": self.send_json({"error": "Not found"}, 404); return
        listener = queue.Queue()
        with SUBSCRIBERS_LOCK: SUBSCRIBERS.add(listener)
        self.send_response(200); self.send_header("Content-Type", "text/event-stream; charset=utf-8"); self.send_header("Cache-Control", "no-cache"); self.send_header("Connection", "keep-alive"); self.send_header("Access-Control-Allow-Origin", "*"); self.end_headers()
        try:
            self.wfile.write(b": connected\n\n"); self.wfile.flush()
            while True:
                try:
                    message = listener.get(timeout=20); raw = json.dumps(message, ensure_ascii=False).encode("utf-8"); self.wfile.write(b"event: " + message["event"].encode() + b"\n"); self.wfile.write(b"data: " + raw + b"\n\n"); self.wfile.flush()
                except queue.Empty: self.wfile.write(b": heartbeat\n\n"); self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError): pass
        finally:
            with SUBSCRIBERS_LOCK: SUBSCRIBERS.discard(listener)

    def do_POST(self):
        path = urlparse(self.path).path
        if path.startswith("/specs/"):
            try:
                length = int(self.headers.get("Content-Length", 0))
                incoming = json.loads(self.rfile.read(length) or "{}")
                if path == "/specs/document":
                    result = save_spec_document(incoming)
                    publish_specs_changed(result["path"])
                    self.send_json({"ok": True, **result}); return
                if path == "/specs/directory":
                    target, relative = safe_specs_path(incoming.get("path"), allow_directory=True)
                    if os.path.exists(target) and not os.path.isdir(target):
                        raise ValueError("目标路径已被文件占用")
                    os.makedirs(target, exist_ok=True)
                    publish_specs_changed(relative)
                    self.send_json({"ok": True, "path": relative}); return
                if path == "/specs/rename":
                    old_target, old_relative = safe_specs_path(incoming.get("oldPath"), allow_directory=True)
                    new_value = str(incoming.get("newPath") or "").strip()
                    if os.path.isfile(old_target) and not new_value.lower().endswith(".md"):
                        new_value += ".md"
                    new_target, new_relative = safe_specs_path(new_value, allow_directory=True)
                    if not os.path.exists(old_target):
                        raise ValueError("找不到要重命名的路径")
                    if os.path.exists(new_target):
                        raise ValueError("目标路径已存在")
                    old_is_file = os.path.isfile(old_target)
                    if os.path.isdir(old_target):
                        old_root = os.path.abspath(old_target)
                        new_root = os.path.abspath(new_target)
                        if os.path.commonpath([old_root, new_root]) == old_root:
                            raise ValueError("目录不能移动到自身或其子目录中")
                    os.makedirs(os.path.dirname(new_target), exist_ok=True)
                    os.rename(old_target, new_target)
                    if old_is_file and os.path.isfile(specs_sidecar_path(old_target)):
                        os.rename(specs_sidecar_path(old_target), specs_sidecar_path(new_target))
                    publish_specs_changed(new_relative)
                    self.send_json({"ok": True, "oldPath": old_relative, "path": new_relative}); return
                self.send_json({"error": "Not found"}, 404); return
            except SpecRevisionConflict as exc:
                self.send_json({"error": str(exc)}, 409); return
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                self.send_json({"error": str(exc)}, 400); return
        if path == "/state":
            try:
                length = int(self.headers.get("Content-Length", 0)); incoming = json.loads(self.rfile.read(length) or "{}")
                with STATE_LOCK:
                    STATE.update({"markdown": incoming.get("markdown", ""), "diagrams": incoming.get("diagrams", {"flow": [], "sequence": [], "class": []})})
                    normalize_state_layout()
                    persist_state()
                publish_state()
                self.send_json({"ok": True, "state": snapshot()}); return
            except (ValueError, json.JSONDecodeError) as exc: self.send_json({"error": str(exc)}, 400); return
        if path != "/mcp": self.send_json({"error": "Not found"}, 404); return
        try:
            length = int(self.headers.get("Content-Length", 0)); request = json.loads(self.rfile.read(length) or "{}"); method, request_id, params = request.get("method"), request.get("id"), request.get("params", {}); session_id = self.headers.get("MCP-Session-Id") or str(uuid.uuid4())
            if method == "initialize": result = {"protocolVersion": PROTOCOL_VERSION, "capabilities": {"tools": {"listChanged": False}}, "serverInfo": {"name": "spec-workbench", "version": "0.3.0"}}
            elif method == "notifications/initialized": self.send_json({}); return
            elif method == "tools/list": result = {"tools": TOOLS}
            elif method == "tools/call":
                name, arguments = params.get("name"), params.get("arguments", {})
                if name not in {tool["name"] for tool in TOOLS}: self.send_json(rpc_result(request_id, {"isError": True, "content": [{"type": "text", "text": "Unknown tool"}]}), 400, session_id); return
                try: result = mutate_tool(name, arguments)
                except (KeyError, TypeError, ValueError) as exc: result = error_result(str(exc))
                result = result if "content" in result else json_result(result)
            else: self.send_json(rpc_result(request_id, {"isError": True, "content": [{"type": "text", "text": f"Unsupported method: {method}"}]}), 400, session_id); return
            self.send_json(rpc_result(request_id, result), session_id=session_id)
        except (ValueError, json.JSONDecodeError) as exc: self.send_json({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}}, 400)

    def do_DELETE(self):
        parsed = urlparse(self.path)
        if parsed.path not in ("/specs/document", "/specs/directory"):
            self.send_json({"error": "Not found"}, 404); return
        try:
            relative = parse_qs(parsed.query).get("path", [""])[0]
            target, normalized = safe_specs_path(relative, allow_directory=parsed.path.endswith("directory"))
            if not os.path.exists(target):
                self.send_json({"error": "找不到要删除的路径"}, 404); return
            if parsed.path.endswith("directory"):
                os.rmdir(target)
            else:
                os.remove(target)
                sidecar = specs_sidecar_path(target)
                if os.path.exists(sidecar):
                    os.remove(sidecar)
            publish_specs_changed(normalized)
            self.send_json({"ok": True, "path": normalized}); return
        except (OSError, ValueError) as exc:
            self.send_json({"error": str(exc)}, 400); return

    def log_message(self, *_): pass


if __name__ == "__main__":
    print(f"Spec workbench MCP listening on http://{HOST}:{PORT}/mcp")
    ThreadingHTTPServer((HOST, PORT), MCPHandler).serve_forever()
