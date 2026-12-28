"""Loopback fixtures, never deployed with the host bundle. No user text is run."""
import argparse
import json
import shutil
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer


def serve(port, root, probe, mode):
    def log(verb, data):
        with (root / "events.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps([verb,data])+"\n")

    def build(request: dict) -> dict:
        log("build",request)
        if request["text"] == "lost":
            return {"unknown":"service lost acknowledgment"}
        return {"state":"pending","ticket":"t-"+request["id"]}

    def poll(project: str, ticket: str, id: str) -> dict:
        log("poll",id)
        assert ticket == "t-"+id
        p = root / "release/demo-station-a" / id
        p.mkdir(parents=True,exist_ok=True)
        name = next(r[1]["target"] for r in
            (json.loads(line) for line in (root/"events.jsonl").read_text(encoding="utf8").splitlines())
            if r[0]=="build" and r[1]["id"]==id)
        dest = {"windows-x64":"app.exe","linux-x64":"app","board-m4-v1":"firmware.bin"}[name]
        shutil.copyfile(probe,p/dest)
        return {"state":"ready","revision":"demo-r1","debug":"private internal field"}

    def feedback(request: dict) -> dict:
        log("feedback",request)
        return {"state":"accepted"}

    def ask(request: dict) -> dict:
        log("ask",request)
        if request["text"]=="private":
            return {"state":"answered","answer":"#include <private.h>"}
        return {"state":"answered","answer":"请核对测试输入和协议版本。","trace":"should-not-pass"}

    if mode=="http":
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                route = self.path.lstrip("/")
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if route != "poll":
                    assert self.headers.get("Idempotency-Key")
                if route=="poll":
                    payload["ticket"]=payload.pop("job")
                reply={"data":{"service":{"build":build,"ask":ask,"feedback":feedback,
                                    "poll":poll}[route](**payload)}}
                data=json.dumps(reply).encode()
                self.send_response(200)
                self.send_header("Content-Type","application/json")
                self.send_header("Content-Length",str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            def log_message(self,*args):
                pass
        HTTPServer(("127.0.0.1",port),Handler).serve_forever()
    else:
        from mcp.server.fastmcp import FastMCP
        svc=FastMCP(name="fixture",host="127.0.0.1",port=port,log_level="ERROR",
                    stateless_http=True,json_response=True)
        for name,func in [("development_build",build),("job_status",poll),
                          ("explain_behavior",ask),("receive_result",feedback)]:
            svc.add_tool(func,name=name)
        svc.run(transport="streamable-http")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("mode",choices=("mcp","http"))
    p.add_argument("port",type=int)
    p.add_argument("root",type=Path)
    p.add_argument("probe",type=Path)
    a=p.parse_args()
    serve(a.port,a.root,a.probe,a.mode)
