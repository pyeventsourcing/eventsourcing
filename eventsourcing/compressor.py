from __future__ import annotations

import zlib
from typing import override

from eventsourcing.persistence.common import AbstractCompressor


class ZlibCompressor(AbstractCompressor):
    """
    `~eventsourcing.persistence.common.AbstractCompressor` strategy
    using Python's standard :mod:`zlib` module.
    """

    @override
    def compress(self, data: bytes) -> bytes:
        """Compress bytes using zlib."""
        return zlib.compress(data)

    @override
    def decompress(self, data: bytes) -> bytes:
        """Decompress bytes using zlib."""
        return zlib.decompress(data)
