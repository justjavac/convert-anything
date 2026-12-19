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
from .base import Converter, ConvertContext, register

_MAX_DEPTH = 100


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
            r"[-+]?(?:0[xX][0-9a-fA-F]+|(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)",
            self.text[self.pos:],
        )
        if not match:
            raise self._error("invalid number")
        token = match.group(0)
        self.pos += match.end()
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


for _converter in (
    CborConverter(), MsgpackConverter(), BsonConverter(),
    JsoncConverter(), PbtxtConverter(), SexpConverter(), BencodeConverter(),
):
    register(_converter)
