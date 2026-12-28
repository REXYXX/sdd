"""Shared by both standalone bundles. State always lives outside the source tree by default."""
import ipaddress
import os
from pathlib import Path
import tempfile
from protocol import BridgeError, check, encode

PORT = 8022


def home(role):
    return Path(os.environ.get("SDD_BRIDGE_HOME") or Path.home()/".sdd-bridge").resolve()/role


def address(value):
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        raise BridgeError("INVALID_IP") from None
    check(not ip.is_unspecified and not ip.is_multicast, "INVALID_IP")
    return str(ip)


def port_number(value):
    check(type(value) is int and 1 <= value <= 65535, "INVALID_PORT")
    return value


def store(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(encode(data)+b"\n")
    try:
        os.replace(f.name, path)
    finally:
        Path(f.name).unlink(missing_ok=True)


def ssh_library():
    try:
        import asyncssh
    except ImportError as exc:
        raise BridgeError("Install LAN dependency: python -m pip install -r requirements.txt") from exc
    return asyncssh


def identity(path):
    ssh = ssh_library()
    if not path.exists():
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        data = ssh.generate_private_key("ssh-ed25519").export_private_key()
        with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as f:
            f.write(data)
    return ssh.read_private_key(path)


def public(key):
    return key.export_public_key().decode("ascii").strip()
