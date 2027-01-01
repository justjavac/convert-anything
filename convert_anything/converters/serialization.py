"""Binary serialization formats: CBOR, MessagePack and BSON.

Each codec is implemented with the Python standard library and converts its
binary representation to/from JSON so binary payloads can enter the routing
graph. The JSON bridge is intentionally small: dictionaries, arrays, strings,
numbers, booleans and null map directly; byte strings use a single-key
``{"$bytes": "<base64>"}`` wrapper. Every converter declares explicit pairs
and malformed binary input raises ConversionFailed.
"""

from __future__ import annotations

import base64
import binascii
import json
import math
import re
import struct
from pathlib import Path
from typing import Any

from ..errors import ConversionFailed
from . import report as _report
from .base import Converter, ConvertContext, register

_MAX_DEPTH = 100
_MAX_ELEMENTS = 1_000_000


# -- JSON bridge ---------------------------------------------------------

def _to_jsonable(value: Any) -> Any:
    if isinstance(value, (bytes, bytearray)):
        return {"$bytes": base64.b64encode(bytes(value)).decode("ascii")}
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for key, item in value.items():
            name = key if isinstance(key, str) else str(key)
            result[name] = _to_jsonable(item)
        return result
    if isinstance(value, (list, tuple)):
        return [_to_jsonable(item) for item in value]
    return value


def _from_jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        if set(value) == {"$bytes"} and isinstance(value["$bytes"], str):
            try:
                return base64.b64decode(value["$bytes"].encode("ascii"), validate=True)
            except (binascii.Error, ValueError) as exc:
                raise ConversionFailed("invalid $bytes base64 payload") from exc
        return {str(key): _from_jsonable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_from_jsonable(item) for item in value]
    return value


def _load_json(source: Path) -> Any:
    try:
        return _from_jsonable(json.loads(source.read_text(encoding="utf-8-sig")))
    except json.JSONDecodeError as exc:
        raise ConversionFailed(f"invalid JSON input: {exc}") from exc


def _write_json(target: Path, value: Any) -> None:
    target.write_text(
        json.dumps(_to_jsonable(value), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


# -- CBOR (RFC 8949 subset) ---------------------------------------------

def _cbor_head(major: int, value: int, out: bytearray) -> None:
    if value < 24:
        out.append((major << 5) | value)
    elif value < 0x100:
        out.append((major << 5) | 24)
        out.append(value)
    elif value < 0x10000:
        out.append((major << 5) | 25)
        out.extend(struct.pack(">H", value))
    elif value < 0x100000000:
        out.append((major << 5) | 26)
        out.extend(struct.pack(">I", value))
    elif value < 0x10000000000000000:
        out.append((major << 5) | 27)
        out.extend(struct.pack(">Q", value))
    else:
        raise ConversionFailed("integer out of CBOR range")


def _cbor_write(value: Any, out: bytearray) -> None:
    if value is None:
        out.append(0xF6)
    elif value is False:
        out.append(0xF4)
    elif value is True:
        out.append(0xF5)
    elif isinstance(value, int):
        if value >= 0:
            _cbor_head(0, value, out)
        else:
            _cbor_head(1, -1 - value, out)
    elif isinstance(value, float):
        out.append(0xFB)
        out.extend(struct.pack(">d", value))
    elif isinstance(value, (bytes, bytearray)):
        payload = bytes(value)
        _cbor_head(2, len(payload), out)
        out.extend(payload)
    elif isinstance(value, str):
        payload = value.encode("utf-8")
        _cbor_head(3, len(payload), out)
        out.extend(payload)
    elif isinstance(value, (list, tuple)):
        _cbor_head(4, len(value), out)
        for item in value:
            _cbor_write(item, out)
    elif isinstance(value, dict):
        _cbor_head(5, len(value), out)
        for key, item in value.items():
            _cbor_write(key, out)
            _cbor_write(item, out)
    else:
        raise ConversionFailed(f"unsupported CBOR value type: {type(value).__name__}")


def _cbor_encode(value: Any) -> bytes:
    out = bytearray()
    _cbor_write(value, out)
    return bytes(out)


def _cbor_uint(data: bytes, pos: int, additional: int) -> tuple[int, int]:
    if additional < 24:
        return additional, pos
    sizes = {24: 1, 25: 2, 26: 4, 27: 8}
    size = sizes.get(additional)
    if size is None:
        raise ConversionFailed(f"invalid CBOR additional info: {additional}")
    if pos + size > len(data):
        raise ConversionFailed("truncated CBOR value")
    value = int.from_bytes(data[pos:pos + size], "big")
    return value, pos + size


def _cbor_read(data: bytes, pos: int, depth: int) -> tuple[Any, int]:
    if depth > _MAX_DEPTH:
        raise ConversionFailed("CBOR nesting limit exceeded")
    if pos >= len(data):
        raise ConversionFailed("truncated CBOR value")
    initial = data[pos]
    pos += 1
    major = initial >> 5
    additional = initial & 0x1F
    if major == 7:
        if additional == 20:
            return False, pos
        if additional == 21:
            return True, pos
        if additional == 22:
            return None, pos
        if additional == 23:
            return None, pos
        if additional == 25:
            if pos + 2 > len(data):
                raise ConversionFailed("truncated CBOR half float")
            return struct.unpack_from(">e", data, pos)[0], pos + 2
        if additional == 26:
            if pos + 4 > len(data):
                raise ConversionFailed("truncated CBOR float")
            return struct.unpack_from(">f", data, pos)[0], pos + 4
        if additional == 27:
            if pos + 8 > len(data):
                raise ConversionFailed("truncated CBOR double")
            return struct.unpack_from(">d", data, pos)[0], pos + 8
        raise ConversionFailed(f"unsupported CBOR simple value: {additional}")
    if major == 6:
        _, pos = _cbor_uint(data, pos, additional)
        return _cbor_read(data, pos, depth + 1)
    if additional == 31:
        if major in (2, 3):
            chunks: list[bytes] = []
            while True:
                if pos >= len(data):
                    raise ConversionFailed("unterminated CBOR string")
                if data[pos] == 0xFF:
                    pos += 1
                    break
                chunk_initial = data[pos]
                if chunk_initial >> 5 != major or (chunk_initial & 0x1F) == 31:
                    raise ConversionFailed("invalid CBOR indefinite string chunk")
                pos += 1
                length, pos = _cbor_uint(data, pos, chunk_initial & 0x1F)
                if pos + length > len(data):
                    raise ConversionFailed("truncated CBOR string chunk")
                chunks.append(data[pos:pos + length])
                pos += length
            payload = b"".join(chunks)
            if major == 2:
                return payload, pos
            try:
                return payload.decode("utf-8"), pos
            except UnicodeDecodeError as exc:
                raise ConversionFailed("invalid UTF-8 in CBOR text string") from exc
        if major == 4:
            items: list[Any] = []
            while True:
                if pos >= len(data):
                    raise ConversionFailed("unterminated CBOR array")
                if data[pos] == 0xFF:
                    return items, pos + 1
                item, pos = _cbor_read(data, pos, depth + 1)
                items.append(item)
        if major == 5:
            mapping: dict[Any, Any] = {}
            while True:
                if pos >= len(data):
                    raise ConversionFailed("unterminated CBOR map")
                if data[pos] == 0xFF:
                    return mapping, pos + 1
                key, pos = _cbor_read(data, pos, depth + 1)
                try:
                    hash(key)
                except TypeError as exc:
                    raise ConversionFailed("unhashable CBOR map key") from exc
                value, pos = _cbor_read(data, pos, depth + 1)
                mapping[key] = value
        raise ConversionFailed("indefinite length not allowed for this CBOR type")
    value, pos = _cbor_uint(data, pos, additional)
    if major == 0:
        return value, pos
    if major == 1:
        return -1 - value, pos
    if major in (2, 3):
        if pos + value > len(data):
            raise ConversionFailed("truncated CBOR string")
        payload = data[pos:pos + value]
        if major == 2:
            return payload, pos + value
        try:
            return payload.decode("utf-8"), pos + value
        except UnicodeDecodeError as exc:
            raise ConversionFailed("invalid UTF-8 in CBOR text string") from exc
    if major == 4:
        items = []
        for _ in range(value):
            item, pos = _cbor_read(data, pos, depth + 1)
            items.append(item)
        return items, pos
    if major == 5:
        mapping = {}
        for _ in range(value):
            key, pos = _cbor_read(data, pos, depth + 1)
            try:
                hash(key)
            except TypeError as exc:
                raise ConversionFailed("unhashable CBOR map key") from exc
            item, pos = _cbor_read(data, pos, depth + 1)
            mapping[key] = item
        return mapping, pos
    raise ConversionFailed(f"unsupported CBOR major type: {major}")


def _cbor_decode(data: bytes) -> Any:
    if not data:
        raise ConversionFailed("empty CBOR input")
    value, pos = _cbor_read(data, 0, 0)
    if pos != len(data):
        raise ConversionFailed("trailing bytes after CBOR value")
    return value


# -- MessagePack ---------------------------------------------------------

def _msgpack_encode(value: Any) -> bytes:
    out = bytearray()
    _msgpack_write(value, out)
    return bytes(out)


def _msgpack_write(value: Any, out: bytearray) -> None:
    if value is None:
        out.append(0xC0)
    elif value is False:
        out.append(0xC2)
    elif value is True:
        out.append(0xC3)
    elif isinstance(value, int):
        if 0 <= value <= 0x7F:
            out.append(value)
        elif -32 <= value < 0:
            out.append(value & 0xFF)
        elif 0 <= value <= 0xFF:
            out.extend((0xCC, value))
        elif 0 <= value <= 0xFFFF:
            out.append(0xCD)
            out.extend(struct.pack(">H", value))
        elif 0 <= value <= 0xFFFFFFFF:
            out.append(0xCE)
            out.extend(struct.pack(">I", value))
        elif 0 <= value <= 0xFFFFFFFFFFFFFFFF:
            out.append(0xCF)
            out.extend(struct.pack(">Q", value))
        elif -128 <= value < 0:
            out.append(0xD0)
            out.extend(struct.pack(">b", value))
        elif -32768 <= value < 0:
            out.append(0xD1)
            out.extend(struct.pack(">h", value))
        elif -2147483648 <= value < 0:
            out.append(0xD2)
            out.extend(struct.pack(">i", value))
        elif -9223372036854775808 <= value < 0:
            out.append(0xD3)
            out.extend(struct.pack(">q", value))
        else:
            raise ConversionFailed("integer out of MessagePack range")
    elif isinstance(value, float):
        out.append(0xCB)
        out.extend(struct.pack(">d", value))
    elif isinstance(value, str):
        payload = value.encode("utf-8")
        length = len(payload)
        if length < 32:
            out.append(0xA0 | length)
        elif length < 0x100:
            out.extend((0xD9, length))
        elif length < 0x10000:
            out.append(0xDA)
            out.extend(struct.pack(">H", length))
        elif length < 0x100000000:
            out.append(0xDB)
            out.extend(struct.pack(">I", length))
        else:
            raise ConversionFailed("MessagePack string too large")
        out.extend(payload)
    elif isinstance(value, (bytes, bytearray)):
        payload = bytes(value)
        length = len(payload)
        if length < 0x100:
            out.extend((0xC4, length))
        elif length < 0x10000:
            out.append(0xC5)
            out.extend(struct.pack(">H", length))
        elif length < 0x100000000:
            out.append(0xC6)
            out.extend(struct.pack(">I", length))
        else:
            raise ConversionFailed("MessagePack binary value too large")
        out.extend(payload)
    elif isinstance(value, (list, tuple)):
        length = len(value)
        if length < 16:
            out.append(0x90 | length)
        elif length < 0x10000:
            out.append(0xDC)
            out.extend(struct.pack(">H", length))
        elif length < 0x100000000:
            out.append(0xDD)
            out.extend(struct.pack(">I", length))
        else:
            raise ConversionFailed("MessagePack array too large")
        for item in value:
            _msgpack_write(item, out)
    elif isinstance(value, dict):
        length = len(value)
        if length < 16:
            out.append(0x80 | length)
        elif length < 0x10000:
            out.append(0xDE)
            out.extend(struct.pack(">H", length))
        elif length < 0x100000000:
            out.append(0xDF)
            out.extend(struct.pack(">I", length))
        else:
            raise ConversionFailed("MessagePack map too large")
        for key, item in value.items():
            _msgpack_write(key, out)
            _msgpack_write(item, out)
    else:
        raise ConversionFailed(f"unsupported MessagePack value type: {type(value).__name__}")


def _msgpack_take(data: bytes, pos: int, size: int) -> bytes:
    if pos + size > len(data):
        raise ConversionFailed("truncated MessagePack value")
    return data[pos:pos + size]


def _msgpack_read(data: bytes, pos: int, depth: int) -> tuple[Any, int]:
    if depth > _MAX_DEPTH:
        raise ConversionFailed("MessagePack nesting limit exceeded")
    if pos >= len(data):
        raise ConversionFailed("truncated MessagePack value")
    code = data[pos]
    pos += 1
    if code <= 0x7F:
        return code, pos
    if code >= 0xE0:
        return code - 0x100, pos
    if 0x80 <= code <= 0x8F:
        return _msgpack_read_map(data, pos, code & 0x0F, depth)
    if 0x90 <= code <= 0x9F:
        return _msgpack_read_array(data, pos, code & 0x0F, depth)
    if 0xA0 <= code <= 0xBF:
        length = code & 0x1F
        payload = _msgpack_take(data, pos, length)
        try:
            return payload.decode("utf-8"), pos + length
        except UnicodeDecodeError as exc:
            raise ConversionFailed("invalid UTF-8 in MessagePack string") from exc
    if code == 0xC0:
        return None, pos
    if code == 0xC2:
        return False, pos
    if code == 0xC3:
        return True, pos
    if code in {0xC4, 0xC5, 0xC6}:
        size = {0xC4: 1, 0xC5: 2, 0xC6: 4}[code]
        raw = _msgpack_take(data, pos, size)
        length = int.from_bytes(raw, "big")
        pos += size
        payload = _msgpack_take(data, pos, length)
        return payload, pos + length
    if code == 0xCA:
        raw = _msgpack_take(data, pos, 4)
        return struct.unpack(">f", raw)[0], pos + 4
    if code in {0xCB}:
        raw = _msgpack_take(data, pos, 8)
        return struct.unpack(">d", raw)[0], pos + 8
    if code in {0xCC, 0xCD, 0xCE, 0xCF, 0xD0, 0xD1, 0xD2, 0xD3}:
        spec = {
            0xCC: (">B", 1, False), 0xCD: (">H", 2, False),
            0xCE: (">I", 4, False), 0xCF: (">Q", 8, False),
            0xD0: (">b", 1, True), 0xD1: (">h", 2, True),
            0xD2: (">i", 4, True), 0xD3: (">q", 8, True),
        }[code]
        raw = _msgpack_take(data, pos, spec[1])
        return struct.unpack(spec[0], raw)[0], pos + spec[1]
    if code in {0xD9, 0xDA, 0xDB}:
        size = {0xD9: 1, 0xDA: 2, 0xDB: 4}[code]
        raw = _msgpack_take(data, pos, size)
        length = int.from_bytes(raw, "big")
        pos += size
        payload = _msgpack_take(data, pos, length)
        try:
            return payload.decode("utf-8"), pos + length
        except UnicodeDecodeError as exc:
            raise ConversionFailed("invalid UTF-8 in MessagePack string") from exc
    if code in {0xDC, 0xDD}:
        size = 2 if code == 0xDC else 4
        raw = _msgpack_take(data, pos, size)
        length = int.from_bytes(raw, "big")
        return _msgpack_read_array(data, pos + size, length, depth)
    if code in {0xDE, 0xDF}:
        size = 2 if code == 0xDE else 4
        raw = _msgpack_take(data, pos, size)
        length = int.from_bytes(raw, "big")
        return _msgpack_read_map(data, pos + size, length, depth)
    raise ConversionFailed(f"unsupported MessagePack type byte: 0x{code:02x}")


def _msgpack_read_array(data: bytes, pos: int, length: int, depth: int) -> tuple[list[Any], int]:
    items: list[Any] = []
    for _ in range(length):
        item, pos = _msgpack_read(data, pos, depth + 1)
        items.append(item)
    return items, pos


def _msgpack_read_map(data: bytes, pos: int, length: int, depth: int) -> tuple[dict[Any, Any], int]:
    mapping: dict[Any, Any] = {}
    for _ in range(length):
        key, pos = _msgpack_read(data, pos, depth + 1)
        try:
            hash(key)
        except TypeError as exc:
            raise ConversionFailed("unhashable MessagePack map key") from exc
        value, pos = _msgpack_read(data, pos, depth + 1)
        mapping[key] = value
    return mapping, pos


def _msgpack_decode(data: bytes) -> Any:
    if not data:
        raise ConversionFailed("empty MessagePack input")
    value, pos = _msgpack_read(data, 0, 0)
    if pos != len(data):
        raise ConversionFailed("trailing bytes after MessagePack value")
    return value


# -- BSON ----------------------------------------------------------------

def _bson_cstring(value: str) -> bytes:
    if "\x00" in value:
        raise ConversionFailed("BSON key or string contains NUL")
    return value.encode("utf-8") + b"\x00"


def _bson_value(value: Any) -> tuple[int, bytes]:
    if value is None:
        return 0x0A, b""
    if isinstance(value, bool):
        return 0x08, b"\x01" if value else b"\x00"
    if isinstance(value, int):
        if -2147483648 <= value <= 2147483647:
            return 0x10, struct.pack("<i", value)
        if -9223372036854775808 <= value <= 9223372036854775807:
            return 0x12, struct.pack("<q", value)
        raise ConversionFailed("integer out of BSON range")
    if isinstance(value, float):
        return 0x01, struct.pack("<d", value)
    if isinstance(value, str):
        payload = value.encode("utf-8") + b"\x00"
        return 0x02, struct.pack("<i", len(payload)) + payload
    if isinstance(value, (bytes, bytearray)):
        payload = bytes(value)
        return 0x05, struct.pack("<i", len(payload)) + b"\x00" + payload
    if isinstance(value, (list, tuple)):
        array_doc = {str(index): item for index, item in enumerate(value)}
        return 0x04, _bson_document(array_doc)
    if isinstance(value, dict):
        return 0x03, _bson_document(value)
    raise ConversionFailed(f"unsupported BSON value type: {type(value).__name__}")


def _bson_document(value: dict[Any, Any]) -> bytes:
    body = bytearray()
    for key, item in value.items():
        name = key if isinstance(key, str) else str(key)
        kind, payload = _bson_value(item)
        body.append(kind)
        body.extend(_bson_cstring(name))
        body.extend(payload)
    total = 4 + len(body) + 1
    return struct.pack("<i", total) + bytes(body) + b"\x00"


def _bson_read_document(data: bytes, pos: int, depth: int) -> tuple[dict[str, Any], int]:
    if depth > _MAX_DEPTH:
        raise ConversionFailed("BSON nesting limit exceeded")
    if pos + 4 > len(data):
        raise ConversionFailed("truncated BSON document")
    size = struct.unpack_from("<i", data, pos)[0]
    if size < 5 or pos + size > len(data):
        raise ConversionFailed("invalid BSON document length")
    end = pos + size - 1
    if data[end] != 0:
        raise ConversionFailed("BSON document is missing its terminator")
    cursor = pos + 4
    result: dict[str, Any] = {}
    while cursor < end:
        kind = data[cursor]
        cursor += 1
        nul = data.find(b"\x00", cursor, end)
        if nul < 0:
            raise ConversionFailed("unterminated BSON element name")
        try:
            key = data[cursor:nul].decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ConversionFailed("invalid UTF-8 in BSON element name") from exc
        cursor = nul + 1
        value, cursor = _bson_read_value(kind, data, cursor, end, depth)
        result[key] = value
    if cursor != end:
        raise ConversionFailed("BSON document length mismatch")
    return result, end + 1


def _bson_read_value(kind: int, data: bytes, pos: int, limit: int, depth: int) -> tuple[Any, int]:
    def need(count: int) -> bytes:
        nonlocal pos
        if pos + count > limit:
            raise ConversionFailed("truncated BSON value")
        chunk = data[pos:pos + count]
        pos += count
        return chunk

    if kind == 0x01:
        return struct.unpack("<d", need(8))[0], pos
    if kind == 0x02:
        length = struct.unpack("<i", need(4))[0]
        if length < 1 or pos + length > limit:
            raise ConversionFailed("invalid BSON string length")
        payload = need(length)
        if payload[-1] != 0:
            raise ConversionFailed("BSON string is not NUL-terminated")
        try:
            return payload[:-1].decode("utf-8"), pos
        except UnicodeDecodeError as exc:
            raise ConversionFailed("invalid UTF-8 in BSON string") from exc
    if kind == 0x03:
        return _bson_read_document(data, pos, depth + 1)
    if kind == 0x04:
        doc, pos = _bson_read_document(data, pos, depth + 1)
        return list(doc.values()), pos
    if kind == 0x05:
        length = struct.unpack("<i", need(4))[0]
        if length < 0 or pos + 1 + length > limit:
            raise ConversionFailed("invalid BSON binary length")
        need(1)
        return need(length), pos
    if kind == 0x06:
        return None, pos
    if kind == 0x07:
        return need(12).hex(), pos
    if kind == 0x08:
        raw = need(1)[0]
        if raw not in {0, 1}:
            raise ConversionFailed("invalid BSON boolean")
        return raw == 1, pos
    if kind == 0x09:
        return struct.unpack("<q", need(8))[0], pos
    if kind == 0x0A:
        return None, pos
    if kind == 0x10:
        return struct.unpack("<i", need(4))[0], pos
    if kind == 0x11:
        return struct.unpack("<Q", need(8))[0], pos
    if kind == 0x12:
        return struct.unpack("<q", need(8))[0], pos
    raise ConversionFailed(f"unsupported BSON element type: 0x{kind:02x}")


def _bson_decode(data: bytes) -> Any:
    if not data:
        raise ConversionFailed("empty BSON input")
    value, pos = _bson_read_document(data, 0, 0)
    if pos != len(data):
        raise ConversionFailed("trailing bytes after BSON document")
    return value


# -- converters ----------------------------------------------------------

def _run_binary(
    src: str, dst: str, source: Path, target: Path, fmt: str,
    encode: Any, decode: Any,
) -> None:
    try:
        if src == fmt:
            value = decode(source.read_bytes())
            _write_json(target, value)
        elif dst == fmt:
            value = _load_json(source)
            target.write_bytes(encode(value))
        else:
            raise ConversionFailed(f"unsupported pair: {src} -> {dst}")
    except ConversionFailed:
        raise
    except (ValueError, TypeError, struct.error, UnicodeDecodeError) as exc:
        raise ConversionFailed(f"invalid {fmt} data: {exc}") from exc


class CborConverter(Converter):
    name = "cbor-convert"
    sources = frozenset({"cbor", "json"})
    targets = frozenset({"cbor", "json"})
    cost = 3
    note = "Convert CBOR binary data to/from JSON"
    pairs = frozenset({("cbor", "json"), ("json", "cbor")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        _run_binary(
            ctx.source_ext(source), ctx.target_ext(target), source, target, "cbor",
            lambda value: _cbor_encode(_from_jsonable(value)),
            lambda data: _to_jsonable(_cbor_decode(data)),
        )


class MsgpackConverter(Converter):
    name = "msgpack-convert"
    sources = frozenset({"msgpack", "json"})
    targets = frozenset({"msgpack", "json"})
    cost = 3
    note = "Convert MessagePack binary data to/from JSON"
    pairs = frozenset({("msgpack", "json"), ("json", "msgpack")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        _run_binary(
            ctx.source_ext(source), ctx.target_ext(target), source, target, "msgpack",
            lambda value: _msgpack_encode(_from_jsonable(value)),
            lambda data: _to_jsonable(_msgpack_decode(data)),
        )


class BsonConverter(Converter):
    name = "bson-convert"
    sources = frozenset({"bson", "json"})
    targets = frozenset({"bson", "json"})
    cost = 3
    note = "Convert BSON documents to/from JSON"
    pairs = frozenset({("bson", "json"), ("json", "bson")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        _run_binary(
            ctx.source_ext(source), ctx.target_ext(target), source, target, "bson",
            lambda value: _bson_document(_from_jsonable(value)),
            lambda data: _to_jsonable(_bson_decode(data)),
        )


# -- JSONC / JSON5 -------------------------------------------------------

class _JsoncParser:
    """Recursive-descent parser for JSON with comments and JSON5 conveniences."""

    def __init__(self, text: str) -> None:
        self.text = text.lstrip("\ufeff")
        self.pos = 0
        self.length = len(self.text)

    def _error(self, message: str) -> ConversionFailed:
        line = self.text.count("\n", 0, self.pos) + 1
        return ConversionFailed(f"invalid JSONC at line {line}: {message}")

    def _skip_space(self) -> None:
        text, length = self.text, self.length
        while self.pos < length:
            char = text[self.pos]
            if char in " \t\r\n\ufeff":
                self.pos += 1
            elif char == "/" and self.pos + 1 < length and text[self.pos + 1] == "/":
                end = text.find("\n", self.pos)
                self.pos = length if end < 0 else end + 1
            elif char == "/" and self.pos + 1 < length and text[self.pos + 1] == "*":
                end = text.find("*/", self.pos + 2)
                if end < 0:
                    raise self._error("unterminated block comment")
                self.pos = end + 2
            else:
                break

    def parse(self) -> Any:
        self._skip_space()
        value = self._parse_value()
        self._skip_space()
        if self.pos != self.length:
            raise self._error("trailing characters after JSON value")
        return value

    def _parse_value(self) -> Any:
        self._skip_space()
        if self.pos >= self.length:
            raise self._error("unexpected end of input")
        char = self.text[self.pos]
        if char == "{":
            return self._parse_object()
        if char == "[":
            return self._parse_array()
        if char in "\"'":
            return self._parse_string()
        if char in "-+." or char.isdigit():
            return self._parse_number()
        identifier = self._parse_identifier()
        if identifier == "true":
            return True
        if identifier == "false":
            return False
        if identifier == "null":
            return None
        if identifier == "Infinity":
            return float("inf")
        if identifier == "NaN":
            return float("nan")
        raise self._error(f"unexpected identifier {identifier!r}")

    def _parse_identifier(self) -> str:
        match = re.match(r"[A-Za-z_$][A-Za-z0-9_$]*", self.text[self.pos:])
        if not match:
            raise self._error("expected a value or identifier")
        self.pos += match.end()
        return match.group(0)

    def _parse_object(self) -> dict[str, Any]:
        self.pos += 1
        result: dict[str, Any] = {}
        self._skip_space()
        if self.pos < self.length and self.text[self.pos] == "}":
            self.pos += 1
            return result
        while True:
            self._skip_space()
            if self.pos >= self.length:
                raise self._error("unterminated object")
            char = self.text[self.pos]
            if char in "\"'":
                key = self._parse_string()
            else:
                key = self._parse_identifier()
            self._skip_space()
            if self.pos >= self.length or self.text[self.pos] != ":":
                raise self._error(f"expected ':' after object key {key!r}")
            self.pos += 1
            result[key] = self._parse_value()
            self._skip_space()
            if self.pos >= self.length:
                raise self._error("unterminated object")
            if self.text[self.pos] == ",":
                self.pos += 1
                self._skip_space()
                if self.pos < self.length and self.text[self.pos] == "}":
                    self.pos += 1
                    return result
                continue
            if self.text[self.pos] == "}":
                self.pos += 1
                return result
            raise self._error("expected ',' or '}' in object")

    def _parse_array(self) -> list[Any]:
        self.pos += 1
        result: list[Any] = []
        self._skip_space()
        if self.pos < self.length and self.text[self.pos] == "]":
            self.pos += 1
            return result
        while True:
            result.append(self._parse_value())
            self._skip_space()
            if self.pos >= self.length:
                raise self._error("unterminated array")
            if self.text[self.pos] == ",":
                self.pos += 1
                self._skip_space()
                if self.pos < self.length and self.text[self.pos] == "]":
                    self.pos += 1
                    return result
                continue
            if self.text[self.pos] == "]":
                self.pos += 1
                return result
            raise self._error("expected ',' or ']' in array")

    def _parse_string(self) -> str:
        quote = self.text[self.pos]
        self.pos += 1
        chunks: list[str] = []
        while self.pos < self.length:
            char = self.text[self.pos]
            if char == quote:
                self.pos += 1
                return "".join(chunks)
            if char == "\\":
                self.pos += 1
                if self.pos >= self.length:
                    raise self._error("unterminated string escape")
                escape = self.text[self.pos]
                self.pos += 1
                simple = {
                    "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t",
                    "v": "\v", "0": "\0", "\\": "\\", "/": "/", '"': '"', "'": "'",
                }
                if escape in simple:
                    chunks.append(simple[escape])
                elif escape == "\n":
                    continue
                elif escape == "\r":
                    if self.pos < self.length and self.text[self.pos] == "\n":
                        self.pos += 1
                    continue
                elif escape in {"x", "u"}:
                    digits = 2 if escape == "x" else 4
                    raw = self.text[self.pos:self.pos + digits]
                    if len(raw) != digits or not re.fullmatch(r"[0-9a-fA-F]+", raw):
                        raise self._error("invalid unicode escape in string")
                    self.pos += digits
                    code = int(raw, 16)
                    if (
                        escape == "u"
                        and 0xD800 <= code <= 0xDBFF
                        and self.text[self.pos:self.pos + 2] == "\\u"
                    ):
                        low_raw = self.text[self.pos + 2:self.pos + 6]
                        if len(low_raw) == 4 and re.fullmatch(r"[0-9a-fA-F]+", low_raw):
                            low = int(low_raw, 16)
                            if 0xDC00 <= low <= 0xDFFF:
                                self.pos += 6
                                code = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00)
                    chunks.append(chr(code))
                else:
                    chunks.append(escape)
                continue
            if char in "\r\n":
                raise self._error("unescaped newline in string")
            chunks.append(char)
            self.pos += 1
        raise self._error("unterminated string")

    def _parse_number(self) -> int | float:
        match = re.match(
            r"[-+]?(?:Infinity|NaN|0[xX][0-9a-fA-F]+|(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)",
            self.text[self.pos:],
        )
        if not match:
            raise self._error("invalid number")
        token = match.group(0)
        self.pos += match.end()
        if token.endswith("Infinity"):
            return float("-inf") if token.startswith("-") else float("inf")
        if token.endswith("NaN"):
            return float("nan")
        if "x" in token.lower():
            return int(token, 16)
        if any(char in token for char in ".eE"):
            return float(token)
        return int(token)


def _parse_jsonc(text: str) -> Any:
    return _JsoncParser(text).parse()


def _dump_json(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    except (TypeError, ValueError) as exc:
        raise ConversionFailed(f"value cannot be represented as JSON: {exc}") from exc


class JsoncConverter(Converter):
    name = "jsonc-convert"
    sources = frozenset({"jsonc", "json"})
    targets = frozenset({"jsonc", "json"})
    cost = 2
    note = "Convert JSONC/JSON5 (comments, trailing commas, unquoted keys) to/from JSON"
    pairs = frozenset({("jsonc", "json"), ("json", "jsonc")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        text = source.read_text(encoding="utf-8-sig", errors="replace")
        if src == "jsonc":
            value = _parse_jsonc(text)
        elif src == "json":
            try:
                value = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON input: {exc}") from exc
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst in {"json", "jsonc"}:
            target.write_text(_dump_json(value), encoding="utf-8")
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- Protocol Buffers text format ---------------------------------------

_PBTXT_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*")
_PBTXT_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*")


class _PbtxtParser:
    def __init__(self, text: str) -> None:
        self.text = text.lstrip("\ufeff")
        self.pos = 0
        self.length = len(self.text)

    def _error(self, message: str) -> ConversionFailed:
        line = self.text.count("\n", 0, self.pos) + 1
        return ConversionFailed(f"invalid pbtxt at line {line}: {message}")

    def _skip_space(self) -> None:
        while self.pos < self.length:
            char = self.text[self.pos]
            if char.isspace():
                self.pos += 1
            elif char == "#":
                end = self.text.find("\n", self.pos)
                self.pos = self.length if end < 0 else end + 1
            else:
                break

    def parse(self) -> dict[str, Any]:
        result = self._parse_message(None)
        self._skip_space()
        if self.pos != self.length:
            raise self._error("trailing characters after message")
        return result

    def _parse_message(self, terminator: str | None) -> dict[str, Any]:
        result: dict[str, Any] = {}
        while True:
            self._skip_space()
            if self.pos >= self.length:
                if terminator is not None:
                    raise self._error(f"unterminated message, expected {terminator!r}")
                return result
            char = self.text[self.pos]
            if terminator is not None and char == terminator:
                self.pos += 1
                return result
            if char in ",;":
                self.pos += 1
                continue
            name = self._parse_field_name()
            self._skip_space()
            has_colon = False
            if self.pos < self.length and self.text[self.pos] == ":":
                has_colon = True
                self.pos += 1
                self._skip_space()
            if self.pos < self.length and self.text[self.pos] in "{<":
                value = self._parse_nested()
            else:
                if not has_colon:
                    raise self._error(f"expected ':' after field {name!r}")
                value = self._parse_value()
            if name in result:
                existing = result[name]
                if isinstance(existing, list):
                    existing.append(value)
                else:
                    result[name] = [existing, value]
            else:
                result[name] = value

    def _parse_field_name(self) -> str:
        if self.pos < self.length and self.text[self.pos] == "[":
            end = self.text.find("]", self.pos)
            if end < 0:
                raise self._error("unterminated extension field name")
            name = self.text[self.pos + 1:end].strip()
            if not name:
                raise self._error("empty extension field name")
            self.pos = end + 1
            return name
        match = _PBTXT_NAME.match(self.text, self.pos)
        if not match:
            raise self._error("expected a field name")
        self.pos = match.end()
        return match.group(0)

    def _parse_nested(self) -> dict[str, Any]:
        opener = self.text[self.pos]
        self.pos += 1
        return self._parse_message("}" if opener == "{" else ">")

    def _parse_value(self) -> Any:
        self._skip_space()
        if self.pos >= self.length:
            raise self._error("missing value")
        char = self.text[self.pos]
        if char == "[":
            self.pos += 1
            items: list[Any] = []
            while True:
                self._skip_space()
                if self.pos >= self.length:
                    raise self._error("unterminated list")
                if self.text[self.pos] == "]":
                    self.pos += 1
                    return items
                if self.text[self.pos] in "{<":
                    items.append(self._parse_nested())
                else:
                    items.append(self._parse_scalar())
                self._skip_space()
                if self.pos < self.length and self.text[self.pos] in ",;":
                    self.pos += 1
        if char in "{<":
            return self._parse_nested()
        return self._parse_scalar()

    def _parse_scalar(self) -> Any:
        self._skip_space()
        if self.pos >= self.length:
            raise self._error("missing scalar value")
        if self.text[self.pos] in "\"'":
            return self._parse_string()
        start = self.pos
        while (
            self.pos < self.length
            and self.text[self.pos] not in " \t\r\n,;]}>#"
        ):
            self.pos += 1
        token = self.text[start:self.pos]
        if not token:
            raise self._error("invalid scalar value")
        lowered = token.lower()
        if lowered in {"true", "t"}:
            return True
        if lowered in {"false", "f"}:
            return False
        if lowered in {"nan", "inf", "+inf", "infinity", "+infinity"}:
            return float(token)
        if lowered in {"-inf", "-infinity"}:
            return float(token)
        if re.fullmatch(r"[-+]?0[xX][0-9a-fA-F]+", token):
            return int(token, 16)
        if re.fullmatch(r"[-+]?\d+", token):
            return int(token)
        if re.fullmatch(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", token):
            return float(token)
        return token

    def _parse_string(self) -> str:
        quote = self.text[self.pos]
        self.pos += 1
        chunks: list[str] = []
        escapes = {
            "n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b",
            "f": "\f", "v": "\v", "\\": "\\", '"': '"', "'": "'", "?": "?",
        }
        while self.pos < self.length:
            char = self.text[self.pos]
            if char == quote:
                self.pos += 1
                return "".join(chunks)
            if char == "\\":
                self.pos += 1
                if self.pos >= self.length:
                    raise self._error("unterminated string escape")
                escape = self.text[self.pos]
                self.pos += 1
                if escape in escapes:
                    chunks.append(escapes[escape])
                elif escape in {"x", "u", "U"}:
                    digits = {"x": 2, "u": 4, "U": 8}[escape]
                    raw = self.text[self.pos:self.pos + digits]
                    if len(raw) != digits or not re.fullmatch(r"[0-9a-fA-F]+", raw):
                        raise self._error("invalid unicode escape in string")
                    self.pos += digits
                    chunks.append(chr(int(raw, 16)))
                elif escape in "01234567":
                    raw = escape
                    for _ in range(2):
                        if self.pos < self.length and self.text[self.pos] in "01234567":
                            raw += self.text[self.pos]
                            self.pos += 1
                    chunks.append(chr(int(raw, 8)))
                else:
                    chunks.append(escape)
                continue
            if char == "\n":
                raise self._error("unescaped newline in string")
            chunks.append(char)
            self.pos += 1
        raise self._error("unterminated string")


def _parse_pbtxt(text: str) -> dict[str, Any]:
    return _PbtxtParser(text).parse()


def _pbtxt_scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value):
            return "nan"
        if math.isinf(value):
            return "inf" if value > 0 else "-inf"
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if value is None:
        raise ConversionFailed("pbtxt cannot represent null values")
    raise ConversionFailed(f"pbtxt cannot represent value of type {type(value).__name__}")


def _pbtxt_lines(value: dict[str, Any], indent: int) -> list[str]:
    pad = "  " * indent
    lines: list[str] = []
    for key, item in value.items():
        name = str(key)
        if _PBTXT_KEY.fullmatch(name):
            field = name
        elif re.fullmatch(r"[A-Za-z0-9_./-]+", name):
            field = f"[{name}]"
        else:
            raise ConversionFailed(f"invalid pbtxt field name: {name!r}")
        if isinstance(item, list):
            for element in item:
                if isinstance(element, dict):
                    lines.append(f"{pad}{field} {{")
                    lines.extend(_pbtxt_lines(element, indent + 1))
                    lines.append(f"{pad}}}")
                else:
                    lines.append(f"{pad}{field}: {_pbtxt_scalar(element)}")
        elif isinstance(item, dict):
            lines.append(f"{pad}{field} {{")
            lines.extend(_pbtxt_lines(item, indent + 1))
            lines.append(f"{pad}}}")
        else:
            lines.append(f"{pad}{field}: {_pbtxt_scalar(item)}")
    return lines


def _write_pbtxt(value: Any) -> str:
    if isinstance(value, list) and value and all(isinstance(item, dict) for item in value):
        value = value[0]
    if not isinstance(value, dict):
        raise ConversionFailed("pbtxt JSON must be an object")
    lines = _pbtxt_lines(value, 0)
    if not lines:
        raise ConversionFailed("pbtxt message is empty")
    return "\n".join(lines) + "\n"


class PbtxtConverter(Converter):
    name = "pbtxt-convert"
    sources = frozenset({"pbtxt", "json"})
    targets = frozenset({"pbtxt", "json"})
    cost = 3
    note = "Convert Protocol Buffers text-format messages to/from JSON"
    pairs = frozenset({("pbtxt", "json"), ("json", "pbtxt")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        text = source.read_text(encoding="utf-8-sig", errors="replace")
        if src == "pbtxt":
            message = _parse_pbtxt(text)
        elif src == "json":
            try:
                value = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON input: {exc}") from exc
            message = value
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            target.write_text(_dump_json(message), encoding="utf-8")
        elif dst == "pbtxt":
            target.write_text(_write_pbtxt(message), encoding="utf-8")
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- S-expressions -------------------------------------------------------

_SEXP_SYMBOL = re.compile(r"^[^\s()\";]+$")
_SEXP_INT = re.compile(r"^[+-]?\d+$")
_SEXP_FLOAT = re.compile(
    r"^[+-]?(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?$|^[+-]?\d+[eE][+-]?\d+$"
)
_SEXP_ESCAPES = {
    "n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\",
    "a": "\a", "b": "\b", "f": "\f", "v": "\v",
}


def _sexp_tokenize(text: str) -> list[object]:
    tokens: list[object] = []
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char.isspace():
            index += 1
            continue
        if char == ";":
            while index < length and text[index] not in "\r\n":
                index += 1
            continue
        if char in "()":
            tokens.append(char)
            index += 1
            continue
        if char == "'":
            tokens.append("'")
            index += 1
            continue
        if char == '"':
            index += 1
            chars: list[str] = []
            while index < length and text[index] != '"':
                if text[index] == "\\":
                    index += 1
                    if index >= length:
                        raise ConversionFailed("unterminated escape in S-expression string")
                    chars.append(_SEXP_ESCAPES.get(text[index], text[index]))
                    index += 1
                else:
                    chars.append(text[index])
                    index += 1
            if index >= length:
                raise ConversionFailed("unterminated string in S-expression")
            index += 1
            tokens.append(("string", "".join(chars)))
            continue
        start = index
        while (
            index < length
            and not text[index].isspace()
            and text[index] not in '()";'
        ):
            index += 1
        tokens.append(("atom", text[start:index]))
    return tokens


def _parse_sexp(text: str) -> list[Any]:
    tokens = _sexp_tokenize(text)
    position = 0

    def parse_expr(depth: int) -> Any:
        nonlocal position
        if depth > _MAX_DEPTH:
            raise ConversionFailed("S-expression nesting too deep")
        if position >= len(tokens):
            raise ConversionFailed("unexpected end of S-expression")
        token = tokens[position]
        if token == "(":
            position += 1
            items: list[Any] = []
            while True:
                if position >= len(tokens):
                    raise ConversionFailed("unclosed S-expression list")
                if tokens[position] == ")":
                    position += 1
                    return items
                items.append(parse_expr(depth + 1))
        if token == ")":
            raise ConversionFailed("unexpected ')' in S-expression")
        if token == "'":
            position += 1
            return ["quote", parse_expr(depth + 1)]
        position += 1
        kind, value = token  # type: ignore[misc]
        if kind == "string":
            return value
        if value == "nil":
            return None
        if value == "#t":
            return True
        if value == "#f":
            return False
        if _SEXP_INT.fullmatch(value):
            return int(value)
        if _SEXP_FLOAT.fullmatch(value):
            return float(value)
        return value

    forms: list[Any] = []
    while position < len(tokens):
        forms.append(parse_expr(0))
    if not forms:
        raise ConversionFailed("no S-expression forms found")
    return forms


def _sexp_document(value: object) -> list[Any]:
    if isinstance(value, dict) and "forms" in value:
        value = value["forms"]
    if not isinstance(value, list):
        raise ConversionFailed("S-expression JSON must be a list of forms")
    if not value:
        raise ConversionFailed("no S-expression forms to write")
    return value


def _sexp_atom(value: object) -> str:
    if value is None:
        return "nil"
    if value is True:
        return "#t"
    if value is False:
        return "#f"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise ConversionFailed("S-expression cannot represent NaN or Infinity")
        return repr(value)
    if isinstance(value, str):
        if (
            value
            and _SEXP_SYMBOL.fullmatch(value)
            and not value.startswith("'")
            and value not in {"nil", "#t", "#f"}
            and not _SEXP_INT.fullmatch(value)
            and not _SEXP_FLOAT.fullmatch(value)
        ):
            return value
        escaped = (
            value.replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("\n", "\\n")
            .replace("\t", "\\t")
            .replace("\r", "\\r")
        )
        return f'"{escaped}"'
    raise ConversionFailed(
        f"S-expression cannot represent value type: {type(value).__name__}"
    )


def _sexp_write(value: object, depth: int = 0) -> str:
    if depth > _MAX_DEPTH:
        raise ConversionFailed("S-expression nesting too deep")
    if isinstance(value, list):
        return "(" + " ".join(_sexp_write(item, depth + 1) for item in value) + ")"
    return _sexp_atom(value)


class SexpConverter(Converter):
    name = "sexp-convert"
    sources = frozenset({"sexp", "json"})
    targets = frozenset({"sexp", "json"})
    cost = 3
    note = "Convert Lisp S-expressions to/from JSON form lists"
    pairs = frozenset({("sexp", "json"), ("json", "sexp")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "sexp":
            forms = _parse_sexp(source.read_text(encoding="utf-8-sig", errors="replace"))
        elif src == "json":
            try:
                forms = _sexp_document(json.loads(source.read_text(encoding="utf-8-sig")))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON input: {exc}") from exc
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            target.write_text(
                json.dumps(forms, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        elif dst == "sexp":
            target.write_text(
                "\n".join(_sexp_write(form) for form in forms) + "\n",
                encoding="utf-8",
            )
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- Bencode -------------------------------------------------------------

def _bdecode_at(data: bytes, position: int, depth: int) -> tuple[Any, int]:
    if depth > _MAX_DEPTH:
        raise ConversionFailed("bencode nesting too deep")
    if position >= len(data):
        raise ConversionFailed("unexpected end of bencode data")
    byte = data[position:position + 1]
    if byte == b"i":
        end = data.find(b"e", position + 1)
        if end < 0:
            raise ConversionFailed("unterminated bencode integer")
        raw = data[position + 1:end]
        if not re.fullmatch(rb"-?(?:0|[1-9][0-9]*)", raw):
            raise ConversionFailed(f"invalid bencode integer: {raw[:40]!r}")
        return int(raw), end + 1
    if byte == b"l":
        position += 1
        items: list[Any] = []
        while True:
            if position >= len(data):
                raise ConversionFailed("unterminated bencode list")
            if data[position:position + 1] == b"e":
                return items, position + 1
            item, position = _bdecode_at(data, position, depth + 1)
            items.append(item)
    if byte == b"d":
        position += 1
        result: dict[bytes, Any] = {}
        previous_key: bytes | None = None
        while True:
            if position >= len(data):
                raise ConversionFailed("unterminated bencode dictionary")
            if data[position:position + 1] == b"e":
                return result, position + 1
            key, position = _bdecode_at(data, position, depth + 1)
            if not isinstance(key, bytes):
                raise ConversionFailed("bencode dictionary keys must be byte strings")
            if previous_key is not None and key <= previous_key:
                raise ConversionFailed("bencode dictionary keys must be unique and sorted")
            previous_key = key
            item, position = _bdecode_at(data, position, depth + 1)
            result[key] = item
    if byte.isdigit():
        colon = data.find(b":", position)
        if colon < 0:
            raise ConversionFailed("invalid bencode string length")
        raw_length = data[position:colon]
        if not re.fullmatch(rb"(?:0|[1-9][0-9]*)", raw_length):
            raise ConversionFailed("invalid bencode string length")
        length = int(raw_length)
        start = colon + 1
        end = start + length
        if end > len(data):
            raise ConversionFailed("truncated bencode string")
        return data[start:end], end
    raise ConversionFailed(f"invalid bencode token at byte {position}")


def _bencode_to_jsonable(value: Any) -> Any:
    if isinstance(value, bytes):
        try:
            return value.decode("utf-8")
        except UnicodeDecodeError:
            return {"$bytes": base64.b64encode(value).decode("ascii")}
    if isinstance(value, list):
        return [_bencode_to_jsonable(item) for item in value]
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for key, item in value.items():
            try:
                name = key.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ConversionFailed("bencode dictionary key is not valid UTF-8") from exc
            result[name] = _bencode_to_jsonable(item)
        return result
    return value


def _bencode(value: Any, depth: int = 0) -> bytes:
    if depth > _MAX_DEPTH:
        raise ConversionFailed("bencode nesting too deep")
    if isinstance(value, bool):
        raise ConversionFailed("bencode does not support booleans")
    if isinstance(value, int):
        return b"i" + str(value).encode("ascii") + b"e"
    if isinstance(value, bytes):
        return str(len(value)).encode("ascii") + b":" + value
    if isinstance(value, str):
        encoded = value.encode("utf-8")
        return str(len(encoded)).encode("ascii") + b":" + encoded
    if isinstance(value, list):
        return b"l" + b"".join(_bencode(item, depth + 1) for item in value) + b"e"
    if isinstance(value, dict):
        items: list[tuple[bytes, Any]] = []
        seen: set[bytes] = set()
        for key, item in value.items():
            if isinstance(key, bytes):
                key_bytes = key
            elif isinstance(key, str):
                key_bytes = key.encode("utf-8")
            else:
                raise ConversionFailed("bencode dictionary keys must be strings")
            if key_bytes in seen:
                raise ConversionFailed("duplicate bencode dictionary key")
            seen.add(key_bytes)
            items.append((key_bytes, item))
        items.sort(key=lambda pair: pair[0])
        return (
            b"d"
            + b"".join(
                _bencode(key, depth + 1) + _bencode(item, depth + 1)
                for key, item in items
            )
            + b"e"
        )
    raise ConversionFailed(
        f"bencode does not support value type: {type(value).__name__}"
    )


class BencodeConverter(Converter):
    name = "bencode-convert"
    sources = frozenset({"bencode", "json"})
    targets = frozenset({"bencode", "json"})
    cost = 3
    note = "Convert bencode data (including .torrent files) to/from JSON"
    pairs = frozenset({("bencode", "json"), ("json", "bencode")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "bencode":
            data = source.read_bytes()
            value, position = _bdecode_at(data, 0, 0)
            if position != len(data):
                raise ConversionFailed("trailing data after bencode value")
            result = _bencode_to_jsonable(value)
        elif src == "json":
            try:
                value = _from_jsonable(
                    json.loads(source.read_text(encoding="utf-8-sig"))
                )
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON input: {exc}") from exc
            result = _bencode(value)
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            target.write_text(
                json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        elif dst == "bencode":
            target.write_bytes(result)
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- JSON5 ---------------------------------------------------------------

class Json5Converter(Converter):
    name = "json5-convert"
    sources = frozenset({"json5", "json", "jsonc"})
    targets = frozenset({"json5", "json", "jsonc"})
    cost = 2
    note = "Convert JSON5 (comments, trailing commas, single quotes, unquoted keys) to/from JSON"
    pairs = frozenset(
        (source, target)
        for source in ("json5", "json", "jsonc")
        for target in ("json5", "json", "jsonc")
        if source != target and "json5" in (source, target)
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        text = source.read_text(encoding="utf-8-sig", errors="replace")
        if src in {"json5", "jsonc"}:
            value = _parse_jsonc(text)
        elif src == "json":
            try:
                value = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON input: {exc}") from exc
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst in {"json", "json5", "jsonc"}:
            target.write_text(_dump_json(value), encoding="utf-8")
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- Hjson ---------------------------------------------------------------

_HJSON_NUMBER = re.compile(
    r"[-+]?(?:0[xX][0-9a-fA-F]+|(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)"
)
_HJSON_KEY_SAFE = re.compile(r"^[^\s{}\[\],:#\"']+$")


class _HjsonParser:
    """Recursive-descent parser for Hjson (comments, quoteless values)."""

    def __init__(self, text: str) -> None:
        self.text = text.lstrip("\ufeff")
        self.pos = 0
        self.length = len(self.text)

    def _error(self, message: str) -> ConversionFailed:
        line = self.text.count("\n", 0, self.pos) + 1
        return ConversionFailed(f"invalid Hjson at line {line}: {message}")

    def _skip_space(self) -> None:
        text, length = self.text, self.length
        while self.pos < length:
            char = text[self.pos]
            if char in " \t\r\n\ufeff":
                self.pos += 1
            elif char == "#":
                end = text.find("\n", self.pos)
                self.pos = length if end < 0 else end + 1
            elif char == "/" and self.pos + 1 < length and text[self.pos + 1] == "/":
                end = text.find("\n", self.pos)
                self.pos = length if end < 0 else end + 1
            elif char == "/" and self.pos + 1 < length and text[self.pos + 1] == "*":
                end = text.find("*/", self.pos + 2)
                if end < 0:
                    raise self._error("unterminated block comment")
                self.pos = end + 2
            else:
                break

    def parse(self) -> Any:
        self._skip_space()
        if self.pos >= self.length:
            raise self._error("empty Hjson document")
        if self.text[self.pos] == "{":
            value = self._parse_object()
        elif self.text[self.pos] == "[":
            value = self._parse_array()
        else:
            value = self._parse_object(braced=False)
        self._skip_space()
        if self.pos != self.length:
            raise self._error("trailing characters after Hjson value")
        return value

    def _parse_object(self, braced: bool = True) -> dict[str, Any]:
        if braced:
            self.pos += 1
        result: dict[str, Any] = {}
        while True:
            self._skip_space()
            if self.pos >= self.length:
                if braced:
                    raise self._error("unterminated object")
                return result
            char = self.text[self.pos]
            if char == "}":
                if not braced:
                    raise self._error("unexpected '}'")
                self.pos += 1
                return result
            if char == ",":
                self.pos += 1
                continue
            key = self._parse_key()
            self._skip_space()
            if self.pos >= self.length or self.text[self.pos] != ":":
                raise self._error(f"expected ':' after key {key!r}")
            self.pos += 1
            result[key] = self._parse_value()
            self._skip_space()
            if self.pos < self.length and self.text[self.pos] == ",":
                self.pos += 1

    def _parse_key(self) -> str:
        self._skip_space()
        if self.pos >= self.length:
            raise self._error("unexpected end of input")
        if self.text[self.pos] in "\"'":
            return self._parse_quoted()
        start = self.pos
        while self.pos < self.length and self.text[self.pos] not in ":\r\n":
            self.pos += 1
        key = self.text[start:self.pos].strip()
        if not key:
            raise self._error("empty object key")
        if any(char in key for char in "{}[]"):
            raise self._error(f"invalid object key: {key!r}")
        return key

    def _parse_array(self) -> list[Any]:
        self.pos += 1
        result: list[Any] = []
        while True:
            self._skip_space()
            if self.pos >= self.length:
                raise self._error("unterminated array")
            if self.text[self.pos] == "]":
                self.pos += 1
                return result
            if self.text[self.pos] == ",":
                self.pos += 1
                continue
            result.append(self._parse_value())
            self._skip_space()
            if self.pos < self.length and self.text[self.pos] == ",":
                self.pos += 1

    def _parse_value(self) -> Any:
        self._skip_space()
        if self.pos >= self.length:
            raise self._error("unexpected end of input")
        char = self.text[self.pos]
        if char == "{":
            return self._parse_object()
        if char == "[":
            return self._parse_array()
        if self.text.startswith("'''", self.pos):
            return self._parse_multiline()
        if char in "\"'":
            return self._parse_quoted()
        return self._parse_quoteless()

    def _parse_quoteless(self) -> Any:
        start = self.pos
        text, length = self.text, self.length
        while self.pos < length:
            char = text[self.pos]
            if char in "\r\n,}]":
                break
            self.pos += 1
        token = text[start:self.pos].strip()
        if not token:
            raise self._error("missing value")
        if token == "true":
            return True
        if token == "false":
            return False
        if token == "null":
            return None
        if _HJSON_NUMBER.fullmatch(token):
            if "x" in token.lower():
                return int(token, 16)
            if any(char in token for char in ".eE"):
                return float(token)
            return int(token)
        return token

    def _parse_quoted(self) -> str:
        quote = self.text[self.pos]
        self.pos += 1
        chunks: list[str] = []
        simple = {
            "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t",
            "\\": "\\", "/": "/", '"': '"', "'": "'",
        }
        while self.pos < self.length:
            char = self.text[self.pos]
            if char == quote:
                self.pos += 1
                return "".join(chunks)
            if char == "\\":
                self.pos += 1
                if self.pos >= self.length:
                    raise self._error("unterminated string escape")
                escape = self.text[self.pos]
                self.pos += 1
                if escape in simple:
                    chunks.append(simple[escape])
                elif escape == "u":
                    raw = self.text[self.pos:self.pos + 4]
                    if len(raw) != 4 or not re.fullmatch(r"[0-9a-fA-F]{4}", raw):
                        raise self._error("invalid unicode escape in string")
                    self.pos += 4
                    chunks.append(chr(int(raw, 16)))
                else:
                    chunks.append(escape)
                continue
            if char in "\r\n":
                raise self._error("unescaped newline in string")
            chunks.append(char)
            self.pos += 1
        raise self._error("unterminated string")

    def _parse_multiline(self) -> str:
        self.pos += 3
        end = self.text.find("'''", self.pos)
        if end < 0:
            raise self._error("unterminated multiline string")
        raw = self.text[self.pos:end].replace("\r\n", "\n").replace("\r", "\n")
        self.pos = end + 3
        if raw.startswith("\n"):
            raw = raw[1:]
        raw = raw.rstrip()
        lines = raw.split("\n")
        indents = [len(line) - len(line.lstrip(" \t")) for line in lines if line.strip()]
        if indents:
            margin = min(indents)
            lines = [line[margin:] if len(line) >= margin else "" for line in lines]
        return "\n".join(lines)


def _parse_hjson(text: str) -> Any:
    return _HjsonParser(text).parse()


def _hjson_key(key: str) -> str:
    if _HJSON_KEY_SAFE.fullmatch(key) and key not in {"true", "false", "null"}:
        return key
    return json.dumps(key, ensure_ascii=False)


def _write_hjson(value: Any, indent: int = 0) -> str:
    pad = "  " * indent
    if isinstance(value, dict):
        if not value:
            return "{}"
        lines = ["{"]
        for key, item in value.items():
            lines.append(f"{pad}  {_hjson_key(str(key))}: {_write_hjson(item, indent + 1)}")
        lines.append(f"{pad}}}")
        return "\n".join(lines)
    if isinstance(value, list):
        if not value:
            return "[]"
        lines = ["["]
        for item in value:
            lines.append(f"{pad}  {_write_hjson(item, indent + 1)}")
        lines.append(f"{pad}]")
        return "\n".join(lines)
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            raise ConversionFailed("Hjson cannot represent NaN or Infinity")
        return json.dumps(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    raise ConversionFailed(f"Hjson cannot represent value of type {type(value).__name__}")


class HjsonConverter(Converter):
    name = "hjson-convert"
    sources = frozenset({"hjson", "json"})
    targets = frozenset({"hjson", "json"})
    cost = 3
    note = "Convert Hjson (comments, unquoted keys and quoteless strings) to/from JSON"
    pairs = frozenset({("hjson", "json"), ("json", "hjson")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        text = source.read_text(encoding="utf-8-sig", errors="replace")
        if src == "hjson":
            value = _parse_hjson(text)
        elif src == "json":
            try:
                value = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON input: {exc}") from exc
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            target.write_text(_dump_json(value), encoding="utf-8")
        elif dst == "hjson":
            target.write_text(_write_hjson(value) + "\n", encoding="utf-8")
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- UBJSON --------------------------------------------------------------

_UBJSON_INT_TYPES: dict[str, tuple[int, str]] = {
    "i": (1, ">b"),
    "U": (1, ">B"),
    "I": (2, ">h"),
    "l": (4, ">i"),
    "L": (8, ">q"),
}


def _ubjson_int_payload(value: int) -> tuple[str, bytes]:
    if -128 <= value <= 127:
        return "i", struct.pack(">b", value)
    if 0 <= value <= 255:
        return "U", struct.pack(">B", value)
    if -32768 <= value <= 32767:
        return "I", struct.pack(">h", value)
    if -2147483648 <= value <= 2147483647:
        return "l", struct.pack(">i", value)
    if -9223372036854775808 <= value <= 9223372036854775807:
        return "L", struct.pack(">q", value)
    raise ConversionFailed("integer out of range for UBJSON")


def _ubjson_length(value: int) -> bytes:
    marker, payload = _ubjson_int_payload(value)
    return marker.encode("ascii") + payload


def _ubjson_encode(value: Any) -> bytes:
    if value is None:
        return b"Z"
    if isinstance(value, bool):
        return b"T" if value else b"F"
    if isinstance(value, int):
        marker, payload = _ubjson_int_payload(value)
        return marker.encode("ascii") + payload
    if isinstance(value, float):
        return b"D" + struct.pack(">d", value)
    if isinstance(value, str):
        encoded = value.encode("utf-8")
        return b"S" + _ubjson_length(len(encoded)) + encoded
    if isinstance(value, (list, tuple)):
        return (
            b"[#" + _ubjson_length(len(value))
            + b"".join(_ubjson_encode(item) for item in value)
        )
    if isinstance(value, dict):
        chunks = [b"{#", _ubjson_length(len(value))]
        for key, item in value.items():
            name = str(key).encode("utf-8")
            chunks.append(_ubjson_length(len(name)))
            chunks.append(name)
            chunks.append(_ubjson_encode(item))
        return b"".join(chunks)
    raise ConversionFailed(f"UBJSON does not support value type: {type(value).__name__}")


class _UbjsonReader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0

    def _take(self, count: int) -> bytes:
        end = self.pos + count
        if end > len(self.data):
            raise ConversionFailed("truncated UBJSON input")
        chunk = self.data[self.pos:end]
        self.pos = end
        return chunk

    def _byte(self) -> int:
        return self._take(1)[0]

    def _read_int_payload(self, marker: str) -> int:
        size, fmt = _UBJSON_INT_TYPES[marker]
        return struct.unpack(fmt, self._take(size))[0]

    def _read_length(self) -> int:
        marker = chr(self._byte())
        if marker not in _UBJSON_INT_TYPES:
            raise ConversionFailed(f"invalid UBJSON length marker: {marker!r}")
        value = self._read_int_payload(marker)
        if value < 0:
            raise ConversionFailed("negative UBJSON length")
        return value

    def _read_key(self) -> str:
        length = self._read_length()
        return self._take(length).decode("utf-8", errors="replace")

    def _read_typed(self, marker: str, depth: int) -> Any:
        if marker == "Z":
            return None
        if marker == "T":
            return True
        if marker == "F":
            return False
        if marker in _UBJSON_INT_TYPES:
            return self._read_int_payload(marker)
        if marker == "d":
            return struct.unpack(">f", self._take(4))[0]
        if marker == "D":
            return struct.unpack(">d", self._take(8))[0]
        if marker == "C":
            length = self._read_length()
            return self._take(length).decode("utf-8", errors="replace")
        if marker in {"S", "H"}:
            length = self._read_length()
            text = self._take(length).decode("utf-8", errors="replace")
            if marker == "H":
                try:
                    return int(text) if re.fullmatch(r"[-+]?\d+", text) else float(text)
                except ValueError as exc:
                    raise ConversionFailed("invalid UBJSON high-precision number") from exc
            return text
        if marker == "[":
            return self._read_array(depth + 1)
        if marker == "{":
            return self._read_object(depth + 1)
        raise ConversionFailed(f"unsupported UBJSON type marker: {marker!r}")

    def _read_value(self, depth: int) -> Any:
        if depth > _MAX_DEPTH:
            raise ConversionFailed("UBJSON nesting too deep")
        while True:
            if self.pos >= len(self.data):
                raise ConversionFailed("truncated UBJSON input")
            marker = chr(self._byte())
            if marker == "N":
                continue
            return self._read_typed(marker, depth)

    def _container_header(self) -> tuple[str | None, int | None]:
        type_marker: str | None = None
        count: int | None = None
        while self.pos < len(self.data) and chr(self.data[self.pos]) in {"$", "#"}:
            marker = chr(self._byte())
            if marker == "$":
                if type_marker is not None:
                    raise ConversionFailed("duplicate UBJSON type marker")
                type_marker = chr(self._byte())
            else:
                if count is not None:
                    raise ConversionFailed("duplicate UBJSON count marker")
                count = self._read_length()
        return type_marker, count

    def _read_array(self, depth: int) -> list[Any]:
        if depth > _MAX_DEPTH:
            raise ConversionFailed("UBJSON nesting too deep")
        type_marker, count = self._container_header()
        items: list[Any] = []
        if count is not None:
            if count > _MAX_ELEMENTS:
                raise ConversionFailed("UBJSON container limit exceeded")
            for _ in range(count):
                if type_marker is not None:
                    items.append(self._read_typed(type_marker, depth))
                else:
                    items.append(self._read_value(depth))
            return items
        while True:
            if self.pos >= len(self.data):
                raise ConversionFailed("unterminated UBJSON array")
            if self.data[self.pos] == ord("]"):
                self.pos += 1
                return items
            if type_marker is not None:
                items.append(self._read_typed(type_marker, depth))
            else:
                items.append(self._read_value(depth))
            if len(items) > _MAX_ELEMENTS:
                raise ConversionFailed("UBJSON container limit exceeded")

    def _read_object(self, depth: int) -> dict[str, Any]:
        if depth > _MAX_DEPTH:
            raise ConversionFailed("UBJSON nesting too deep")
        type_marker, count = self._container_header()
        result: dict[str, Any] = {}
        if count is not None:
            if count > _MAX_ELEMENTS:
                raise ConversionFailed("UBJSON container limit exceeded")
            for _ in range(count):
                key = self._read_key()
                if type_marker is not None:
                    result[key] = self._read_typed(type_marker, depth)
                else:
                    result[key] = self._read_value(depth)
            return result
        while True:
            if self.pos >= len(self.data):
                raise ConversionFailed("unterminated UBJSON object")
            if self.data[self.pos] == ord("}"):
                self.pos += 1
                return result
            key = self._read_key()
            if type_marker is not None:
                result[key] = self._read_typed(type_marker, depth)
            else:
                result[key] = self._read_value(depth)
            if len(result) > _MAX_ELEMENTS:
                raise ConversionFailed("UBJSON container limit exceeded")


def _ubjson_decode(data: bytes) -> Any:
    if not data:
        raise ConversionFailed("empty UBJSON input")
    reader = _UbjsonReader(data)
    value = reader._read_value(0)
    if reader.pos != len(data):
        raise ConversionFailed("trailing bytes after UBJSON value")
    return value


class UbjsonConverter(Converter):
    name = "ubjson-convert"
    sources = frozenset({"ubjson", "json"})
    targets = frozenset({"ubjson", "json"})
    cost = 3
    note = "Convert Universal Binary JSON (UBJSON) documents to/from JSON"
    pairs = frozenset({("ubjson", "json"), ("json", "ubjson")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "ubjson":
            value = _to_jsonable(_ubjson_decode(source.read_bytes()))
        elif src == "json":
            try:
                value = _from_jsonable(json.loads(source.read_text(encoding="utf-8-sig")))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON input: {exc}") from exc
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            target.write_text(_dump_json(value), encoding="utf-8")
        elif dst == "ubjson":
            target.write_bytes(_ubjson_encode(value))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


for _converter in (
    CborConverter(), MsgpackConverter(), BsonConverter(),
    JsoncConverter(), Json5Converter(), HjsonConverter(), UbjsonConverter(),
    PbtxtConverter(), SexpConverter(), BencodeConverter(),
):
    register(_converter)


# -- shared helpers for EDN, GML and N-Triples ---------------------------

def _ser_read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def _ser_write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def _ser_stringify(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _ser_delimited(rows: list[dict[str, object]], delimiter: str) -> str:
    import csv
    import io

    fields: list[str] = []
    for row in rows:
        for key in row:
            if key not in fields:
                fields.append(key)
    fields = fields or ["value"]
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields, delimiter=delimiter)
    writer.writeheader()
    for row in rows:
        writer.writerow({key: _ser_stringify(row.get(key, "")) for key in fields})
    return buffer.getvalue().replace("\r\n", "\n")


def _ser_rows_from_delimited(text: str, delimiter: str) -> list[dict[str, str]]:
    import csv
    import io

    return list(csv.DictReader(io.StringIO(text), delimiter=delimiter))


def _ser_as_rows(
    value: object,
    keys: tuple[str, ...] = ("records", "rows", "items", "entries", "triples"),
) -> list[dict[str, object]]:
    if isinstance(value, list):
        return [row for row in value if isinstance(row, dict)]
    if isinstance(value, dict):
        for key in keys:
            nested = value.get(key)
            if isinstance(nested, list):
                return [row for row in nested if isinstance(row, dict)]
        return [value]
    return [{"value": value}]


# -- EDN (Extensible Data Notation) --------------------------------------

_EDN_KEYWORD = re.compile(r":[A-Za-z0-9*+!\-_?$&=<>.]+(?:/[A-Za-z0-9*+!\-_?$&=<>.]+)?")


def _edn_skip(text: str, position: int) -> int:
    length = len(text)
    while position < length:
        char = text[position]
        if char in " \t\r\n,":
            position += 1
            continue
        if char == ";":
            newline = text.find("\n", position)
            position = length if newline < 0 else newline + 1
            continue
        break
    return position


def _edn_string(text: str, position: int) -> tuple[str, int]:
    out: list[str] = []
    length = len(text)
    while position < length:
        char = text[position]
        if char == '"':
            return "".join(out), position + 1
        if char == "\\":
            if position + 1 >= length:
                raise ConversionFailed("unterminated EDN string escape")
            nxt = text[position + 1]
            mapping = {
                "n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\",
                "b": "\b", "f": "\f", "/": "/",
            }
            if nxt in mapping:
                out.append(mapping[nxt])
                position += 2
                continue
            if nxt == "u":
                digits = text[position + 2:position + 6]
                if len(digits) != 4 or not re.fullmatch(r"[0-9A-Fa-f]{4}", digits):
                    raise ConversionFailed("invalid EDN unicode escape")
                out.append(chr(int(digits, 16)))
                position += 6
                continue
            raise ConversionFailed(f"invalid EDN escape: \\{nxt}")
        out.append(char)
        position += 1
    raise ConversionFailed("unterminated EDN string")


def _edn_value(text: str, position: int, depth: int) -> tuple[Any, int]:
    if depth > _MAX_DEPTH:
        raise ConversionFailed("EDN nesting too deep")
    if position >= len(text):
        raise ConversionFailed("unexpected end of EDN input")
    char = text[position]
    if char in "[(":
        closing = "]" if char == "[" else ")"
        items: list[Any] = []
        position = _edn_skip(text, position + 1)
        while True:
            if position >= len(text):
                raise ConversionFailed(f"unterminated EDN collection (expected {closing!r})")
            if text[position] == closing:
                return items, position + 1
            item, position = _edn_value(text, position, depth + 1)
            items.append(item)
            position = _edn_skip(text, position)
    if char == "{":
        result: dict[str, Any] = {}
        position = _edn_skip(text, position + 1)
        while True:
            if position >= len(text):
                raise ConversionFailed("unterminated EDN map")
            if text[position] == "}":
                return result, position + 1
            key, position = _edn_value(text, position, depth + 1)
            key_text = _edn_key(key)
            position = _edn_skip(text, position)
            if position >= len(text) or text[position] == "}":
                raise ConversionFailed("EDN map has an odd number of elements")
            value, position = _edn_value(text, position, depth + 1)
            if key_text in result:
                raise ConversionFailed(f"duplicate EDN map key: {key_text!r}")
            result[key_text] = value
            position = _edn_skip(text, position)
    if text.startswith("#{", position):
        items = []
        position = _edn_skip(text, position + 2)
        while True:
            if position >= len(text):
                raise ConversionFailed("unterminated EDN set")
            if text[position] == "}":
                return {"$set": items}, position + 1
            item, position = _edn_value(text, position, depth + 1)
            items.append(item)
            position = _edn_skip(text, position)
    if text.startswith("#_", position):
        _, position = _edn_value(text, _edn_skip(text, position + 2), depth + 1)
        return _edn_value(text, _edn_skip(text, position), depth)
    if char == "#":
        match = re.match(r"#([A-Za-z][A-Za-z0-9_.-]*)", text[position:])
        if not match:
            raise ConversionFailed("invalid EDN dispatch form")
        tag = match.group(1)
        position = _edn_skip(text, position + match.end())
        value, position = _edn_value(text, position, depth + 1)
        return {"$tag": tag, "value": value}, position
    if char == '"':
        return _edn_string(text, position + 1)
    if char == ":":
        match = _EDN_KEYWORD.match(text, position)
        if not match:
            raise ConversionFailed("invalid EDN keyword")
        return match.group(0), match.end()
    match = re.match(r"[^\s,\[\]{}()\";]+", text[position:])
    if not match:
        raise ConversionFailed(f"invalid EDN token at position {position}")
    token = match.group(0)
    end = position + match.end()
    if token == "nil":
        return None, end
    if token == "true":
        return True, end
    if token == "false":
        return False, end
    if token.startswith("\\"):
        return token, end
    if re.fullmatch(r"[+-]?\d+N?", token):
        return int(token.rstrip("N")), end
    if re.fullmatch(r"[+-]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?M?", token) and any(
        mark in token for mark in ".eEM"
    ):
        return float(token.rstrip("M")), end
    return token, end


def _edn_key(key: Any) -> str:
    if isinstance(key, str):
        return key
    return _edn_write(key, 0)


def _edn_write(value: Any, depth: int) -> str:
    if depth > _MAX_DEPTH:
        raise ConversionFailed("EDN nesting too deep")
    if value is None:
        return "nil"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise ConversionFailed("EDN cannot represent NaN or Infinity")
        return repr(value)
    if isinstance(value, str):
        if _EDN_KEYWORD.fullmatch(value):
            return value
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + " ".join(_edn_write(item, depth + 1) for item in value) + "]"
    if isinstance(value, dict):
        keys = list(value.keys())
        if keys == ["$set"] and isinstance(value["$set"], list):
            return "#{" + " ".join(_edn_write(item, depth + 1) for item in value["$set"]) + "}"
        if set(keys) == {"$tag", "value"} and isinstance(value["$tag"], str):
            return f"#{value['$tag']} {_edn_write(value['value'], depth + 1)}"
        if keys == ["$forms"] and isinstance(value["$forms"], list):
            return "\n".join(_edn_write(item, depth + 1) for item in value["$forms"])
        parts: list[str] = []
        for key, item in value.items():
            key_text = _edn_write(str(key), depth + 1)
            parts.append(f"{key_text} {_edn_write(item, depth + 1)}")
        return "{" + " ".join(parts) + "}"
    raise ConversionFailed(f"EDN cannot represent value type: {type(value).__name__}")


def _parse_edn(text: str) -> Any:
    position = _edn_skip(text, 0)
    values: list[Any] = []
    while position < len(text):
        value, position = _edn_value(text, position, 0)
        values.append(value)
        position = _edn_skip(text, position)
    if not values:
        raise ConversionFailed("no EDN values found")
    return values[0] if len(values) == 1 else {"$forms": values}


class EdnConverter(Converter):
    name = "edn-convert"
    sources = frozenset({"edn", "json"})
    targets = frozenset({"edn", "json"})
    cost = 3
    note = "Convert EDN (Extensible Data Notation) to/from JSON"
    pairs = frozenset({("edn", "json"), ("json", "edn")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "edn":
            value = _parse_edn(_ser_read(source))
        elif src == "json":
            try:
                value = json.loads(_ser_read(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            _ser_write(target, json.dumps(value, ensure_ascii=False, indent=2) + "\n")
        elif dst == "edn":
            _ser_write(target, _edn_write(value, 0) + "\n")
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- GML (Graph Modeling Language) ---------------------------------------

def _gml_tokens(text: str) -> list[tuple[str, Any]]:
    tokens: list[tuple[str, Any]] = []
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char in " \t\r\n":
            index += 1
            continue
        if char == "#":
            newline = text.find("\n", index)
            index = length if newline < 0 else newline + 1
            continue
        if char in "[]":
            tokens.append((char, char))
            index += 1
            continue
        if char == '"':
            index += 1
            buffer: list[str] = []
            while index < length and text[index] != '"':
                if text[index] == "\\" and index + 1 < length:
                    nxt = text[index + 1]
                    buffer.append({"n": "\n", "t": "\t", "r": "\r"}.get(nxt, nxt))
                    index += 2
                else:
                    buffer.append(text[index])
                    index += 1
            if index >= length:
                raise ConversionFailed("unterminated string in GML")
            index += 1
            tokens.append(("string", "".join(buffer)))
            continue
        start = index
        while index < length and text[index] not in ' \t\r\n[]"#':
            index += 1
        word = text[start:index]
        if re.fullmatch(r"[+-]?\d+", word):
            tokens.append(("int", int(word)))
        elif re.fullmatch(r"[+-]?(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?", word):
            tokens.append(("float", float(word)))
        else:
            tokens.append(("word", word))
    return tokens


def _parse_gml(text: str) -> dict[str, object]:
    tokens = _gml_tokens(text)
    position = 0

    def parse_pairs(depth: int, stop_bracket: bool) -> list[tuple[str, Any]]:
        nonlocal position
        if depth > _MAX_DEPTH:
            raise ConversionFailed("GML nesting too deep")
        pairs: list[tuple[str, Any]] = []
        while position < len(tokens):
            kind, value = tokens[position]
            if kind == "]":
                if stop_bracket:
                    position += 1
                    return pairs
                raise ConversionFailed("unexpected ']' in GML")
            if kind not in {"word", "string"}:
                raise ConversionFailed(f"expected GML key, found {value!r}")
            key = str(value)
            position += 1
            if position >= len(tokens):
                raise ConversionFailed(f"GML key {key!r} is missing a value")
            next_kind, next_value = tokens[position]
            if next_kind == "[":
                position += 1
                pairs.append((key, parse_pairs(depth + 1, True)))
            elif next_kind in {"word", "string", "int", "float"}:
                position += 1
                pairs.append((key, next_value))
            else:
                raise ConversionFailed(f"invalid GML value for key {key!r}")
        if stop_bracket:
            raise ConversionFailed("unterminated GML block")
        return pairs

    pairs = parse_pairs(0, False)
    if not pairs:
        raise ConversionFailed("no GML content found")

    def block_value(raw_pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        repeated: set[str] = set()
        for key, value in raw_pairs:
            converted = block_value(value) if isinstance(value, list) else value
            if key in result:
                if key not in repeated:
                    result[key] = [result[key]]
                    repeated.add(key)
                result[key].append(converted)
            else:
                result[key] = converted
        return result

    doc: dict[str, Any] = {}
    graph = None
    for key, value in pairs:
        if key.lower() == "graph" and isinstance(value, list):
            graph = block_value(value)
        else:
            doc[key.lower()] = value
    if graph is None:
        raise ConversionFailed("GML document has no graph block")
    doc["graph"] = graph
    return doc


def _gml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise ConversionFailed("GML cannot represent NaN or Infinity")
        return repr(value)
    if isinstance(value, str):
        escaped = (
            value.replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("\n", "\\n")
            .replace("\r", "\\r")
        )
        return f'"{escaped}"'
    raise ConversionFailed(f"GML cannot represent value type: {type(value).__name__}")


def _gml_lines(key: str, value: Any, level: int) -> list[str]:
    pad = "  " * level
    if isinstance(value, dict):
        lines = [f"{pad}{key} ["]
        for child_key, child_value in value.items():
            lines.extend(_gml_lines(str(child_key), child_value, level + 1))
        lines.append(f"{pad}]")
        return lines
    if isinstance(value, list):
        lines = []
        for item in value:
            lines.extend(_gml_lines(key, item, level))
        return lines
    return [f"{pad}{key} {_gml_value(value)}"]


def _gml_document(value: Any, depth: int = 0) -> dict[str, Any]:
    if depth > _MAX_DEPTH:
        raise ConversionFailed("GML JSON nesting too deep")
    if not isinstance(value, dict):
        raise ConversionFailed("GML JSON must be an object")
    graph = value.get("graph")
    if graph is None:
        if "node" in value or "edge" in value:
            graph = value
            extras: dict[str, Any] = {}
        else:
            raise ConversionFailed("GML JSON must contain a graph object")
    else:
        extras = {key: item for key, item in value.items() if key != "graph"}
    if not isinstance(graph, dict) or not graph:
        raise ConversionFailed("GML graph must be a non-empty object")

    def check(item: Any, level: int) -> Any:
        if level > _MAX_DEPTH:
            raise ConversionFailed("GML JSON nesting too deep")
        if item is None or isinstance(item, (bool, int, float, str)):
            if isinstance(item, float) and (math.isnan(item) or math.isinf(item)):
                raise ConversionFailed("GML cannot represent NaN or Infinity")
            return item
        if isinstance(item, list):
            return [check(child, level + 1) for child in item]
        if isinstance(item, dict):
            return {str(key): check(child, level + 1) for key, child in item.items()}
        raise ConversionFailed(f"GML cannot represent value type: {type(item).__name__}")

    result: dict[str, Any] = {str(key): check(item, depth + 1) for key, item in extras.items()}
    result["graph"] = {str(key): check(item, depth + 1) for key, item in graph.items()}
    return result


def _write_gml(doc: dict[str, Any]) -> str:
    lines: list[str] = []
    for key, value in doc.items():
        if key == "graph":
            continue
        lines.extend(_gml_lines(str(key), value, 0))
    lines.append("graph [")
    for key, value in doc["graph"].items():
        lines.extend(_gml_lines(str(key), value, 1))
    lines.append("]")
    return "\n".join(lines) + "\n"


class GmlConverter(Converter):
    name = "gml-convert"
    sources = frozenset({"gml", "json"})
    targets = frozenset({"gml", "json"})
    cost = 3
    note = "Convert Graph Modeling Language (GML) graphs to/from JSON"
    pairs = frozenset({("gml", "json"), ("json", "gml")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "gml":
            doc = _parse_gml(_ser_read(source))
        elif src == "json":
            try:
                doc = _gml_document(json.loads(_ser_read(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            _ser_write(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        elif dst == "gml":
            _ser_write(target, _write_gml(doc))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- RDF N-Triples -------------------------------------------------------

def _nt_unescape(text: str) -> str:
    def replace(match: re.Match[str]) -> str:
        token = match.group(1)
        mapping = {"t": "\t", "n": "\n", "r": "\r", '"': '"', "\\": "\\"}
        if token in mapping:
            return mapping[token]
        if token.startswith("u") and len(token) == 5:
            return chr(int(token[1:], 16))
        if token.startswith("U") and len(token) == 9:
            return chr(int(token[1:], 16))
        raise ConversionFailed(f"invalid N-Triples escape: \\{token}")

    return re.sub(r"\\(u[0-9A-Fa-f]{4}|U[0-9A-Fa-f]{8}|.)", replace, text)


def _nt_escape(text: str) -> str:
    out: list[str] = []
    for char in text:
        if char == "\\":
            out.append("\\\\")
        elif char == '"':
            out.append('\\"')
        elif char == "\n":
            out.append("\\n")
        elif char == "\r":
            out.append("\\r")
        elif char == "\t":
            out.append("\\t")
        elif ord(char) < 32:
            out.append(f"\\u{ord(char):04x}")
        else:
            out.append(char)
    return "".join(out)


def _nt_parse_term(text: str, allow_literal: bool) -> tuple[dict[str, str], str]:
    if text.startswith("<"):
        end = text.find(">")
        if end < 0:
            raise ConversionFailed("unterminated N-Triples IRI")
        iri = text[1:end]
        if not iri or any(char.isspace() for char in iri):
            raise ConversionFailed(f"invalid N-Triples IRI: {iri!r}")
        return {"kind": "iri", "value": iri, "language": "", "datatype": ""}, text[end + 1:]
    if text.startswith("_:"):
        match = re.match(r"_:[A-Za-z0-9_.-]+", text)
        if not match:
            raise ConversionFailed("invalid N-Triples blank node")
        return {"kind": "bnode", "value": match.group(0), "language": "", "datatype": ""}, text[match.end():]
    if allow_literal and text.startswith('"'):
        position = 1
        raw: list[str] = []
        length = len(text)
        while position < length:
            char = text[position]
            if char == "\\":
                if position + 1 >= length:
                    raise ConversionFailed("unterminated N-Triples escape")
                raw.append(char)
                raw.append(text[position + 1])
                position += 2
                continue
            if char == '"':
                position += 1
                break
            raw.append(char)
            position += 1
        else:
            raise ConversionFailed("unterminated N-Triples literal")
        value = _nt_unescape("".join(raw))
        language = ""
        datatype = ""
        if position < length and text[position] == "@":
            match = re.match(r"@([A-Za-z]+(?:-[A-Za-z0-9]+)*)", text[position:])
            if not match:
                raise ConversionFailed("invalid N-Triples language tag")
            language = match.group(1)
            position += match.end()
        elif text.startswith("^^", position):
            match = re.match(r"\^\^<([^>]*)>", text[position:])
            if not match or not match.group(1):
                raise ConversionFailed("invalid N-Triples datatype")
            datatype = match.group(1)
            position += match.end()
        return {
            "kind": "literal",
            "value": value,
            "language": language,
            "datatype": datatype,
        }, text[position:]
    raise ConversionFailed(f"invalid N-Triples term: {text[:40]!r}")


def _ntriples_row(
    subject: dict[str, str], predicate: dict[str, str], obj: dict[str, str]
) -> dict[str, object]:
    return {
        "subject": subject["value"],
        "subject_type": subject["kind"],
        "predicate": predicate["value"],
        "object": obj["value"],
        "object_type": obj["kind"],
        "language": obj["language"],
        "datatype": obj["datatype"],
    }


def _parse_ntriples(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        subject, rest = _nt_parse_term(line, allow_literal=False)
        rest = rest.lstrip()
        predicate, rest = _nt_parse_term(rest, allow_literal=False)
        if predicate["kind"] != "iri":
            raise ConversionFailed("N-Triples predicate must be an IRI")
        rest = rest.lstrip()
        obj, rest = _nt_parse_term(rest, allow_literal=True)
        if rest.strip() != ".":
            raise ConversionFailed(f"N-Triples statement must end with '.': {line[:60]!r}")
        rows.append(_ntriples_row(subject, predicate, obj))
        if len(rows) > 200_000:
            raise ConversionFailed("N-Triples statement limit exceeded")
    if not rows:
        raise ConversionFailed("no N-Triples statements found")
    return rows


def _ntriples_rows(value: object) -> list[dict[str, object]]:
    raw_rows = _ser_as_rows(value)
    rows: list[dict[str, object]] = []
    for item in raw_rows:
        if not isinstance(item, dict):
            raise ConversionFailed("N-Triples statement must be an object")
        subject = _ser_stringify(item.get("subject", "")).strip()
        subject_type = _ser_stringify(item.get("subject_type", "iri")).strip() or "iri"
        predicate = _ser_stringify(item.get("predicate", "")).strip()
        obj = _ser_stringify(item.get("object", ""))
        object_type = _ser_stringify(item.get("object_type", "literal")).strip() or "literal"
        language = _ser_stringify(item.get("language", "")).strip()
        datatype = _ser_stringify(item.get("datatype", "")).strip()
        if not subject or subject_type not in {"iri", "bnode"}:
            raise ConversionFailed("N-Triples statement requires a valid subject")
        if subject_type == "bnode" and not subject.startswith("_:"):
            subject = "_:" + subject
        if subject_type == "iri" and (subject.startswith("<") or any(char.isspace() for char in subject)):
            raise ConversionFailed(f"invalid N-Triples subject IRI: {subject!r}")
        if not predicate or any(char.isspace() for char in predicate):
            raise ConversionFailed(f"invalid N-Triples predicate: {predicate!r}")
        if object_type not in {"iri", "literal", "bnode"}:
            raise ConversionFailed(f"invalid N-Triples object type: {object_type!r}")
        if object_type == "bnode" and not obj.startswith("_:"):
            obj = "_:" + obj
        if object_type == "iri" and (not obj or any(char.isspace() for char in obj)):
            raise ConversionFailed(f"invalid N-Triples object IRI: {obj!r}")
        if object_type == "literal" and language and datatype:
            raise ConversionFailed("N-Triples literal cannot have both a language tag and a datatype")
        if language and not re.fullmatch(r"[A-Za-z]+(?:-[A-Za-z0-9]+)*", language):
            raise ConversionFailed(f"invalid N-Triples language tag: {language!r}")
        rows.append(
            {
                "subject": subject,
                "subject_type": subject_type,
                "predicate": predicate,
                "object": obj,
                "object_type": object_type,
                "language": language,
                "datatype": datatype,
            }
        )
    if not rows:
        raise ConversionFailed("no N-Triples statements to write")
    return rows


def _write_ntriples(rows: list[dict[str, object]]) -> str:
    lines: list[str] = []
    for row in rows:
        subject = (
            f"<{row['subject']}>"
            if row["subject_type"] == "iri"
            else str(row["subject"])
        )
        predicate = f"<{row['predicate']}>"
        if row["object_type"] == "iri":
            obj = f"<{row['object']}>"
        elif row["object_type"] == "bnode":
            obj = str(row["object"])
        else:
            obj = f'"{_nt_escape(str(row["object"]))}"'
            if row["language"]:
                obj += f"@{row['language']}"
            elif row["datatype"]:
                obj += f"^^<{row['datatype']}>"
        lines.append(f"{subject} {predicate} {obj} .")
    if not lines:
        raise ConversionFailed("no N-Triples statements to write")
    return "\n".join(lines) + "\n"


class NtriplesConverter(Converter):
    name = "ntriples-convert"
    sources = frozenset({"ntriples", "json", "csv", "tsv"})
    targets = frozenset({"ntriples", "json", "csv", "tsv"})
    cost = 3
    note = "Convert RDF N-Triples statements to/from JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("ntriples", "json", "csv", "tsv")
        for target in ("ntriples", "json", "csv", "tsv")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "ntriples":
            rows = _parse_ntriples(_ser_read(source))
        elif src == "json":
            try:
                rows = _ntriples_rows(json.loads(_ser_read(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _ntriples_rows(
                _ser_rows_from_delimited(_ser_read(source), "\t" if src == "tsv" else ",")
            )
        if dst == "ntriples":
            _ser_write(target, _write_ntriples(rows))
        elif dst == "json":
            _ser_write(target, json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        else:
            _ser_write(target, _ser_delimited(rows, "\t" if dst == "tsv" else ","))


# -- N-Quads -------------------------------------------------------------

def _parse_nquads(text: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        subject, rest = _nt_parse_term(line, allow_literal=False)
        rest = rest.lstrip()
        predicate, rest = _nt_parse_term(rest, allow_literal=False)
        if predicate["kind"] != "iri":
            raise ConversionFailed("N-Quads predicate must be an IRI")
        rest = rest.lstrip()
        obj, rest = _nt_parse_term(rest, allow_literal=True)
        rest = rest.lstrip()
        graph = {"kind": "", "value": "", "language": "", "datatype": ""}
        if not rest.startswith("."):
            graph, rest = _nt_parse_term(rest, allow_literal=False)
            rest = rest.lstrip()
        if rest.strip() != ".":
            raise ConversionFailed(f"N-Quads statement must end with '.': {line[:60]!r}")
        row = _ntriples_row(subject, predicate, obj)
        row["graph"] = graph["value"]
        row["graph_type"] = graph["kind"]
        rows.append(row)
        if len(rows) > 200_000:
            raise ConversionFailed("N-Quads statement limit exceeded")
    if not rows:
        raise ConversionFailed("no N-Quads statements found")
    return rows


def _nquads_rows(value: object) -> list[dict[str, object]]:
    raw_rows = _ser_as_rows(value)
    rows: list[dict[str, object]] = []
    for item in raw_rows:
        if not isinstance(item, dict):
            raise ConversionFailed("N-Quads statement must be an object")
        normalized = _ntriples_rows([item])[0]
        graph = _ser_stringify(item.get("graph", "")).strip()
        graph_type = _ser_stringify(
            item.get("graph_type", "iri" if graph else "")
        ).strip()
        if graph:
            if graph_type not in {"iri", "bnode"}:
                raise ConversionFailed(f"invalid N-Quads graph type: {graph_type!r}")
            if graph_type == "bnode" and not graph.startswith("_:"):
                graph = "_:" + graph
            if graph_type == "iri" and (
                graph.startswith("<") or any(char.isspace() for char in graph)
            ):
                raise ConversionFailed(f"invalid N-Quads graph IRI: {graph!r}")
        else:
            graph_type = ""
        normalized["graph"] = graph
        normalized["graph_type"] = graph_type
        rows.append(normalized)
    if not rows:
        raise ConversionFailed("no N-Quads statements to write")
    return rows


def _write_nquads(rows: list[dict[str, object]]) -> str:
    lines: list[str] = []
    for row in rows:
        subject = (
            f"<{row['subject']}>"
            if row["subject_type"] == "iri"
            else str(row["subject"])
        )
        predicate = f"<{row['predicate']}>"
        if row["object_type"] == "iri":
            obj = f"<{row['object']}>"
        elif row["object_type"] == "bnode":
            obj = str(row["object"])
        else:
            obj = f'"{_nt_escape(str(row["object"]))}"'
            if row.get("language"):
                obj += f"@{row['language']}"
            elif row.get("datatype"):
                obj += f"^^<{row['datatype']}>"
        graph = str(row.get("graph", "") or "")
        graph_type = str(row.get("graph_type", "") or ("iri" if graph else ""))
        tail_text = ""
        if graph:
            tail_text = f" <{graph}>" if graph_type == "iri" else f" {graph}"
        lines.append(f"{subject} {predicate} {obj}{tail_text} .")
    if not lines:
        raise ConversionFailed("no N-Quads statements to write")
    return "\n".join(lines) + "\n"


class NquadsConverter(Converter):
    name = "nquads-convert"
    sources = frozenset({"nquads", "ntriples", "json", "csv", "tsv"})
    targets = frozenset({"nquads", "ntriples", "json", "csv", "tsv"})
    cost = 3
    note = "Convert RDF N-Quads statements to/from N-Triples, JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("nquads", "ntriples", "json", "csv", "tsv")
        for target in ("nquads", "ntriples", "json", "csv", "tsv")
        if source != target and (source == "nquads" or target == "nquads")
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "nquads":
            rows = _parse_nquads(_ser_read(source))
        elif src == "ntriples":
            rows = _parse_ntriples(_ser_read(source))
            for row in rows:
                row["graph"] = ""
                row["graph_type"] = ""
        elif src == "json":
            try:
                rows = _nquads_rows(json.loads(_ser_read(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _nquads_rows(
                _ser_rows_from_delimited(_ser_read(source), "\t" if src == "tsv" else ",")
            )
        if dst == "nquads":
            _ser_write(target, _write_nquads(rows))
        elif dst == "ntriples":
            _ser_write(target, _write_ntriples(rows))
        elif dst == "json":
            _ser_write(target, json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        else:
            _ser_write(target, _ser_delimited(rows, "\t" if dst == "tsv" else ","))


# -- Turtle (RDF) --------------------------------------------------------

_RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
_XSD = "http://www.w3.org/2001/XMLSchema#"

_TURTLE_TOKEN = re.compile(
    r"(?P<ws>\s+)"
    r"|(?P<comment>\#[^\n]*)"
    r"|(?P<iri><(?:[^<>\\]|\\.)*>)"
    r"|(?P<long_double>\x22\x22\x22(?:\\.|(?!\x22\x22\x22).)*\x22\x22\x22)"
    r"|(?P<long_single>\x27\x27\x27(?:\\.|(?!\x27\x27\x27).)*\x27\x27\x27)"
    r'|(?P<string>"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\')'
    r"|(?P<directive>@(?:prefix|base)\b)"
    r"|(?P<lang>@[A-Za-z]+(?:-[A-Za-z0-9]+)*)"
    r"|(?P<datatype>\^\^)"
    r"|(?P<number>[+-]?(?:\d+\.\d+|\.\d+|\d+)(?:[eE][+-]?\d+)?)"
    r"|(?P<bnode>_:[A-Za-z0-9_.-]+)"
    r"|(?P<pname>(?:[A-Za-z][A-Za-z0-9_-]*)?:[A-Za-z0-9_%:-]*(?:\.[A-Za-z0-9_%:-]+)*)"
    r"|(?P<word>[A-Za-z][A-Za-z0-9_-]*)"
    r"|(?P<punct>[.;,\[\]\(\)])",
    re.DOTALL,
)


def _turtle_tokens(text: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    position = 0
    while position < len(text):
        match = _TURTLE_TOKEN.match(text, position)
        if not match:
            raise ConversionFailed(
                f"invalid Turtle syntax near: {text[position:position + 40]!r}"
            )
        position = match.end()
        kind = match.lastgroup or ""
        if kind in {"ws", "comment"}:
            continue
        tokens.append((kind, match.group()))
    return tokens


def _turtle_unescape(text: str) -> str:
    def replace(match: re.Match[str]) -> str:
        token = match.group(1)
        mapping = {
            "t": "\t", "b": "\b", "n": "\n", "r": "\r", "f": "\f",
            '"': '"', "'": "'", "\\": "\\",
        }
        if token in mapping:
            return mapping[token]
        if token.startswith("u") and len(token) == 5:
            return chr(int(token[1:], 16))
        if token.startswith("U") and len(token) == 9:
            return chr(int(token[1:], 16))
        raise ConversionFailed(f"invalid Turtle escape: \\{token}")

    return re.sub(r"\\(u[0-9A-Fa-f]{4}|U[0-9A-Fa-f]{8}|.)", replace, text)


class _TurtleParser:
    def __init__(self, text: str) -> None:
        self.tokens = _turtle_tokens(text)
        self.index = 0
        self.prefixes: dict[str, str] = {}
        self.base = ""
        self.bnode_counter = 0
        self.triples: list[dict[str, object]] = []

    def peek(self) -> tuple[str, str]:
        if self.index < len(self.tokens):
            return self.tokens[self.index]
        return "", ""

    def take(self) -> tuple[str, str]:
        token = self.peek()
        self.index += 1
        return token

    def expect_punct(self, value: str) -> None:
        kind, token = self.take()
        if kind != "punct" or token != value:
            raise ConversionFailed(f"expected Turtle '{value}', got {token!r}")

    def _resolve_iri(self, iri: str) -> str:
        if iri.startswith("#") and self.base:
            return self.base + iri
        if re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", iri):
            return iri
        if self.base:
            return self.base + iri
        return iri

    def _expand_pname(self, token: str) -> str:
        prefix, _, local = token.partition(":")
        if prefix not in self.prefixes:
            raise ConversionFailed(f"unknown Turtle prefix: {prefix!r}")
        return self.prefixes[prefix] + _turtle_unescape(local)

    def _new_bnode(self) -> str:
        self.bnode_counter += 1
        return f"_:b{self.bnode_counter}"

    def _parse_prefix_directive(self) -> None:
        _kind, _value = self.take()
        kind, token = self.take()
        if kind != "pname" or not token.endswith(":"):
            raise ConversionFailed(f"invalid Turtle prefix declaration: {token!r}")
        prefix = token[:-1]
        kind, iri_token = self.take()
        if kind != "iri":
            raise ConversionFailed("Turtle prefix declaration requires an IRI")
        self.prefixes[prefix] = self._resolve_iri(_turtle_unescape(iri_token[1:-1]))
        if self.peek() == ("punct", "."):
            self.take()

    def _parse_base_directive(self) -> None:
        _kind, _value = self.take()
        kind, iri_token = self.take()
        if kind != "iri":
            raise ConversionFailed("Turtle base declaration requires an IRI")
        self.base = self._resolve_iri(_turtle_unescape(iri_token[1:-1]))
        if self.peek() == ("punct", "."):
            self.take()

    def _parse_term(self, allow_literal: bool) -> dict[str, str]:
        kind, value = self.take()
        if kind == "iri":
            return {
                "kind": "iri",
                "value": self._resolve_iri(_turtle_unescape(value[1:-1])),
                "language": "",
                "datatype": "",
            }
        if kind == "pname":
            return {
                "kind": "iri", "value": self._expand_pname(value),
                "language": "", "datatype": "",
            }
        if kind == "bnode":
            return {
                "kind": "bnode", "value": value, "language": "", "datatype": "",
            }
        if kind == "word" and value == "a":
            return {
                "kind": "iri", "value": _RDF_TYPE, "language": "", "datatype": "",
            }
        if kind == "punct" and value == "[":
            name = self._new_bnode()
            node = {"kind": "bnode", "value": name, "language": "", "datatype": ""}
            if self.peek() == ("punct", "]"):
                self.take()
                return node
            self._parse_predicate_object_list(node, end="]")
            self.expect_punct("]")
            return node
        if kind in {"string", "long_double", "long_single"}:
            if not allow_literal:
                raise ConversionFailed("Turtle literal is not allowed here")
            raw = value[1:-1] if kind == "string" else value[3:-3]
            literal = _turtle_unescape(raw)
            language = ""
            datatype = ""
            if self.peek()[0] == "lang":
                _kind, tag = self.take()
                language = tag[1:]
            elif self.peek() == ("datatype", "^^"):
                self.take()
                dkind, dvalue = self.take()
                if dkind == "iri":
                    datatype = self._resolve_iri(_turtle_unescape(dvalue[1:-1]))
                elif dkind == "pname":
                    datatype = self._expand_pname(dvalue)
                else:
                    raise ConversionFailed("invalid Turtle datatype")
            return {
                "kind": "literal", "value": literal,
                "language": language, "datatype": datatype,
            }
        if kind == "number":
            if not allow_literal:
                raise ConversionFailed("Turtle literal is not allowed here")
            if "e" in value.lower():
                datatype = _XSD + "double"
            elif "." in value:
                datatype = _XSD + "decimal"
            else:
                datatype = _XSD + "integer"
            return {
                "kind": "literal", "value": value,
                "language": "", "datatype": datatype,
            }
        if kind == "word" and value in {"true", "false"}:
            if not allow_literal:
                raise ConversionFailed("Turtle literal is not allowed here")
            return {
                "kind": "literal", "value": value,
                "language": "", "datatype": _XSD + "boolean",
            }
        raise ConversionFailed(f"unexpected Turtle token: {value!r}")

    def _parse_predicate_object_list(self, subject: dict[str, str], end: str) -> None:
        while True:
            kind, value = self.peek()
            if not kind:
                raise ConversionFailed("unterminated Turtle statement")
            if kind == "punct" and value == end:
                return
            predicate = self._parse_term(allow_literal=False)
            if predicate["kind"] != "iri":
                raise ConversionFailed("Turtle predicate must be an IRI")
            while True:
                obj = self._parse_term(allow_literal=True)
                self.triples.append(_ntriples_row(subject, predicate, obj))
                if len(self.triples) > 200_000:
                    raise ConversionFailed("Turtle statement limit exceeded")
                if self.peek() == ("punct", ","):
                    self.take()
                    continue
                break
            kind, value = self.peek()
            if kind == "punct" and value == ";":
                self.take()
                if self.peek() == ("punct", end) or self.peek()[1] in {".", "]"}:
                    return
                continue
            if kind == "punct" and value == end:
                return
            if kind == "punct" and value == ".":
                return
            if not kind:
                raise ConversionFailed("unterminated Turtle statement")
            raise ConversionFailed(f"unexpected Turtle token after object: {value!r}")

    def parse(self) -> list[dict[str, object]]:
        while self.index < len(self.tokens):
            kind, value = self.peek()
            if kind == "directive" or (
                kind == "word" and value.lower() in {"prefix", "base"}
            ):
                keyword = value.lower().lstrip("@")
                if keyword == "prefix":
                    self._parse_prefix_directive()
                else:
                    self._parse_base_directive()
                continue
            subject = self._parse_term(allow_literal=False)
            if subject["kind"] not in {"iri", "bnode"}:
                raise ConversionFailed("Turtle subject must be an IRI or blank node")
            self._parse_predicate_object_list(subject, end=".")
            self.expect_punct(".")
        if not self.triples:
            raise ConversionFailed("no Turtle statements found")
        return self.triples


def _parse_turtle(text: str) -> list[dict[str, object]]:
    return _TurtleParser(text).parse()


class TurtleConverter(Converter):
    name = "turtle-convert"
    sources = frozenset({"turtle", "ntriples", "json", "csv", "tsv"})
    targets = frozenset({"turtle", "ntriples", "json", "csv", "tsv"})
    cost = 3
    note = "Convert RDF Turtle graphs to/from N-Triples, JSON, CSV and TSV"
    pairs = frozenset(
        (source, target)
        for source in ("turtle", "ntriples", "json", "csv", "tsv")
        for target in ("turtle", "ntriples", "json", "csv", "tsv")
        if source != target and (source == "turtle" or target == "turtle")
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "turtle":
            rows = _parse_turtle(_ser_read(source))
        elif src == "ntriples":
            rows = _parse_ntriples(_ser_read(source))
        elif src == "json":
            try:
                rows = _ntriples_rows(json.loads(_ser_read(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            rows = _ntriples_rows(
                _ser_rows_from_delimited(_ser_read(source), "\t" if src == "tsv" else ",")
            )
        if dst == "turtle":
            # N-Triples is a subset of Turtle, so the canonical writer is valid.
            _ser_write(target, _write_ntriples(rows))
        elif dst == "ntriples":
            _ser_write(target, _write_ntriples(rows))
        elif dst == "json":
            _ser_write(target, json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        else:
            _ser_write(target, _ser_delimited(rows, "\t" if dst == "tsv" else ","))


# -- KDL (KDL Document Language) -----------------------------------------

_KDL_NUMBER = re.compile(
    r"^[+-]?(?:0x[0-9A-Fa-f_]+|0o[0-7_]+|0b[01_]+|"
    r"(?:\d[\d_]*(?:\.\d[\d_]*)?|\.\d[\d_]*)(?:[eE][+-]?\d[\d_]*)?)$"
)
_KDL_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
_KDL_RESERVED = frozenset({"true", "false", "null", "inf", "nan"})
_KDL_BARE_STOP = frozenset(" \t\r\n{}();=,[]\"")


class _KdlParser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.pos = 0
        self.length = len(text)

    def error(self, message: str) -> None:
        raise ConversionFailed(f"KDL parse error at offset {self.pos}: {message}")

    def _starts_comment(self, pos: int) -> bool:
        return self.text.startswith("//", pos) or self.text.startswith("/*", pos)

    def skip_space(self, newlines: bool = True) -> None:
        while self.pos < self.length:
            char = self.text[self.pos]
            if char in " \t\r":
                self.pos += 1
                continue
            if char == "\n":
                if not newlines:
                    return
                self.pos += 1
                continue
            if self.text.startswith("//", self.pos):
                end = self.text.find("\n", self.pos + 2)
                if end < 0:
                    self.pos = self.length
                    return
                self.pos = end
                if not newlines:
                    return
                continue
            if self.text.startswith("/*", self.pos):
                depth = 1
                self.pos += 2
                while self.pos < self.length and depth:
                    if self.text.startswith("/*", self.pos):
                        depth += 1
                        self.pos += 2
                    elif self.text.startswith("*/", self.pos):
                        depth -= 1
                        self.pos += 2
                    else:
                        self.pos += 1
                if depth:
                    self.error("unterminated block comment")
                continue
            return

    def parse_string(self) -> str:
        if self.text.startswith('"""', self.pos):
            self.pos += 3
            if self.pos < self.length and self.text[self.pos] == "\n":
                self.pos += 1
            end = self.text.find('"""', self.pos)
            if end < 0:
                self.error("unterminated multiline string")
            raw = self.text[self.pos:end]
            self.pos = end + 3
            return self._unescape(raw)
        if self.text[self.pos] != '"':
            self.error("expected string")
        self.pos += 1
        out: list[str] = []
        while self.pos < self.length:
            char = self.text[self.pos]
            if char == '"':
                self.pos += 1
                return "".join(out)
            if char == "\\":
                self.pos += 1
                out.append(self._escape_char())
                continue
            if char == "\n":
                self.error("newline in single-line string")
            out.append(char)
            self.pos += 1
        self.error("unterminated string")

    def _unescape(self, raw: str) -> str:
        out: list[str] = []
        index = 0
        while index < len(raw):
            char = raw[index]
            if char != "\\":
                out.append(char)
                index += 1
                continue
            index += 1
            if index >= len(raw):
                self.error("unterminated string escape")
            escape = raw[index]
            if escape == "u":
                if index + 1 < len(raw) and raw[index + 1] == "{":
                    end = raw.find("}", index + 2)
                    if end < 0:
                        self.error("unterminated unicode escape")
                    digits = raw[index + 2:end]
                    try:
                        out.append(chr(int(digits, 16)))
                    except ValueError as exc:
                        raise ConversionFailed(f"invalid unicode escape: {digits!r}") from exc
                    index = end + 1
                    continue
                digits = raw[index + 1:index + 5]
                try:
                    out.append(chr(int(digits, 16)))
                except ValueError as exc:
                    raise ConversionFailed(f"invalid unicode escape: {digits!r}") from exc
                index += 5
                continue
            mapping = {
                "n": "\n", "r": "\r", "t": "\t", "\\": "\\", '"': '"',
                "/": "/", "b": "\b", "f": "\f", "s": " ",
            }
            if escape not in mapping:
                self.error(f"unknown string escape: \\{escape}")
            out.append(mapping[escape])
            index += 1
        return "".join(out)

    def _escape_char(self) -> str:
        if self.pos >= self.length:
            self.error("unterminated string escape")
        escape = self.text[self.pos]
        if escape == "u":
            if self.pos + 1 < self.length and self.text[self.pos + 1] == "{":
                end = self.text.find("}", self.pos + 2)
                if end < 0:
                    self.error("unterminated unicode escape")
                digits = self.text[self.pos + 2:end]
                self.pos = end + 1
            else:
                digits = self.text[self.pos + 1:self.pos + 5]
                self.pos += 5
            try:
                return chr(int(digits, 16))
            except ValueError as exc:
                raise ConversionFailed(f"invalid unicode escape: {digits!r}") from exc
        mapping = {
            "n": "\n", "r": "\r", "t": "\t", "\\": "\\", '"': '"',
            "/": "/", "b": "\b", "f": "\f", "s": " ",
        }
        if escape not in mapping:
            self.error(f"unknown string escape: \\{escape}")
        self.pos += 1
        return mapping[escape]

    def parse_raw_string(self) -> str:
        self.pos += 1  # consume 'r'
        hashes = 0
        while self.pos < self.length and self.text[self.pos] == "#":
            hashes += 1
            self.pos += 1
        if self.pos >= self.length or self.text[self.pos] != '"':
            self.error("invalid raw string")
        if self.text.startswith('"""', self.pos):
            self.pos += 3
            if self.pos < self.length and self.text[self.pos] == "\n":
                self.pos += 1
            closing = '"""' + "#" * hashes
            end = self.text.find(closing, self.pos)
            if end < 0:
                self.error("unterminated raw multiline string")
            value = self.text[self.pos:end]
            self.pos = end + len(closing)
            return value
        self.pos += 1
        closing = '"' + "#" * hashes
        end = self.text.find(closing, self.pos)
        if end < 0:
            self.error("unterminated raw string")
        value = self.text[self.pos:end]
        self.pos = end + len(closing)
        return value

    def _is_raw_string(self) -> bool:
        if self.pos >= self.length or self.text[self.pos] != "r":
            return False
        index = self.pos + 1
        while index < self.length and self.text[index] == "#":
            index += 1
        return index < self.length and self.text[index] == '"'

    def parse_bare(self) -> str:
        start = self.pos
        while self.pos < self.length:
            char = self.text[self.pos]
            if char in _KDL_BARE_STOP:
                break
            if self._starts_comment(self.pos) or self.text.startswith("/-", self.pos):
                break
            self.pos += 1
        if self.pos == start:
            self.error("expected value")
        return self.text[start:self.pos]

    def parse_scalar(self) -> Any:
        if self.pos >= self.length:
            self.error("expected value")
        char = self.text[self.pos]
        if char == '"':
            return self.parse_string()
        if self._is_raw_string():
            return self.parse_raw_string()
        token = self.parse_bare()
        lowered = token.lower()
        if token == "#true" or lowered == "true":
            return True
        if token == "#false" or lowered == "false":
            return False
        if token == "#null" or lowered == "null":
            return None
        if token in {"#inf", "inf", "+inf"}:
            return float("inf")
        if token in {"-inf"}:
            return float("-inf")
        if token in {"#nan", "nan", "+nan", "-nan"}:
            return float("nan")
        if _KDL_NUMBER.match(token):
            cleaned = token.replace("_", "")
            sign = 1
            body = cleaned
            if body.startswith(("+", "-")):
                if body[0] == "-":
                    sign = -1
                body = body[1:]
            try:
                if body.startswith(("0x", "0X")):
                    return sign * int(body, 16)
                if body.startswith(("0o", "0O")):
                    return sign * int(body, 8)
                if body.startswith(("0b", "0B")):
                    return sign * int(body, 2)
                if "." in body or "e" in body.lower():
                    return sign * float(body)
                return sign * int(body)
            except ValueError as exc:
                raise ConversionFailed(f"invalid KDL number: {token!r}") from exc
        return token

    def parse_type_annotation(self) -> str | None:
        if self.pos >= self.length or self.text[self.pos] != "(":
            return None
        self.pos += 1
        self.skip_space(False)
        if self.pos < self.length and self.text[self.pos] == '"':
            name = self.parse_string()
        else:
            start = self.pos
            while self.pos < self.length and self.text[self.pos] not in " \t\r\n)":
                self.pos += 1
            name = self.text[start:self.pos]
        self.skip_space(False)
        if self.pos >= self.length or self.text[self.pos] != ")":
            self.error("unterminated type annotation")
        self.pos += 1
        return name

    def parse_value(self) -> Any:
        self.skip_space(False)
        self.parse_type_annotation()
        self.skip_space(False)
        return self.parse_scalar()

    def parse_key(self) -> str | None:
        self.skip_space(False)
        if self.pos >= self.length:
            return None
        if self.text[self.pos] == '"':
            return self.parse_string()
        if self._is_raw_string():
            return self.parse_raw_string()
        start = self.pos
        while self.pos < self.length:
            char = self.text[self.pos]
            if char in _KDL_BARE_STOP:
                break
            if self._starts_comment(self.pos) or self.text.startswith("/-", self.pos):
                break
            self.pos += 1
        if self.pos == start:
            return None
        return self.text[start:self.pos]

    def try_parse_property(self, node: dict[str, Any], discard: bool = False) -> bool:
        saved = self.pos
        key = self.parse_key()
        if key is None:
            self.pos = saved
            return False
        self.skip_space(False)
        if self.pos >= self.length or self.text[self.pos] != "=":
            self.pos = saved
            return False
        self.pos += 1
        value = self.parse_value()
        if not discard:
            node["properties"][key] = value
        return True

    def parse_children(self) -> list[dict[str, Any]]:
        self.skip_space(False)
        if self.pos >= self.length or self.text[self.pos] != "{":
            self.error("expected '{'")
        self.pos += 1
        children = self.parse_nodes(inside=True)
        self.skip_space(True)
        if self.pos >= self.length or self.text[self.pos] != "}":
            self.error("expected '}'")
        self.pos += 1
        return children

    def parse_node(self) -> dict[str, Any]:
        self.skip_space(False)
        annotation = self.parse_type_annotation()
        self.skip_space(False)
        name = self.parse_key()
        if name is None:
            self.error("expected node name")
        node: dict[str, Any] = {"name": name, "args": [], "properties": {}, "children": []}
        if annotation:
            node["type"] = annotation
        while True:
            self.skip_space(False)
            if self.pos >= self.length:
                break
            char = self.text[self.pos]
            if char in "\n;}":
                break
            if char == ";":
                break
            if self._starts_comment(self.pos):
                self.skip_space(False)
                continue
            if self.text.startswith("/-", self.pos):
                self.pos += 2
                self.skip_space(False)
                if self.pos < self.length and self.text[self.pos] == "{":
                    self.parse_children()
                elif not self.try_parse_property(node, discard=True):
                    self.parse_value()
                continue
            if char == "{":
                node["children"] = self.parse_children()
                break
            if self.try_parse_property(node):
                continue
            node["args"].append(self.parse_value())
        return node

    def parse_nodes(self, inside: bool = False) -> list[dict[str, Any]]:
        nodes: list[dict[str, Any]] = []
        while True:
            self.skip_space(True)
            if self.pos >= self.length:
                if inside:
                    self.error("unterminated child block")
                break
            char = self.text[self.pos]
            if char == "}":
                if not inside:
                    self.error("unexpected '}'")
                break
            if char == ";":
                self.pos += 1
                continue
            if self.text.startswith("/-", self.pos):
                self.pos += 2
                self.skip_space(True)
                if self.pos < self.length and self.text[self.pos] not in ";}":
                    self.parse_node()
                continue
            nodes.append(self.parse_node())
        return nodes

    def parse(self) -> dict[str, Any]:
        nodes = self.parse_nodes()
        if not nodes:
            raise ConversionFailed("KDL document contains no nodes")
        return {"nodes": nodes}


def _parse_kdl(text: str) -> dict[str, Any]:
    return _KdlParser(text).parse()


def _kdl_scalar(value: Any, label: str) -> Any:
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    raise ConversionFailed(f"KDL {label} must be a string, number, boolean or null")


def _kdl_nodes(value: Any, depth: int = 0) -> list[dict[str, Any]]:
    if depth > _MAX_DEPTH:
        raise ConversionFailed("KDL node nesting limit exceeded")
    if not isinstance(value, list):
        raise ConversionFailed("KDL 'nodes' must be a list")
    result: list[dict[str, Any]] = []
    for raw in value:
        if not isinstance(raw, dict):
            raise ConversionFailed("KDL node must be an object")
        name = raw.get("name")
        if not isinstance(name, str) or not name:
            raise ConversionFailed("KDL node requires a non-empty 'name'")
        args = raw.get("args", [])
        if not isinstance(args, list):
            raise ConversionFailed("KDL node 'args' must be a list")
        properties = raw.get("properties", {})
        if not isinstance(properties, dict):
            raise ConversionFailed("KDL node 'properties' must be an object")
        children = raw.get("children", [])
        node: dict[str, Any] = {
            "name": name,
            "args": [_kdl_scalar(item, "argument") for item in args],
            "properties": {
                str(key): _kdl_scalar(item, "property value")
                for key, item in properties.items()
            },
            "children": _kdl_nodes(children, depth + 1) if children else [],
        }
        if isinstance(raw.get("type"), str) and raw["type"]:
            node["type"] = raw["type"]
        result.append(node)
    return result


def _kdl_document(value: Any) -> dict[str, Any]:
    if isinstance(value, dict) and "nodes" in value:
        return {"nodes": _kdl_nodes(value["nodes"])}
    if isinstance(value, list):
        return {"nodes": _kdl_nodes(value)}
    raise ConversionFailed("KDL JSON must be an object with a 'nodes' list or a list of nodes")


def _kdl_ident(value: str) -> str:
    if _KDL_IDENT.match(value) and value not in _KDL_RESERVED:
        return value
    return json.dumps(value, ensure_ascii=False)


def _kdl_value(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value):
            return "nan"
        if math.isinf(value):
            return "inf" if value > 0 else "-inf"
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    raise ConversionFailed(f"unsupported KDL value: {type(value).__name__}")


def _kdl_node_lines(node: dict[str, Any], indent: int) -> list[str]:
    prefix = " " * indent
    parts = [_kdl_ident(str(node.get("name", "")))]
    if node.get("type"):
        parts[0] = f"({_kdl_ident(str(node['type']))})" + parts[0]
    parts += [_kdl_value(item) for item in node.get("args", [])]
    for key, value in node.get("properties", {}).items():
        parts.append(f"{_kdl_ident(str(key))}={_kdl_value(value)}")
    children = node.get("children", [])
    if children:
        lines = [prefix + " ".join(parts) + " {"]
        for child in children:
            lines.extend(_kdl_node_lines(child, indent + 4))
        lines.append(prefix + "}")
        return lines
    return [prefix + " ".join(parts)]


def _write_kdl(document: dict[str, Any]) -> str:
    nodes = document.get("nodes", [])
    if not isinstance(nodes, list) or not nodes:
        raise ConversionFailed("no KDL nodes to write")
    lines: list[str] = []
    for node in nodes:
        if not isinstance(node, dict):
            raise ConversionFailed("KDL node must be an object")
        lines.extend(_kdl_node_lines(node, 0))
    return "\n".join(lines) + "\n"


class KdlConverter(Converter):
    name = "kdl-convert"
    sources = frozenset({"kdl", "json"})
    targets = frozenset({"kdl", "json"})
    cost = 3
    note = "Convert KDL documents (nodes, arguments, properties and child blocks) to/from JSON"
    pairs = frozenset({("kdl", "json"), ("json", "kdl")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "kdl":
            document = _parse_kdl(_ser_read(source))
        elif src == "json":
            try:
                document = _kdl_document(json.loads(_ser_read(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            _ser_write(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")
        elif dst == "kdl":
            _ser_write(target, _write_kdl(document))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- RON ------------------------------------------------------------------

_RON_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_RON_NUMBER = re.compile(r"[-+]?(?:0[xX][0-9a-fA-F_]+|0[oO][0-7_]+|0[bB][01_]+|(?:\d[\d_]*)?(?:\.\d[\d_]*)?(?:[eE][-+]?\d+)?)")


class _RonParser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.pos = 0

    def error(self, message: str) -> ConversionFailed:
        return ConversionFailed(f"invalid RON at offset {self.pos}: {message}")

    def skip(self) -> None:
        while self.pos < len(self.text):
            if self.text[self.pos].isspace():
                self.pos += 1
            elif self.text.startswith("//", self.pos):
                end = self.text.find("\n", self.pos)
                self.pos = len(self.text) if end < 0 else end + 1
            elif self.text.startswith("/*", self.pos):
                end = self.text.find("*/", self.pos + 2)
                if end < 0:
                    raise self.error("unterminated block comment")
                self.pos = end + 2
            elif self.text.startswith("/-", self.pos):
                self.pos += 2
                self.skip()
                if self.pos < len(self.text):
                    self.value()
            else:
                break

    def literal(self, token: str) -> bool:
        self.skip()
        if self.text.startswith(token, self.pos):
            self.pos += len(token)
            return True
        return False

    def expect(self, token: str) -> None:
        if not self.literal(token):
            raise self.error(f"expected {token!r}")

    def string(self) -> str:
        if self.text.startswith("r#", self.pos):
            marks = 0
            index = self.pos + 1
            while index < len(self.text) and self.text[index] == "#":
                marks += 1
                index += 1
            if index >= len(self.text) or self.text[index] != '"':
                raise self.error("invalid raw string")
            terminator = '"' + "#" * marks
            end = self.text.find(terminator, index + 1)
            if end < 0:
                raise self.error("unterminated raw string")
            self.pos = end + len(terminator)
            return self.text[index + 1:end]
        self.expect('"')
        result: list[str] = []
        while self.pos < len(self.text):
            char = self.text[self.pos]
            self.pos += 1
            if char == '"':
                return "".join(result)
            if char != "\\":
                result.append(char)
                continue
            if self.pos >= len(self.text):
                break
            escaped = self.text[self.pos]
            self.pos += 1
            mapping = {
                "n": "\n", "r": "\r", "t": "\t", "0": "\0",
                "\\": "\\", '"': '"', "'": "'",
            }
            if escaped == "u" and self.pos < len(self.text) and self.text[self.pos] == "{":
                end = self.text.find("}", self.pos + 1)
                if end < 0:
                    raise self.error("unterminated unicode escape")
                try:
                    result.append(chr(int(self.text[self.pos + 1:end], 16)))
                except ValueError as exc:
                    raise self.error("invalid unicode escape") from exc
                self.pos = end + 1
                continue
            result.append(mapping.get(escaped, escaped))
        raise self.error("unterminated string")

    def value(self) -> object:
        self.skip()
        if self.pos >= len(self.text):
            raise self.error("unexpected end of input")
        char = self.text[self.pos]
        if char == '"' or self.text.startswith("r#", self.pos):
            return self.string()
        if char == "(":
            self.pos += 1
            self.skip()
            if self.literal(")"):
                return {}
            is_map = False
            saved = self.pos
            try:
                if self.text[self.pos] in {'"', "r"}:
                    self.string()
                else:
                    match = _RON_IDENT.match(self.text, self.pos)
                    if match:
                        self.pos = match.end()
                self.skip()
                is_map = self.text.startswith(":", self.pos)
            except ConversionFailed:
                is_map = False
            self.pos = saved
            return self.mapping_body(")") if is_map else self.sequence(")")
        if char == "[":
            self.pos += 1
            return self.sequence("]")
        if char == "{":
            self.pos += 1
            return self.mapping_body("}")
        if char == "'":
            self.pos += 1
            result = self.string() if self.text.startswith('"', self.pos) else self.text[self.pos]
            if not self.literal("'"):
                raise self.error("unterminated character literal")
            return result
        match = _RON_IDENT.match(self.text, self.pos)
        if match:
            token = match.group(0)
            self.pos = match.end()
            if token == "true":
                return True
            if token == "false":
                return False
            if token in {"None", "none"}:
                return None
            if token == "Some":
                self.expect("(")
                values = self.sequence(")")
                return values[0] if values else None
            self.skip()
            if self.text.startswith("(", self.pos):
                self.pos += 1
                fields = self.mapping_body(")")
                return {"$ron_struct": token, "fields": fields}
            return token
        number = _RON_NUMBER.match(self.text, self.pos)
        if number and number.group(0) not in {"", "-", "+", "."}:
            self.pos = number.end()
            raw = number.group(0).replace("_", "")
            try:
                if re.fullmatch(r"[-+]?0[xX][0-9a-fA-F]+", raw):
                    return int(raw, 16)
                if re.fullmatch(r"[-+]?0[oO][0-7]+", raw):
                    return int(raw, 8)
                if re.fullmatch(r"[-+]?0[bB][01]+", raw):
                    return int(raw, 2)
                if any(symbol in raw for symbol in ".eE"):
                    return float(raw)
                return int(raw)
            except ValueError as exc:
                raise self.error("invalid number") from exc
        raise self.error(f"unexpected token {char!r}")

    def sequence(self, closing: str) -> list[object]:
        values: list[object] = []
        self.skip()
        if self.literal(closing):
            return values
        while True:
            values.append(self.value())
            self.skip()
            if self.literal(","):
                self.skip()
                if self.literal(closing):
                    break
                continue
            self.expect(closing)
            break
        return values

    def mapping_body(self, closing: str) -> dict[str, object]:
        result: dict[str, object] = {}
        self.skip()
        if self.literal(closing):
            return result
        while True:
            self.skip()
            key = self.string() if self.text[self.pos] in {'"', "r"} else None
            if key is None:
                match = _RON_IDENT.match(self.text, self.pos)
                if not match:
                    raise self.error("expected map key")
                key = match.group(0)
                self.pos = match.end()
            self.expect(":")
            result[key] = self.value()
            self.skip()
            if self.literal(","):
                self.skip()
                if self.literal(closing):
                    break
                continue
            self.expect(closing)
            break
        return result


def _parse_ron(text: str) -> object:
    parser = _RonParser(text)
    value = parser.value()
    parser.skip()
    if parser.pos != len(parser.text):
        raise parser.error("trailing content")
    return value


def _ron_quote(value: object) -> str:
    text = str(value)
    return (
        '"'
        + text.replace("\\", "\\\\").replace('"', '\\"')
        .replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
        + '"'
    )


def _ron_value(value: object) -> str:
    if isinstance(value, dict):
        if "$ron_struct" in value:
            name = str(value["$ron_struct"])
            fields = value.get("fields")
            if not isinstance(fields, dict):
                raise ConversionFailed("RON struct has no fields object")
            return name + "(" + ", ".join(
                f"{_ron_quote(key)}: {_ron_value(item)}" for key, item in fields.items()
            ) + ")"
        return "(" + ", ".join(
            f"{_ron_quote(key)}: {_ron_value(item)}" for key, item in value.items()
        ) + ")"
    if isinstance(value, list):
        return "[" + ", ".join(_ron_value(item) for item in value) + "]"
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "None"
    if isinstance(value, str):
        return _ron_quote(value)
    if isinstance(value, (int, float)):
        return str(value)
    raise ConversionFailed(f"cannot encode {type(value).__name__} as RON")


class RonConverter(Converter):
    name = "ron-convert"
    sources = frozenset({"ron", "json"})
    targets = frozenset({"ron", "json"})
    cost = 3
    note = "Convert RON (Rusty Object Notation) maps, lists and structs to/from JSON"
    pairs = frozenset({("ron", "json"), ("json", "ron")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "ron":
            document = _parse_ron(_ser_read(source))
        elif src == "json":
            try:
                document = json.loads(_ser_read(source))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            _ser_write(target, json.dumps(document, ensure_ascii=False, indent=2) + "\n")
        elif dst == "ron":
            _ser_write(target, _ron_value(document) + "\n")
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- PHP serialize --------------------------------------------------------

class _PhpParser:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0

    def fail(self, message: str) -> None:
        raise ConversionFailed(f"PHP serialize parse error at byte {self.pos}: {message}")

    def expect(self, char: bytes) -> None:
        if self.data[self.pos : self.pos + 1] != char:
            self.fail(f"expected {char.decode('ascii')!r}")
        self.pos += 1

    def token(self) -> bytes:
        end = self.data.find(b";", self.pos)
        if end < 0:
            self.fail("unterminated token")
        value = self.data[self.pos : end]
        self.pos = end + 1
        return value

    def length(self) -> int:
        self.expect(b":")
        end = self.pos
        while end < len(self.data) and self.data[end : end + 1].isdigit():
            end += 1
        if end == self.pos or self.data[end : end + 1] != b":":
            self.fail("invalid length delimiter")
        size = int(self.data[self.pos : end])
        if size < 0 or size > len(self.data):
            self.fail("length out of range")
        self.pos = end + 1
        return size

    def quoted(self) -> bytes:
        size = self.length()
        self.expect(b'"')
        value = self.data[self.pos : self.pos + size]
        if len(value) != size:
            self.fail("truncated string")
        self.pos += size
        self.expect(b'"')
        self.expect(b";")
        return value

    def parse(self, depth: int = 0) -> Any:
        if depth > _MAX_DEPTH:
            self.fail("maximum nesting depth exceeded")
        if self.pos >= len(self.data):
            self.fail("unexpected end of input")
        tag = self.data[self.pos : self.pos + 1]
        self.pos += 1
        if tag == b"N":
            self.expect(b";")
            return None
        if tag == b"b":
            self.expect(b":")
            token = self.token()
            if token not in {b"0", b"1"}:
                self.fail("invalid boolean")
            return token == b"1"
        if tag == b"i":
            self.expect(b":")
            try:
                return int(self.token())
            except ValueError as exc:
                self.fail("invalid integer")
                raise AssertionError from exc
        if tag == b"d":
            self.expect(b":")
            try:
                value = float(self.token())
            except ValueError as exc:
                self.fail("invalid float")
                raise AssertionError from exc
            return value if math.isfinite(value) else 0.0
        if tag == b"s":
            return self.quoted().decode("utf-8", errors="replace")
        if tag == b"a":
            count = self.length()
            self.expect(b"{")
            pairs = [(self.parse(depth + 1), self.parse(depth + 1)) for _ in range(count)]
            self.expect(b"}")
            if all(isinstance(key, int) and index == key for index, (key, _) in enumerate(pairs)):
                return [value for _, value in pairs]
            return {str(key): value for key, value in pairs}
        if tag == b"O":
            name = self.quoted().decode("utf-8", errors="replace")
            count = self.length()
            self.expect(b"{")
            pairs = [(self.parse(depth + 1), self.parse(depth + 1)) for _ in range(count)]
            self.expect(b"}")
            return {"__php_class__": name, "properties": {str(key): value for key, value in pairs}}
        self.fail(f"unsupported type tag {tag!r}")


def _php_value(value: Any) -> str:
    if value is None:
        return "N;"
    if isinstance(value, bool):
        return f"b:{int(value)};"
    if isinstance(value, int):
        return f"i:{value};"
    if isinstance(value, float):
        return f"d:{value if math.isfinite(value) else 0.0};"
    if isinstance(value, str):
        raw = value.encode("utf-8")
        return f's:{len(raw)}:"{value}";'
    if isinstance(value, (list, tuple)):
        return f"a:{len(value)}:{{" + "".join(_php_value(item) for item in value) + "}"
    if isinstance(value, dict):
        if "__php_class__" in value:
            name = str(value["__php_class__"])
            props = value.get("properties", {})
            if not isinstance(props, dict):
                props = {}
            return f'O:{len(name.encode("utf-8"))}:"{name}":{len(props)}:{{' + "".join(
                _php_value(str(key)) + _php_value(item) for key, item in props.items()
            ) + "}"
        return f"a:{len(value)}:{{" + "".join(
            _php_value(str(key)) + _php_value(item) for key, item in value.items()
        ) + "}"
    return f's:{len(str(value).encode("utf-8"))}:"{value}";'


class PhpserializeConverter(Converter):
    name = "phpserialize-convert"
    sources = frozenset({"phpserialize", "json"})
    targets = frozenset({"phpserialize", "json", "yaml", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert PHP serialized values to/from JSON, YAML, CSV, TSV, Markdown and text"
    pairs = frozenset(
        {("phpserialize", target) for target in ("json", "yaml", "csv", "tsv", "md", "txt")}
        | {("json", "phpserialize")}
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "phpserialize":
            value = _PhpParser(source.read_bytes()).parse()
        elif src == "json":
            value = _report.read_json(source, "PHP serialize JSON")
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "phpserialize":
            target.write_bytes(_php_value(value).encode("utf-8"))
        elif dst == "yaml":
            from .text import obj_to_yaml
            _ser_write(target, obj_to_yaml(value))
        else:
            _report.write_report(target, value, dst, title="PHP serialized data")


# -- Netstrings -----------------------------------------------------------

def _parse_netstring(data: bytes) -> list[str]:
    items: list[str] = []
    pos = 0
    while pos < len(data):
        colon = data.find(b":", pos)
        if colon < 0 or colon == pos:
            raise ConversionFailed("invalid netstring: missing length prefix")
        try:
            size = int(data[pos:colon])
        except ValueError as exc:
            raise ConversionFailed("invalid netstring: non-numeric length") from exc
        if size < 0:
            raise ConversionFailed("invalid netstring: negative length")
        start = colon + 1
        end = start + size
        if end >= len(data) or data[end : end + 1] != b",":
            raise ConversionFailed("invalid netstring: missing trailing comma")
        items.append(data[start:end].decode("utf-8", errors="replace"))
        pos = end + 1
    if not items:
        raise ConversionFailed("empty netstring payload")
    return items


def _write_netstring(document: object) -> bytes:
    if isinstance(document, dict):
        values = document.get("strings")
        if not isinstance(values, list):
            rows = document.get("rows", [])
            values = [row.get("value", "") for row in rows if isinstance(row, dict)]
    elif isinstance(document, list):
        values = document
    else:
        values = [document]
    chunks: list[bytes] = []
    for value in values:
        raw = _report.stringify(value).encode("utf-8")
        chunks.append(str(len(raw)).encode("ascii") + b":" + raw + b",")
    return b"".join(chunks)


class NetstringConverter(Converter):
    name = "netstring-convert"
    sources = frozenset({"netstring", "json"})
    targets = frozenset({"netstring", "json", "yaml", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert DJB netstrings to/from JSON, YAML, CSV, TSV, Markdown and text"
    pairs = frozenset(
        {("netstring", target) for target in ("json", "yaml", "csv", "tsv", "md", "txt")}
        | {("json", "netstring")}
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "netstring":
            strings = _parse_netstring(source.read_bytes())
            document: object = {
                "format": "netstring",
                "strings": strings,
                "rows": [{"index": index, "value": item} for index, item in enumerate(strings)],
            }
        elif src == "json":
            document = _report.read_json(source, "netstring JSON")
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "netstring":
            target.write_bytes(_write_netstring(document))
        elif dst == "yaml":
            from .text import obj_to_yaml
            _ser_write(target, obj_to_yaml(document))
        else:
            _report.write_report(target, document, dst, keys=("rows", "strings"), title="Netstrings")


# -- SQL INSERT dumps -----------------------------------------------------

_SQL_INSERT = re.compile(
    r"INSERT\s+INTO\s+([`\"\w.]+)\s*\(([^)]*)\)\s*VALUES\s*(.*?);",
    re.IGNORECASE | re.DOTALL,
)


def _split_sql_tuples(text: str) -> list[str]:
    tuples: list[str] = []
    current: list[str] = []
    depth = 0
    quote = False
    index = 0
    while index < len(text):
        char = text[index]
        if quote:
            current.append(char)
            if char == "'":
                if index + 1 < len(text) and text[index + 1] == "'":
                    current.append("'")
                    index += 2
                    continue
                quote = False
            index += 1
            continue
        if char == "'":
            quote = True
            current.append(char)
            index += 1
            continue
        if char == "(":
            depth += 1
            if depth == 1:
                current = []
                index += 1
                continue
        elif char == ")":
            depth -= 1
            if depth == 0:
                tuples.append("".join(current))
                current = []
                index += 1
                continue
        if depth >= 1:
            current.append(char)
        index += 1
    if quote or depth != 0:
        raise ConversionFailed("invalid SQL dump: unbalanced tuple or string")
    return tuples


def _split_sql_fields(text: str) -> list[str]:
    parts: list[str] = []
    current: list[str] = []
    quote = False
    index = 0
    while index < len(text):
        char = text[index]
        if quote:
            current.append(char)
            if char == "'":
                if index + 1 < len(text) and text[index + 1] == "'":
                    current.append("'")
                    index += 2
                    continue
                quote = False
            index += 1
            continue
        if char == "'":
            quote = True
            current.append(char)
            index += 1
            continue
        if char == ",":
            parts.append("".join(current).strip())
            current = []
            index += 1
            continue
        current.append(char)
        index += 1
    parts.append("".join(current).strip())
    return parts


def _sql_value(token: str) -> Any:
    token = token.strip()
    if token.upper() == "NULL":
        return None
    if token.upper() in {"TRUE", "FALSE"}:
        return token.upper() == "TRUE"
    if len(token) >= 2 and token[0] == "'" and token[-1] == "'":
        return token[1:-1].replace("''", "'")
    if re.fullmatch(r"[-+]?\d+", token):
        return int(token)
    if re.fullmatch(r"[-+]?(?:\d+\.\d*|\.\d+)(?:[eE][-+]?\d+)?", token):
        return float(token)
    return token


def _parse_sqldump(text: str) -> dict[str, object]:
    cleaned = re.sub(r"(?m)^\s*--.*$", "", text)
    cleaned = re.sub(r"/\*.*?\*/", "", cleaned, flags=re.DOTALL)
    tables: list[dict[str, object]] = []
    rows: list[dict[str, object]] = []
    for match in _SQL_INSERT.finditer(cleaned):
        table = match.group(1).strip('`"')
        columns = [item.strip().strip('`"') for item in match.group(2).split(",") if item.strip()]
        if not columns:
            raise ConversionFailed("invalid SQL INSERT: empty column list")
        tuples = _split_sql_tuples(match.group(3))
        if not tuples:
            raise ConversionFailed("invalid SQL INSERT: no value tuples")
        table_rows: list[dict[str, object]] = []
        for raw_tuple in tuples:
            values = [_sql_value(item) for item in _split_sql_fields(raw_tuple)]
            if len(values) != len(columns):
                raise ConversionFailed("invalid SQL INSERT: column/value count mismatch")
            row = dict(zip(columns, values))
            table_rows.append(row)
            rows.append({"table": table, **row})
        tables.append({"table": table, "columns": columns, "rows": table_rows})
    if not tables:
        raise ConversionFailed("no INSERT INTO statements found")
    return {"format": "sqldump", "tables": tables, "rows": rows}


def _sql_literal(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


def _write_sqldump(document: object) -> str:
    tables: list[dict[str, Any]] = []
    if isinstance(document, dict) and isinstance(document.get("tables"), list):
        tables = [item for item in document["tables"] if isinstance(item, dict)]
    elif isinstance(document, dict) and isinstance(document.get("rows"), list):
        grouped: dict[str, list[dict[str, Any]]] = {}
        for row in document["rows"]:
            if isinstance(row, dict):
                grouped.setdefault(str(row.get("table", "data")), []).append(row)
        for name, rows in grouped.items():
            tables.append({"table": name, "rows": rows})
    elif isinstance(document, list):
        tables = [{"table": "data", "rows": [row for row in document if isinstance(row, dict)]}]
    lines: list[str] = []
    for table in tables:
        name = re.sub(r"[^\w.]", "_", str(table.get("table", "data"))) or "data"
        rows = table.get("rows", [])
        if not isinstance(rows, list):
            continue
        columns = table.get("columns")
        if not isinstance(columns, list) or not columns:
            columns = []
            for row in rows:
                if isinstance(row, dict):
                    for key in row:
                        if key != "table" and key not in columns:
                            columns.append(key)
        if not columns:
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            values = ", ".join(_sql_literal(row.get(column)) for column in columns)
            lines.append(f"INSERT INTO {name} ({', '.join(str(column) for column in columns)}) VALUES ({values});")
    return "\n".join(lines) + ("\n" if lines else "")


class SqldumpConverter(Converter):
    name = "sqldump-convert"
    sources = frozenset({"sqldump", "json"})
    targets = frozenset({"sqldump", "json", "yaml", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Convert SQL INSERT dumps to/from JSON, YAML, CSV, TSV, Markdown and text"
    pairs = frozenset(
        {("sqldump", target) for target in ("json", "yaml", "csv", "tsv", "md", "txt")}
        | {("json", "sqldump")}
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "sqldump":
            document = _parse_sqldump(_report.read_text(source))
        elif src == "json":
            document = _report.read_json(source, "SQL dump JSON")
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "sqldump":
            target.write_bytes(_write_sqldump(document).encode("utf-8"))
        elif dst == "yaml":
            from .text import obj_to_yaml
            _ser_write(target, obj_to_yaml(document))
        else:
            _report.write_report(target, document, dst, keys=("rows",), title="SQL INSERT dump")


for _converter in (
    EdnConverter(), GmlConverter(), NtriplesConverter(), NquadsConverter(), TurtleConverter(),
    KdlConverter(),
    RonConverter(),
    PhpserializeConverter(), NetstringConverter(), SqldumpConverter(),
):
    register(_converter)


# -- Apple .strings localization tables --------------------------------------

_STRINGS_REPORTS = frozenset({"json", "csv", "tsv", "md", "txt"})

_STRINGS_ESCAPES = {
    "\\n": "\n", "\\t": "\t", "\\r": "\r", '\\"': '"',
    "\\\\": "\\", "\\'": "'",
}


def _strings_unescape(value: str) -> str:
    output: list[str] = []
    index = 0
    while index < len(value):
        if value[index] == "\\" and index + 1 < len(value):
            pair = value[index:index + 2]
            if pair in _STRINGS_ESCAPES:
                output.append(_STRINGS_ESCAPES[pair])
                index += 2
                continue
            if value[index + 1] in "01234567":
                octal = value[index + 1:index + 4]
                try:
                    output.append(chr(int(octal, 8)))
                    index += 4
                    continue
                except ValueError:
                    pass
        output.append(value[index])
        index += 1
    return "".join(output)


def _parse_strings(text: str) -> dict[str, Any]:
    entries: list[dict[str, str]] = []
    for match in re.finditer(
        r'"((?:[^"\\]|\\.)*)"\s*=\s*"((?:[^"\\]|\\.)*)"\s*;', text
    ):
        entries.append({
            "key": _strings_unescape(match.group(1)),
            "value": _strings_unescape(match.group(2)),
        })
    return {"format": "strings", "count": len(entries), "entries": entries}


class StringsConverter(Converter):
    name = "strings-convert"
    sources = frozenset({"strings"})
    targets = _STRINGS_REPORTS
    cost = 2
    note = (
        "Convert Apple .strings localization tables to JSON, CSV, TSV, "
        "Markdown or text, decoding quoted keys and escape sequences"
    )
    pairs = frozenset(("strings", target) for target in _STRINGS_REPORTS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_strings(_report.read_text(source))
        if not document["entries"]:
            raise ConversionFailed("no \"key\" = \"value\" entries found")
        _report.write_report(
            target, document, ctx.target_ext(target), keys=("entries",), title="Apple .strings"
        )


register(StringsConverter())
