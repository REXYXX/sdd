"""SSH exchange and worker. Each trust domain uses a separate store."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import struct
import sys
import tempfile
import time
from lan import home, store
from protocol import (BridgeError, LIMIT, VERSION, check, encode, exact, key,
                      message, sha, validate_event, validate_manifest)


def public_text(value):
    message(value)
    # Only a secondary filter. Release review is still required by default.
    check(not re.search(r'(?i)\x60{3}|#\s*include|-----BEGIN |(?:token|password|secret)\s*[:=]|'
                        r'Bearer\s+|(?:[A-Z]:\\|/(?:etc|home|srv|opt|usr)/)|'
                        r'\.(?:cpp|hpp|pdb|cc|cxx|git)\b', value), "REVIEW_TEXT")
    return value


def check_windows_image(data, target, filename):
    """Check the PE signature and COFF fields before sending a Linux build to Windows."""
    check(len(data) >= 64 and data[:2] == b"MZ", "NOT_PE")
    offset, = struct.unpack_from("<I", data, 0x3c)
    check(64 <= offset <= len(data)-24 and data[offset:offset+4] == b"PE\0\0", "NOT_PE")
    machine, = struct.unpack_from("<H", data, offset+4)
    flags, = struct.unpack_from("<H", data, offset+22)
    expected = {"windows-x64":0x8664, "windows-arm64":0xaa64}.get(target)
    check(expected is None or machine == expected, "WRONG_PE_ARCH")
    check(bool(flags & 0x2000) == filename.endswith(".dll"), "WRONG_PE_KIND")


def config_path(explicit, start=False):
    if explicit:
        return Path(explicit)
    if Path("server.json").is_file():
        return Path("server.json")
    path = home("server")/"server.json"
    if start and not path.exists():
        store(path, dict(project="sdd", station="lan", store="data", outbox="release",
              publication="manual", targets={
                  "windows-x64":"app.exe", "windows-arm64":"app.exe",
                  "linux-x64":"app", "linux-arm64":"app", "board-m4-v1":"firmware.bin"}))
    return path


class Exchange:
    def __init__(self, filename):
        p = Path(filename).resolve()
        self.cfg = json.loads(p.read_text(encoding="utf-8-sig"))
        self.root = (p.parent / self.cfg["store"]).resolve()
        self.out = (p.parent / self.cfg["outbox"]).resolve()
        self.limit = int(self.cfg.get("max_bytes", 134217728))
        check(0 < self.limit <= 2**30, "CHECK_LIMIT")
        self.project = key(self.cfg["project"])
        self.station = key(self.cfg["station"])
        self.targets = self.cfg["targets"]
        for t, basename in self.targets.items():
            key(t)
            check(basename in ("app", "app.exe", "firmware.bin", "app.so", "app.dll"), "BAD_TARGET_FILE")
        (self.root / "blobs").mkdir(parents=True, exist_ok=True, mode=0o700)
        self.db = sqlite3.connect(self.root/"queue.sqlite", timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute("""CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, payload TEXT NOT NULL, state TEXT NOT NULL,
            public TEXT, draft TEXT, ticket TEXT, changed REAL, next_poll REAL)""")
        self.db.execute("CREATE TABLE IF NOT EXISTS audit (job TEXT, at REAL, state TEXT)")
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS scope (slot INTEGER PRIMARY KEY, project TEXT, station TEXT)")
            self.db.execute("INSERT OR IGNORE INTO scope VALUES(1,?,?)", (self.project, self.station))
            scope = self.db.execute("SELECT project,station FROM scope WHERE slot=1").fetchone()
            check(tuple(scope)==(self.project,self.station), "STORE_SCOPE_MISMATCH")

    def row(self, jid):
        r = self.db.execute("SELECT * FROM jobs WHERE id=?", (key(jid),)).fetchone()
        check(r is not None, "NOT_FOUND")
        return r

    def update(self, jid, state, **changes):
        changes.update(state=state, changed=time.time())
        sql = ",".join(k+"=?" for k in changes)
        self.db.execute("UPDATE jobs SET "+sql+" WHERE id=?", (*changes.values(), jid))
        self.db.execute("INSERT INTO audit VALUES(?,?,?)", (jid, time.time(), state))

    def status(self, jid):
        r = self.row(jid)
        item = json.loads(r["payload"])
        data = {"id": jid, "kind": item["kind"], "state": r["state"], "ref": item["ref"]}
        if r["state"] in ("ready", "answered"):
            data.update(json.loads(r["public"]))
        return data

    def submit(self, item):
        validate_event(item)
        body = encode(item).decode()
        jid, kind, ref = item["id"], item["kind"], item["ref"]
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            existing = self.db.execute("SELECT payload FROM jobs WHERE id=?", (jid,)).fetchone()
            if existing:
                check(existing[0] == body, "ID_CONFLICT")
                return self.status(jid)
            if ref is not None:
                prior = self.status(key(ref))
            if kind == "build":
                check(item["target"] in self.targets, "UNKNOWN_TARGET")
            elif kind == "feedback":
                check(item["station"] == self.station, "WRONG_STATION")
                check(prior["state"] == "ready", "NOT_READY")
                m = prior["manifest"]
                check(m["sha256"] == item["sha256"] and m["target"] == item["target"],
                      "BUILD_MISMATCH")
            self.db.execute("INSERT INTO jobs(id,payload,state,next_poll) VALUES(?,?,'queued',0)",
                            (jid, body))
            self.update(jid, "queued")
        return self.status(jid)

    def rpc(self, req):
        exact(req, "version project station op data")
        check(req["version"] == VERSION and req["project"] == self.project
              and req["station"] == self.station, "WRONG_SCOPE")
        op, data = req["op"], req["data"]
        if op == "ping":
            exact(data, "")
            return {"project": self.project, "station": self.station, "targets": sorted(self.targets),
                    "mode": self.cfg.get("agent", {}).get("type", "inbox"), "version": VERSION}
        if op == "submit":
            return self.submit(data)
        check(op in ("status", "fetch"), "UNKNOWN_OP")
        exact(data, "id")
        result = self.status(key(data["id"]))
        if op == "fetch":
            check(result["state"] == "ready", "NOT_READY")
        return result

    def snapshot(self, item, revision, source=None):
        jid, target = item["id"], item["target"]
        folder = self.out / jid
        name = self.targets[target]
        path = folder / name if source is None else Path(os.path.abspath(source))
        check((source is not None or not folder.is_symlink()) and not path.is_symlink()
              and path.resolve() == path and path.is_file(), "CHECK_OUTBOX")
        with path.open("rb") as f:
            content = f.read(self.limit+1)
        check(0 < len(content) <= self.limit, "SIZE_LIMIT")
        if name.endswith((".exe", ".dll")) or target in ("windows-x64", "windows-arm64"):
            check_windows_image(content, target, name)
        if name in ("app", "app.so"):
            check(content.startswith(b"\x7fELF"), "NOT_ELF")
        manifest = dict(id=jid, target=target, revision=revision, bytes=len(content), sha256=sha(content))
        validate_manifest(manifest)
        dest = self.root / "blobs" / jid
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as f:
            f.write(content)
        os.replace(f.name, dest)
        return {"manifest": manifest}

    def settle(self, jid, result):
        r = self.row(jid)
        item = json.loads(r["payload"])
        kind, state = item["kind"], result["state"]
        check(r["state"] in ("dispatching", "uncertain"), "BAD_STATE")
        if state == "pending":
            ticket = result.get("ticket", r["ticket"])
            check(isinstance(ticket, str) and 0 < len(ticket) <= 200)
            self.update(jid, "waiting", ticket=ticket,
                        next_poll=time.time()+int(self.cfg.get("poll_seconds", 5)))
        elif state == "failed":
            self.update(jid, "failed")
        elif kind == "feedback" and state == "accepted":
            self.update(jid, "accepted")
        else:
            if kind == "build" and state == "ready":
                data = self.snapshot(item, result["revision"])
            else:
                check(kind == "ask" and state == "answered", "UNEXPECTED_RESULT")
                data = {"answer": public_text(result["answer"])}
            self.update(jid, "review", draft=encode(data).decode())
            if self.cfg.get("publication") == "trusted-release":
                self.release(jid)

    def release(self, jid):
        r = self.row(jid)
        check(r["state"] == "review", "NOT_IN_REVIEW")
        final = "ready" if json.loads(r["payload"])["kind"] == "build" else "answered"
        self.update(jid, final, public=r["draft"], draft=None)

    def respond(self, args):
        """An explicit, server-local release decision on a manual inbox item."""
        check("agent" not in self.cfg, "ADAPTER_OWNS_QUEUE")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            job = self.row(args.id)
            check(job["state"] == "queued", "NOT_QUEUED")
            item = json.loads(job["payload"])
            check(item["kind"] == {"reply":"ask", "publish":"build", "accept":"feedback"}[args.cmd],
                  "WRONG_JOB_KIND")
            if args.cmd == "accept":
                self.update(args.id, "accepted")
            else:
                if args.cmd == "reply":
                    data = dict(answer=public_text(args.answer))
                else:
                    data = self.snapshot(item, args.revision, args.file)
                self.update(args.id, "review", draft=encode(data).decode())
                self.release(args.id)
        return self.status(args.id)

    def tick(self):
        check("agent" in self.cfg, "MANUAL_INBOX_USE_jobs_AND_inspect")
        from adapters import invoke
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            row = self.db.execute("""SELECT * FROM jobs WHERE state IN ('queued','waiting')
                AND next_poll<=? ORDER BY changed,rowid LIMIT 1""", (time.time(),)).fetchone()
            if not row:
                return {"state": "idle"}
            jid = row["id"]
            item = json.loads(row["payload"])
            self.update(jid, "dispatching")
        try:
            action = item["kind"] if row["state"] == "queued" else "poll"
            values = dict(item, project=self.project, station=self.station, ticket=row["ticket"],
                          related=None)
            if item["ref"]:
                parent = self.row(item["ref"])
                values["related"] = {"request": json.loads(parent["payload"]),
                                     "result": self.status(item["ref"])}
            result = invoke(self.cfg["agent"], action, values)
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                self.settle(jid, result)
        except Exception as exc:
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                if self.row(jid)["state"] == "dispatching":
                    self.update(jid, "uncertain")
            return {"id": jid, "state": "uncertain", "local_error": type(exc).__name__}
        return self.status(jid)


def dispatch(filename, line):
    blob = None
    ex = None
    try:
        check(len(line) <= LIMIT and line.endswith(b"\n"))
        request = json.loads(line)
        ex = Exchange(filename)
        reply = {"ok": True, "data": ex.rpc(request)}
        if request["op"] == "fetch":
            blob = (ex.root/"blobs"/reply["data"]["id"]).open("rb")
    except BridgeError as err:
        reply = {"ok": False, "error": str(err)}
    except Exception:
        reply = {"ok": False, "error": "GATEWAY_ERROR"}
    finally:
        if ex is not None:
            ex.db.close()
    return encode(reply)+b"\n", blob


def serve(filename):
    header, blob = dispatch(filename, sys.stdin.buffer.readline(LIMIT+1))
    sys.stdout.buffer.write(header)
    if blob is not None:
        with blob:
            shutil.copyfileobj(blob, sys.stdout.buffer, 1024*1024)


def auto_tick(path):
    ex = Exchange(path)
    try:
        return ex.tick()["state"]
    finally:
        ex.db.close()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--config", help="custom server.json for an existing HTTP/MCP service")
    sub = p.add_subparsers(dest="cmd", required=True)
    start = sub.add_parser("start", help="start the LAN listener for one verification host")
    start.add_argument("ip", nargs="?", help="verification host IP, remembered after first use")
    start.add_argument("--port", type=int)
    start.add_argument("--reset", action="store_true", help="revoke the paired host and issue a new code")
    for op in ("reply", "publish", "accept"):
        s = sub.add_parser(op, help="local inbox only, explicitly release "+op)
        s.add_argument("id", type=key)
        if op == "reply":
            s.add_argument("answer")
        elif op == "publish":
            s.add_argument("revision")
            s.add_argument("file", type=Path)
    for op in ("rpc", "tick", "worker", "inspect", "release", "reject", "reconcile", "jobs"):
        s = sub.add_parser(op)
        if op in ("inspect", "release", "reject", "reconcile"):
            s.add_argument("id", type=key)
        if op == "reconcile":
            s.add_argument("response_json", type=Path)
    if len(sys.argv) == 1 and sys.stdin.isatty():
        ip = input("测试机 IP / Verification host IP (Enter = reuse): ").strip()
        a = p.parse_args(["start", ip] if ip else ["start"])
    else:
        a = p.parse_args()
    a.config = config_path(a.config, start=a.cmd=="start")
    check(a.config.is_file(), "NO_CONFIG_RUN_gateway.py_start_HOST_IP")
    if a.cmd == "rpc":
        serve(a.config)
        return
    ex = Exchange(a.config)
    if a.cmd == "start":
        from listener import listen
        mode = ex.cfg["agent"]["type"] if "agent" in ex.cfg else "inbox"
        info = dict(project=ex.project, station=ex.station, mode=mode)
        ex.db.close()
        try:
            asyncio.run(listen(a.config, a, info, dispatch, auto_tick if "agent" in ex.cfg else None))
        except KeyboardInterrupt:
            pass
        except OSError as err:
            raise BridgeError("CHECK_HOST_IP_ROUTE_AND_LISTEN_PORT: " + str(err)) from err
    elif a.cmd in ("reply", "publish", "accept"):
        print(encode(ex.respond(a)).decode())
    elif a.cmd in ("tick", "worker"):
        while True:
            outcome = ex.tick()
            if a.cmd == "tick" or outcome["state"] != "idle":
                print(encode({k:v for k,v in outcome.items() if k in ("id","state","local_error")}).decode(), flush=True)
            if a.cmd == "tick":
                return
            if outcome["state"] == "idle":
                time.sleep(2)
    elif a.cmd == "jobs":
        print(json.dumps([dict(r) for r in ex.db.execute(
            "SELECT id,state,changed FROM jobs ORDER BY changed DESC LIMIT 100")]))
    elif a.cmd == "inspect":
        print(encode(dict(ex.row(a.id))).decode())
    else:
        with ex.db:
            ex.db.execute("BEGIN IMMEDIATE")
            if a.cmd == "release":
                ex.release(a.id)
            elif a.cmd == "reject":
                allowed = ("review",) if "agent" in ex.cfg else ("queued", "review")
                check(ex.row(a.id)["state"] in allowed, "NOT_IN_REVIEW")
                ex.update(a.id, "failed", draft=None)
            else:
                ex.settle(a.id, json.loads(a.response_json.read_text(encoding="utf-8-sig")))
        print(encode(ex.status(a.id)).decode())


if __name__ == "__main__":
    try:
        main()
    except BridgeError as e:
        raise SystemExit(str(e))
