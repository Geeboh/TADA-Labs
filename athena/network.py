"""Select a single dashboard address from Linux interfaces without DNS or remote probes."""
from array import array
import fcntl
from ipaddress import IPv4Address, IPv4Network
import os
from pathlib import Path
import socket
import struct
import sys

PRIVATE = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
BRIDGES = ("docker", "br-", "lxcbr", "virbr", "podman", "veth", "cni")


def private(address: str) -> bool:
    if not isinstance(address, str):
        return False
    try:
        ip = IPv4Address(address)
    except ValueError:
        return False
    return any(ip in block for block in PRIVATE)


def _interfaces():
    """Linux SIOCGIFCONF includes secondary IPv4 addresses. Ignore down and loopback links."""
    size = 40 if struct.calcsize("P") == 8 else 32  # Native struct ifreq size.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        capacity = 32 * size
        while True:
            data = array("B", bytes(capacity))
            request = struct.pack("iP", capacity, data.buffer_info()[0])
            length, _ = struct.unpack("iP", fcntl.ioctl(sock, 0x8912, request))
            if length + size <= capacity:
                break
            capacity *= 2
        for pos in range(0, length, size):
            name, raw = struct.unpack_from("16s4x4s", data, pos)
            name = name.split(b"\0", 1)[0].split(b":", 1)[0]
            try:
                flags = fcntl.ioctl(sock, 0x8913, name.ljust(size, b"\0"))  # SIOCGIFFLAGS
            except OSError:
                continue  # Interface disappeared during discovery.
            if struct.unpack_from("H", flags, 16)[0] & 0x9 == 1:  # IFF_UP, no IFF_LOOPBACK
                yield os.fsdecode(name), socket.inet_ntoa(raw)


def _routes():
    """Minimum metric for each up default route, when procfs is available."""
    routes = {}
    try:
        lines = Path("/proc/net/route").read_bytes().splitlines()[1:]
        for line in lines:
            name, dest, _, flags, _, _, metric, mask, *_ = line.split()
            if dest == mask == b"00000000" and int(flags, 16) & 1:
                key = os.fsdecode(name)
                routes[key] = min(int(metric), routes.get(key, int(metric)))
    except (OSError, ValueError):
        return {}
    return routes


def resolve(lan: str | None) -> str:
    if lan is None:
        return "127.0.0.1"
    if lan != "auto" and not private(lan):
        raise ValueError("Use --lan with a private IPv4 address in 10/8, 172.16/12 or 192.168/16")
    local = [(name, ip) for name, ip in _interfaces() if private(ip)]
    if not local:
        raise ValueError("No private IPv4 LAN address on an active interface. Check the host network.")
    if lan != "auto":
        if any(ip == lan for _, ip in local):
            return lan
        raise ValueError(f"{lan} is not assigned to an active interface on this host")
    routes = _routes()
    candidates = [(routes.get(name, float("inf")), ip) for name, ip in local
                  if not name.startswith(BRIDGES)]
    if candidates:
        best = min(candidates)[0]
        choices = {ip for metric, ip in candidates if metric == best}
        if len(choices) == 1:
            return choices.pop()
    options = ", ".join(f"{name} {ip}" for name, ip in local)
    raise ValueError(f"Choose a trusted interface with --lan IP. Available addresses include {options}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Expected auto or a private IPv4 address")
    try:
        print(resolve(sys.argv[1]))
    except (OSError, ValueError) as exc:
        sys.exit(f"ATHENA · {exc}")
