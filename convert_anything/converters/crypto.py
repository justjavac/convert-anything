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
from . import report as _report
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


# -- OpenSSH public keys and known_hosts ---------------------------------

_SSH_KEY_TYPES = {
    "ssh-rsa": "rsa",
    "ssh-dss": "dsa",
    "ssh-ed25519": "ed25519",
    "ecdsa-sha2-nistp256": "ecdsa",
    "ecdsa-sha2-nistp384": "ecdsa",
    "ecdsa-sha2-nistp521": "ecdsa",
    "sk-ssh-ed25519@openssh.com": "ed25519-sk",
    "sk-ecdsa-sha2-nistp256@openssh.com": "ecdsa-sk",
}
_SSH_TOKEN = re.compile(r"\S+")


def _ssh_string(data: bytes, offset: int) -> tuple[bytes, int]:
    if offset + 4 > len(data):
        raise ConversionFailed("truncated SSH key blob")
    length = int.from_bytes(data[offset:offset + 4], "big")
    offset += 4
    if offset + length > len(data):
        raise ConversionFailed("truncated SSH key blob")
    return data[offset:offset + length], offset + length


def _ssh_key_bits(key_type: str, blob: bytes) -> int:
    embedded, offset = _ssh_string(blob, 0)
    try:
        embedded_type = embedded.decode("ascii")
    except UnicodeDecodeError as exc:
        raise ConversionFailed("invalid SSH key blob type") from exc
    if embedded_type != key_type:
        raise ConversionFailed(
            f"SSH key blob type {embedded_type!r} does not match {key_type!r}"
        )
    if key_type in {"ssh-ed25519", "sk-ssh-ed25519@openssh.com"}:
        public, _ = _ssh_string(blob, offset)
        if len(public) != 32:
            raise ConversionFailed("invalid Ed25519 public key length")
        return 256
    if key_type == "ssh-rsa":
        _, offset = _ssh_string(blob, offset)
        modulus, _ = _ssh_string(blob, offset)
        return int.from_bytes(modulus, "big").bit_length()
    if key_type == "ssh-dss":
        prime, offset = _ssh_string(blob, offset)
        for _ in range(3):
            _, offset = _ssh_string(blob, offset)
        return int.from_bytes(prime, "big").bit_length()
    if key_type.startswith(("ecdsa-sha2-nistp", "sk-ecdsa-sha2-nistp")):
        curve, offset = _ssh_string(blob, offset)
        _, offset = _ssh_string(blob, offset)
        name = curve.decode("ascii", "replace")
        return {"nistp256": 256, "nistp384": 384, "nistp521": 521}.get(name, 0)
    return 0


def _ssh_decode_key(key_type: str, key_b64: str) -> int:
    try:
        blob = base64.b64decode(key_b64.encode("ascii"), validate=True)
    except (binascii.Error, ValueError, UnicodeEncodeError) as exc:
        raise ConversionFailed(f"invalid base64 in SSH public key: {exc}") from exc
    if not blob:
        raise ConversionFailed("SSH public key data is empty")
    return _ssh_key_bits(key_type, blob)


def _parse_sshpubkey(text: str) -> dict[str, Any]:
    keys: list[dict[str, Any]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        matches = list(_SSH_TOKEN.finditer(line))
        type_index = None
        for index, match in enumerate(matches):
            if match.group(0) in _SSH_KEY_TYPES:
                type_index = index
                break
        if type_index is None:
            raise ConversionFailed(f"unrecognized SSH public key line: {line!r}")
        if type_index + 1 >= len(matches):
            raise ConversionFailed("SSH public key line is missing key data")
        key_type = matches[type_index].group(0)
        options = line[:matches[type_index].start()].strip()
        key_b64 = matches[type_index + 1].group(0)
        comment = line[matches[type_index + 1].end():].strip()
        keys.append(
            {
                "type": key_type,
                "key": key_b64,
                "comment": comment,
                "options": options,
                "bits": _ssh_decode_key(key_type, key_b64),
            }
        )
        if len(keys) > _MAX_BLOCKS:
            raise ConversionFailed("SSH public key limit exceeded")
    if not keys:
        raise ConversionFailed("no SSH public keys found")
    return {"keys": keys}


def _sshpubkey_document(value: object) -> dict[str, Any]:
    if isinstance(value, dict) and isinstance(value.get("keys"), list):
        raw_keys = value["keys"]
    elif isinstance(value, list):
        raw_keys = value
    else:
        raise ConversionFailed("SSH public key JSON must be an object with keys or a list")
    if not raw_keys:
        raise ConversionFailed("no SSH public keys to write")
    keys: list[dict[str, Any]] = []
    for item in raw_keys:
        if not isinstance(item, dict):
            raise ConversionFailed("SSH public key must be an object")
        key_type = str(item.get("type", "")).strip()
        if key_type not in _SSH_KEY_TYPES:
            raise ConversionFailed(f"unsupported SSH key type: {key_type!r}")
        key_b64 = str(item.get("key", "")).strip()
        if not key_b64:
            raise ConversionFailed("SSH public key data is empty")
        keys.append(
            {
                "type": key_type,
                "key": key_b64,
                "comment": str(item.get("comment", "") or ""),
                "options": str(item.get("options", "") or ""),
                "bits": _ssh_decode_key(key_type, key_b64),
            }
        )
    return {"keys": keys}


def _write_sshpubkey(doc: dict[str, Any]) -> str:
    lines: list[str] = []
    for item in doc["keys"]:
        prefix = f"{item['options']} " if item["options"] else ""
        line = f"{prefix}{item['type']} {item['key']}"
        if item["comment"]:
            line += f" {item['comment']}"
        lines.append(line)
    if not lines:
        raise ConversionFailed("no SSH public keys to write")
    return "\n".join(lines) + "\n"


class SshpubkeyConverter(Converter):
    name = "sshpubkey-convert"
    sources = frozenset({"sshpubkey", "json"})
    targets = frozenset({"sshpubkey", "json"})
    cost = 3
    note = "Convert OpenSSH public keys (authorized_keys lines) to/from JSON"
    pairs = frozenset({("sshpubkey", "json"), ("json", "sshpubkey")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "sshpubkey":
            doc = _parse_sshpubkey(_read_text(source))
        elif src == "json":
            try:
                doc = _sshpubkey_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            _write_text(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        elif dst == "sshpubkey":
            _write_text(target, _write_sshpubkey(doc))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


def _parse_knownhosts(text: str) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        tokens = line.split()
        marker = ""
        if tokens and tokens[0] in {"@cert-authority", "@revoked"}:
            marker = tokens.pop(0)
        if len(tokens) < 3:
            raise ConversionFailed(f"invalid known_hosts line: {line!r}")
        hosts_token, key_type, key_b64 = tokens[0], tokens[1], tokens[2]
        comment = " ".join(tokens[3:])
        if key_type not in _SSH_KEY_TYPES:
            raise ConversionFailed(f"unsupported SSH key type in known_hosts: {key_type!r}")
        hosts = [host for host in hosts_token.split(",") if host]
        if not hosts:
            raise ConversionFailed("known_hosts entry has no host")
        entries.append(
            {
                "marker": marker,
                "hosts": hosts,
                "type": key_type,
                "key": key_b64,
                "comment": comment,
                "bits": _ssh_decode_key(key_type, key_b64),
            }
        )
        if len(entries) > _MAX_BLOCKS:
            raise ConversionFailed("known_hosts entry limit exceeded")
    if not entries:
        raise ConversionFailed("no known_hosts entries found")
    return {"entries": entries}


def _knownhosts_document(value: object) -> dict[str, Any]:
    if isinstance(value, dict) and isinstance(value.get("entries"), list):
        raw_entries = value["entries"]
    elif isinstance(value, list):
        raw_entries = value
    else:
        raise ConversionFailed("known_hosts JSON must be an object with entries or a list")
    if not raw_entries:
        raise ConversionFailed("no known_hosts entries to write")
    entries: list[dict[str, Any]] = []
    for item in raw_entries:
        if not isinstance(item, dict):
            raise ConversionFailed("known_hosts entry must be an object")
        raw_hosts = item.get("hosts", [])
        if isinstance(raw_hosts, str):
            raw_hosts = [host for host in raw_hosts.split(",") if host]
        if not isinstance(raw_hosts, list) or not raw_hosts:
            raise ConversionFailed("known_hosts entry requires at least one host")
        hosts = [str(host).strip() for host in raw_hosts]
        if any(not host or any(char in host for char in " \t\r\n,") for host in hosts):
            raise ConversionFailed("invalid known_hosts host name")
        marker = str(item.get("marker", "") or "").strip()
        if marker and marker not in {"@cert-authority", "@revoked"}:
            raise ConversionFailed(f"invalid known_hosts marker: {marker!r}")
        key_type = str(item.get("type", "")).strip()
        if key_type not in _SSH_KEY_TYPES:
            raise ConversionFailed(f"unsupported SSH key type: {key_type!r}")
        key_b64 = str(item.get("key", "")).strip()
        if not key_b64:
            raise ConversionFailed("known_hosts key data is empty")
        entries.append(
            {
                "marker": marker,
                "hosts": hosts,
                "type": key_type,
                "key": key_b64,
                "comment": str(item.get("comment", "") or ""),
                "bits": _ssh_decode_key(key_type, key_b64),
            }
        )
    return {"entries": entries}


def _write_knownhosts(doc: dict[str, Any]) -> str:
    lines: list[str] = []
    for item in doc["entries"]:
        prefix = f"{item['marker']} " if item["marker"] else ""
        line = f"{prefix}{','.join(item['hosts'])} {item['type']} {item['key']}"
        if item["comment"]:
            line += f" {item['comment']}"
        lines.append(line)
    if not lines:
        raise ConversionFailed("no known_hosts entries to write")
    return "\n".join(lines) + "\n"


class KnownhostsConverter(Converter):
    name = "knownhosts-convert"
    sources = frozenset({"knownhosts", "json"})
    targets = frozenset({"knownhosts", "json"})
    cost = 3
    note = "Convert OpenSSH known_hosts entries to/from JSON"
    pairs = frozenset({("knownhosts", "json"), ("json", "knownhosts")})

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        if src == "knownhosts":
            doc = _parse_knownhosts(_read_text(source))
        elif src == "json":
            try:
                doc = _knownhosts_document(json.loads(_read_text(source)))
            except json.JSONDecodeError as exc:
                raise ConversionFailed(f"invalid JSON: {exc}") from exc
        else:
            raise ConversionFailed(f"unsupported source format: {src}")
        if dst == "json":
            _write_text(target, json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
        elif dst == "knownhosts":
            _write_text(target, _write_knownhosts(doc))
        else:
            raise ConversionFailed(f"unsupported target format: {dst}")


# -- JSON Web Key (JWK) ----------------------------------------------------

_JWK_PUBLIC_FIELDS = ("kty", "use", "key_ops", "alg", "kid", "x5c", "x5t", "n", "e", "crv", "x", "y")


def _jwk_key(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConversionFailed("JWK must be a JSON object")
    if "kty" not in value:
        raise ConversionFailed("JWK is missing the required 'kty' field")
    return value


def _jwk_document(value: Any) -> dict[str, Any]:
    if isinstance(value, dict) and isinstance(value.get("keys"), list):
        keys = [_jwk_key(item) for item in value["keys"]]
        return {"keys": keys, "kind": "set"}
    return {"keys": [_jwk_key(value)], "kind": "single"}


def _jwk_summary(document: dict[str, Any], dst: str) -> str:
    keys = document.get("keys", [])
    assert isinstance(keys, list)
    if dst == "json":
        payload = {"keys": keys} if document.get("kind") == "set" else keys[0]
        return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    lines = [f"JWK {document.get('kind', 'single')}: {len(keys)} key(s)", ""]
    for index, key in enumerate(keys, 1):
        assert isinstance(key, dict)
        lines.append(f"## Key {index}")
        for field in _JWK_PUBLIC_FIELDS:
            if field in key:
                value = key[field]
                if isinstance(value, list):
                    value = ", ".join(str(item) for item in value)
                lines.append(f"{field}: {value}")
        lines.append("")
    if dst == "md":
        lines = ["# JSON Web Key", ""] + lines[2:]
    return "\n".join(lines).rstrip() + "\n"


class JwkConverter(Converter):
    name = "jwk-convert"
    sources = frozenset({"jwk", "json"})
    targets = frozenset({"jwk", "json", "txt", "md"})
    cost = 3
    note = "Inspect JSON Web Keys (single key or key set) as JSON, text or Markdown"
    pairs = frozenset(
        (source, target)
        for source in ("jwk", "json")
        for target in ("jwk", "json", "txt", "md")
        if source != target
    )

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        src, dst = ctx.source_ext(source), ctx.target_ext(target)
        try:
            value = json.loads(_read_text(source))
        except json.JSONDecodeError as exc:
            raise ConversionFailed(f"invalid JSON: {exc}") from exc
        document = _jwk_document(value)
        _write_text(target, _jwk_summary(document, dst))


def _decode_jwe_segment(segment: str) -> bytes:
    padded = segment + "=" * (-len(segment) % 4)
    try:
        return base64.urlsafe_b64decode(padded)
    except (ValueError, binascii.Error) as exc:
        raise ConversionFailed(f"invalid JWE base64url segment: {exc}") from exc


def _parse_jwe(text: str) -> dict[str, Any]:
    token = text.strip().splitlines()[0].strip() if text.strip() else ""
    parts = token.split(".")
    if len(parts) != 5 or not all(re.fullmatch(r"[A-Za-z0-9_-]*", part) for part in parts):
        raise ConversionFailed("invalid JWE compact token: expected 5 base64url parts")
    protected_raw = _decode_jwe_segment(parts[0])
    try:
        header = json.loads(protected_raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ConversionFailed(f"invalid JWE protected header: {exc}") from exc
    if not isinstance(header, dict) or "alg" not in header or "enc" not in header:
        raise ConversionFailed("JWE protected header requires alg and enc")
    segments = [
        ("protected", parts[0], protected_raw),
        ("encrypted_key", parts[1], _decode_jwe_segment(parts[1])),
        ("iv", parts[2], _decode_jwe_segment(parts[2])),
        ("ciphertext", parts[3], _decode_jwe_segment(parts[3])),
        ("tag", parts[4], _decode_jwe_segment(parts[4])),
    ]
    rows = [
        {
            "part": name,
            "bytes": len(raw),
            "value": json.dumps(header, ensure_ascii=False, sort_keys=True) if name == "protected" else segment,
        }
        for name, segment, raw in segments
    ]
    return {
        "format": "jwe",
        "alg": header.get("alg", ""),
        "enc": header.get("enc", ""),
        "protected": header,
        "rows": rows,
    }


class JweConverter(Converter):
    name = "jwe-convert"
    sources = frozenset({"jwe"})
    targets = frozenset({"json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Inspect compact JWE headers and segment sizes as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("jwe", target) for target in ("json", "csv", "tsv", "md", "txt"))

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_jwe(_read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), keys=("rows",), title="JSON Web Encryption")


for _converter in (
    PemConverter(), DerConverter(), JwtConverter(),
    SshpubkeyConverter(), KnownhostsConverter(), JwkConverter(), JweConverter(),
):
    register(_converter)
