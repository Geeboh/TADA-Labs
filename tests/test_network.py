"""LAN selection must work offline without relying on the test host's network."""
from array import array
from pathlib import Path
import socket
import struct
import unittest
from unittest.mock import patch

from athena import network


class NetworkTests(unittest.TestCase):
    def test_private_is_strict_rfc1918(self):
        for value in ("10.0.0.1", "10.255.255.254", "172.16.0.1", "172.31.255.255", "192.168.0.1"):
            self.assertTrue(network.private(value))
        with patch.object(network, "_interfaces", side_effect=AssertionError("unexpected lookup")):
            self.assertEqual(network.resolve(None), "127.0.0.1")
            for value in ("127.0.0.1", "0.0.0.0", "8.8.8.8", "169.254.1.1", "100.64.1.1",
                          "192.0.2.1", "172.15.255.255", "172.32.0.0", "192.169.0.0",
                          "localhost", "::ffff:10.1.1.1", "10.1.1.01", "10.1.2.3:8789", "", 167772161):
                self.assertFalse(network.private(value))
                with self.assertRaises(ValueError):
                    network.resolve(value)

    def test_metric_and_explicit_assignment(self):
        devices = [("eth0", "192.168.1.4"), ("eth1", "10.0.0.8"), ("docker0", "172.17.0.1")]
        with (patch.object(network, "_interfaces", return_value=devices),
              patch.object(network, "_routes", return_value={"eth0": 100, "eth1": 50})):
            self.assertEqual(network.resolve("auto"), "10.0.0.8")
            self.assertEqual(network.resolve("192.168.1.4"), "192.168.1.4")
            with self.assertRaisesRegex(ValueError, "not assigned"):
                network.resolve("192.168.1.9")

    def test_ambiguous_or_missing_lan(self):
        devices = [("lo", "127.0.0.1"), ("eth0", "203.0.113.5")]
        with (patch.object(network, "_interfaces", return_value=devices),
              patch.object(network, "_routes", return_value={})):
            with self.assertRaisesRegex(ValueError, "No private IPv4"):
                network.resolve("auto")
            devices.append(("br-123456", "172.18.0.1"))
            with self.assertRaisesRegex(ValueError, "--lan IP"):
                network.resolve("auto")
            devices.append(("vmbr0", "10.0.0.3"))
            self.assertEqual(network.resolve("auto"), "10.0.0.3")
            devices.append(("vmbr0", "10.0.0.4"))
            with self.assertRaisesRegex(ValueError, "--lan IP"):
                network.resolve("auto")
            self.assertEqual(network.resolve("10.0.0.4"), "10.0.0.4")

    def test_default_route_metrics(self):
        table = b"""Iface Destination Gateway Flags RefCnt Use Metric Mask
eth0 00000000 0100000A 0003 0 0 90 00000000
eth0 00000000 0100000A 0003 0 0 70 00000000
eth1 00000000 0100000A 0002 0 0 10 00000000
eth1 00000000 0100000A 0003 0 0 10 00FFFFFF
"""
        with patch.object(Path, "read_bytes", return_value=table):
            self.assertEqual(network._routes(), {"eth0": 70})
        with patch.object(Path, "read_bytes", side_effect=PermissionError):
            self.assertEqual(network._routes(), {})

    def test_linux_interface_records_and_link_flags(self):
        buffers = []
        entries = [(b"lo", "127.0.0.1"), (b"eth0", "10.0.0.1"),
                   (b"eth0:2", "10.0.0.2"), (b"eth1", "10.0.0.3")]

        def allocate(*args):
            buffers.append(array(*args))
            return buffers[-1]

        def ioctl(_, request, data):
            if request == 0x8912:  # SIOCGIFCONF
                buffer = buffers[-1]
                size = 40 if struct.calcsize("P") == 8 else 32
                for index, (name, ip) in enumerate(entries):
                    struct.pack_into("16sH2x4s", buffer, index*size, name,
                                     socket.AF_INET, socket.inet_aton(ip))
                return struct.pack("iP", len(entries)*size, buffer.buffer_info()[0])
            self.assertEqual(request, 0x8913)
            name = data.split(b"\0", 1)[0]
            flags = {b"lo": 9, b"eth0": 0x1043, b"eth1": 0}[name]
            return struct.pack("16sH", name, flags)

        with patch.object(network, "array", allocate), patch.object(network.fcntl, "ioctl", ioctl):
            self.assertEqual(list(network._interfaces()), [("eth0", "10.0.0.1"), ("eth0", "10.0.0.2")])
