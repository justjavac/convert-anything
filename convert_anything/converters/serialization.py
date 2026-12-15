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


for _converter in (CborConverter(), MsgpackConverter(), BsonConverter()):
    register(_converter)
