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


# -- PKCS#10 Certificate Signing Request -----------------------------------

_OID_NAMES = {
    "2.5.4.3": "CN", "2.5.4.6": "C", "2.5.4.7": "L", "2.5.4.8": "ST",
    "2.5.4.10": "O", "2.5.4.11": "OU", "1.2.840.113549.1.9.1": "emailAddress",
    "1.2.840.113549.1.1.1": "rsaEncryption",
    "1.2.840.113549.1.1.11": "sha256WithRSAEncryption",
    "1.2.840.113549.1.1.12": "sha384WithRSAEncryption",
    "1.2.840.113549.1.1.13": "sha512WithRSAEncryption",
    "1.2.840.10045.2.1": "ecPublicKey",
    "1.2.840.10045.4.3.2": "ecdsa-with-SHA256",
    "1.2.840.10045.4.3.3": "ecdsa-with-SHA384",
    "1.3.101.112": "Ed25519",
}


def _der_tlv(data: bytes, offset: int) -> tuple[int, bytes, int]:
    if offset + 2 > len(data):
        raise ConversionFailed("truncated DER TLV")
    tag = data[offset]
    length = data[offset + 1]
    offset += 2
    if length & 0x80:
        count = length & 0x7F
        if not count or offset + count > len(data):
            raise ConversionFailed("invalid DER length")
        length = int.from_bytes(data[offset : offset + count], "big")
        offset += count
    if offset + length > len(data):
        raise ConversionFailed("truncated DER value")
    return tag, data[offset : offset + length], offset + length


def _der_oid(raw: bytes) -> str:
    if not raw:
        return ""
    first = raw[0]
    parts = [str(first // 40), str(first % 40)]
    value = 0
    for byte in raw[1:]:
        value = (value << 7) | (byte & 0x7F)
        if not byte & 0x80:
            parts.append(str(value))
            value = 0
    return ".".join(parts)


def _parse_csr(text: str) -> dict[str, Any]:
    match = _PEM_BLOCK.search(text)
    if not match or "CERTIFICATE REQUEST" not in match.group(1).upper():
        raise ConversionFailed("expected a PEM PKCS#10 CERTIFICATE REQUEST block")
    try:
        der = base64.b64decode(re.sub(r"\s+", "", match.group(2)), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ConversionFailed(f"invalid CSR base64: {exc}") from exc
    try:
        tag, outer, end = _der_tlv(der, 0)
        if tag != 0x30 or end != len(der):
            raise ConversionFailed("CSR is not a single DER SEQUENCE")
        tag, cri, cri_end = _der_tlv(outer, 0)
        if tag != 0x30:
            raise ConversionFailed("missing CertificationRequestInfo")
        cursor = 0
        _, version_raw, cursor = _der_tlv(cri, cursor)
        version = int.from_bytes(version_raw, "big") if version_raw else 0
        tag, subject, cursor = _der_tlv(cri, cursor)
        if tag != 0x30:
            raise ConversionFailed("missing CSR subject")
        tag, spki, cursor = _der_tlv(cri, cursor)
        if tag != 0x30:
            raise ConversionFailed("missing subjectPublicKeyInfo")
        _, sig_alg, _ = _der_tlv(outer, cri_end)
    except (ConversionFailed, ValueError) as exc:
        raise ConversionFailed(f"invalid CSR DER structure: {exc}") from exc

    attributes: list[dict[str, Any]] = []
    pos = 0
    while pos < len(subject):
        _, rdn, pos = _der_tlv(subject, pos)
        inner = 0
        while inner < len(rdn):
            _, attr, inner = _der_tlv(rdn, inner)
            cursor = 0
            oid = ""
            value = ""
            while cursor < len(attr):
                item_tag, item_raw, cursor = _der_tlv(attr, cursor)
                if item_tag == 0x06 and not oid:
                    oid = _der_oid(item_raw)
                elif not value:
                    value = item_raw.decode("utf-8", errors="replace")
            name = _OID_NAMES.get(oid, oid)
            entry = {"oid": oid, "name": name, "value": value}
            attributes.append(entry)
    pub_alg_oid = ""
    pub_bits = 0
    try:
        _, alg_seq, spki_cursor = _der_tlv(spki, 0)
        acursor = 0
        while acursor < len(alg_seq):
            item_tag, item_raw, acursor = _der_tlv(alg_seq, acursor)
            if item_tag == 0x06:
                pub_alg_oid = _der_oid(item_raw)
                break
        _, bit_string, _ = _der_tlv(spki, spki_cursor)
        if bit_string:
            pub_bits = (len(bit_string) - 1) * 8 - bit_string[0]
    except (ConversionFailed, ValueError):
        pass
    sig_alg_oid = ""
    try:
        cursor = 0
        while cursor < len(sig_alg):
            item_tag, item_raw, cursor = _der_tlv(sig_alg, cursor)
            if item_tag == 0x06:
                sig_alg_oid = _der_oid(item_raw)
                break
    except (ConversionFailed, ValueError):
        pass
    rows = [{"kind": "subject", "name": item["name"], "value": item["value"], "oid": item["oid"]} for item in attributes]
    rows.extend([
        {"kind": "metadata", "name": "version", "value": str(version), "oid": ""},
        {"kind": "metadata", "name": "signatureAlgorithm", "value": _OID_NAMES.get(sig_alg_oid, sig_alg_oid), "oid": sig_alg_oid},
        {"kind": "metadata", "name": "publicKeyAlgorithm", "value": _OID_NAMES.get(pub_alg_oid, pub_alg_oid), "oid": pub_alg_oid},
        {"kind": "metadata", "name": "publicKeyBits", "value": str(pub_bits), "oid": ""},
    ])
    return {
        "format": "csr", "label": match.group(1), "version": version,
        "subject": attributes, "signatureAlgorithm": _OID_NAMES.get(sig_alg_oid, sig_alg_oid),
        "publicKeyAlgorithm": _OID_NAMES.get(pub_alg_oid, pub_alg_oid),
        "publicKeyBits": pub_bits, "rows": rows,
    }


class CsrConverter(Converter):
    name = "csr-convert"
    sources = frozenset({"csr"})
    targets = frozenset({"json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Inspect PKCS#10 PEM certificate signing requests (subject, algorithms, key size) as JSON, CSV, TSV, Markdown or text (input only)"
    pairs = frozenset(("csr", target) for target in ("json", "csv", "tsv", "md", "txt"))

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_csr(_read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), title="PKCS#10 CSR")


# -- OpenPGP ASCII armor ---------------------------------------------------

_PGP_ARMOR = re.compile(
    r"-----BEGIN PGP ([A-Z0-9 ]+)-----[ \t]*\r?\n(.*?)-----END PGP \1-----",
    re.DOTALL,
)
_PGP_TAGS = {
    1: "Public-Key Encrypted Session Key", 2: "Signature", 3: "Symmetric-Key Encrypted Session Key",
    4: "One-Pass Signature", 5: "Secret-Key", 6: "Public-Key", 7: "Secret-Subkey",
    8: "Compressed Data", 9: "Symmetric-Encrypted Data", 11: "Literal Data",
    13: "User ID", 14: "Public-Subkey", 17: "User Attribute", 18: "Sym Encrypted Integrity Protected Data",
    19: "Modification Detection Code", 20: "Marker", 21: "Padding",
}


def _parse_pgp(text: str) -> dict[str, Any]:
    match = _PGP_ARMOR.search(text)
    if not match:
        raise ConversionFailed("expected an ASCII-armored OpenPGP block")
    kind = match.group(1).strip()
    lines = match.group(2).splitlines()
    headers: dict[str, str] = {}
    body_lines: list[str] = []
    in_body = False
    for line in lines:
        stripped = line.strip()
        if not in_body:
            if not stripped:
                in_body = True
            elif ":" in stripped:
                key, value = stripped.split(":", 1)
                headers[key.strip()] = value.strip()
        elif stripped.startswith("=") and len(stripped) == 5:
            break
        elif stripped:
            body_lines.append(stripped)
    try:
        raw = base64.b64decode("".join(body_lines), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ConversionFailed(f"invalid OpenPGP armor base64: {exc}") from exc
    packets: list[dict[str, Any]] = []
    offset = 0
    while offset < len(raw):
        first = raw[offset]
        offset += 1
        if first & 0x80:
            if first & 0x40:
                tag = first & 0x3F
                length_byte = raw[offset] if offset < len(raw) else 0
                offset += 1
                if length_byte < 192:
                    length = length_byte
                elif length_byte < 224:
                    if offset + 1 > len(raw):
                        break
                    length = ((length_byte - 192) << 8) + raw[offset] + 192
                    offset += 1
                elif length_byte == 255:
                    if offset + 4 > len(raw):
                        break
                    length = int.from_bytes(raw[offset : offset + 4], "big")
                    offset += 4
                else:
                    length = 1 << (length_byte & 0x1F)
            else:
                tag = (first >> 2) & 0x0F
                length_type = first & 0x03
                size = 1 << length_type
                if offset + size > len(raw):
                    break
                length = int.from_bytes(raw[offset : offset + size], "big")
                offset += size
        else:
            raise ConversionFailed("invalid OpenPGP packet header")
        end = min(len(raw), offset + length)
        packets.append({
            "index": len(packets) + 1, "tag": tag,
            "name": _PGP_TAGS.get(tag, f"Private/Experimental {tag}"), "bytes": end - offset,
        })
        offset = end
    rows = [{"kind": "armor", "name": key, "value": value} for key, value in headers.items()]
    rows += [{"kind": "packet", "name": item["name"], "value": f"tag={item['tag']} bytes={item['bytes']}"} for item in packets]
    return {"format": "pgp", "kind": kind, "headers": headers, "packets": packets, "rows": rows}


class PgpConverter(Converter):
    name = "pgp-convert"
    sources = frozenset({"pgp"})
    targets = frozenset({"json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = "Inspect ASCII-armored OpenPGP headers and packet tags as JSON, CSV, TSV, Markdown or text (input only; no decryption)"
    pairs = frozenset(("pgp", target) for target in ("json", "csv", "tsv", "md", "txt"))

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_pgp(_read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), title="OpenPGP Armor")


for _converter in (
    PemConverter(), DerConverter(), JwtConverter(),
    SshpubkeyConverter(), KnownhostsConverter(), JwkConverter(), JweConverter(),
    CsrConverter(), PgpConverter(),
):
    register(_converter)


_CRYPTO_REPORTS = frozenset({"json", "csv", "tsv", "md", "txt"})
_PKCS7_CONTENT_TYPES = {
    "1.2.840.113549.1.7.1": "data",
    "1.2.840.113549.1.7.2": "signedData",
    "1.2.840.113549.1.7.3": "envelopedData",
    "1.2.840.113549.1.7.4": "signedAndEnvelopedData",
    "1.2.840.113549.1.7.5": "digestedData",
    "1.2.840.113549.1.7.6": "encryptedData",
}


def _der_oids(data: bytes, depth: int = 0, max_depth: int = 6) -> list[str]:
    """Collect object identifiers from a DER tree without evaluating crypto."""
    found: list[str] = []
    offset = 0
    while offset + 2 <= len(data) and depth < max_depth:
        try:
            tag, value, next_offset = _der_tlv(data, offset)
        except ConversionFailed:
            break
        if tag == 0x06:
            found.append(_der_oid(value))
        elif tag & 0x20:
            found.extend(_der_oids(value, depth + 1, max_depth))
        offset = next_offset
    return found


def _parse_pkcs7(text: str) -> dict[str, Any]:
    match = _PEM_BLOCK.search(text)
    if not match or not re.search(r"PKCS7|CMS", match.group(1).upper()):
        raise ConversionFailed("expected a PEM PKCS7 or CMS block")
    der = base64.b64decode(re.sub(r"\s+", "", match.group(2)), validate=True)
    oids = _der_oids(der)
    content_types = [
        _PKCS7_CONTENT_TYPES[oid] for oid in oids if oid in _PKCS7_CONTENT_TYPES
    ]
    return {
        "label": match.group(1),
        "der_bytes": len(der),
        "content_type": content_types[0] if content_types else "unknown",
        "oids": oids[:100],
    }


class Pkcs7Converter(Converter):
    name = "pkcs7-convert"
    sources = frozenset({"pkcs7"})
    targets = _CRYPTO_REPORTS
    cost = 3
    note = "Inspect PKCS#7/CMS PEM containers, content types and OIDs as reports (input only, no verification)"
    pairs = frozenset(("pkcs7", target) for target in _CRYPTO_REPORTS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_pkcs7(_read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), keys=("oids",), title="PKCS#7 / CMS Container")


def _parse_crl(text: str) -> dict[str, Any]:
    match = _PEM_BLOCK.search(text)
    if not match or "CRL" not in match.group(1).upper():
        raise ConversionFailed("expected a PEM X509 CRL block")
    der = base64.b64decode(re.sub(r"\s+", "", match.group(2)), validate=True)
    oids = _der_oids(der)
    revoked: list[dict[str, Any]] = []
    try:
        tag, body, _ = _der_tlv(der, 0)
        if tag == 0x30:
            offset = 0
            parts: list[bytes] = []
            while offset + 2 <= len(body):
                _, value, end = _der_tlv(body, offset)
                parts.append(value)
                offset = end
            if len(parts) >= 3:
                _, tbs, _ = _der_tlv(parts[0], 0)
                tbs_offset = 0
                tbs_parts: list[bytes] = []
                while tbs_offset + 2 <= len(tbs):
                    _, tbs_value, tbs_end = _der_tlv(tbs, tbs_offset)
                    tbs_parts.append(tbs_value)
                    tbs_offset = tbs_end
                if len(tbs_parts) >= 5:
                    # version(optional), signature, issuer, thisUpdate, nextUpdate, revokedCertificates
                    for candidate in tbs_parts[3:]:
                        rev_tag, rev_body, _ = _der_tlv(candidate, 0)
                        if rev_tag == 0x30:
                            pos = 0
                            while pos + 2 <= len(rev_body):
                                entry_tag, entry_body, entry_end = _der_tlv(rev_body, pos)
                                if entry_tag == 0x30:
                                    fields = []
                                    fpos = 0
                                    while fpos + 2 <= len(entry_body):
                                        _, field, fend = _der_tlv(entry_body, fpos)
                                        fields.append(field)
                                        fpos = fend
                                    if len(fields) >= 2:
                                        revoked.append({
                                            "user_certificate": fields[0].hex(),
                                            "revocation_date": fields[1].decode("ascii", errors="replace"),
                                        })
                                pos = entry_end
    except ConversionFailed:
        pass
    return {
        "label": match.group(1),
        "der_bytes": len(der),
        "signature_algorithms": [oid for oid in oids if oid.startswith("1.2.840.113549.1.1.")][:10],
        "oids": oids[:100],
        "revoked_count": len(revoked),
        "revoked": revoked,
    }


class CrlConverter(Converter):
    name = "crl-convert"
    sources = frozenset({"crl"})
    targets = _CRYPTO_REPORTS
    cost = 3
    note = "Inspect PEM X.509 certificate revocation lists and revoked serials (input only)"
    pairs = frozenset(("crl", target) for target in _CRYPTO_REPORTS)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_crl(_read_text(source))
        _report.write_report(target, document, ctx.target_ext(target), keys=("revoked",), title="X.509 CRL")


register(Pkcs7Converter())
register(CrlConverter())


# -- PKCS#12 personal information exchange ------------------------------------

_P12_OIDS = {
    "1.2.840.113549.1.12.10.1": "pkcs12-pfxData",
    "1.2.840.113549.1.7.1": "data",
    "1.2.840.113549.1.7.6": "encryptedData",
    "1.2.840.113549.1.5.3": "pbeWithSHAAnd3-KeyTripleDES-CBC",
    "1.2.840.113549.1.5.13": "pbES2",
    "1.2.840.113549.1.12.1.1": "pbeWithSHAAnd128BitRC4",
    "1.2.840.113549.1.12.1.2": "pbeWithSHAAnd40BitRC4",
    "1.2.840.113549.1.12.1.3": "pbeWithSHAAnd3-KeyTripleDES-CBC",
    "1.2.840.113549.1.12.1.4": "pbeWithSHAAnd40BitRC2-CBC",
    "1.2.840.113549.1.12.1.5": "pbeWithSHAAnd128BitRC2-CBC",
    "1.2.840.113549.1.9.20": "friendlyName",
    "1.2.840.113549.1.9.21": "localKeyId",
    "2.16.840.1.101.3.4.1.2": "aes-256-CBC",
    "2.16.840.1.101.3.4.1.42": "pbkdf2",
}


def _p12_decode_oid(raw: bytes) -> str:
    if not raw:
        return ""
    first = raw[0]
    arcs = [first // 40, first % 40]
    value = 0
    for byte in raw[1:]:
        value = (value << 7) | (byte & 0x7F)
        if not byte & 0x80:
            arcs.append(value)
            value = 0
    return ".".join(str(arc) for arc in arcs)


def _parse_p12(data: bytes) -> dict[str, Any]:
    if not data.startswith(b"\x30"):
        raise ConversionFailed("not a DER-encoded PKCS#12 archive")
    oids: list[dict[str, str]] = []
    limit = min(len(data), 65_536)
    pos = 0
    while pos + 2 <= limit:
        if data[pos] == 0x06:
            length = data[pos + 1]
            if length and pos + 2 + length <= limit:
                oid = _p12_decode_oid(data[pos + 2:pos + 2 + length])
                if oid:
                    oids.append({"oid": oid, "name": _P12_OIDS.get(oid, "")})
                pos += 2 + length
                continue
        pos += 1
    if not any(item["oid"] == "1.2.840.113549.1.12.10.1" for item in oids):
        raise ConversionFailed("missing PKCS#12 pfxData OID (1.2.840.113549.1.12.10.1)")
    return {
        "format": "pkcs12",
        "der_size": len(data),
        "oid_count": len(oids),
        "oids": oids[:128],
        "note": "ASN.1 OID inspection only; certificates and keys are not decrypted.",
    }


class P12Converter(Converter):
    name = "p12-meta"
    sources = frozenset({"p12"})
    targets = frozenset({"json", "csv", "tsv", "md", "txt"})
    cost = 3
    note = (
        "Inspect PKCS#12 (.p12/.pfx) DER OIDs and encryption algorithms as "
        "JSON, CSV, TSV, Markdown or text (input only; no passphrase needed)"
    )
    pairs = frozenset(("p12", target) for target in targets)

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        document = _parse_p12(source.read_bytes())
        _report.write_report(target, document, ctx.target_ext(target), title="PKCS#12")


register(P12Converter())
