"""Lossless, pure-stdlib Protobuf wire-format parser, patcher, and serializer.

Preserves every unknown field byte-for-byte in its original order so binary
Protobuf blobs (e.g. Antigravity trajectory_metadata_blob, raw_summary, and
agyhub_summaries_proto.pb) can be updated safely without `.proto` schemas.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass
class ProtoField:
    field_num: int
    wire_type: int
    raw_value: bytes  # for wire_type=2: payload ONLY (without length varint); for 0/1/5: exact value bytes


def encode_varint(value: int) -> bytes:
    if value < 0:
        # Protobuf uses 64-bit two's complement for negative varints
        value &= (1 << 64) - 1
    out = bytearray()
    while True:
        b = value & 0x7F
        value >>= 7
        if value:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def decode_varint(data: bytes | memoryview, pos: int) -> tuple[int, int]:
    val = 0
    shift = 0
    n = len(data)
    while pos < n:
        b = data[pos]
        pos += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            return val, pos
        shift += 7
        if shift > 70:
            raise ValueError("Malformed protobuf varint (>10 bytes)")
    raise ValueError("Truncated protobuf varint")


def parse_fields(blob: bytes) -> list[ProtoField]:
    """Parse raw protobuf bytes into an ordered list of ProtoField objects."""
    mv = memoryview(blob)
    n = len(mv)
    pos = 0
    fields: list[ProtoField] = []
    while pos < n:
        tag, pos = decode_varint(mv, pos)
        field_num = tag >> 3
        wire_type = tag & 0x7
        if field_num == 0:
            raise ValueError(f"Invalid protobuf field number 0 at offset {pos}")
        if wire_type == 0:
            start = pos
            _, pos = decode_varint(mv, pos)
            fields.append(ProtoField(field_num, 0, bytes(mv[start:pos])))
        elif wire_type == 1:
            if pos + 8 > n:
                raise ValueError("Truncated fixed64 field")
            fields.append(ProtoField(field_num, 1, bytes(mv[pos : pos + 8])))
            pos += 8
        elif wire_type == 2:
            length, pos = decode_varint(mv, pos)
            if pos + length > n:
                raise ValueError("Truncated length-delimited field")
            fields.append(ProtoField(field_num, 2, bytes(mv[pos : pos + length])))
            pos += length
        elif wire_type == 5:
            if pos + 4 > n:
                raise ValueError("Truncated fixed32 field")
            fields.append(ProtoField(field_num, 5, bytes(mv[pos : pos + 4])))
            pos += 4
        else:
            raise ValueError(f"Unsupported protobuf wire type {wire_type} for field {field_num}")
    return fields


def encode_fields(fields: list[ProtoField]) -> bytes:
    """Serialize ProtoField objects back into wire format."""
    parts: list[bytes] = []
    for f in fields:
        parts.append(encode_varint((f.field_num << 3) | f.wire_type))
        if f.wire_type == 2:
            parts.append(encode_varint(len(f.raw_value)))
            parts.append(f.raw_value)
        else:
            parts.append(f.raw_value)
    return b"".join(parts)


def get_string_field(blob: bytes, field_num: int) -> str | None:
    for f in parse_fields(blob):
        if f.field_num == field_num and f.wire_type == 2:
            return f.raw_value.decode("utf-8", errors="replace")
    return None


def get_bytes_field(blob: bytes, field_num: int) -> bytes | None:
    for f in parse_fields(blob):
        if f.field_num == field_num and f.wire_type == 2:
            return f.raw_value
    return None


def get_all_bytes_fields(blob: bytes, field_num: int) -> list[bytes]:
    return [f.raw_value for f in parse_fields(blob) if f.field_num == field_num and f.wire_type == 2]


def make_string_field(field_num: int, value: str) -> ProtoField:
    return ProtoField(field_num, 2, value.encode("utf-8"))


def make_bytes_field(field_num: int, value: bytes) -> ProtoField:
    return ProtoField(field_num, 2, value)


def set_bytes_field(
    blob: bytes,
    field_num: int,
    new_value: bytes,
    *,
    replace_all: bool = True,
    insert_if_missing: bool = True,
) -> bytes:
    """Replace length-delimited field(s) matching `field_num`, preserving all other fields."""
    fields = parse_fields(blob)
    out: list[ProtoField] = []
    replaced = False
    for f in fields:
        if f.field_num == field_num and f.wire_type == 2:
            if not replaced:
                out.append(ProtoField(field_num, 2, new_value))
                replaced = True
            elif not replace_all:
                out.append(f)
            # else: drop duplicate repeated instances if consolidating into single workspace
        else:
            out.append(f)
    if not replaced and insert_if_missing:
        out.append(ProtoField(field_num, 2, new_value))
    return encode_fields(out)


def set_string_field(
    blob: bytes,
    field_num: int,
    new_value: str,
    *,
    replace_all: bool = True,
    insert_if_missing: bool = True,
) -> bytes:
    return set_bytes_field(
        blob,
        field_num,
        new_value.encode("utf-8"),
        replace_all=replace_all,
        insert_if_missing=insert_if_missing,
    )


def transform_submessage(
    blob: bytes,
    field_num: int,
    fn: Callable[[bytes], bytes],
) -> bytes:
    """Apply `fn` to every length-delimited submessage at `field_num`."""
    fields = parse_fields(blob)
    out: list[ProtoField] = []
    for f in fields:
        if f.field_num == field_num and f.wire_type == 2:
            out.append(ProtoField(field_num, 2, fn(f.raw_value)))
        else:
            out.append(f)
    return encode_fields(out)


def transform_map_entries(
    blob: bytes,
    entry_field_num: int,
    key_matcher: Callable[[str], bool],
    value_transform: Callable[[str, bytes], bytes],
) -> tuple[bytes, int]:
    """Patch entries in a protobuf map<string, Message> field (f1=key, f2=value)."""
    fields = parse_fields(blob)
    out: list[ProtoField] = []
    changed = 0
    for f in fields:
        if f.field_num == entry_field_num and f.wire_type == 2:
            entry_fields = parse_fields(f.raw_value)
            key = None
            for ef in entry_fields:
                if ef.field_num == 1 and ef.wire_type == 2:
                    key = ef.raw_value.decode("utf-8", errors="replace")
                    break
            if key is not None and key_matcher(key):
                new_ef: list[ProtoField] = []
                for ef in entry_fields:
                    if ef.field_num == 2 and ef.wire_type == 2:
                        new_val = value_transform(key, ef.raw_value)
                        if new_val != ef.raw_value:
                            changed += 1
                        new_ef.append(ProtoField(2, 2, new_val))
                    else:
                        new_ef.append(ef)
                out.append(ProtoField(entry_field_num, 2, encode_fields(new_ef)))
            else:
                out.append(f)
        else:
            out.append(f)
    return encode_fields(out), changed
