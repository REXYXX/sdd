"""First-use pairing and pinned SSH transport for the LAN listener."""
import asyncio
import getpass
import json
from pathlib import Path
import sys
from lan import address, home, identity, port_number, public, ssh_library, store
from protocol import BridgeError, LIMIT, check, key


def config_path(explicit=None):
    if explicit:
        return Path(explicit)
    paired = home("host")/"host.json"
    return paired if paired.exists() else Path("host.json")


def options(link):
    ssh = ssh_library()
    pinned = ssh.import_public_key(link["server_key"])
    return dict(host=address(link["ip"]), port=port_number(link["port"]),
                config=None, known_hosts=([pinned], [], []), agent_path=None,
                kbdint_auth=False, connect_timeout=12, login_timeout=12, encoding=None)


def authenticated(link):
    return ssh_library().connect(**options(link), username="sdd",
                                 client_keys=[identity(home("host")/"identity")],
                                 password_auth=False)


async def exchange(link, request, output, limit):
    async with authenticated(link) as conn:
        async with conn.create_process("sdd-bridge-v1") as proc:
            proc.stdin.write(request)
            proc.stdin.write_eof()
            size = 0
            while chunk := await proc.stdout.read(65536):
                size += len(chunk)
                check(size <= limit + LIMIT, "SIZE_LIMIT")
                output.write(chunk)
            await proc.wait_closed()
            check(proc.exit_status == 0, "SSH_REQUEST_FAILED")


def execute(coro, timeout=None):
    ssh = ssh_library()
    try:
        return asyncio.run(asyncio.wait_for(coro, timeout))
    except ssh.HostKeyNotVerifiable as exc:
        raise BridgeError("SERVER_KEY_CHANGED_CHECK_SERVER") from exc
    except ssh.PermissionDenied as exc:
        raise BridgeError("AUTH_FAILED_CHECK_PAIRING_CODE_OR_CLIENT_KEY") from exc
    except (OSError, ssh.Error, asyncio.TimeoutError) as exc:
        raise BridgeError("SSH_UNREACHABLE_CHECK_BOTH_IPS_PORT_AND_SERVER") from exc


async def discover(link):
    async with authenticated(link) as conn:
        status = await conn.run("sdd-info-v1", timeout=15)
        check(status.exit_status == 0 and len(status.stdout) <= LIMIT, "LAN_INFO_FAILED")
        return json.loads(status.stdout)


async def pair(ip, port, reset):
    ssh = ssh_library()
    path = home("host")/"host.json"
    old = json.loads(path.read_bytes()) if path.exists() else {}
    peer = await asyncio.wait_for(ssh.get_server_host_key(ip, port, config=None), 12)
    check(peer is not None, "NO_SERVER_KEY")
    link = dict(ip=ip, port=port, server_key=public(peer))
    previous = old.get("lan", {}).get("server_key")
    check(not previous or previous == link["server_key"] or reset,
          "SERVER_KEY_CHANGED_VERIFY_BEFORE_CONNECT_WITH_--reset")
    info = None
    if previous == link["server_key"]:
        try:
            info = await discover(link)
        except ssh.PermissionDenied:
            pass  # A local reset on the server requires a fresh pairing code.
    if info is None:
        print("Server SSH fingerprint:", peer.get_fingerprint(), file=sys.stderr, flush=True)
        prompt = "核对服务器指纹后输入 8 位配对码 / Pairing code: "
        if sys.stdin.isatty():
            code = getpass.getpass(prompt)
        else:
            print(prompt, file=sys.stderr, flush=True)
            code = sys.stdin.readline().strip()
        check(len(code) == 8 and code.isascii() and code.isdigit(), "INVALID_PAIRING_CODE")
        client = identity(home("host")/"identity")
        async with ssh.connect(**options(link), username="pair", password=code,
                               client_keys=None, public_key_auth=False) as conn:
            result = await conn.run("sdd-pair-v1", input=client.export_public_key(), timeout=15)
            check(result.exit_status == 0 and result.stdout == b"ok\n", "PAIRING_FAILED")
        info = await discover(link)
    project, station = key(info["project"]), key(info["station"])
    # Bind cached reports and artifacts to a server, even when both use the default scope.
    server_id = peer.get_fingerprint("sha256").split(":")[1].replace("/", "_").replace("+", "-")
    same = previous == link["server_key"] and (old.get("project"),old.get("station")) == (project,station)
    cfg = old if same else dict(workspace="results/"+server_id, profiles={})
    cfg.update(lan=link, project=project, station=station)
    store(path, cfg)
    return path
