"""Local, single-writer checklist for a complete C/C++ task. Standard library only."""
import argparse
import json
import os
import re
import tempfile
from pathlib import Path

STEPS = {
    "R": ("cc-requirements", "整理需求和判据"),
    "B": ("cc-test", "只根据公开契约设计黑盒用例"),
    "A": ("cc-architecture", "定义模块、依赖、资源归属"),
    "D": ("cc-design", "细化接口、状态、失败路径和任务卡"),
    "U": ("cc-test", "设计单元断言和反例"),
    "I": ("cc-implement", "按卡实现、构建和自测"),
    "C": ("cc-review", "核对设计、代码和测试差异"),
    "V": ("cc-test", "执行测试、回归与交付复核"),
}
ORDER = list(STEPS)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def valid_text(value):
    return isinstance(value, str) and bool(value.strip())


def validate(state):
    require(isinstance(state, dict) and state.get("schema") == 1, "记录格式不支持")
    require(valid_text(state.get("goal")), "缺少目标")
    records = state.get("records")
    require(isinstance(records, list) and len(records) <= len(ORDER), "步骤列表无效")
    for item, expected in zip(records, ORDER):
        require(isinstance(item, dict) and item.get("step") == expected
                and valid_text(item.get("evidence")), "记录缺失、乱序或缺少证据")
        if expected == "V":
            validate_counts(item.get("ut"), item.get("bb"))
    require(isinstance(state.get("history"), list), "缺少返工记录")
    require(state.get("hold") == "" or valid_text(state.get("hold")), "暂停原因无效")
    require(len(records) < len(ORDER) or not state["hold"], "已完成状态不能同时暂停")


def validate_counts(ut, bb):
    total = 0
    for value in (ut, bb):
        if isinstance(value, str) and re.fullmatch(r"[1-9][0-9]*", value):
            total += int(value)
        else:
            require(isinstance(value, str) and value.startswith("NA:") and value[3:].strip(),
                    "UT 和黑盒各填实测通过的正整数，确实不适用写 NA:原因")
    require(total > 0, "没有执行测试，不能将完整开发流程记为实测完成")


def save(path, state, create=False):
    validate(state)
    data = json.dumps(state, ensure_ascii=False, indent=2) + "\n"
    if create:
        with path.open("x", encoding="utf-8") as f:
            f.write(data)
        return
    tmp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                      delete=False)
    try:
        with tmp:
            tmp.write(data)
        os.replace(tmp.name, path)
    finally:
        if os.path.exists(tmp.name):
            os.unlink(tmp.name)


def show(state):
    n = len(state["records"])
    print("目标", state["goal"])
    for item in state["records"]:
        print(item["step"], item["evidence"])
    if n == len(ORDER):
        result = state["records"][-1]
        print("已登记全部步骤  UT", result["ut"], " 黑盒", result["bb"])
        print("此工具只核对记录，不验证测试真实性。")
        return
    key = ORDER[n]
    name, title = STEPS[key]
    if state["hold"]:
        print("已暂停", state["hold"])
    print("当前", key, "$" + name, title)
    print("技能文件", Path(__file__).resolve().parents[2] / name / "SKILL.md")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, help="single-task JSON file")
    sub = parser.add_subparsers(dest="op", required=True)
    sub.add_parser("show")
    for op in ("init", "done", "back", "hold", "resume"):
        cmd = sub.add_parser(op)
        if op in ("done", "back"):
            cmd.add_argument("step", choices=ORDER)
        cmd.add_argument("note", help="goal, evidence or reason")
        if op == "done":
            cmd.add_argument("--ut")
            cmd.add_argument("--bb")
    args = parser.parse_args()
    path = args.file
    require(not path.is_symlink(), "请选择普通文件")
    if args.op != "show":
        require(valid_text(args.note), "缺少目标、证据或理由")
    if args.op == "init":
        state = dict(schema=1, goal=args.note, records=[], history=[], hold="")
        save(path, state, create=True)
    else:
        state = json.loads(path.read_text(encoding="utf-8-sig"))
        validate(state)
        records, history = state["records"], state["history"]
        n = len(records)
        if args.op == "done":
            require(not state["hold"], "正在暂停，先解决原因并 resume")
            require(n < len(ORDER) and ORDER[n] == args.step, "只能完成当前步骤，请先 show")
            item = dict(step=args.step, evidence=args.note)
            if args.step == "V":
                validate_counts(args.ut, args.bb)
                item.update(ut=args.ut, bb=args.bb)
            else:
                require(args.ut is None and args.bb is None, "仅 V 登记测试数量")
            records.append(item)
        elif args.op == "back":
            pos = ORDER.index(args.step)
            require(pos < n, "只能退回已登记的步骤")
            history.append(dict(op="back", reason=args.note, obsolete=records[pos:],
                                previous_hold=state["hold"]))
            del records[pos:]
            state["hold"] = ""
        elif args.op in ("hold", "resume"):
            require(n < len(ORDER), "流程已结束，请先退回受影响步骤")
            require(bool(state["hold"]) == (args.op == "resume"), "暂停状态不符，请先 show")
            history.append(dict(op=args.op, step=ORDER[n], reason=args.note))
            state["hold"] = args.note if args.op == "hold" else ""
        if args.op != "show":
            save(path, state)
    show(state)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as e:
        raise SystemExit("未更新记录，请核对文件与参数：" + str(e))
