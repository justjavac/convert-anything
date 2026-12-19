"""Certificate and key container formats: PEM text and DER binary.

PEM wraps base64-encoded DER blocks between ``-----BEGIN <label>-----`` and
``-----END <label>-----`` markers; DER is the raw ASN.1 binary. PEM converts
to/from a JSON block list (label, optional headers and base64 DER), while
single-block PEM and DER convert directly in both directions. Standard library
only; malformed input raises ConversionFailed.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from pathlib import Path
from typing import Any

from ..errors import ConversionFailed
from .base import Converter, ConvertContext, register

_MAX_BLOCKS = 10_000
_PEM_BLOCK = re.compile(
    r"-----BEGIN ([A-Z0-9 ]+)-----[ \t]*\r?\n(.*?)\r?\n?-----END \1-----",
    re.DOTALL,
)
_LABEL = re.compile(r"^[A-Z0-9 ]+$")


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def _write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def _parse_pem(text: str) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    for match in _PEM_BLOCK.finditer(text):
        label = match.group(1).strip()
        if not _LABEL.fullmatch(label):
            raise ConversionFailed(f"invalid PEM label: {label!r}")
        headers: dict[str, str] = {}
        payload_lines: list[str] = []
        in_headers = True
        for raw_line in match.group(2).splitlines():
            line = raw_line.strip()
            if in_headers:
                if not line:
                    in_headers = False
                    continue
                if ":" in line:
                    key, _, value = line.partition(":")
                    headers[key.strip()] = value.strip()
                    continue
                in_headers = False
            if line:
                payload_lines.append(line)
        encoded = "".join(payload_lines)
        if not encoded:
            raise ConversionFailed(f"PEM block {label!r} has no base64 payload")
        try:
            der = base64.b64decode(encoded.encode("ascii"), validate=True)
        except (binascii.Error, ValueError, UnicodeEncodeError) as exc:
            raise ConversionFailed(f"invalid base64 in PEM block {label!r}") from exc
        blocks.append(
            {
                "label": label,
                "headers": headers,
                "der_base64": base64.b64encode(der).decode("ascii"),
            }
        )
        if len(blocks) > _MAX_BLOCKS:
            raise ConversionFailed("PEM block limit exceeded")
    if not blocks:
        raise ConversionFailed("no PEM blocks found")
    return blocks


def _blocks_from_json(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        if isinstance(value.get("blocks"), list):
            value = value["blocks"]
        elif "label" in value or "der_base64" in value:
            value = [value]
        else:
            raise ConversionFailed("PEM JSON needs a block object or a list of blocks")
    if not isinstance(value, list):
        raise ConversionFailed("PEM JSON must be a list of blocks")
    blocks: list[dict[str, Any]] = []
    for item in value:
        if not isinstance(item, dict):
            raise ConversionFailed("PEM block must be an object")
        label = str(item.get("label", "")).strip()
        if not _LABEL.fullmatch(label):
            raise ConversionFailed(f"invalid PEM label: {label!r}")
        raw_headers = item.get("headers", {})
        if not isinstance(raw_headers, dict):
            raise ConversionFailed("PEM headers must be an object")
        headers = {str(key): "" if val is None else str(val) for key, val in raw_headers.items()}
        der_base64 = item.get("der_base64", "")
        if not isinstance(der_base64, str):
            raise ConversionFailed("PEM der_base64 must be a base64 string")
        try:
            der = base64.b64decode(der_base64.encode("ascii"), validate=True)
        except (binascii.Error, ValueError, UnicodeEncodeError) as exc:
            raise ConversionFailed("invalid PEM der_base64 payload") from exc
        if not der:
            raise ConversionFailed(f"PEM block {label!r} has no DER payload")
        blocks.append(
            {
                "label": label,
                "headers": headers,
                "der_base64": base64.b64encode(der).decode("ascii"),
            }
        )
        if len(blocks) > _MAX_BLOCKS:
            raise ConversionFailed("PEM block limit exceeded")
    if not blocks:
        raise ConversionFailed("no PEM blocks to write")
    return blocks


def _format_pem_block(block: dict[str, Any]) -> str:
    label = str(block["label"])
    der = base64.b64decode(str(block["der_base64"]).encode("ascii"), validate=True)
    encoded = base64.b64encode(der).decode("ascii")
    lines = [f"-----BEGIN {label}-----"]
    headers = block.get("headers", {})
    if isinstance(headers, dict) and headers:
        for key, value in headers.items():
            lines.append(f"{key}: {value}")
        lines.append("")
    lines.extend(encoded[i:i + 64] for i in range(0, len(encoded), 64))
    lines.append(f"-----END {label}-----")
    return "\n".join(lines)


def _write_pem(blocks: list[dict[str, Any]]) -> str:
    return "\n".join(_format_pem_block(block) for block in blocks) + "\n"


class PemConverter(Converter):
    name = "pem-convert"
    sources = frozenset({"pem", "json"})
    targets = frozenset({"pem", "json"})
    cost = 3
    note = "Convert PEM certificate/key blocks to/from JSON (labels, headers, DER base64)"
    pairs = frozenset({("pem", "json"), ("json", "pem")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "pem":
            blocks = _parse_pem(_read_text(source))
        elif src == "json":
            try:
                blocks = _blocks_from_json(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            _write_text(target, json.dumps(blocks, ensure_ascii=False, indent=2) + "\n")
        elif dst == "pem":
            _write_text(target, _write_pem(blocks))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


class DerConverter(Converter):
    name = "der-convert"
    sources = frozenset({"der", "pem"})
    targets = frozenset({"der", "pem"})
    cost = 3
    note = "Convert single-block PEM to raw DER and wrap DER bytes as PEM (-o label=...)"
    pairs = frozenset({("pem", "der"), ("der", "pem")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "pem" and dst == "der":
            blocks = _parse_pem(_read_text(source))
            if len(blocks) != 1:
                raise ConversionFailed(
                    "PEM to DER requires exactly one block; convert multi-block PEM to JSON first"
                )
            try:
                der = base64.b64decode(
                    str(blocks[0]["der_base64"]).encode("ascii"), validate=True
                )
            except (binascii.Error, ValueError, UnicodeEncodeError) as exc:  # pragma: no cover
                raise ConversionFailed("invalid DER payload in PEM block") from exc
            target.write_bytes(der)
            return
        if src == "der" and dst == "pem":
            der = source.read_bytes()
            if not der:
                raise ConversionFailed("DER input is empty")
            label = str(ctx.options.get("label", "CERTIFICATE")).strip().upper() or "CERTIFICATE"
            if not _LABEL.fullmatch(label):
                raise ConversionFailed(f"invalid PEM label: {label!r}")
            block = {
                "label": label,
                "headers": {},
                "der_base64": base64.b64encode(der).decode("ascii"),
            }
            _write_text(target, _write_pem([block]))
            return
        raise ConversionFailed(f"unsupported pair: {src} -> {dst}")


# -- JWT (JSON Web Token) ------------------------------------------------

def _b64url_decode(segment: str, label: str) -> bytes:
    padded = segment + "=" * (-len(segment) % 4)
    try:
        return base64.urlsafe_b64decode(padded.encode("ascii"))
    except (binascii.Error, ValueError, UnicodeEncodeError) as exc:
        raise ConversionFailed(f"invalid base64url in JWT {label}") from exc


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _parse_jwt(text: str) -> dict[str, Any]:
    compact = text.strip()
    if not compact:
        raise ConversionFailed("empty JWT token")
    parts = compact.split(".")
    if len(parts) == 5:
        raise ConversionFailed("encrypted JWT (JWE) is not supported")
    if len(parts) != 3:
        raise ConversionFailed("JWT must have three dot-separated segments")
    header_segment, payload_segment, signature_segment = parts
    if not header_segment or not payload_segment:
        raise ConversionFailed("JWT header and payload segments must not be empty")
    for segment, label in (
        (header_segment, "header"),
        (payload_segment, "payload"),
        (signature_segment, "signature"),
    ):
        if not re.fullmatch(r"[A-Za-z0-9_-]*", segment):
            raise ConversionFailed(f"JWT {label} segment is not base64url")
    try:
        header = json.loads(_b64url_decode(header_segment, "header").decode("utf-8"))
        payload = json.loads(_b64url_decode(payload_segment, "payload").decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ConversionFailed("JWT header and payload must be UTF-8 JSON objects") from exc
    if not isinstance(header, dict) or not isinstance(payload, dict):
        raise ConversionFailed("JWT header and payload must be JSON objects")
    return {"header": header, "payload": payload, "signature": signature_segment}


def _jwt_document(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConversionFailed("JWT JSON must be an object")
    header = value.get("header")
    payload = value.get("payload")
    if not isinstance(header, dict) or not isinstance(payload, dict):
        raise ConversionFailed("JWT JSON needs header and payload objects")
    signature = value.get("signature", "")
    if signature is None:
        signature = ""
    if not isinstance(signature, str) or not re.fullmatch(r"[A-Za-z0-9_-]*", signature):
        raise ConversionFailed("JWT signature must be a base64url string")
    return {"header": header, "payload": payload, "signature": signature}


def _write_jwt(doc: dict[str, Any]) -> str:
    header_bytes = json.dumps(
        doc["header"], separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    payload_bytes = json.dumps(
        doc["payload"], separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    return (
        f"{_b64url_encode(header_bytes)}.{_b64url_encode(payload_bytes)}."
        f"{doc['signature']}\n"
    )


class JwtConverter(Converter):
    name = "jwt-convert"
    sources = frozenset({"jwt", "json"})
    targets = frozenset({"jwt", "json"})
    cost = 3
    note = "Decode JWT (JWS compact) tokens to/from JSON header, payload and signature"
    pairs = frozenset({("jwt", "json"), ("json", "jwt")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "jwt":
            doc = _parse_jwt(_read_text(source))
        elif src == "json":
            try:
                doc = _jwt_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            _write_text(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        elif dst == "jwt":
            _write_text(target, _write_jwt(doc))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


for _converter in (PemConverter(), DerConverter(), JwtConverter()):
    register(_converter)
