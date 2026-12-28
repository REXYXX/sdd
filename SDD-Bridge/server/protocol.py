"""Wire contracts shared by the verification host and the exchange service."""
import hashlib
import json
import re

LIMIT = 64 * 1024
VERSION = 1
RESERVED = {"aux", "con", "prn", "nul"} | {p+str(n) for n in range(10) for p in ("com", "lpt")}


class BridgeError(Exception):
    pass


def check(condition, code="BAD_REQUEST"):
    if not condition:
        raise BridgeError(code)


def key(value):
    check(isinstance(value, str) and re.fullmatch("[a-z][a-z0-9-]{0,47}", value)
          and value not in RESERVED, "INVALID_ID")
    return value


def digest(value):
    check(isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value), "INVALID_HASH")
    return value


def message(value):
    check(isinstance(value, str) and value.strip() and len(value) <= 3000
          and all(c.isprintable() or c in "\n\r\t" for c in value), "INVALID_TEXT")
    return value


def encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def exact(obj, fields):
    check(isinstance(obj, dict) and set(obj) == set(fields.split()), "UNEXPECTED_FIELDS")


def validate_event(item):
    check(isinstance(item, dict))
    op = item.get("kind")
    key(item.get("id"))
    if op in ("build", "ask"):
        exact(item, "id kind ref text target")
        message(item["text"])
        if item["ref"] is not None:
            key(item["ref"])
        if op == "build":
            key(item["target"])
        else:
            check(item["target"] is None)
        return
    check(op == "feedback")
    exact(item, "id kind ref target sha256 suite suite_sha256 station cases verdict")
    for field in ("ref", "suite", "station", "target"):
        key(item[field])
    digest(item["sha256"])
    digest(item["suite_sha256"])
    cases = item["cases"]
    check(isinstance(cases, list) and 1 <= len(cases) <= 128, "BAD_CASE_COUNT")
    ids = set()
    for case in cases:
        exact(case, "case state ms exit")
        case_id = key(case["case"])
        check(case_id not in ids, "DUPLICATE_CASE")
        ids.add(case_id)
        check(case["state"] in ("pass", "fail", "timeout", "infra", "skipped"))
        check(type(case["ms"]) is int and 0 <= case["ms"] < 10**9)
        check(case["exit"] is None or (type(case["exit"]) is int and abs(case["exit"]) <= 2**32))
        check(case["state"] not in ("pass", "fail") or case["exit"] is not None)
    check(item["verdict"] == verdict(cases), "BAD_VERDICT")


def verdict(cases):
    states = {c["state"] for c in cases}
    if "infra" in states or "timeout" in states or "skipped" in states:
        return "incomplete"
    return "pass" if states == {"pass"} else "fail"


def validate_manifest(m):
    exact(m, "id target revision bytes sha256")
    key(m["id"])
    key(m["target"])
    digest(m["sha256"])
    check(type(m["bytes"]) is int and m["bytes"] > 0)
    check(isinstance(m["revision"], str) and re.fullmatch("[A-Za-z0-9_.-]{1,80}", m["revision"]))
