import re
import struct
from typing import List, Optional, Tuple


_HEX_TAG_RE = re.compile(r"<HEX:([0-9A-Fa-f]{2})>")


def decode_bb3u_string_bytes(raw: bytes) -> str:
    """Decode a BB3U UTF-8 string preserving non-printable control bytes as <HEX:XX> tags."""
    out: List[str] = []
    i = 0
    n = len(raw)
    while i < n:
        b = raw[i]
        if b == 0x0A:
            out.append("\n")
            i += 1
        elif b < 0x20 or b == 0x7F:
            out.append("<HEX:%02X>" % b)
            i += 1
        else:
            # Consume maximal contiguous UTF-8 printable span
            j = i
            while j < n and (raw[j] >= 0x20 and raw[j] != 0x7F):
                j += 1
            chunk = raw[i:j]
            try:
                out.append(chunk.decode("utf-8"))
            except UnicodeDecodeError:
                for cb in chunk:
                    if 0x20 <= cb < 0x7F:
                        out.append(chr(cb))
                    else:
                        out.append("<HEX:%02X>" % cb)
            i = j
    return "".join(out)


def encode_bb3u_string_bytes(text: str) -> bytes:
    """Encode a BB3U string (with <HEX:XX> tags) back to raw UTF-8 + control bytes."""
    out = bytearray()
    pos = 0
    for m in _HEX_TAG_RE.finditer(text):
        if m.start() > pos:
            out.extend(text[pos : m.start()].encode("utf-8"))
        out.append(int(m.group(1), 16))
        pos = m.end()
    if pos < len(text):
        out.extend(text[pos:].encode("utf-8"))
    return bytes(out)


class StringBank:
    """Represents a single BB3U string bank entry inside a language archive (e.g. /EN[2])."""

    def __init__(
        self,
        archive_name: str,
        entry_index: int,
        bank_id: int,
        strings: List[str],
    ) -> None:
        self.archive_name = archive_name
        self.entry_index = entry_index
        self.bank_id = bank_id
        self.strings = strings

    @property
    def id_base(self) -> int:
        return self.bank_id << 10

    @property
    def preview(self) -> str:
        for s in self.strings:
            clean = s.replace("\n", " ").strip()
            if clean and not clean.startswith("<HEX:"):
                return clean[:24]
        return ""


class StringArchiveModel:
    """Holds all decoded string banks across one or more language archives (/EN, /FR, ...)."""

    def __init__(self, banks: List[StringBank]) -> None:
        self.banks = banks


def is_bb3u_string_bank(blob: bytes) -> bool:
    """Return True if blob matches BB3U string bank format: u8 bank_id + u32 count + u32 end_offsets + data."""
    if len(blob) < 9:
        return False
    bank_id = blob[0]
    count = struct.unpack_from("<I", blob, 1)[0]
    if bank_id > 16 or count == 0 or count > 2048:
        return False
    header_end = 5 + (count * 4)
    if len(blob) < header_end:
        return False
    last_off = struct.unpack_from("<I", blob, header_end - 4)[0]
    return header_end + last_off == len(blob)


def decode_string_bank(archive_name: str, entry_index: int, blob: bytes) -> StringBank:
    """Decode a single BB3U string bank blob (k.a(int, byte[]) in k_ne600.java)."""
    if len(blob) < 5:
        raise ValueError("String bank blob too small.")
    bank_id = blob[0]
    count = struct.unpack_from("<I", blob, 1)[0]
    if count > 2048:
        raise ValueError("Unreasonable string bank count: %d" % count)

    header_end = 5 + (count * 4)
    if len(blob) < header_end:
        raise ValueError("String bank truncated in offset table.")

    end_offsets = struct.unpack_from("<%dI" % count, blob, 5)
    data = blob[header_end:]

    strings: List[str] = []
    prev = 0
    for idx, end in enumerate(end_offsets):
        if end < prev or end > len(data):
            raise ValueError("Invalid string offset at index %d (%d..%d)." % (idx, prev, end))
        strings.append(decode_bb3u_string_bytes(data[prev:end]))
        prev = end

    return StringBank(
        archive_name=archive_name,
        entry_index=entry_index,
        bank_id=bank_id,
        strings=strings,
    )


def encode_string_bank(bank: StringBank) -> bytes:
    """Serialize a StringBank back to BB3U binary format."""
    count = len(bank.strings)
    encoded = [encode_bb3u_string_bytes(s) for s in bank.strings]

    end_offsets: List[int] = []
    cur = 0
    for raw in encoded:
        cur += len(raw)
        end_offsets.append(cur)

    out = bytearray()
    out.append(bank.bank_id & 0xFF)
    out.extend(struct.pack("<I", count))
    if count > 0:
        out.extend(struct.pack("<%dI" % count, *end_offsets))
    for raw in encoded:
        out.extend(raw)
    return bytes(out)


def discover_string_banks(archive_buffers: dict) -> StringArchiveModel:
    """Scan all loaded archives for BB3U string banks (e.g. /EN[2], /FR[2], ...)."""
    banks: List[StringBank] = []
    for arch_name, entries in archive_buffers.items():
        for idx, blob in enumerate(entries):
            if blob and is_bb3u_string_bank(blob):
                try:
                    banks.append(decode_string_bank(arch_name, idx, blob))
                except Exception:
                    continue
    return StringArchiveModel(banks)
