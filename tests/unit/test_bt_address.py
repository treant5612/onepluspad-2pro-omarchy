# SPDX-License-Identifier: MIT
"""The Bluetooth address helper, against a made-up kernel on a socket pair."""

import contextlib
import io
import socket
import struct
import threading
import unittest
from unittest import mock

import support
from test_device_scripts import TempDir

bt = support.load("bt_address", support.DEVICE / "lib/bt-address")

MACHINE_ID = "0123456789abcdef0123456789abcdef"
ADDRESS = bytes.fromhex("020304050607")
FACTORY = bytes.fromhex("0403020100ff")
INDEX_ADDED = 0x0004
UNCONF_INDEX_ADDED = 0x001D


def text(address: bytes) -> str:
    return address.hex(":")


class Kernel(threading.Thread):
    """One controller: hidden during setup, then unconfigured or configured."""

    def __init__(self, state="unconfigured", setup=0, refuse=0, returns=True, missing=2):
        super().__init__(daemon=True)
        self.client, self.sock = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.state, self.setup, self.refuse, self.returns = state, setup, refuse, returns
        self.missing = missing
        self.address = FACTORY
        self.sent = []

    def event(self, code, index, body=b""):
        self.sock.send(struct.pack("<HHH", code, index, len(body)) + body)

    def complete(self, opcode, index, body=b""):
        self.event(bt.COMMAND_COMPLETE, index, struct.pack("<HB", opcode, 0) + body)

    def listing(self, opcode, state):
        visible = self.setup <= 0 and self.state == state
        self.complete(opcode, bt.NO_INDEX, struct.pack("<HH", 1, 0) if visible else b"\0\0")

    def run(self):
        while packet := self.sock.recv(4096):
            opcode, index, length = struct.unpack_from("<HHH", packet)
            self.sent.append(opcode)
            if opcode == bt.READ_INDEX_LIST:
                self.listing(opcode, "configured")
            elif opcode == bt.READ_UNCONF_INDEX_LIST:
                if self.setup == 1 and self.state == "configured":
                    self.setup = 0
                    self.event(INDEX_ADDED, 0)
                self.listing(opcode, "unconfigured")
                if self.setup > 0:
                    self.setup -= 1
                    if self.setup == 0:
                        added = INDEX_ADDED if self.state == "configured" else UNCONF_INDEX_ADDED
                        self.event(added, 0)
            elif opcode == 0x0037:
                self.complete(opcode, index, struct.pack("<HII", 0, 3, self.missing))
            elif opcode == bt.READ_INFO:
                self.complete(opcode, index, self.address[::-1] + bytes(274))
            elif opcode == bt.SET_PUBLIC_ADDRESS:
                if self.refuse:
                    self.event(bt.COMMAND_STATUS, index, struct.pack("<HB", opcode, self.refuse))
                    continue
                self.address = packet[6:6 + length][::-1]
                self.state = "busy"
                self.complete(opcode, index, bytes(4))
                if self.returns:
                    self.state = "configured"
                    self.event(INDEX_ADDED, 0)


class SetAddress(unittest.TestCase):
    def setUp(self):
        self.internal = self.enterContext(mock.patch.object(bt, "is_internal", return_value=True))

    def set_address(self, timeout=5.0, **options):
        kernel = Kernel(**options)
        self.addCleanup(kernel.sock.close)
        self.addCleanup(kernel.join, 5)
        self.addCleanup(kernel.client.close)
        kernel.start()
        return kernel, lambda: bt.Management(kernel.client, timeout).set_address(0, ADDRESS)

    def test_configures_the_controller(self):
        kernel, run = self.set_address()
        self.assertTrue(run())
        self.assertEqual(kernel.address, ADDRESS)

    def test_waits_for_the_firmware_setup(self):
        kernel, run = self.set_address(setup=1)
        self.assertTrue(run())
        self.assertEqual(kernel.address, ADDRESS)

    def test_does_not_modify_a_reused_index(self):
        self.internal.return_value = False
        kernel, run = self.set_address()
        with self.assertRaises(bt.Error):
            run()
        self.assertNotIn(bt.SET_PUBLIC_ADDRESS, kernel.sent)

    def test_unconfigured_does_not_always_mean_missing_address(self):
        kernel, run = self.set_address(missing=1)
        with self.assertRaises(bt.Error):
            run()
        self.assertNotIn(bt.SET_PUBLIC_ADDRESS, kernel.sent)

    def test_leaves_a_configured_controller_alone(self):
        for setup in (0, 1):
            kernel, run = self.set_address(state="configured", setup=setup)
            self.assertFalse(run())
            self.assertEqual(kernel.address, FACTORY)
            self.assertNotIn(bt.SET_PUBLIC_ADDRESS, kernel.sent)

    def test_reports_failures(self):
        _, run = self.set_address(refuse=0x0B)
        with self.assertRaisesRegex(bt.Error, "0x0b"):
            run()
        for options in ({"returns": False}, {"state": "absent"}):
            _, run = self.set_address(timeout=0.2, **options)
            with self.assertRaises(TimeoutError):
                run()


class ChooseAddress(TempDir):
    def setUp(self):
        super().setUp()
        self.override = self.tmp / "bt-address"
        self.machine_id = self.tmp / "machine-id"
        self.machine_id.write_text(MACHINE_ID + "\n")

    def choose(self):
        return bt.choose(self.override, self.machine_id)

    def test_derived_address(self):
        address, source = self.choose()
        self.assertEqual(source, self.machine_id)
        self.assertEqual(self.choose()[0], address)
        self.assertEqual(address[0] & 3, 2, "locally administered and unicast")
        others = {bt.derive(f"{n:032x}") for n in range(1, 500)}
        self.assertEqual(len(others), 499)
        self.assertTrue(all(a[0] & 3 == 2 and bt.is_device_address(a) for a in others))
        self.assertNotIn(address.hex(), MACHINE_ID)

    def test_machine_id_must_be_initialised(self):
        for value in ("", "uninitialized\n", "0" * 32, "\u00e9"):
            self.machine_id.write_text(value)
            with self.assertRaises(bt.Error):
                self.choose()

    def test_dangling_override_does_not_change_identity(self):
        self.override.symlink_to(self.tmp / "missing")
        with self.assertRaises(bt.Error):
            self.choose()

    def test_override(self):
        self.override.write_text(text(ADDRESS).upper() + "\n")
        self.assertEqual(self.choose(), (ADDRESS, self.override))
        # A typing error must not silently change the address.
        multicast, reserved = "010203040506", "0203049e8b33"
        for value in ("", "hello", "\u00e9", text(ADDRESS)[:-3], text(bytes(6)), text(b"\xff" * 6),
                      text(bytes.fromhex(multicast)), text(bytes.fromhex(reserved))):
            with self.subTest(value):
                self.override.write_text(value)
                with self.assertRaisesRegex(bt.Error, "bt-address"):
                    self.choose()


class Main(unittest.TestCase):
    def test_address_is_not_logged(self):
        kernel = Kernel()
        kernel.start()
        self.addCleanup(kernel.join, 5)
        self.addCleanup(kernel.sock.close)
        out = io.StringIO()
        with mock.patch.object(bt, "choose", return_value=(ADDRESS, bt.MACHINE_ID)), \
                mock.patch.object(bt, "is_internal", return_value=True), \
                mock.patch.object(bt, "open_control", return_value=kernel.client), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.assertEqual(bt.main(["hci0"]), 0)
        self.assertIn("hci0: public address set", out.getvalue())
        self.assertNotIn(text(ADDRESS), out.getvalue().lower())


if __name__ == "__main__":
    unittest.main()
