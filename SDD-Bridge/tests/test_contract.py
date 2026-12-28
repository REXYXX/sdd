"""Fast, offline tests. No SSH, device, or CodeAgent required."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

BASE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE/"server"))
from gateway import Exchange, public_text, check_windows_image
from listener import Pairing
from adapters import bind
from protocol import BridgeError, validate_event, sha


class PairingContract(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"peer.json"
        self.pair = Pairing(self.path, "127.0.0.1", None, False)

    def test_one_use(self):
        code = self.pair.pin
        self.pair.save()
        self.assertNotIn("pin", json.loads(self.path.read_bytes()))
        self.assertTrue(self.pair.authorize(code))
        self.assertFalse(self.pair.authorize(code))
        self.assertEqual(Pairing(self.path,None,None,False).port, 8022)

    def test_attempt_limit(self):
        for _ in range(5):
            self.assertFalse(self.pair.authorize("incorrect"))
        self.assertFalse(self.pair.authorize(self.pair.pin))

    def test_expired(self):
        with patch("listener.time.monotonic", return_value=self.pair.expires):
            self.assertFalse(self.pair.authorize(self.pair.pin))

    def test_invalid_ip_and_port(self):
        for ip, port in [("0.0.0.0",8022), ("name",8022), ("127.0.0.1",65536)]:
            with self.subTest(ip=ip,port=port), self.assertRaises(BridgeError):
                Pairing(self.path, ip, port, False)


def image_header(machine=0x8664, flags=2):
    """Only the signature and fields consumed by the release check."""
    return (b"MZ".ljust(60,b"\0") + (64).to_bytes(4,"little") + b"PE\0\0" +
            machine.to_bytes(2,"little") + bytes(16) + flags.to_bytes(2,"little"))


class Contract(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        p=Path(t.name)/"server.json"
        self.config=p
        p.write_bytes((BASE/"server/server.http.example.json").read_bytes())
        self.ex=Exchange(p)
        self.addCleanup(self.ex.db.close)
        self.build=dict(kind="build",id="b1",ref=None,text="build it",target="windows-x64")
        self.report=dict(kind="feedback",id="r1",ref="b1",target="windows-x64",station="station-a",
                         sha256=sha(image_header()),suite="demo",suite_sha256=sha(b"suite"),
                         cases=[dict(case="b01",state="pass",exit=0,ms=5)],verdict="pass")

    def publish(self):
        self.ex.submit(self.build)
        d=self.ex.out/"b1"
        d.mkdir(parents=True)
        (d/"app.exe").write_bytes(image_header())
        with patch("adapters.invoke",return_value={"state":"ready","revision":"v1"}):
            self.assertEqual(self.ex.tick()["state"],"review")
        with self.ex.db:
            self.ex.release("b1")

    def test_windows_target(self):
        check_windows_image(image_header(0xaa64), "windows-arm64", "app.exe")
        with self.assertRaisesRegex(BridgeError,"WRONG_PE_ARCH"):
            check_windows_image(image_header(0xaa64), "windows-x64", "app.exe")
        with self.assertRaisesRegex(BridgeError,"WRONG_PE_KIND"):
            check_windows_image(image_header(flags=0x2002), "windows-x64", "app.exe")

    def test_reject_linux_and_truncated_files(self):
        for data in (b"\x7fELF"+bytes(120),b"MZ123",image_header()[:-1]):
            with self.assertRaisesRegex(BridgeError,"NOT_PE"):
                check_windows_image(data, "windows-x64", "app.exe")

    def test_identity_and_replay(self):
        self.assertEqual(self.ex.submit(self.build), self.ex.submit(self.build))
        with self.assertRaisesRegex(BridgeError,"ID_CONFLICT"):
            self.ex.submit(dict(self.build,text="not the same"))

    def test_scope(self):
        with self.assertRaisesRegex(BridgeError,"WRONG_SCOPE"):
            self.ex.rpc(dict(project="demo",station="other",version=1,op="ping",data={}))

    def test_disallow_shell_and_path(self):
        for action in ("exec","shell","read","release"):
            with self.subTest(action=action), self.assertRaises(BridgeError):
                self.ex.rpc(dict(project="demo",station="station-a",version=1,op=action,data={}))
        for extra in (dict(id="../b"),dict(id="con"),dict(path="file.c"),dict(command="run"),
                      dict(target="unknown")):
            with self.subTest(extra=extra),self.assertRaises(BridgeError):
                self.ex.submit({**self.build,**extra})

    def test_protect_review_and_reject_code(self):
        self.ex.submit(dict(self.build,kind="ask",target=None))
        with patch("adapters.invoke",return_value={"state":"answered","answer":"summary","raw":"private"}):
            self.ex.tick()
        self.assertNotIn("answer",self.ex.status("b1"))
        with self.ex.db:
            self.ex.release("b1")
        self.assertEqual(self.ex.status("b1")["answer"],"summary")
        self.assertNotIn("raw",self.ex.status("b1"))
        for s in ("#include <internal.h>", "secret=abc","/srv/private/file.cpp"):
            with self.assertRaises(BridgeError):
                public_text(s)

    def test_pin_feedback(self):
        self.publish()
        for bad in (dict(sha256=sha(b"old")),dict(station="other"),dict(target="linux-x64"),
                    dict(stdout="sensitive"),dict(verdict="fail"),dict(cases=[])):
            with self.subTest(bad=bad),self.assertRaises(BridgeError):
                self.ex.submit({**self.report,**bad})
        self.assertEqual(self.ex.submit(self.report)["state"],"queued")

    def test_no_duplicate_or_skipped_pass(self):
        with self.assertRaises(BridgeError):
            validate_event(dict(self.report,cases=self.report["cases"]*2))
        with self.assertRaises(BridgeError):
            validate_event(dict(self.report,cases=[dict(case="a",exit=None,ms=0,state="skipped")]))

    def test_uncertain_not_replayed(self):
        self.ex.submit(self.build)
        with patch("adapters.invoke",side_effect=TimeoutError) as f:
            self.assertEqual(self.ex.tick()["state"],"uncertain")
            self.assertEqual(self.ex.tick()["state"],"idle")
            self.assertEqual(f.call_count,1)

    def test_config_binding(self):
        values={"id":"b1","related":{"request":{"text":"文本"}}}
        self.assertEqual(bind({"job":"$id","prompt":"$related.request.text"},values),
                         {"job":"b1","prompt":"文本"})

    def test_no_unexpected_files(self):
        self.ex.submit(self.build)
        d=self.ex.out/"b1"
        d.mkdir(parents=True)
        (d/"app.exe").write_bytes(b"text")
        with patch("adapters.invoke",return_value={"state":"ready","revision":"hash"}):
            self.assertEqual(self.ex.tick()["state"],"uncertain")
        self.assertNotIn("manifest",self.ex.status("b1"))


if __name__=="__main__":
    unittest.main()
