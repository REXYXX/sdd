"""End-to-end LAN pairing in temporary accounts on 127.0.0.1. Never uses live SSH settings."""
import argparse
import asyncio
from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

BASE = Path(__file__).resolve().parents[1]
IP = "127.0.0.1"


def port():
    with socket.socket() as sock:
        sock.bind((IP, 0))
        return str(sock.getsockname()[1])


@contextmanager
def background(cwd, *args):
    with subprocess.Popen([sys.executable, "-B", "-u", *args], cwd=cwd,
                          stdout=subprocess.PIPE, text=True, encoding="utf8") as child:
        try:
            yield child
        finally:
            child.terminate()
            child.wait(10)


@contextmanager
def listen(cwd, *args):
    with background(cwd, BASE/"server/gateway.py", "start", *args) as proc:
        code = None
        for line in proc.stdout:
            if line.startswith("Pairing code: "):
                code = line.split()[2]
            if line.startswith("Host: "):
                break
        else:
            raise RuntimeError("LAN service failed to start")
        yield code


def cli(cwd, script, *args, code="", rc=0):
    result = subprocess.run([sys.executable, "-B", BASE/script, *args], cwd=cwd, input=code+"\n",
                            encoding="utf8", capture_output=True, timeout=30)
    assert result.returncode == rc, (args, result.stdout, result.stderr)
    assert not code or (code not in result.stdout and code not in result.stderr)
    return json.loads(result.stdout)


async def restricted(link):
    sys.path.insert(0, str(BASE/"host"))
    from direct import authenticated
    async with authenticated(link) as conn:
        assert (await conn.run("not-a-bridge-request", timeout=5)).exit_status == 1


def run(root, probe, mode):
    server = root/"server"
    host = root/"host"
    for path in (server,host):
        path.mkdir()
    client = root/"client-state"
    srv = root/"service-state"
    listen_port = port()
    start = [IP, "--port", listen_port]
    connect = ["connect", *start]

    def h(*args, **kwargs):
        os.environ["SDD_BRIDGE_HOME"] = str(client)
        return cli(host, "host/host.py", *args, **kwargs)

    def g(*args, **kwargs):
        os.environ["SDD_BRIDGE_HOME"] = str(srv)
        return cli(server, "server/gateway.py", *args, **kwargs)

    def wait(jid, expected):
        for _ in range(25):
            if h("status", jid)["state"] == expected:
                return
            time.sleep(0.25)
        raise AssertionError((jid, expected))

    os.environ["SDD_BRIDGE_HOME"] = str(srv)
    if mode != "inbox":
        api_port = port()
        cfg = json.loads((BASE/f"server/server.{mode}.example.json").read_bytes())
        agent = cfg["agent"]
        agent.pop("token_env")
        cfg.update(publication="trusted-release", poll_seconds=0)
        url = "http://127.0.0.1:"+api_port
        if mode == "http":
            for k, route in agent["routes"].items():
                route.update(url=url+"/"+k, result_path="data.service")
        else:
            agent["url"] = url+"/mcp"
        (server/"server.json").write_text(json.dumps(cfg), encoding="utf8")
        with background(server, BASE/"tests/mock_agent.py", mode, api_port, server, probe):
            with listen(server, *start) as code:
                info = h(*connect, code=code)
                assert info["mode"] == mode and info["project"] == "demo"
                h("ask", "q1", "检查接口")
                wait("q1", "answered")
                h("build","b1",info["runner_host"],"构建")
                wait("b1","ready")
                assert h("fetch","b1")["verified"]
                assert h("run","b1","smoke","r1")["verdict"] == "pass"
                h("feedback","r1")
                wait("r1","accepted")
                print("LAN",mode,"scope, automatic worker, question, build, binary, run and feedback passed")
        return
    with listen(server, *start) as code:
        wrong = f"{(int(code)+1)%100000000:08d}"
        assert "AUTH_FAILED" in h(*connect, code=wrong, rc=2)["error"]
        assert not (client/"host/host.json").exists()
        info = h(*connect, code=code)
        assert info["connected"] and info["mode"] == "inbox"
        assert h("doctor")["runner_host"] == info["runner_host"]
        assert h(*connect)["connected"]  # no code required
        saved = (client/"host/host.json").read_bytes()
        assert code.encode() not in saved
        asyncio.run(restricted(json.loads(saved)["lan"]))
        other = root/"another-client"
        os.environ["SDD_BRIDGE_HOME"] = str(other)
        assert "AUTH_FAILED" in cli(host,"host/host.py",*connect,code=code,rc=2)["error"]
        assert h("ask","q1","支持离线启动吗？")["state"] == "queued"
        assert g("jobs")[0]["id"] == "q1"
        assert "支持离线启动吗" in g("inspect","q1")["payload"]
        g("reply","q1","支持")
        assert h("status","q1")["answer"] == "支持"
        h("build","b1","本机验证")
        assert json.loads(g("inspect","b1")["payload"])["target"] == info["runner_host"]
        g("publish","b1","test-v1",str(probe))
        result = h("fetch","b1")
        assert (Path(result["directory"])/"artifact").read_bytes() == probe.read_bytes()
        assert h("run","b1","smoke","r1")["verdict"] == "pass"
        assert h("report","r1")["ref"] == "b1"
        h("feedback","r1")
        assert g("accept","r1")["state"] == "accepted"
        assert h("status","r1")["state"] == "accepted"
        subprocess.run([sys.executable, "-B", BASE/"tests/check_stdio.py", "--paired"],
                       cwd=host, check=True, timeout=60)
        assert json.loads(g("inspect","mcp-build")["payload"])["target"] == info["runner_host"]
        print("LAN inbox: wrong PIN, pairing, command isolation, replay denial and round trip passed",flush=True)
    os.environ["SDD_BRIDGE_HOME"] = str(srv)
    with listen(server) as code:
        assert code is None
        assert h("status","q1")["answer"] == "支持"
    os.environ["SDD_BRIDGE_HOME"] = str(root/"replacement")
    with listen(server, *start):
        assert "SERVER_KEY_CHANGED" in h("doctor",rc=2)["error"]
        assert "SERVER_KEY_CHANGED" in h(*connect,rc=2)["error"]
        assert (client/"host/host.json").read_bytes() == saved
    os.environ["SDD_BRIDGE_HOME"] = str(srv)
    with listen(server, "--reset") as code:
        assert "AUTH_FAILED" in h("doctor",rc=2)["error"]
        assert h(*connect,code=code)["connected"]
    print("Restart, changed server key detection and explicit re-pair passed")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    p = argparse.ArgumentParser()
    p.add_argument("probe", type=Path)
    p.add_argument("--mode", choices=("inbox", "http", "mcp"), default="inbox")
    a = p.parse_args()
    os.environ["PYTHONUTF8"] = "1"
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp), a.probe.resolve(strict=True), a.mode)
