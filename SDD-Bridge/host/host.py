"""Host-only client. No source checkout and no remote command templates."""
import argparse
import hashlib
import json
import os
import platform
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from direct import config_path
from lan import PORT, address, port_number, ssh_library
from protocol import (BridgeError, LIMIT, VERSION, check, encode, key, message,
                      sha, validate_event, validate_manifest, verdict)


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(encode(data)+b"\n")
    os.replace(f.name, path)


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def file_hash(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024*1024), b""):
            h.update(chunk)
    return h.hexdigest()


def machine():
    arch = platform.machine().lower()
    return platform.system().lower()+"-"+{"amd64":"x64","x86_64":"x64","aarch64":"arm64"}.get(arch,arch)


class Host:
    def __init__(self, config):
        path = config_path(config).resolve()
        check(path.is_file(), "NO_CONFIG_RUN_host.py_connect_SERVER_IP")
        self.cfg = load(path)
        self.base = path.parent
        self.project = key(self.cfg["project"])
        self.station = key(self.cfg["station"])
        self.root = (self.base / self.cfg["workspace"]).resolve() / self.project / self.station
        self.limit = int(self.cfg.get("max_bytes", 134217728))
        self.link = self.cfg.get("lan")
        if self.link:
            self.cfg["profiles"].setdefault("smoke", {
                "enabled": True, "mode": "native", "runner_host": machine(), "target": machine(),
                "cases": [{"id": "startup", "exit": 0, "timeout": 10}]})
            return
        self.ssh = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
                    "-o", "ClearAllForwardings=yes", "-o", "ForwardAgent=no",
                    "-o", "ForwardX11=no", "-o", "ConnectTimeout=10"]
        if self.cfg.get("ssh_config"):
            self.ssh += ["-F", str(self.base/self.cfg["ssh_config"])]
        self.ssh += [key(self.cfg["alias"]), "sdd-bridge-v1"]

    def rpc(self, op, value):
        request = encode(dict(project=self.project, station=self.station,
                              version=VERSION, op=op, data=value))+b"\n"
        check(len(request) <= LIMIT, "REQUEST_TOO_LARGE")
        with tempfile.TemporaryFile() as stream:
            timeout = self.cfg.get("ssh_timeout", 120)
            if self.link:
                from direct import exchange, execute
                ssh_library()
                execute(exchange(self.link, request, stream, self.limit if op == "fetch" else 0), timeout)
            else:
                p = subprocess.run(self.ssh, input=request, stderr=subprocess.PIPE, stdout=stream,
                                   timeout=timeout, shell=False)
                check(p.returncode == 0, "SSH_FAILED_CHECK_ALIAS_HOSTKEY_AND_ACCESS")
            stream.seek(0)
            line = stream.readline(LIMIT+1)
            check(len(line) <= LIMIT and line.endswith(b"\n"), "BAD_HEADER")
            reply = json.loads(line)
            check(reply.get("ok") is True, reply.get("error", "REJECTED"))
            body = reply["data"]
            if op != "ping":
                check(body.get("id") == value["id"], "WRONG_ID")
            if op == "fetch":
                return self.store_artifact(value["id"], body, stream)
            check(not stream.read(1), "UNEXPECTED_BYTES")
            return body

    def store_artifact(self, jid, body, stream):
        check(body["state"] == "ready")
        m = body["manifest"]
        validate_manifest(m)
        check(m["id"] == jid and m["bytes"] <= self.limit, "MANIFEST_MISMATCH")
        folder = self.root/"artifacts"/key(jid)
        folder.mkdir(parents=True, exist_ok=True)
        if (folder/"manifest.json").exists():
            check(load(folder/"manifest.json") == m, "CHANGED_MANIFEST")
        with tempfile.NamedTemporaryFile(dir=folder,delete=False) as f:
            shutil.copyfileobj(stream, f)
        tmp = Path(f.name)
        try:
            check(tmp.stat().st_size == m["bytes"] and file_hash(tmp) == m["sha256"],"INTEGRITY_ERROR")
            os.replace(tmp, folder/"artifact")
        finally:
            tmp.unlink(missing_ok=True)
        save(folder/"manifest.json",m)
        return {"verified":True, "manifest":m, "directory":str(folder)}

    def submit(self, item):
        validate_event(item)
        return self.rpc("submit",item)

    def run(self, jid, profile, runid):
        spec = self.cfg["profiles"][key(profile)]
        check(spec.get("enabled") is True, "PROFILE_DISABLED")
        check(machine() == spec["runner_host"], "WRONG_RUNNER_HOST")
        folder = self.root/"artifacts"/key(jid)
        m = load(folder/"manifest.json")
        validate_manifest(m)
        artifact = folder/"artifact"
        check(m["target"] == spec["target"] and jid == m["id"], "WRONG_TARGET")
        check(artifact.stat().st_size == m["bytes"] and file_hash(artifact) == m["sha256"], "INTEGRITY_ERROR")
        cases = spec["cases"]
        check(1 <= len(cases) <= 128 and len({key(c["id"]) for c in cases}) == len(cases),
              "CHECK_CASES")
        mode = spec["mode"]
        check(mode in ("native", "harness"), "UNKNOWN_RUNNER")
        if mode == "native":
            check(m["target"] == machine(), "WRONG_TARGET")
            name = "program.exe" if os.name=="nt" else "program"
        else:
            check(Path(spec["runner"]).is_absolute() and Path(spec["runner"]).is_file(), "NO_HARNESS")
            name = "payload.bin"
        for c in cases:
            check(isinstance(c.get("args",[]),list) and all(isinstance(a,str) for a in c.get("args",[])))
            check(type(c.get("exit",0)) is int and 0 < c.get("timeout",30) <= 3600)
            check("stdout" in c or "exit" in c, "MISSING_EXPECTATION")
        run = self.root/"runs"/key(runid)
        run.parent.mkdir(exist_ok=True)
        check(not run.exists(), "RUN_EXISTS")
        run.mkdir()
        (run/"logs").mkdir()
        target = run/name
        shutil.copyfile(artifact,target)
        if mode == "native":
            target.chmod(0o700)
        prefix = [str(target)] if mode=="native" else [spec["runner"],str(target)]
        report = {"kind":"feedback","id":runid,"ref":jid,"target":m["target"],
                  "sha256":m["sha256"],"station":self.station,"suite":profile,
                  "suite_sha256":sha(encode(spec)),"cases":[]}
        # Only explicitly selected environment variables go to the runner.
        env = {k:os.environ[k] for k in ("SystemRoot","WINDIR","TEMP","TMP","LANG","LC_ALL")
               if k in os.environ}
        env.update(spec.get("env",{}))
        blocked = False
        for c in cases:
            row = dict(case=c["id"],state="skipped",exit=None,ms=0)
            report["cases"].append(row)
            if blocked:
                continue
            check(file_hash(target)==m["sha256"],"INTEGRITY_ERROR")
            casepath = run/"logs"/c["id"]
            casepath.mkdir()
            start = time.monotonic()
            try:
                with (casepath/"out.log").open("wb") as out,(casepath/"err.log").open("wb") as err:
                    proc = subprocess.run(prefix+c.get("args",[]),cwd=casepath,env=env,shell=False,
                        input=c.get("stdin","").encode("utf-8"),stdout=out,stderr=err,
                        timeout=c.get("timeout",30))
                row["exit"] = proc.returncode
                ok = proc.returncode == c.get("exit",0)
                for field, logfile in (("stdout","out.log"),("stderr","err.log")):
                    if field in c:
                        with (casepath/logfile).open("rb") as f:
                            got = f.read(LIMIT+1)
                        ok = ok and len(got)<=LIMIT and got.replace(b"\r\n",b"\n")==c[field].encode()
                row["state"] = "pass" if ok else "fail"
                if mode=="harness" and proc.returncode in spec.get("infra_exit",[125]):
                    row["state"] = "infra"
                    blocked = True
            except subprocess.TimeoutExpired:
                row["state"] = "timeout"
                blocked = True
            except OSError:
                row["state"] = "infra"
                blocked = True
            row["ms"] = int((time.monotonic()-start)*1000)
        report["verdict"] = verdict(report["cases"])
        validate_event(report)
        save(run/"feedback.json",report)
        return report

    def report(self, runid):
        report = load(self.root/"runs"/key(runid)/"feedback.json")
        validate_event(report)
        check(report["id"] == runid and report["kind"]=="feedback" and
              report["station"]==self.station)
        return report


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--config", help="explicit host.json, otherwise use the paired server")
    sub = p.add_subparsers(dest="cmd",required=True)
    sub.add_parser("doctor")
    connect = sub.add_parser("connect", help="pair once using the server IP")
    connect.add_argument("ip")
    connect.add_argument("--port", type=int, default=PORT)
    connect.add_argument("--reset", action="store_true", help="allow a verified replacement server key")
    for op in ("build","ask","status","fetch","run","report","feedback"):
        cmd = sub.add_parser(op)
        cmd.add_argument("id")
        if op=="build":
            cmd.add_argument("target", nargs="?", default=machine(),
                             help="target platform, defaults to this verification host")
        if op in ("build","ask"):
            cmd.add_argument("text")
            cmd.add_argument("--ref")
        if op=="run":
            cmd.add_argument("profile")
            cmd.add_argument("runid")
    if len(sys.argv) == 1 and sys.stdin.isatty():
        ip = input("服务器 IP / Server IP (Enter = doctor): ").strip()
        a = p.parse_args(["connect", ip] if ip else ["doctor"])
    else:
        a=p.parse_args()
    if a.cmd == "connect":
        from direct import execute, pair
        check(not a.config, "CONNECT_USES_PERSONAL_SETTINGS_ONLY")
        ssh_library()
        a.config = execute(pair(address(a.ip), port_number(a.port), a.reset))
    host=Host(a.config)
    if a.cmd in ("connect","doctor"):
        result=host.rpc("ping",{})
        result.update(runner_host=machine(),profiles=list(host.cfg["profiles"]))
        if a.cmd == "connect":
            result["connected"] = True
    elif a.cmd in ("build","ask"):
        result=host.submit(dict(kind=a.cmd,id=a.id,ref=a.ref,text=message(a.text),
                                target=getattr(a,"target",None)))
    elif a.cmd=="run":
        result=host.run(a.id,a.profile,a.runid)
    elif a.cmd in ("report","feedback"):
        result=host.report(a.id)
        if a.cmd=="feedback":
            result=host.submit(result)
    else:
        result=host.rpc(a.cmd,{"id":key(a.id)})
    print(encode(result).decode())
    if a.cmd in ("run","report") and result["verdict"]!="pass":
        sys.exit(3 if result["verdict"]=="fail" else 4)


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        error = str(exc) if isinstance(exc, BridgeError) else type(exc).__name__
        hints = {
            "NO_CONFIG_RUN_host.py_connect_SERVER_IP": "先运行 python host.py connect 服务器IP",
            "AUTH_FAILED_CHECK_PAIRING_CODE_OR_CLIENT_KEY": "检查配对码。已配对其他机器时，先在服务器确认后运行 start --reset，再重新配对。",
            "SSH_UNREACHABLE_CHECK_BOTH_IPS_PORT_AND_SERVER": "检查两端填写的是对方 IP、服务端仍在运行且端口可达。",
            "SERVER_KEY_CHANGED_CHECK_SERVER": "服务器身份改变。请向管理员核实，确认后再重新配对。",
            "INVALID_IP": "请输入对方的 IP 地址，不带端口。"
        }
        print(json.dumps({"error":error, **({"hint":hints[error]} if error in hints else {})},
                         ensure_ascii=False))
        sys.exit(2)
