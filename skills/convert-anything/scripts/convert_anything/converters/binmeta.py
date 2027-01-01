"""Binary container metadata readers: PE/COFF, ELF, Mach-O, WebAssembly,
Java class files, Windows ShellLink, DICOM, SWF, JPEG XL, XCF, Stata DTA,
DMG/UDIF and CAB cabinets. All inspection only -- nothing here executes or
repackages the input."""

from __future__ import annotations

import struct
import zlib
import plistlib
from pathlib import Path
from typing import Any

from ..errors import ConversionFailed
from . import report as _report
from .base import Converter, ConvertContext, register

_REPORT_TARGETS = ("json", "csv", "tsv", "md", "txt")


def _fail(message: str) -> ConversionFailed:
    return ConversionFailed(message)


def _u16(data: bytes, offset: int, little: bool = True) -> int:
    if offset + 2 > len(data):
        return 0
    return int.from_bytes(data[offset:offset + 2], "little" if little else "big")


def _u32(data: bytes, offset: int, little: bool = True) -> int:
    if offset + 4 > len(data):
        return 0
    return int.from_bytes(data[offset:offset + 4], "little" if little else "big")


def _u64(data: bytes, offset: int, little: bool = True) -> int:
    if offset + 8 > len(data):
        return 0
    return int.from_bytes(data[offset:offset + 8], "little" if little else "big")


def _hex(value: int, width: int = 8) -> str:
    return f"0x{value:0{width}x}"


def _filetime(timestamp: int) -> str:
    if timestamp == 0:
        return ""
    # Windows FILETIME: 100 ns ticks since 1601-01-01 UTC.
    seconds = timestamp / 10_000_000 - 11_644_473_600
    from datetime import datetime, timezone
    try:
        return datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat()
    except (OverflowError, OSError, ValueError):
        return ""


# -- PE/COFF executables -----------------------------------------------------

_PE_MACHINES = {
    0x014C: "i386", 0x01C0: "ARM", 0x01C4: "ARM Thumb-2", 0x01F0: "PowerPC",
    0x0200: "IA-64", 0x5032: "RISC-V32", 0x5064: "RISC-V64", 0x8664: "x86-64",
    0xAA64: "ARM64", 0x01C2: "ARMNT",
}
_PE_SUBSYSTEMS = {
    1: "native", 2: "windows-gui", 3: "windows-console", 5: "os2-console",
    7: "posix-console", 9: "windows-ce", 10: "efi-application",
    11: "efi-boot-driver", 12: "efi-runtime-driver", 13: "efi-rom",
    14: "xbox", 16: "windows-boot-application",
}
_PE_CHARACTERISTICS = [
    (0x0001, "relocs-stripped"), (0x0002, "executable"), (0x0004, "line-numbers-stripped"),
    (0x0008, "coff-symbols-stripped"), (0x0020, "large-address-aware"),
    (0x0040, "16-bit"), (0x0100, "32-bit"), (0x0200, "debug-stripped"),
    (0x1000, "dll"), (0x2000, "system"), (0x4000, "dll-driver"),
]
_SECTION_FLAGS = [
    (0x00000020, "code"), (0x00000040, "initialized-data"), (0x00000080, "uninitialized-data"),
    (0x02000000, "discardable"), (0x04000000, "not-cached"), (0x08000000, "not-paged"),
    (0x10000000, "shared"), (0x20000000, "executable"), (0x40000000, "readable"),
    (0x80000000, "writable"),
]


def _parse_pe(data: bytes) -> dict[str, Any]:
    if len(data) < 64:
        raise _fail("file too short for a DOS header")
    dos: dict[str, Any] = {
        "last_page_bytes": _u16(data, 2),
        "pages": _u16(data, 4),
        "relocations": _u16(data, 6),
        "header_paragraphs": _u16(data, 8),
        "minimum_alloc": _u16(data, 10),
        "maximum_alloc": _u16(data, 12),
        "initial_ss": _hex(_u16(data, 14), 4),
        "initial_sp": _hex(_u16(data, 16), 4),
        "initial_ip": _hex(_u16(data, 20), 4),
        "relocation_offset": _hex(_u16(data, 24), 4),
    }
    lfanew = _u32(data, 0x3C)
    if not 0x40 <= lfanew < len(data) or data[lfanew:lfanew + 4] != b"PE\x00\x00":
        dos["format"] = "DOS MZ executable (no PE header)"
        return {"format": "dos-mz", "dos_header": dos}
    coff_offset = lfanew + 4
    machine = _u16(data, coff_offset)
    nsections = _u16(data, coff_offset + 2)
    opt_size = _u16(data, coff_offset + 16)
    characteristics = _u16(data, coff_offset + 18)
    doc: dict[str, Any] = {
        "format": "pe",
        "dos_header": dos,
        "machine": _PE_MACHINES.get(machine, _hex(machine, 4)),
        "machine_code": _hex(machine, 4),
        "sections_count": nsections,
        "timestamp": _filetime(_u32(data, coff_offset + 4)),
        "coff_symbol_count": _u32(data, coff_offset + 12),
        "characteristics": [name for bit, name in _PE_CHARACTERISTICS if characteristics & bit],
    }
    opt_offset = coff_offset + 20
    if opt_size >= 2 and opt_offset + opt_size <= len(data):
        opt_magic = _u16(data, opt_offset)
        pe32plus = opt_magic == 0x20B
        doc["optional_header"] = {
            "format": "pe32+" if pe32plus else "pe32",
            "linker_version": f"{_u16(data, opt_offset + 2) >> 8}.{_u16(data, opt_offset + 2) & 0xFF}",
            "size_of_code": _u32(data, opt_offset + 4),
            "entry_point_rva": _hex(_u32(data, opt_offset + 16), 8),
            "image_base": _hex(
                _u64(data, opt_offset + 24) if pe32plus else _u32(data, opt_offset + 28), 16
            ),
            "subsystem": _PE_SUBSYSTEMS.get(
                _u16(data, opt_offset + (68 if pe32plus else 72)),
                _hex(_u16(data, opt_offset + (68 if pe32plus else 72)), 4),
            ),
        }
    sections: list[dict[str, Any]] = []
    table_offset = opt_offset + opt_size
    for index in range(min(nsections, 96)):
        entry = table_offset + index * 40
        if entry + 40 > len(data):
            break
        name = data[entry:entry + 8].rstrip(b"\x00").decode("ascii", "replace")
        flags = _u32(data, entry + 36)
        sections.append({
            "name": name,
            "virtual_size": _u32(data, entry + 8),
            "virtual_address": _hex(_u32(data, entry + 12), 8),
            "raw_size": _u32(data, entry + 16),
            "raw_offset": _u32(data, entry + 20),
            "flags": [label for bit, label in _SECTION_FLAGS if flags & bit],
        })
    doc["sections"] = sections
    return doc


# -- ELF ----------------------------------------------------------------------

_ELF_TYPES = {0: "none", 1: "relocatable", 2: "executable", 3: "shared", 4: "core"}
_ELF_MACHINES = {
    0: "none", 3: "x86", 8: "MIPS", 20: "PowerPC", 21: "PowerPC64", 22: "S390",
    40: "ARM", 50: "IA-64", 62: "x86-64", 183: "AArch64", 243: "RISC-V",
}
_ELF_OSABI = {0: "System V", 3: "Linux", 6: "Solaris", 9: "FreeBSD", 12: "OpenBSD"}
_ELF_PH_TYPES = {
    1: "load", 2: "dynamic", 3: "interp", 4: "note", 6: "phdr", 7: "tls",
    0x6474E550: "eh_frame", 0x6474E551: "stack-flags", 0x6474E552: "relro",
    0x6474E553: "property",
}


def _parse_elf(data: bytes) -> dict[str, Any]:
    if len(data) < 52:
        raise _fail("file too short for an ELF header")
    is64 = data[4] == 2
    little = data[5] == 1
    ident = {
        "class": "64-bit" if is64 else "32-bit",
        "endianness": "little" if little else "big",
        "osabi": _ELF_OSABI.get(data[7], str(data[7])),
    }
    etype = _u16(data, 16, little)
    emachine = _u16(data, 18, little)
    doc: dict[str, Any] = {
        "format": "elf",
        "ident": ident,
        "type": _ELF_TYPES.get(etype, _hex(etype, 4)),
        "machine": _ELF_MACHINES.get(emachine, str(emachine)),
        "version": _u32(data, 20, little),
        "entry_point": _hex(_u64(data, 24, little) if is64 else _u32(data, 24, little), 16),
        "program_header_offset": _u64(data, 32, little) if is64 else _u32(data, 28, little),
        "section_header_offset": _u64(data, 40, little) if is64 else _u32(data, 32, little),
        "flags": _hex(_u32(data, 48, little) if is64 else _u32(data, 36, little), 8),
    }
    phoff = _u64(data, 32, little) if is64 else _u32(data, 28, little)
    phentsize = _u16(data, 54, little) if is64 else _u16(data, 42, little)
    phnum = _u16(data, 56, little) if is64 else _u16(data, 44, little)
    segments: list[dict[str, Any]] = []
    for index in range(min(phnum, 64)):
        offset = phoff + index * phentsize
        if offset + phentsize > len(data) or phentsize == 0:
            break
        if is64:
            ptype = _u32(data, offset, little)
            segments.append({
                "type": _ELF_PH_TYPES.get(ptype, _hex(ptype, 8)),
                "offset": _u64(data, offset + 8, little),
                "virtual_address": _hex(_u64(data, offset + 16, little), 16),
                "file_size": _u64(data, offset + 32, little),
                "memory_size": _u64(data, offset + 40, little),
            })
        else:
            ptype = _u32(data, offset, little)
            segments.append({
                "type": _ELF_PH_TYPES.get(ptype, _hex(ptype, 8)),
                "offset": _u32(data, offset + 4, little),
                "virtual_address": _hex(_u32(data, offset + 12, little), 8),
                "file_size": _u32(data, offset + 16, little),
                "memory_size": _u32(data, offset + 20, little),
            })
    doc["program_headers"] = segments
    shoff = _u64(data, 40, little) if is64 else _u32(data, 32, little)
    shentsize = _u16(data, 58, little) if is64 else _u16(data, 46, little)
    shnum = _u16(data, 60, little) if is64 else _u16(data, 48, little)
    shstrndx = _u16(data, 62, little) if is64 else _u16(data, 50, little)
    names = ""
    if shstrndx < shnum and shoff and shentsize:
        str_off = shoff + shstrndx * shentsize
        if str_off + shentsize <= len(data):
            if is64:
                str_pos = _u64(data, str_off + 24, little)
                str_size = _u64(data, str_off + 32, little)
            else:
                str_pos = _u32(data, str_off + 16, little)
                str_size = _u32(data, str_off + 20, little)
            if str_pos + str_size <= len(data):
                names = data[str_pos:str_pos + str_size].decode("utf-8", "replace")
    name_list = names.split("\x00")
    sections: list[dict[str, Any]] = []
    for index in range(min(shnum, 96)):
        offset = shoff + index * shentsize
        if offset + shentsize > len(data) or shentsize == 0:
            break
        if is64:
            name_idx = _u32(data, offset, little)
            stype = _u32(data, offset + 4, little)
            size = _u64(data, offset + 32, little)
        else:
            name_idx = _u32(data, offset, little)
            stype = _u32(data, offset + 4, little)
            size = _u32(data, offset + 20, little)
        sections.append({
            "name": name_list[name_idx] if name_idx < len(name_list) else "",
            "type": stype,
            "size": size,
        })
    doc["sections"] = sections
    return doc


# -- Mach-O -------------------------------------------------------------------

_MACHO_FILETYPES = {
    1: "object", 2: "executable", 3: "fixed-vm-shlib", 4: "core", 5: "preload",
    6: "dylib", 7: "dylinker", 8: "bundle", 9: "sharedlib", 10: "dylib-stub",
    11: "dsym", 12: "kext-bundle",
}
_MACHO_CMDS = {
    0x1: "LC_SEGMENT", 0x2: "LC_SYMTAB", 0x3: "LC_SYMSEG", 0x4: "LC_THREAD",
    0x5: "LC_UNIXTHREAD", 0xb: "LC_DYSYMTAB", 0xc: "LC_LOAD_DYLIB",
    0xd: "LC_ID_DYLIB", 0xe: "LC_LOAD_DYLINKER", 0xf: "LC_ID_DYLINKER",
    0x12: "LC_PREBOUND_DYLIB", 0x15: "LC_LOAD_WEAK_DYLIB", 0x18: "LC_LOAD_WEAK_DYLIB",
    0x19: "LC_SEGMENT_64", 0x1b: "LC_UUID", 0x1c: "LC_RPATH",
    0x1d: "LC_CODE_SIGNATURE", 0x1e: "LC_SEGMENT_SPLIT_INFO", 0x1f: "LC_REEXPORT_DYLIB",
    0x20: "LC_LAZY_LOAD_DYLIB", 0x21: "LC_ENCRYPTION_INFO", 0x22: "LC_DYLD_INFO",
    0x80000022: "LC_DYLD_INFO_ONLY", 0x23: "LC_LOAD_UPWARD_DYLIB",
    0x24: "LC_VERSION_MIN_MACOSX", 0x25: "LC_VERSION_MIN_IPHONEOS",
    0x26: "LC_FUNCTION_STARTS", 0x27: "LC_DYLD_ENVIRONMENT",
    0x28: "LC_MAIN", 0x80000028: "LC_MAIN", 0x29: "LC_DATA_IN_CODE",
    0x2a: "LC_SOURCE_VERSION", 0x2b: "LC_DYLIB_CODE_SIGN_DRS",
    0x2c: "LC_ENCRYPTION_INFO_64", 0x2d: "LC_LINKER_OPTION",
    0x2f: "LC_VERSION_MIN_WATCHOS", 0x32: "LC_BUILD_VERSION",
    0x33: "LC_DYLD_EXPORTS_TRIE", 0x34: "LC_DYLD_CHAINED_FIXUPS",
}
_MACHO_CPU = {
    1: "vax", 6: "mc680x0", 7: "x86", 7 | 0x01000000: "x86-64", 10: "mc98000",
    11: "hppa", 12: "arm", 12 | 0x01000000: "arm64", 13: "mc88000", 14: "sparc",
    15: "i860", 18: "powerpc", 18 | 0x01000000: "powerpc64",
}


def _parse_macho_fat(data: bytes) -> dict[str, Any]:
    count = _u32(data, 4, little=False)
    slices: list[dict[str, Any]] = []
    for index in range(min(count, 32)):
        offset = 8 + index * 20
        if offset + 20 > len(data):
            break
        cputype = _u32(data, offset, little=False)
        slices.append({
            "cpu": _MACHO_CPU.get(cputype, _hex(cputype)),
            "offset": _u32(data, offset + 8, little=False),
            "size": _u32(data, offset + 12, little=False),
            "alignment": 1 << _u32(data, offset + 16, little=False),
        })
    return {
        "format": "mach-o-fat",
        "architectures": count,
        "slices": slices,
    }


def _parse_macho(data: bytes) -> dict[str, Any]:
    magic = data[:4]
    if magic == b"\xca\xfe\xba\xbe":
        return _parse_macho_fat(data)
    if magic in (b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf"):
        little, is64 = False, magic == b"\xfe\xed\xfa\xcf"
    elif magic in (b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe"):
        little, is64 = True, magic == b"\xcf\xfa\xed\xfe"
    else:
        raise _fail("not a Mach-O binary")
    if len(data) < (32 if is64 else 28):
        raise _fail("file too short for a Mach-O header")
    doc: dict[str, Any] = {
        "format": "mach-o",
        "bits": 64 if is64 else 32,
        "endianness": "little" if little else "big",
        "cpu_type": _MACHO_CPU.get(_u32(data, 4, little), _hex(_u32(data, 4, little))),
        "filetype": _MACHO_FILETYPES.get(_u32(data, 12, little), _hex(_u32(data, 12, little))),
        "load_commands": _u32(data, 16, little),
        "sizeof_commands": _u32(data, 20, little),
        "flags": _hex(_u32(data, 24, little), 8),
    }
    header_size = 32 if is64 else 28
    commands: list[dict[str, Any]] = []
    position = header_size
    for _ in range(min(_u32(data, 16, little), 256)):
        if position + 8 > len(data):
            break
        cmd = _u32(data, position, little)
        size = _u32(data, position + 4, little)
        if size < 8 or position + size > len(data):
            break
        entry: dict[str, Any] = {"command": _MACHO_CMDS.get(cmd, _hex(cmd)), "size": size}
        name = entry["command"]
        if name in {"LC_SEGMENT", "LC_SEGMENT_64"}:
            entry["segment"] = data[position + 8:position + 24].rstrip(b"\x00").decode("ascii", "replace")
            entry["vm_size"] = _u64(data, position + 24, little) if is64 else _u32(data, position + 24, little)
            entry["file_size"] = _u64(data, position + 32, little) if is64 else _u32(data, position + 28, little)
            entry["nsects"] = _u32(data, position + 40, little) if is64 else _u32(data, position + 36, little)
        elif name in {
            "LC_LOAD_DYLIB", "LC_ID_DYLIB", "LC_REEXPORT_DYLIB",
            "LC_LOAD_UPWARD_DYLIB", "LC_LAZY_LOAD_DYLIB", "LC_LOAD_WEAK_DYLIB",
        }:
            name_offset = _u32(data, position + 8, little)
            end = data.find(b"\x00", position + name_offset)
            entry["dylib"] = data[position + name_offset:end].decode("utf-8", "replace") if end != -1 else ""
        elif name == "LC_UUID":
            entry["uuid"] = data[position + 8:position + 24].hex()
        elif name == "LC_MAIN":
            entry["entry_offset"] = _u64(data, position + 8, little)
        elif name == "LC_RPATH":
            path_offset = _u32(data, position + 8, little)
            end = data.find(b"\x00", position + path_offset)
            entry["path"] = data[position + path_offset:end].decode("utf-8", "replace") if end != -1 else ""
        commands.append(entry)
        position += size
    doc["load_command_list"] = commands
    return doc


# -- WebAssembly ---------------------------------------------------------------

_WASM_SECTIONS = {
    0: "custom", 1: "type", 2: "import", 3: "function", 4: "table", 5: "memory",
    6: "global", 7: "export", 8: "start", 9: "element", 10: "code", 11: "data",
    12: "data-count", 13: "tag",
}


def _leb128_u32(data: bytes, offset: int) -> tuple[int, int]:
    result = 0
    shift = 0
    for _ in range(5):
        if offset >= len(data):
            raise _fail("truncated LEB128 value in WebAssembly module")
        byte = data[offset]
        offset += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, offset
        shift += 7
    raise _fail("oversized LEB128 value in WebAssembly module")


def _parse_wasm(data: bytes) -> dict[str, Any]:
    if len(data) < 8:
        raise _fail("file too short for a WebAssembly module")
    doc: dict[str, Any] = {
        "format": "webassembly",
        "version": _u32(data, 4),
    }
    sections: list[dict[str, Any]] = []
    position = 8
    while position < len(data):
        section_id = data[position]
        position += 1
        size, position = _leb128_u32(data, position)
        entry: dict[str, Any] = {
            "section": _WASM_SECTIONS.get(section_id, str(section_id)),
            "size": size,
        }
        if section_id == 0 and position < len(data):
            try:
                name_len, name_pos = _leb128_u32(data, position)
                entry["name"] = data[name_pos:name_pos + name_len].decode("utf-8", "replace")
            except ConversionFailed:
                pass
        sections.append(entry)
        position += size
    doc["sections"] = sections
    return doc


# -- Java class files -----------------------------------------------------------

_CLASS_ACCESS = [
    (0x0001, "public"), (0x0010, "final"), (0x0020, "super"),
    (0x0200, "interface"), (0x0400, "abstract"), (0x1000, "synthetic"),
    (0x2000, "annotation"), (0x4000, "enum"), (0x8000, "module"),
]


def _parse_class(data: bytes) -> dict[str, Any]:
    if len(data) < 10:
        raise _fail("file too short for a Java class file")
    minor = _u16(data, 4, little=False)
    major = _u16(data, 6, little=False)
    release = {
        45: "1.1", 46: "1.2", 47: "1.3", 48: "1.4", 49: "5", 50: "6",
        51: "7", 52: "8", 53: "9", 54: "10", 55: "11", 56: "12", 57: "13",
        58: "14", 59: "15", 60: "16", 61: "17", 62: "18", 63: "19", 64: "20",
        65: "21", 66: "22", 67: "23", 68: "24", 69: "25", 70: "26",
    }.get(major, f"major {major}")
    doc: dict[str, Any] = {
        "format": "java-class",
        "class_file_version": f"{major}.{minor}",
        "java_release": release,
    }
    position = 8
    pool_count = _u16(data, position, little=False)
    position += 2
    utf8s: dict[int, str] = {}
    class_names: dict[int, int] = {}
    skipped: list[str] = []
    index = 1
    while index < pool_count:
        if position >= len(data):
            raise _fail("truncated constant pool")
        tag = data[position]
        position += 1
        if tag == 1:
            length = _u16(data, position, little=False)
            position += 2
            utf8s[index] = data[position:position + length].decode("utf-8", "replace")
            position += length
        elif tag in (3, 4):
            position += 4
        elif tag in (5, 6):
            position += 8
            index += 1  # long/double occupy two constant pool slots
        elif tag in (7, 8, 16, 19, 20):
            value = _u16(data, position, little=False)
            position += 2
            if tag == 7:
                class_names[index] = value
        elif tag in (9, 10, 11, 12, 17, 18):
            position += 4
        elif tag == 15:
            position += 3
        else:
            skipped.append(f"tag {tag} at cp#{index}")
            raise _fail(f"unknown constant pool tag {tag}")
        index += 1
    doc["constant_pool_entries"] = pool_count - 1
    if skipped:
        doc["unparsed_pool_entries"] = skipped
    access = _u16(data, position, little=False)
    position += 2
    this_class = _u16(data, position, little=False)
    position += 2
    super_class = _u16(data, position, little=False)
    position += 2
    doc["access_flags"] = [name for bit, name in _CLASS_ACCESS if access & bit]
    doc["this_class"] = utf8s.get(class_names.get(this_class, 0), "")
    if super_class:
        doc["super_class"] = utf8s.get(class_names.get(super_class, 0), "")
    interfaces = _u16(data, position, little=False)
    position += 2 + 2 * interfaces
    doc["interfaces_count"] = interfaces
    if position + 6 <= len(data):
        doc["fields_count"] = _u16(data, position, little=False)
        doc["methods_count"] = _u16(data, position + 2, little=False)
        doc["class_attributes_count"] = _u16(data, position + 4, little=False)
    return doc


# -- Windows ShellLink (.lnk) ---------------------------------------------------

_LNK_FLAGS = [
    (0x0001, "has-target-id-list"), (0x0002, "has-link-info"),
    (0x0004, "has-name"), (0x0008, "has-relative-path"),
    (0x0010, "has-working-dir"), (0x0020, "has-arguments"),
    (0x0040, "has-icon-location"), (0x0080, "unicode"),
    (0x0100, "force-no-link-info"), (0x0200, "has-exp-string"),
    (0x0400, "separate-env-icons"), (0x0800, "keep-local-id-list"),
    (0x2000, "enable-target-metadata"),
]
_FILE_ATTRS = [
    (0x0001, "read-only"), (0x0002, "hidden"), (0x0010, "directory"),
    (0x0020, "archive"), (0x0080, "normal"), (0x0400, "offline"),
]


def _parse_lnk(data: bytes) -> dict[str, Any]:
    if len(data) < 76 or data[:4] != b"\x4c\x00\x00\x00":
        raise _fail("not a Windows ShellLink file")
    if data[4:20] != bytes.fromhex("0114020000000000c000000000000046"):
        raise _fail("ShellLink header GUID mismatch")
    flags = _u32(data, 20)
    attributes = _u32(data, 24)
    doc: dict[str, Any] = {
        "format": "windows-shelllink",
        "link_flags": [name for bit, name in _LNK_FLAGS if flags & bit],
        "file_attributes": [name for bit, name in _FILE_ATTRS if attributes & bit],
        "creation_time": _filetime(_u64(data, 28)),
        "access_time": _filetime(_u64(data, 36)),
        "write_time": _filetime(_u64(data, 44)),
        "file_size": _u32(data, 52),
        "icon_index": _u32(data, 56),
        "show_command": {1: "normal", 3: "maximized", 7: "minimized"}.get(_u32(data, 60), ""),
    }
    position = 76
    unicode = bool(flags & 0x0080)
    if flags & 0x0001 and position + 2 <= len(data):
        idlist_size = _u16(data, position)
        position += 2 + idlist_size
    if flags & 0x0002 and position + 4 <= len(data):
        link_info_size = _u32(data, position)
        if 0 < link_info_size <= len(data) - position:
            info = data[position:position + link_info_size]
            local_offset = _u32(info, 16)
            if local_offset and local_offset + 1 < len(info):
                end = info.find(b"\x00", local_offset)
                doc["local_path"] = info[local_offset:end].decode("latin-1", "replace")
        position += link_info_size
    strings = {}
    for flag, label in ((0x0004, "name"), (0x0008, "relative_path"),
                        (0x0010, "working_dir"), (0x0020, "arguments"),
                        (0x0040, "icon_location")):
        if not flags & flag or position + 2 > len(data):
            continue
        count = _u16(data, position)
        position += 2
        if unicode:
            raw = data[position:position + count * 2]
            value = raw.decode("utf-16-le", "replace")
            position += count * 2
        else:
            raw = data[position:position + count]
            value = raw.decode("latin-1", "replace")
            position += count
        strings[label] = value
    doc["strings"] = strings
    return doc


# -- DICOM (file meta group) -----------------------------------------------------

_DCM_LONG_VR = {"OB", "OD", "OF", "OL", "OV", "OW", "SQ", "UC", "UR", "UT", "UN"}
_TRANSFER_SYNTAXES = {
    "1.2.840.10008.1.2": "implicit VR little endian",
    "1.2.840.10008.1.2.1": "explicit VR little endian",
    "1.2.840.10008.1.2.1.99": "deflated explicit VR LE",
    "1.2.840.10008.1.2.2": "explicit VR big endian",
    "1.2.840.10008.1.2.4.50": "JPEG baseline",
    "1.2.840.10008.1.2.4.57": "JPEG lossless",
    "1.2.840.10008.1.2.4.70": "JPEG lossless SV1",
    "1.2.840.10008.1.2.4.80": "JPEG-LS lossless",
    "1.2.840.10008.1.2.4.90": "JPEG 2000 lossless",
    "1.2.840.10008.1.2.4.91": "JPEG 2000",
    "1.2.840.10008.1.2.5": "RLE lossless",
    "1.2.840.10008.1.2.6.1": "RFC 2557 MIME encapsulation",
}
_META_TAGS = {
    (0x0002, 0x0001): "FileMetaInformationVersion",
    (0x0002, 0x0002): "MediaStorageSOPClassUID",
    (0x0002, 0x0003): "MediaStorageSOPInstanceUID",
    (0x0002, 0x0010): "TransferSyntaxUID",
    (0x0002, 0x0012): "ImplementationClassUID",
    (0x0002, 0x0013): "ImplementationVersionName",
    (0x0002, 0x0016): "SourceApplicationEntityTitle",
    (0x0002, 0x0100): "PrivateInformationCreatorUID",
}


def _parse_dcm(data: bytes) -> dict[str, Any]:
    if len(data) < 132 or data[128:132] != b"DICM":
        raise _fail("missing DICM preamble magic at offset 128")
    doc: dict[str, Any] = {"format": "dicom"}
    elements: list[dict[str, Any]] = []
    position = 132
    while position + 8 <= len(data):
        group = _u16(data, position)
        element = _u16(data, position + 2)
        vr = data[position + 4:position + 6].decode("ascii", "replace")
        if group != 0x0002 or not vr.isalpha():
            break
        if vr in _DCM_LONG_VR:
            length = _u32(data, position + 8)
            value_start = position + 12
        else:
            length = _u16(data, position + 6)
            value_start = position + 8
        if value_start + length > len(data):
            break
        label = _META_TAGS.get((group, element), f"({group:04X},{element:04X})")
        raw = data[value_start:value_start + length]
        value = raw.decode("ascii", "replace").strip(" \x00")
        if label == "TransferSyntaxUID":
            value = f"{value} ({_TRANSFER_SYNTAXES[value]})" if value in _TRANSFER_SYNTAXES else value
        elements.append({"tag": label, "vr": vr, "length": length, "value": value})
        position = value_start + length
    if not elements:
        raise _fail("no DICOM file meta group (0002,xxxx) elements found")
    doc["meta_elements"] = elements
    transfer = next(
        (item["value"] for item in elements if item["tag"] == "TransferSyntaxUID"), ""
    )
    if transfer:
        doc["transfer_syntax"] = transfer
    return doc


# -- SWF -------------------------------------------------------------------------

_SWF_TAGS = {
    0: "End", 1: "ShowFrame", 2: "DefineShape", 4: "PlaceObject", 5: "RemoveObject",
    6: "DefineBits", 7: "DefineButton", 8: "JPEGTables", 9: "SetBackgroundColor",
    10: "DefineFont", 11: "DefineText", 12: "DoAction", 13: "DefineFontInfo",
    14: "DefineSound", 15: "StartSound", 17: "DefineButtonSound", 18: "SoundStreamHead",
    19: "SoundStreamHead2", 20: "DefineBitsLossless", 21: "DefineBitsJPEG2",
    22: "DefineShape2", 23: "DefineButton2", 24: "Protect", 26: "PlaceObject2",
    28: "RemoveObject2", 32: "DefineShape3", 33: "DefineText2", 34: "DefineButton2",
    35: "DefineBitsJPEG3", 36: "DefineBitsLossless2", 37: "DefineEditText",
    39: "DefineSprite", 41: "ProductInfo", 43: "FrameLabel", 45: "SoundStreamHead2",
    46: "DefineMorphShape", 48: "DefineFont2", 56: "ExportAssets", 57: "ImportAssets",
    58: "EnableDebugger", 59: "DoInitAction", 60: "DefineVideoStream", 61: "VideoFrame",
    62: "DefineFontInfo2", 64: "EnableDebugger2", 65: "ScriptLimits", 66: "SetTabIndex",
    69: "FileAttributes", 70: "PlaceObject3", 71: "ImportAssets2", 72: "DoABC",
    73: "DefineFontAlignZones", 74: "CSMTextSettings", 75: "DefineFont3",
    76: "SymbolClass", 77: "Metadata", 78: "DefineScalingGrid", 82: "DoABC",
    83: "DefineShape4", 84: "DefineMorphShape2", 86: "DefineSceneAndFrameLabelData",
    87: "DefineBinaryData", 88: "DefineFontName", 89: "StartSound2",
    90: "DefineBitsJPEG4", 91: "DefineFont4", 93: "EnableTelemetry",
}


def _parse_swf_rect(data: bytes, offset: int) -> tuple[dict[str, Any], int]:
    if offset >= len(data):
        raise _fail("truncated SWF stage rectangle")
    first = data[offset]
    nbits = first >> 3
    total_bits = 5 + 4 * nbits
    size = (total_bits + 7) // 8
    accumulator = int.from_bytes(data[offset:offset + size], "big")
    shift = size * 8 - 5 - nbits
    values = []
    for _ in range(4):
        value = (accumulator >> shift) & ((1 << nbits) - 1)
        if first & 0x40:  # twips are signed
            if value >= 1 << (nbits - 1):
                value -= 1 << nbits
        values.append(value)
        shift -= nbits
    return {"nbits": nbits, "xmin": values[0], "xmax": values[1],
            "ymin": values[2], "ymax": values[3]}, offset + size


def _parse_swf(data: bytes) -> dict[str, Any]:
    if len(data) < 8:
        raise _fail("file too short for a SWF file")
    signature = data[:3]
    if signature == b"FWS":
        compression = "none"
        body = data[8:]
    elif signature == b"CWS":
        compression = "zlib"
        try:
            body = zlib.decompress(data[8:])
        except zlib.error as exc:
            raise _fail(f"compressed SWF body: {exc}") from exc
    elif signature == b"ZWS":
        compression = "lzma"
        body = b""
    else:
        raise _fail("not a SWF file (expected FWS/CWS/ZWS signature)")
    doc: dict[str, Any] = {
        "format": "swf",
        "version": data[3],
        "declared_file_length": _u32(data, 4),
        "compression": compression,
    }
    if compression == "lzma":
        doc["note"] = "LZMA-compressed body not decoded"
        return doc
    rect, position = _parse_swf_rect(body, 0)
    doc["stage_rect_twips"] = rect
    if position + 4 <= len(body):
        doc["frame_rate"] = _u16(body, position) / 256.0
        doc["frame_count"] = _u16(body, position + 2)
        position += 4
    tags: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    while position + 2 <= len(body) and len(tags) < 4096:
        code_and_length = _u16(body, position)
        position += 2
        code = code_and_length >> 6
        length = code_and_length & 0x3F
        if length == 0x3F:
            if position + 4 > len(body):
                break
            length = _u32(body, position)
            position += 4
        name = _SWF_TAGS.get(code, f"tag {code}")
        counts[name] = counts.get(name, 0) + 1
        tags.append({"tag": name, "length": length})
        position += length
        if code == 0:
            break
    doc["tag_count"] = len(tags)
    doc["tag_summary"] = counts
    doc["tags"] = tags[:256]
    return doc


# -- JPEG XL ---------------------------------------------------------------------

_JXL_BOXES = {
    b"ftyp": "file type", b"jxlp": "codestream (partial)", b"jxlc": "codestream",
    b"jxli": "codestream index", b"jbrd": "JPEG bitstream reconstruction data",
    b"Exif": "Exif metadata", b"xml ": "XML metadata", b"jxll": "level box",
}


def _parse_jxl(data: bytes) -> dict[str, Any]:
    if data[:2] == b"\xff\x0a":
        return {
            "format": "jpeg-xl",
            "container": "naked codestream",
            "signature": "FF 0A",
        }
    if data[:12] != b"\x00\x00\x00\x0cJXL \r\n\x87\n":
        raise _fail("not a JPEG XL file")
    doc: dict[str, Any] = {"format": "jpeg-xl", "container": "ISOBMFF"}
    boxes: list[dict[str, Any]] = []
    position = 12
    while position + 8 <= len(data):
        size = _u32(data, position, little=False)
        box_type = data[position + 4:position + 8]
        header = 8
        if size == 1:
            if position + 16 > len(data):
                break
            size = _u64(data, position + 8, little=False)
            header = 16
        elif size == 0:
            size = len(data) - position
        if size < header:
            break
        entry = {
            "type": _JXL_BOXES.get(box_type, box_type.decode("latin-1", "replace")),
            "fourcc": box_type.decode("latin-1", "replace"),
            "size": size,
        }
        if box_type == b"ftyp" and position + header + 4 <= len(data):
            entry["brand"] = data[position + header:position + header + 4].decode("latin-1", "replace")
        boxes.append(entry)
        position += size
    doc["boxes"] = boxes
    return doc


# -- GIMP XCF ---------------------------------------------------------------------

_XCF_BASE_TYPES = {0: "RGB", 1: "grayscale", 2: "indexed"}
_XCF_PRECISION = {
    100: "8-bit linear", 150: "8-bit gamma", 200: "16-bit linear",
    250: "16-bit gamma", 300: "32-bit linear", 350: "32-bit gamma",
    500: "16-bit float", 600: "32-bit float",
}
_XCF_PROPS = {
    0: "end-of-properties", 1: "colormap", 2: "active-layer", 3: "active-channel",
    4: "selection", 5: "floating-selection", 6: "opacity", 7: "visible",
    8: "linked", 9: "lock-alpha", 10: "apply-mask", 11: "edit-mask",
    12: "show-mask", 13: "show-masked", 14: "offsets", 15: "color", 16: "comment",
    17: "sample-points", 18: "old-selection", 19: "user-unit", 21: "vectors",
}
_XCF_VERSIONS_64BIT = ("v011", "v012", "v013")


def _parse_xcf(data: bytes) -> dict[str, Any]:
    if data[:9] != b"gimp xcf ":
        raise _fail("not a GIMP XCF image")
    version = data[9:13].decode("ascii", "replace")
    if len(data) < 25:
        raise _fail("truncated XCF header")
    doc: dict[str, Any] = {
        "format": "gimp-xcf",
        "version": "original" if version == "file" else version,
        "width": _u32(data, 13, little=False),
        "height": _u32(data, 17, little=False),
        "base_type": _XCF_BASE_TYPES.get(_u32(data, 21, little=False), "unknown"),
    }
    position = 25
    if version not in ("file", "v001", "v002", "v003"):
        doc["precision"] = _XCF_PRECISION.get(
            _u32(data, position, little=False), _hex(_u32(data, position, little=False))
        )
        position += 4
    props: list[dict[str, Any]] = []
    while position + 8 <= len(data) and len(props) < 256:
        prop_type = _u32(data, position, little=False)
        length = _u32(data, position + 4, little=False)
        position += 8
        if prop_type == 0:
            break
        props.append({
            "property": _XCF_PROPS.get(prop_type, str(prop_type)),
            "length": length,
        })
        position += length
    doc["image_properties"] = props
    offset_size = 8 if version in _XCF_VERSIONS_64BIT else 4
    read_offset = (lambda pos: _u64(data, pos, little=False)) if offset_size == 8 else (
        lambda pos: _u32(data, pos, little=False)
    )
    layers: list[int] = []
    channels: list[int] = []
    cursor = position
    while cursor + offset_size <= len(data):
        offset = read_offset(cursor)
        cursor += offset_size
        if offset == 0:
            break
        layers.append(offset)
    while cursor + offset_size <= len(data):
        offset = read_offset(cursor)
        cursor += offset_size
        if offset == 0:
            break
        channels.append(offset)
    doc["layer_pointers"] = len(layers)
    doc["channel_pointers"] = len(channels)
    return doc


# -- Stata DTA ---------------------------------------------------------------------


def _parse_dta(data: bytes) -> dict[str, Any]:
    if data.startswith(b"<stata_dta>"):
        import re as _re
        header = data[:2048].decode("utf-8", "replace")
        match = lambda tag: (_re.search(rf"<{tag}>([^<]*)</{tag}>", header) or [None, ""])[1]
        release = match("release") or match("format")
        doc: dict[str, Any] = {
            "format": "stata-dta",
            "release": release,
            "byteorder": match("byteorder"),
            "variables": int(match("K") or 0),
            "observations": int(match("N") or 0),
            "dataset_label": match("label"),
            "timestamp": match("timestamp"),
        }
        return doc
    if not data:
        raise _fail("empty file")
    version = data[0]
    if version in (113, 114, 115):
        little = data[1] == 1
        doc = {
            "format": "stata-dta",
            "release": str(version),
            "byteorder": "LSF" if little else "MSF",
            "variables": _u16(data, 2, little),
            "observations": _u32(data, 4, little),
            "dataset_label": data[8:89].decode("latin-1", "replace").strip("\x00 "),
            "timestamp": data[89:107].decode("latin-1", "replace").strip("\x00 "),
        }
        return doc
    raise _fail(
        f"unsupported Stata DTA release {version}: this reader handles 113-118 "
        "(117/118 use the <stata_dta> XML header)"
    )


# -- Apple DMG / UDIF ---------------------------------------------------------------


def _parse_dmg(path: Path) -> dict[str, Any]:
    with open(path, "rb") as handle:
        handle.seek(-512, 2)
        trailer = handle.read(512)
    if len(trailer) < 512 or trailer[:4] != b"koly":
        raise _fail("missing koly UDIF trailer in the last 512 bytes")
    xml_start = trailer.find(b"<?xml", 216)
    properties: dict[str, Any] = {}
    if xml_start != -1:
        xml_end = trailer.find(b"</plist>", xml_start)
        payload = trailer[xml_start:xml_end + 8] if xml_end != -1 else trailer[xml_start:].rstrip(b"\x00")
        try:
            loaded = plistlib.loads(payload)
            if isinstance(loaded, dict):
                properties = loaded
        except (ValueError, plistlib.InvalidFileException):
            properties = {}
    checksum_size = min(_u32(trailer, 84, little=False), 128)
    checksum = trailer[88:88 + checksum_size].hex() if checksum_size else ""
    doc: dict[str, Any] = {
        "format": "apple-dmg",
        "signature": "koly",
        "version": _u32(trailer, 4, little=False),
        "header_size": _u64(trailer, 8, little=False),
        "flags": _hex(_u32(trailer, 16, little=False)),
        "data_fork_offset": _u64(trailer, 24, little=False),
        "data_fork_length": _u64(trailer, 32, little=False),
        "rsrc_fork_offset": _u64(trailer, 40, little=False),
        "rsrc_fork_length": _u64(trailer, 48, little=False),
        "segment_number": _u32(trailer, 56, little=False),
        "segment_count": _u32(trailer, 60, little=False),
        "segment_id": trailer[64:80].hex(),
        "data_checksum": checksum,
    }
    if properties:
        doc["resource_fork_properties"] = properties
    return doc


# -- Microsoft CAB ------------------------------------------------------------------

_CAB_FLAGS = [
    (0x0001, "prev-cabinet"), (0x0002, "next-cabinet"), (0x0004, "reserve-fields"),
]
_CAB_COMPRESSION = {
    0: "none", 1: "MSZIP", 2: "Quantum", 3: "LZX",
}


def _parse_cab(data: bytes) -> dict[str, Any]:
    # CFHEADER: signature(4) reserved1(4) cbCabinet(4) reserved2(4)
    # coffFiles(4) reserved3(4) versionMinor(1) versionMajor(1) cFolders(2)
    # cFiles(2) flags(2) setID(2) iCabinet(2) [reserve fields]
    if data[:4] != b"MSCF" or len(data) < 36:
        raise _fail("not a CAB cabinet file")
    if _u32(data, 4) not in (0, 1):
        raise _fail("CAB reserved1 field is invalid")
    flags = _u16(data, 30)
    folder_reserve = 0
    header_size = 36
    if flags & 0x0004:
        folder_reserve = _u16(data, 38)
        header_size = 36 + _u16(data, 36)
    doc: dict[str, Any] = {
        "format": "cab",
        "size": _u32(data, 8),
        "file_table_offset": _u32(data, 16),
        "version": f"{data[25]}.{data[24]}",
        "folder_count": _u16(data, 26),
        "file_count": _u16(data, 28),
        "flags": [name for bit, name in _CAB_FLAGS if flags & bit],
        "set_id": _u16(data, 32),
        "cabinet_index": _u16(data, 34),
    }
    folders: list[dict[str, Any]] = []
    position = header_size
    for _ in range(min(_u16(data, 26), 256)):
        if position + 8 > len(data):
            break
        compression = _u16(data, position + 6)
        folders.append({
            "data_offset": _u32(data, position),
            "data_blocks": _u16(data, position + 4),
            "compression": _CAB_COMPRESSION.get(compression & 0xF, _hex(compression)),
        })
        position += 8 + folder_reserve
    doc["folders"] = folders
    files: list[dict[str, Any]] = []
    for _ in range(min(_u16(data, 28), 4096)):
        if position + 17 > len(data):
            break
        end = data.find(b"\x00", position + 16)
        if end == -1 or end == position + 16:
            break
        name = data[position + 16:end].decode("latin-1", "replace")
        date = _u16(data, position + 10)
        time = _u16(data, position + 12)
        files.append({
            "name": name,
            "size": _u32(data, position),
            "folder_index": _u16(data, position + 8),
            "attributes": _hex(_u16(data, position + 14), 4),
            "timestamp": (
                f"{1980 + (date >> 9)}-{(date >> 5) & 0xF:02d}-{date & 0x1F:02d} "
                f"{time >> 11:02d}:{(time >> 5) & 0x3F:02d}"
            ),
        })
        position = end + 1
    doc["files"] = files
    return doc


# -- Converter classes --------------------------------------------------------------

class _BinMetaConverter(Converter):
    """Shared plumbing for input-only binary metadata readers."""

    cost = 3
    requires: tuple[str, ...] = ()

    def __init__(self, fmt: str, label: str, note: str) -> None:
        self.name = f"{fmt}-meta"
        self.sources = frozenset({fmt})
        self.targets = frozenset(_REPORT_TARGETS)
        self.pairs = frozenset((fmt, target) for target in _REPORT_TARGETS)
        self.note = note
        self._fmt = fmt
        self._label = label

    def run(self, source: Path, target: Path, ctx: ConvertContext) -> None:
        data = source.read_bytes()
        document = self._parse(source, data)
        document.setdefault("format", self._fmt)
        _report.write_report(target, document, ctx.target_ext(target), title=self._label)

    def _parse(self, source: Path, data: bytes) -> dict[str, Any]:
        raise NotImplementedError


class ExeConverter(_BinMetaConverter):
    def __init__(self) -> None:
        super().__init__(
            "exe", "PE/COFF executable",
            "Inspect DOS/PE headers, machine, subsystem and section table of "
            "PE/COFF executables (exe, dll, ocx, cpl, sys) as JSON, CSV, TSV, "
            "Markdown or text (input only)",
        )

    def _parse(self, source: Path, data: bytes) -> dict[str, Any]:
        return _parse_pe(data)


class ElfConverter(_BinMetaConverter):
    def __init__(self) -> None:
        super().__init__(
            "elf", "ELF object",
            "Inspect ELF identification, entry point, program headers and "
            "section table as JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, source: Path, data: bytes) -> dict[str, Any]:
        return _parse_elf(data)


class MachoConverter(_BinMetaConverter):
    def __init__(self) -> None:
        super().__init__(
            "macho", "Mach-O binary",
            "Inspect Mach-O headers, load commands and fat multi-architecture "
            "slices as JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, source: Path, data: bytes) -> dict[str, Any]:
        return _parse_macho(data)


class WasmConverter(_BinMetaConverter):
    def __init__(self) -> None:
        super().__init__(
            "wasm", "WebAssembly module",
            "Inspect the WebAssembly binary version and section layout as "
            "JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, source: Path, data: bytes) -> dict[str, Any]:
        return _parse_wasm(data)


class ClassConverter(_BinMetaConverter):
    def __init__(self) -> None:
        super().__init__(
            "class", "Java class file",
            "Inspect Java class file version, constant pool size, class name, "
            "access flags and member counts as JSON, CSV, TSV, Markdown or "
            "text (input only)",
        )

    def _parse(self, source: Path, data: bytes) -> dict[str, Any]:
        return _parse_class(data)


class LnkConverter(_BinMetaConverter):
    def __init__(self) -> None:
        super().__init__(
            "lnk", "Windows ShellLink",
            "Inspect Windows .lnk shortcuts: flags, timestamps, link info and "
            "target strings as JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, source: Path, data: bytes) -> dict[str, Any]:
        return _parse_lnk(data)


class DcmConverter(_BinMetaConverter):
    def __init__(self) -> None:
        super().__init__(
            "dcm", "DICOM file meta",
            "Inspect the DICOM file meta group (transfer syntax, SOP class, "
            "implementation) as JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, source: Path, data: bytes) -> dict[str, Any]:
        return _parse_dcm(data)


class SwfConverter(_BinMetaConverter):
    def __init__(self) -> None:
        super().__init__(
            "swf", "SWF animation",
            "Inspect SWF version, stage rectangle, frame rate and tag layout "
            "as JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, source: Path, data: bytes) -> dict[str, Any]:
        return _parse_swf(data)


class JxlConverter(_BinMetaConverter):
    def __init__(self) -> None:
        super().__init__(
            "jxl", "JPEG XL",
            "Inspect JPEG XL containers (ISOBMFF boxes) and naked codestreams "
            "as JSON, CSV, TSV, Markdown or text (input only)",
        )

    def _parse(self, source: Path, data: bytes) -> dict[str, Any]:
        return _parse_jxl(data)


class XcfConverter(_BinMetaConverter):
    def __init__(self) -> None:
        super().__init__(
            "xcf", "GIMP XCF image",
            "Inspect GIMP XCF headers: version, dimensions, base type, "
            "properties and layer pointers as JSON, CSV, TSV, Markdown or "
            "text (input only)",
        )

    def _parse(self, source: Path, data: bytes) -> dict[str, Any]:
        return _parse_xcf(data)


class DtaConverter(_BinMetaConverter):
    def __init__(self) -> None:
        super().__init__(
            "dta", "Stata dataset",
            "Inspect Stata .dta datasets (releases 113-118): byte order, "
            "variable and observation counts as JSON, CSV, TSV, Markdown or "
            "text (input only)",
        )

    def _parse(self, source: Path, data: bytes) -> dict[str, Any]:
        return _parse_dta(data)


class DmgConverter(_BinMetaConverter):
    def __init__(self) -> None:
        super().__init__(
            "dmg", "Apple disk image",
            "Inspect Apple UDIF (DMG) koly trailers: fork offsets, lengths, "
            "segment ID and checksum as JSON, CSV, TSV, Markdown or text "
            "(input only)",
        )

    def _parse(self, source: Path, data: bytes) -> dict[str, Any]:
        return _parse_dmg(source)


class CabConverter(_BinMetaConverter):
    def __init__(self) -> None:
        super().__init__(
            "cab", "CAB cabinet",
            "Inspect Microsoft CAB cabinets: version, compression per folder "
            "and the stored file table as JSON, CSV, TSV, Markdown or text "
            "(input only)",
        )

    def _parse(self, source: Path, data: bytes) -> dict[str, Any]:
        return _parse_cab(data)


register(ExeConverter())
register(ElfConverter())
register(MachoConverter())
register(WasmConverter())
register(ClassConverter())
register(LnkConverter())
register(DcmConverter())
register(SwfConverter())
register(JxlConverter())
register(XcfConverter())
register(DtaConverter())
register(DmgConverter())
register(CabConverter())
