# SPDX-License-Identifier: MIT
"""Decode synthetic Android sparse images independently of the encoder."""

import io
import struct
import unittest

import support

sparse = support.load("android_sparse", support.REPO / "installer/lib/android_sparse.py")
CHUNK = 4 * 1024 * 1024


class AndroidSparse(unittest.TestCase):
    def round_trip(self, raw, expected):
        dest = io.BytesIO()
        sparse.encode(io.BytesIO(raw), dest, len(raw))
        dest.seek(0)
        self.assertEqual(struct.unpack("<IHHHHIIII", dest.read(28)),
                         (0xED26FF3A, 1, 0, 28, 12, 4096, len(raw) // 4096, len(expected), 0))
        decoded = bytearray()
        for kind, blocks in expected:
            tag, reserved, count, length = struct.unpack("<HHII", dest.read(12))
            self.assertEqual((tag, reserved, count), (kind, 0, blocks))
            if tag == 0xCAC2:
                self.assertEqual(length, 16)
                pattern = dest.read(4)
                self.assertEqual(pattern, bytes(4))
                decoded.extend(pattern * (count * 1024))
            else:
                self.assertEqual(tag, 0xCAC1)
                self.assertEqual(length, 12 + 4096 * count)
                decoded.extend(dest.read(length - 12))
        self.assertEqual(dest.read(), b"")
        self.assertEqual(decoded, raw)

    def test_mixed_chunks_and_short_tail(self):
        self.round_trip(bytes(CHUNK) + bytes(CHUNK - 1) + b"x" + bytes(8192),
                        [(0xCAC2, 1024), (0xCAC1, 1024), (0xCAC2, 2)])
        self.round_trip(b"q" * CHUNK + b"x" + bytes(4095), [(0xCAC1, 1024), (0xCAC1, 1)])
        self.round_trip(bytes(4096), [(0xCAC2, 1)])

    def test_streams_16_gib_without_large_reads_or_seeks(self):
        zero = bytes(CHUNK)

        class Source:
            remaining = 4096

            def read(self, size):
                if not self.remaining:
                    return b""
                if size != CHUNK:
                    raise AssertionError(size)
                self.remaining -= 1
                return zero

        dest = io.BytesIO()
        sparse.encode(Source(), dest, 16 << 30)
        self.assertEqual(dest.tell(), 28 + 4096 * 16)
        self.assertEqual(struct.unpack_from("<II", dest.getvalue(), 16), (4194304, 4096))

    def test_rejects_unrepresentable_or_mismatched_sizes(self):
        for size in (0, -4096, 4097, 4096 << 32):
            with self.subTest(size=size), self.assertRaisesRegex(ValueError, "4096-byte"):
                sparse.encode(io.BytesIO(), io.BytesIO(), size)
        for length in (4095, 4097):
            with self.subTest(length=length), self.assertRaisesRegex(ValueError, "truncated|logical"):
                sparse.encode(io.BytesIO(bytes(length)), io.BytesIO(), 4096)
