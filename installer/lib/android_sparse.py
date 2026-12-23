# SPDX-License-Identifier: MIT
"""Stream a raw partition image into Android sparse v1, writing every block."""

import struct
from typing import BinaryIO

BLOCK_SIZE = 4096
CHUNK_SIZE = 4 * 1024 * 1024
HEADER = struct.Struct("<I4H4I")
CHUNK = struct.Struct("<2H2I")
RAW = 0xCAC1
FILL = 0xCAC2


def block_count(size: int) -> int:
    blocks, remainder = divmod(size, BLOCK_SIZE)
    if remainder or not 0 < blocks <= 0xFFFFFFFF:
        raise ValueError("sparse image size must be 1..4294967295 whole 4096-byte blocks")
    return blocks


def encode(source: BinaryIO, output: BinaryIO, size: int) -> None:
    """Read at most one 4 MiB chunk at a time. Both streams start at offset 0."""
    blocks = block_count(size)
    chunks = (size + CHUNK_SIZE - 1) // CHUNK_SIZE
    output.write(HEADER.pack(0xED26FF3A, 1, 0, HEADER.size, CHUNK.size,
                             BLOCK_SIZE, blocks, chunks, 0))
    written = 0
    zeros = bytes(CHUNK_SIZE)
    for _ in range(chunks):
        length = min(CHUNK_SIZE, size - written)
        data = source.read(length)
        if len(data) != length:
            raise ValueError("truncated raw image during sparse conversion")
        # DONT_CARE would leave stale bytes on a reused partition.
        if data == zeros[:length]:
            kind, payload = FILL, bytes(4)
        else:
            kind, payload = RAW, data
        count = length // BLOCK_SIZE
        output.write(CHUNK.pack(kind, 0, count, CHUNK.size + len(payload)))
        output.write(payload)
        written += count * BLOCK_SIZE
    if written != size or source.read(1):
        raise ValueError("sparse logical size differs from raw image")
