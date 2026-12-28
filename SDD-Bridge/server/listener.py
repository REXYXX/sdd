"""An application-only SSH listener. It never launches a command or a shell."""
import asyncio
import json
import secrets
import socket
import time
from lan import PORT, address, home, identity, port_number, public, ssh_library, store
from protocol import BridgeError, LIMIT, check, encode, sha


def local_ip(peer):
    # Select the same local interface the OS would use for traffic back to the host.
    family = socket.AF_INET6 if ":" in peer else socket.AF_INET
    with socket.socket(family, socket.SOCK_DGRAM) as s:
        s.connect((peer, PORT))
        return s.getsockname()[0]


class Pairing:
    def __init__(self, path, ip, port, reset):
        self.path = path
        previous = json.loads(path.read_bytes()) if path.exists() else {}
        check(ip or previous.get("ip"), "FIRST_START_NEEDS_HOST_IP")
        self.ip = address(ip or previous["ip"])
        self.port = port_number(port if port is not None else previous.get("port", PORT))
        self.client = None if reset else previous.get("client")
        self.pin = None if self.client else f"{secrets.randbelow(100000000):08d}"
        self.expires = time.monotonic() + 300
        self.remaining = 5

    def save(self):
        store(self.path, dict(ip=self.ip, port=self.port, client=self.client))

    def authorize(self, password):
        if not self.pin or self.remaining <= 0 or time.monotonic() >= self.expires:
            return False
        self.remaining -= 1
        if not secrets.compare_digest(self.pin.encode(), password.encode()):
            return False
        self.pin = None
        return True

    def register(self, line):
        check(self.pin is None and not self.client, "PAIRING_CLOSED")
        key = ssh_library().import_public_key(line)
        check(key.get_algorithm() == "ssh-ed25519", "EXPECTED_ED25519")
        self.client = public(key)
        self.save()


async def read_request(stream, limit):
    buf = bytearray()
    while len(buf) <= limit:
        data = await stream.read(min(8192, limit+1-len(buf)))
        if not data:
            break
        buf.extend(data)
        if b"\n" in data:
            break
    check(len(buf) <= limit and buf.endswith(b"\n"), "BAD_HEADER")
    return bytes(buf)


async def listen(config, args, info, dispatch, worker=None):
    ssh = ssh_library()
    folder = home("server")/sha(str(config.resolve()).encode())[:20]
    pair = Pairing(folder/"peer.json", args.ip, args.port, args.reset)
    server_key = identity(folder/"identity")
    local = local_ip(pair.ip)

    class Access(ssh.SSHServer):
        def connection_made(self, conn):
            if conn.get_extra_info("peername")[0] != pair.ip:
                conn.abort()

        def begin_auth(self, username):
            return True

        def public_key_auth_supported(self):
            return True

        def validate_public_key(self, username, key):
            return username == "sdd" and pair.client == public(key)

        def password_auth_supported(self):
            return pair.pin is not None

        def validate_password(self, username, password):
            return username == "pair" and pair.authorize(password)

    async def handle(proc):
        user = proc.get_extra_info("username")
        if user == "pair" and proc.command == "sdd-pair-v1":
            line = await asyncio.wait_for(read_request(proc.stdin, 1024), 10)
            pair.register(line)
            print("Paired", pair.ip, flush=True)
            proc.stdout.write(b"ok\n")
        elif user == "sdd" and proc.command == "sdd-info-v1":
            proc.stdout.write(encode(info)+b"\n")
        elif user == "sdd" and proc.command == "sdd-bridge-v1":
            line = await asyncio.wait_for(read_request(proc.stdin, LIMIT), 12)
            header, blob = await asyncio.to_thread(dispatch, config, line)
            proc.stdout.write(header)
            if blob is not None:
                with blob:
                    while chunk := blob.read(65536):
                        proc.stdout.write(chunk)
                        await proc.stdout.drain()
        else:
            return 1
        return 0

    async def process(proc):
        try:
            status = await asyncio.wait_for(handle(proc), 180)
        except (BridgeError, ssh.Error, ValueError, OSError, asyncio.TimeoutError):
            status = 1
        proc.exit(status)

    async with await ssh.listen(local, pair.port, server_factory=Access, config=None,
            server_host_keys=[server_key], process_factory=process, encoding=None,
            kbdint_auth=False, allow_pty=False, agent_forwarding=False, x11_forwarding=False,
            gss_auth=False, gss_kex=False, login_timeout=20) as server:
        pair.save()
        print(f"SSH {local} port {pair.port} | host {pair.ip} | mode {info['mode']}")
        print("Server SSH fingerprint:", server_key.get_fingerprint())
        if pair.pin:
            print(f"Pairing code: {pair.pin}  (5 min, 5 attempts, restart to renew)")
        else:
            print("Paired | start --reset to replace the host")
        print(f"Host: python host.py connect {local}" +
              (f" --port {pair.port}" if pair.port != PORT else ""), flush=True)
        if worker:
            while True:
                state = await asyncio.to_thread(worker, config)
                if state == "idle":
                    await asyncio.sleep(1)
        else:
            await server.wait_closed()
