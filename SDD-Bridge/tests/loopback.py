"""Exercise the OpenSSH client against an isolated, loopback-only AsyncSSH fixture."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import asyncssh

BASE=Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE/"host"))
from host import machine


def store(path, value):
    path.write_text(json.dumps(value,ensure_ascii=False),encoding="utf-8")


def run_checks(temp, mode, probe):
    with socket.socket() as s:
        s.bind(("127.0.0.1",0))
        port=s.getsockname()[1]
    url=f"http://127.0.0.1:{port}"
    hostconf=json.loads((BASE/"host/host.example.json").read_text(encoding="utf8"))
    hostconf["ssh_config"]="openssh"
    target=machine()
    if target not in ("windows-x64","linux-x64"):
        raise RuntimeError("Fixture needs a Windows x64 or Linux x64 runner")
    pc=hostconf["profiles"]
    pc["smoke"]={"enabled":True,"target":target,"runner_host":target,"mode":"native",
                 "cases":[{"id":"read","stdin":"LEFT\n","stdout":"LEFT 5\n","exit":0}]}
    pc["mismatch"]={**pc["smoke"],"cases":[{"id":"wrong","stdin":"LEFT\n","stdout":"LEFT 4\n"}]}
    pc["hang"]={**pc["smoke"],"cases":[{"id":"slow","args":["--wait"],"exit":0,"timeout":0.1},
                                        {"id":"remaining","args":["--self-test"],"exit":0}]}
    pc["device"]={**pc["smoke"],"mode":"harness","runner":str(probe),"target":"board-m4-v1",
                  "cases":[{"id":"probe","args":["offline"],"exit":0}]}
    pc["disabled"]={**pc["smoke"],"enabled":False}
    store(temp/"host.json",hostconf)
    cfg=json.loads((BASE / f"server/server.{mode}.example.json").read_text(encoding="utf8"))
    cfg["poll_seconds"]=0
    cfg["agent"].pop("token_env")
    if mode=="mcp":
        cfg["agent"]["url"]=url+"/mcp"
    else:
        for k,v in cfg["agent"]["routes"].items():
            v.update(url=url+"/"+k,result_path="data.service")
    store(temp/"server.json",cfg)

    def cmd(file,*args,rc=0):
        done=subprocess.run([sys.executable,"-B","-X","utf8",BASE/file,*args],
             cwd=temp,capture_output=True,encoding="utf8",timeout=65)
        if done.returncode!=rc:
            raise RuntimeError((args,done.returncode,done.stdout,done.stderr[-900:]))
        return json.loads(done.stdout)

    def host(*a,rc=0):
        return cmd("host/host.py",*a,rc=rc)

    def srv(*a):
        return cmd("server/gateway.py",*a)

    def tick(expected):
        got=srv("tick")
        assert got["state"]==expected,got

    api=subprocess.Popen([sys.executable,"-B","-X","utf8",BASE/"tests/mock_agent.py",
                          mode,str(port),temp,probe],cwd=temp)
    try:
        for _ in range(100):
            if api.poll() is not None:
                raise RuntimeError("mock service unavailable")
            try:
                with socket.create_connection(("127.0.0.1",port),timeout=0.1):
                    break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError("mock service start timed out")
        ssh=subprocess.run(["ssh","-T","-F",str(temp/"openssh"),"-o","StrictHostKeyChecking=yes",
                            "-o","BatchMode=yes","sdd-validation","sdd-bridge-v1"],
                           input=b"{}\n",capture_output=True,timeout=10)
        if ssh.returncode!=0:
            raise RuntimeError(ssh.stderr)
        assert host("doctor")["runner_host"]==target
        print(mode, "SSH handshake and project check passed",flush=True)
        build=["build","b1",target,"检查空闲名额"]
        assert host(*build)["state"]=="queued"
        assert host(*build)["state"]=="queued"
        assert host("build","b1",target,"changed",rc=2)["error"]=="ID_CONFLICT"
        tick("waiting")
        tick("review")
        assert "manifest" not in host("status","b1")
        assert host("fetch","b1",rc=2)["error"]=="NOT_READY"
        srv("release","b1")
        artifact=host("fetch","b1")
        data=Path(artifact["directory"])/"artifact"
        assert data.read_bytes()==probe.read_bytes()
        assert host("run","b1","smoke","r1")["verdict"]=="pass"
        assert host("run","b1","smoke","r1",rc=2)["error"]=="RUN_EXISTS"
        assert host("run","b1","mismatch","r2",rc=3)["verdict"]=="fail"
        assert host("feedback","r2")["state"]=="queued"
        tick("accepted")
        assert host("feedback","r2")["state"]=="accepted"
        assert host("ask","q1","为什么返回结果和预期不同？","--ref","r2")["state"]=="queued"
        tick("review")
        assert "answer" not in host("status","q1")
        srv("release","q1")
        ans=host("status","q1")
        assert "核对" in ans["answer"] and "trace" not in ans
        events=[json.loads(s) for s in (temp/"events.jsonl").read_text(encoding="utf8").splitlines()]
        assert [e[0] for e in events]==["build","poll","feedback","ask"]
        assert events[-1][1]["related"]["request"]["verdict"]=="fail"
        assert "LEFT 5" not in json.dumps(events)
        print(mode,"async build, review, download, native pass/fail, feedback, linked answer passed",flush=True)
        if mode=="mcp":
            subprocess.run([sys.executable,"-B","-X","utf8",BASE/"tests/check_stdio.py"],
                           cwd=temp,timeout=65,check=True)
        if mode=="http":
            assert host("run","b1","device","bad",rc=2)["error"]=="WRONG_TARGET"
            assert host("run","b1","disabled","bad",rc=2)["error"]=="PROFILE_DISABLED"
            inc=host("run","b1","hang","r3",rc=4)
            assert [i["state"] for i in inc["cases"]]==["timeout","skipped"]
            data.write_bytes(b"stale")
            assert host("run","b1","smoke","bad",rc=2)["error"]=="INTEGRITY_ERROR"
            blob=temp/"var/demo-station-a/blobs/b1"
            blob.write_bytes(b"wrong")
            assert host("fetch","b1",rc=2)["error"]=="INTEGRITY_ERROR"
            assert data.read_bytes()==b"stale"
            host("build","b2","board-m4-v1","测试设备")
            tick("waiting")
            tick("review")
            srv("release","b2")
            host("fetch","b2")
            assert host("run","b2","device","r4",rc=4)["cases"][0]["state"]=="infra"
            host("ask","q2","private")
            tick("uncertain")
            assert "answer" not in host("status","q2")
            host("build","b3",target,"lost")
            tick("uncertain")
            tick("idle")
            store(temp/"reply.json",{"state":"failed"})
            assert srv("reconcile","b3","reply.json")["state"]=="failed"
            print(mode,"negative cases, timeouts, fake device isolation and reconciliation passed",flush=True)
    finally:
        api.terminate()
        api.wait(timeout=10)


async def exercise(mode,probe):
    with tempfile.TemporaryDirectory(prefix="ssh-lab-",dir=Path.cwd()) as tmp:
        temp=Path(tmp).resolve()
        os.environ["SDD_BRIDGE_HOME"] = str(temp/"separate-state")
        user_key=asyncssh.generate_private_key("ssh-ed25519")
        server_key=asyncssh.generate_private_key("ssh-ed25519")
        user_key.write_private_key(temp/"identity")
        (temp/"identity").chmod(0o600)
        if os.name=="nt":
            import re
            who=subprocess.check_output(["whoami","/user","/fo","csv","/nh"])
            sid=re.search(rb"S-1-[0-9-]+",who).group().decode()
            subprocess.run(["icacls",str(temp/"identity"),"/inheritance:r","/grant:r",
                            "*"+sid+":(F)"],check=True,stdout=subprocess.PIPE)

        class Auth(asyncssh.SSHServer):
            def begin_auth(self,user):
                return True
            def public_key_auth_supported(self):
                return True
            def validate_public_key(self,user,pub):
                return user=="fixture" and pub==user_key.convert_to_public()

        async def handler(channel):
            if channel.command!="sdd-bridge-v1":
                channel.exit(1)
                return
            req=await channel.stdin.readline()
            child=await asyncio.create_subprocess_exec(sys.executable,"-B","-X","utf8",
                str(BASE/"server/gateway.py"),"rpc",cwd=temp,stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE)
            out,_=await child.communicate(req)
            channel.stdout.write(out)
            channel.exit(child.returncode)

        async with await asyncssh.create_server(Auth,"127.0.0.1",0,server_host_keys=[server_key],
                process_factory=handler,encoding=None) as listener:
            port=listener.get_port()
            (temp/"known").write_bytes(f"[127.0.0.1]:{port} ".encode()+server_key.export_public_key())
            (temp/"openssh").write_text(
                f'Host sdd-validation\n HostName 127.0.0.1\n Port {port}\n User fixture\n'
                f' IdentitiesOnly yes\n IdentityFile "{temp.as_posix()}/identity"\n'
                f' UserKnownHostsFile "{temp.as_posix()}/known"\n',encoding="utf8")
            await asyncio.to_thread(run_checks,temp,mode,probe)


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Do not run tests with -O")
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=("http","mcp"))
    parser.add_argument("probe",type=Path)
    opt=parser.parse_args()
    asyncio.run(exercise(opt.mode,opt.probe.resolve(strict=True)))
