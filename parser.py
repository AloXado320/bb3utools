import argparse
import json
import lzma
import os
import re
import struct
import sys
import traceback
import zipfile
from typing import Dict, List, Optional, Sequence, Tuple


MANIFEST_FILENAME = "manifest.json"
JAR_MANIFEST_FILENAME = "jar_manifest.json"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

# Known BB3U logical base archives (in display order; discovery also detects any other)
KNOWN_ARCHIVES: Tuple[str, ...] = (
    "/2",
    "/3",
    "/4",
    "/5",
    "/6",
    "/7",
    "/8",
    "/9",
    "/10",
    "/11",
    "/12",
    "/13",
    "/14",
    "/15",
    "/16",
    "/EN",
    "/FR",
    "/DE",
    "/ES",
    "/IT",
    "/PT",
    "/RU",
    "/PL",
    "/CZ",
    "/TR",
    "/CN",
    "/JP",
    "/KR",
)

_PART_RE = re.compile(r"^(.+)\.(\d+)$")


def detect_extension(data: bytes) -> str:
    """Detect common media headers; fallback to .bin for proprietary Gameloft data."""
    if data.startswith(b"MThd"):
        return ".mid"
    if data.startswith(b"RIFF"):
        return ".wav"
    if data.startswith(b"#!AMR"):
        return ".amr"
    if data.startswith(b"MMMD"):
        return ".mmf"
    if data.startswith(PNG_SIGNATURE):
        return ".png"
    return ".bin"


def parse_bb3u_header(raw: bytes) -> Tuple[int, int, List[int]]:
    """Parse BB3U base archive header -> (total_entries, num_parts, part_starts)."""
    if len(raw) < 6:
        raise ValueError("Archive buffer is too small for a BB3U header.")
    total_entries, num_parts = struct.unpack_from("<HH", raw, 0)
    if total_entries == 0 or num_parts == 0 or num_parts > 64:
        raise ValueError(
            "Invalid BB3U header (total_entries=%d, num_parts=%d)." % (total_entries, num_parts)
        )
    header_end = 4 + (num_parts * 2)
    if len(raw) < header_end:
        raise ValueError("Archive buffer truncated inside part_starts table.")
    part_starts = list(struct.unpack_from("<%dH" % num_parts, raw, 4))
    if part_starts[0] != 0:
        raise ValueError("First part start must be 0, got %d." % part_starts[0])
    for i in range(1, num_parts):
        if part_starts[i] < part_starts[i - 1] or part_starts[i] > total_entries:
            raise ValueError("Non-monotonic part_starts: %r" % (part_starts,))
    return total_entries, num_parts, part_starts


def _read_part_entries(
    part_raw: bytes,
    entry_count: int,
    offset_table_pos: int,
) -> Tuple[List[bytes], List[int]]:
    """Read entry payloads and 1-byte prefixes from a single BB3U archive part."""
    num_offsets = entry_count + 1
    table_end = offset_table_pos + (num_offsets * 4)
    if len(part_raw) < table_end:
        raise ValueError(
            "Part buffer too small for offset table (%d < %d)." % (len(part_raw), table_end)
        )

    offsets = struct.unpack_from("<%dI" % num_offsets, part_raw, offset_table_pos)
    payloads: List[bytes] = []
    prefixes: List[int] = []
    total_len = len(part_raw)

    for idx in range(entry_count):
        start = offsets[idx]
        end = offsets[idx + 1]
        if end < start or end > total_len:
            raise ValueError(
                "Invalid entry bounds at local index %d: %d..%d (file size %d)."
                % (idx, start, end, total_len)
            )
        size = end - start
        if size == 0:
            payloads.append(b"")
            prefixes.append(0)
        else:
            pref = part_raw[start]
            blob = part_raw[start + 1 : end]
            if pref >= 127 and len(blob) >= 13:
                try:
                    blob = lzma.decompress(blob, format=lzma.FORMAT_ALONE)
                    pref -= 127
                except Exception:
                    pass
            prefixes.append(pref)
            payloads.append(blob)

    return payloads, prefixes


def read_multipart_archive_bytes(
    part_blobs: Sequence[bytes],
    return_meta: bool = False,
):
    """Parse a BB3U single- or multi-part archive from a list of raw part byte buffers."""
    if not part_blobs:
        raise ValueError("No archive part buffers provided.")

    base_raw = part_blobs[0]
    total_entries, num_parts, part_starts = parse_bb3u_header(base_raw)
    if len(part_blobs) < num_parts:
        raise ValueError(
            "Archive declares %d parts, but only %d were provided." % (num_parts, len(part_blobs))
        )

    all_payloads: List[bytes] = []
    all_prefixes: List[int] = []

    for part_idx in range(num_parts):
        p_start = part_starts[part_idx]
        p_end = total_entries if part_idx == num_parts - 1 else part_starts[part_idx + 1]
        count = p_end - p_start
        table_pos = (4 + num_parts * 2) if part_idx == 0 else 0
        payloads, prefixes = _read_part_entries(part_blobs[part_idx], count, table_pos)
        all_payloads.extend(payloads)
        all_prefixes.extend(prefixes)

    if return_meta:
        return all_payloads, part_starts, all_prefixes
    return all_payloads


def read_archive_bytes(raw: bytes) -> List[bytes]:
    """Parse a single-part BB3U archive buffer."""
    return read_multipart_archive_bytes([raw])


def write_multipart_archive_bytes(
    payloads: Sequence[bytes],
    part_starts: Optional[Sequence[int]] = None,
    prefixes: Optional[Sequence[int]] = None,
) -> List[bytes]:
    """Serialize payloads into one or more BB3U archive part byte buffers."""
    total_entries = len(payloads)
    if part_starts is None or len(part_starts) == 0:
        starts = [0]
    else:
        starts = [int(s) for s in part_starts if 0 <= int(s) <= total_entries]
        if not starts or starts[0] != 0:
            starts = [0]
    num_parts = len(starts)

    if prefixes is None or len(prefixes) < total_entries:
        pref_list = list(prefixes or []) + [0] * (total_entries - len(prefixes or []))
    else:
        pref_list = [int(p) & 0xFF for p in prefixes[:total_entries]]

    part_outputs: List[bytes] = []
    for part_idx in range(num_parts):
        p_start = starts[part_idx]
        p_end = total_entries if part_idx == num_parts - 1 else starts[part_idx + 1]
        part_payloads = payloads[p_start:p_end]
        part_prefs = pref_list[p_start:p_end]
        count = len(part_payloads)

        out = bytearray()
        if part_idx == 0:
            out.extend(struct.pack("<HH", total_entries, num_parts))
            out.extend(struct.pack("<%dH" % num_parts, *starts))
            table_pos = len(out)
        else:
            table_pos = 0

        data_start = table_pos + ((count + 1) * 4)
        offsets: List[int] = [data_start]
        cur = data_start
        for blob in part_payloads:
            if blob:
                cur += 1 + len(blob)
            offsets.append(cur)

        out.extend(struct.pack("<%dI" % (count + 1), *offsets))
        for blob, pref in zip(part_payloads, part_prefs):
            if blob:
                out.append(pref & 0xFF)
                out.extend(blob)

        part_outputs.append(bytes(out))

    return part_outputs


def is_bb3u_archive(raw: bytes, zf: Optional[zipfile.ZipFile] = None, jar_name: str = "") -> bool:
    """Return True if raw bytes look like a valid BB3U base container archive."""
    if len(raw) < 14 or raw.startswith(PNG_SIGNATURE):
        return False
    try:
        total_entries, num_parts, part_starts = parse_bb3u_header(raw)
        if total_entries > 4096:
            return False
        part0_count = total_entries if num_parts == 1 else part_starts[1]
        table_pos = 4 + (num_parts * 2)
        payloads, _ = _read_part_entries(raw, part0_count, table_pos)
        if num_parts > 1 and zf is not None and jar_name:
            names_set = set(zf.namelist())
            for w in range(1, num_parts):
                p_name = "%s.%d" % (jar_name, w)
                if p_name not in names_set:
                    return False
        return len(payloads) > 0 or total_entries > 0
    except Exception:
        return False


def discover_jar_archives(jar_path: str) -> List[str]:
    """List logical BB3U base archive names (e.g. '/2', '/11', '/14', '/EN') inside a JAR."""
    found: List[str] = []
    seen = set()
    with zipfile.ZipFile(jar_path, "r") as zf:
        names = zf.namelist()
        by_logical = {
            "/" + n.lstrip("/").lower(): n for n in names if not n.endswith("/")
        }

        for logical in KNOWN_ARCHIVES:
            actual = by_logical.get(logical.lower())
            if actual is None:
                continue
            raw = zf.read(actual)
            if is_bb3u_archive(raw, zf=zf, jar_name=actual):
                found.append("/" + actual.lstrip("/"))
                seen.add(actual)

        for name in names:
            if name.endswith("/") or name in seen:
                continue
            low = name.lower()
            if low.endswith((".class", ".png", ".mf", ".sf", ".rsa", ".dsa")):
                continue
            if _PART_RE.match(name):
                continue
            raw = zf.read(name)
            if is_bb3u_archive(raw, zf=zf, jar_name=name):
                found.append("/" + name.lstrip("/"))
                seen.add(name)

    return found


def read_jar_archive(zf: zipfile.ZipFile, base_name: str) -> Tuple[List[bytes], List[int], List[int]]:
    """Read a base archive and all its numbered .1, .2, ... parts from an open ZipFile."""
    clean = base_name.lstrip("/")
    names_map = {n.lstrip("/").lower(): n for n in zf.namelist() if not n.endswith("/")}
    actual = names_map.get(clean.lower())
    if actual is None:
        raise FileNotFoundError("Archive '%s' not found in JAR." % base_name)

    base_raw = zf.read(actual)
    _, num_parts, _ = parse_bb3u_header(base_raw)
    parts = [base_raw]
    for w in range(1, num_parts):
        part_key = ("%s.%d" % (clean, w)).lower()
        p_actual = names_map.get(part_key)
        if p_actual is None:
            raise FileNotFoundError("Missing archive part '%s.%d' in JAR." % (base_name, w))
        parts.append(zf.read(p_actual))

    return read_multipart_archive_bytes(parts, return_meta=True)


def extract_archive(archive_path: str, output_dir: Optional[str] = None) -> None:
    """Extract a single or multi-part BB3U container archive from disk."""
    with open(archive_path, "rb") as f:
        base_raw = f.read()
    _, num_parts, _ = parse_bb3u_header(base_raw)
    part_blobs = [base_raw]
    for w in range(1, num_parts):
        part_path = "%s.%d" % (archive_path, w)
        if not os.path.isfile(part_path):
            raise FileNotFoundError("Missing split archive part: '%s'" % part_path)
        with open(part_path, "rb") as pf:
            part_blobs.append(pf.read())

    entries, part_starts, prefixes = read_multipart_archive_bytes(part_blobs, return_meta=True)
    if output_dir is None:
        output_dir = "%s_extracted" % os.path.splitext(archive_path)[0]
    os.makedirs(output_dir, exist_ok=True)

    pad = max(2, len(str(max(0, len(entries) - 1))))
    file_list: List[Optional[str]] = []
    extracted = 0

    for idx, blob in enumerate(entries):
        if not blob:
            file_list.append(None)
            print("[%0*d] Empty placeholder (null)" % (pad, idx))
            continue
        ext = detect_extension(blob)
        fname = "entry_%0*d%s" % (pad, idx, ext)
        with open(os.path.join(output_dir, fname), "wb") as ef:
            ef.write(blob)
        file_list.append(fname)
        extracted += 1
        print("[%0*d] Extracted: %s (%d bytes, prefix=0x%02X)" % (pad, idx, fname, len(blob), prefixes[idx]))

    manifest = {
        "format": "bb3u",
        "part_starts": part_starts,
        "prefixes": prefixes,
        "files": file_list,
    }
    mf_path = os.path.join(output_dir, MANIFEST_FILENAME)
    with open(mf_path, "w", encoding="utf-8") as mf:
        json.dump(manifest, mf, indent=2)

    print("\nDone: %d files extracted to '%s' (%d part(s))." % (extracted, output_dir, num_parts))


def extract_jar(jar_path: str, output_dir: Optional[str] = None) -> None:
    """Extract all BB3U multipart archives and standalone PNGs from a .jar file."""
    if not os.path.isfile(jar_path):
        raise FileNotFoundError("JAR file not found: '%s'" % jar_path)

    if output_dir is None:
        output_dir = "%s_extracted" % os.path.splitext(jar_path)[0]
    os.makedirs(output_dir, exist_ok=True)

    archives_dir = os.path.join(output_dir, "archives")
    images_dir = os.path.join(output_dir, "images")
    os.makedirs(archives_dir, exist_ok=True)
    os.makedirs(images_dir, exist_ok=True)

    jar_manifest: Dict[str, object] = {
        "format": "bb3u",
        "source_jar": os.path.basename(jar_path),
        "archives": [],
        "images": [],
    }

    archives = discover_jar_archives(jar_path)
    with zipfile.ZipFile(jar_path, "r") as zf:
        for logical in archives:
            clean = logical.lstrip("/")
            entries, part_starts, prefixes = read_jar_archive(zf, logical)
            sub_dir = os.path.join(archives_dir, clean)
            os.makedirs(sub_dir, exist_ok=True)

            pad = max(2, len(str(max(0, len(entries) - 1))))
            flist: List[Optional[str]] = []
            for idx, blob in enumerate(entries):
                if not blob:
                    flist.append(None)
                    continue
                ext = detect_extension(blob)
                fname = "entry_%0*d%s" % (pad, idx, ext)
                with open(os.path.join(sub_dir, fname), "wb") as ef:
                    ef.write(blob)
                flist.append(fname)

            manifest = {
                "format": "bb3u",
                "part_starts": part_starts,
                "prefixes": prefixes,
                "files": flist,
            }
            with open(os.path.join(sub_dir, MANIFEST_FILENAME), "w", encoding="utf-8") as mf:
                json.dump(manifest, mf, indent=2)

            jar_manifest["archives"].append({
                "jar_name": clean,
                "dir": os.path.join("archives", clean),
                "count": len(entries),
                "parts": len(part_starts),
            })
            print("[ARC] /%s -> %d entries (%d part(s))" % (clean, len(entries), len(part_starts)))

        for info in zf.infolist():
            if info.is_dir():
                continue
            name = info.filename
            if name.lower().endswith((".class", ".mf", ".sf", ".rsa", ".dsa")):
                continue
            raw = zf.read(name)
            if raw.startswith(PNG_SIGNATURE):
                rel = name.lstrip("/")
                if not rel.lower().endswith(".png"):
                    rel += ".png"
                target = os.path.join(images_dir, rel)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with open(target, "wb") as f:
                    f.write(raw)
                jar_manifest["images"].append({"jar_name": name, "file": os.path.join("images", rel)})
                print("[PNG] %s -> %s (%d bytes)" % (name, rel, len(raw)))

    mf_path = os.path.join(output_dir, JAR_MANIFEST_FILENAME)
    with open(mf_path, "w", encoding="utf-8") as f:
        json.dump(jar_manifest, f, indent=2)

    print(
        "\nDone: extracted %d archives and %d standalone PNGs to '%s'."
        % (len(jar_manifest["archives"]), len(jar_manifest["images"]), output_dir)
    )


def pack_archive(input_target: str, output_archive: str) -> None:
    """Repack an extracted folder or manifest.json into a BB3U single- or multi-part archive."""
    if os.path.isdir(input_target):
        base_dir = input_target
        manifest_path = os.path.join(base_dir, MANIFEST_FILENAME)
    elif os.path.isfile(input_target):
        manifest_path = input_target
        base_dir = os.path.dirname(os.path.abspath(manifest_path))
    else:
        raise FileNotFoundError("Directory or manifest not found: '%s'" % input_target)

    with open(manifest_path, "r", encoding="utf-8") as mf:
        data = json.load(mf)

    if isinstance(data, dict):
        items = data.get("files", [])
        part_starts = data.get("part_starts", [0])
        prefixes = data.get("prefixes")
    elif isinstance(data, list):
        items = data
        part_starts = [0]
        prefixes = None
    else:
        raise ValueError("Invalid manifest format in '%s'." % manifest_path)

    payloads: List[bytes] = []
    for idx, entry in enumerate(items):
        if entry is None or entry == "":
            payloads.append(b"")
            continue
        file_path = entry if os.path.isabs(entry) else os.path.join(base_dir, entry)
        if not os.path.isfile(file_path):
            raise FileNotFoundError("Missing file for index %d: '%s'" % (idx, file_path))
        with open(file_path, "rb") as ef:
            payloads.append(ef.read())

    part_blobs = write_multipart_archive_bytes(payloads, part_starts=part_starts, prefixes=prefixes)
    parent_dir = os.path.dirname(os.path.abspath(output_archive))
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)

    total_bytes = 0
    for w, blob in enumerate(part_blobs):
        out_path = output_archive if w == 0 else "%s.%d" % (output_archive, w)
        with open(out_path, "wb") as out_f:
            out_f.write(blob)
        total_bytes += len(blob)

    print(
        "Done: packed %d entries into %d part(s) at '%s' (%d bytes total)."
        % (len(payloads), len(part_blobs), output_archive, total_bytes)
    )


def list_jar_contents(jar_path: str) -> None:
    """List detected BB3U archives, part counts, and entry counts inside a .jar file."""
    archives = discover_jar_archives(jar_path)
    with zipfile.ZipFile(jar_path, "r") as zf:
        for logical in archives:
            entries, part_starts, _ = read_jar_archive(zf, logical)
            non_empty = sum(1 for e in entries if e)
            total_bytes = sum(len(e) for e in entries)
            print(
                "%-8s  %3d entries (%3d active)  %d part(s)  %7d payload bytes"
                % (logical, len(entries), non_empty, len(part_starts), total_bytes)
            )


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="parser.py",
        description="Block Breaker 3 Unlimited (BB3U) Multipart Archive & JAR Extractor/Repacker",
    )
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--extract", metavar="ARCHIVE", help="Extract a BB3U archive (and its .1/.2 parts).")
    action.add_argument("--extract-jar", metavar="JAR", help="Extract all BB3U archives and PNGs from a .jar.")
    action.add_argument("--list-jar", metavar="JAR", help="List detected BB3U container archives inside a .jar.")
    action.add_argument("--pack", metavar="INPUT", help="Pack a directory or manifest.json into a BB3U archive.")
    parser.add_argument("-o", "--output", metavar="PATH", help="Output directory or base archive path.")
    return parser


def main() -> None:
    parser = build_arg_parser()
    args = parser.parse_args()
    try:
        if args.extract:
            extract_archive(args.extract, args.output)
        elif args.extract_jar:
            extract_jar(args.extract_jar, args.output)
        elif args.list_jar:
            list_jar_contents(args.list_jar)
        elif args.pack:
            if not args.output:
                parser.error("--pack requires -o / --output <output_archive>.")
            pack_archive(args.pack, args.output)
    except Exception as exc:
        print("Error: %s" % exc)
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
