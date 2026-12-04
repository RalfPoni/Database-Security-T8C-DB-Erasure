"""Decoders that expose personal data hidden by storage-level compression.

* gzip     - compressed logical backups (pg_dump | gzip)
* LZF/RDB  - Redis RDB snapshots and the RDB preamble of AOF base files store
             strings longer than 20 bytes LZF-compressed (rdbcompression yes)
"""
from __future__ import annotations

import gzip
import zlib


def gunzip(data: bytes) -> bytes | None:
    try:
        return gzip.decompress(data)
    except (OSError, EOFError, zlib.error):
        # truncated or partial file: decompress as much as possible
        try:
            d = zlib.decompressobj(16 + zlib.MAX_WBITS)
            return d.decompress(data)
        except zlib.error:
            return None


def lzf_decompress(inp: bytes, out_len: int) -> bytes | None:
    out = bytearray()
    i, n = 0, len(inp)
    while i < n:
        ctrl = inp[i]
        i += 1
        if ctrl < 32:
            run = ctrl + 1
            if i + run > n:
                return None
            out += inp[i:i + run]
            i += run
        else:
            length = ctrl >> 5
            ref = len(out) - ((ctrl & 0x1F) << 8) - 1
            if length == 7:
                if i >= n:
                    return None
                length += inp[i]
                i += 1
            if i >= n:
                return None
            ref -= inp[i]
            i += 1
            length += 2
            if ref < 0:
                return None
            for _ in range(length):
                out.append(out[ref])
                ref += 1
        if len(out) > out_len:
            return None
    return bytes(out) if len(out) == out_len else None


def _rdb_len(buf: bytes, pos: int) -> tuple[int, int] | None:
    if pos >= len(buf):
        return None
    b = buf[pos]
    kind = b >> 6
    if kind == 0:
        return b & 0x3F, pos + 1
    if kind == 1:
        if pos + 1 >= len(buf):
            return None
        return ((b & 0x3F) << 8) | buf[pos + 1], pos + 2
    if b == 0x80:
        if pos + 5 > len(buf):
            return None
        return int.from_bytes(buf[pos + 1:pos + 5], "big"), pos + 5
    if b == 0x81:
        if pos + 9 > len(buf):
            return None
        return int.from_bytes(buf[pos + 1:pos + 9], "big"), pos + 9
    return None


def rdb_lzf_strings(buf: bytes, max_len: int = 1 << 24) -> bytes:
    """Return every LZF-compressed string found in an RDB byte stream, joined by NUL."""
    parts = []
    pos = buf.find(b"\xC3")
    while pos != -1:
        r1 = _rdb_len(buf, pos + 1)
        if r1:
            clen, p2 = r1
            r2 = _rdb_len(buf, p2)
            if r2:
                ulen, p3 = r2
                if 0 < clen <= ulen <= max_len and p3 + clen <= len(buf):
                    s = lzf_decompress(buf[p3:p3 + clen], ulen)
                    if s is not None:
                        parts.append(s)
        pos = buf.find(b"\xC3", pos + 1)
    return b"\x00".join(parts)
