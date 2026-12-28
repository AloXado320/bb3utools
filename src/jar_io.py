import os
import struct
import zipfile
from typing import Dict, List, Optional, Sequence, Tuple

from parser import (
    parse_bb3u_header,
    read_multipart_archive_bytes,
    write_multipart_archive_bytes,
)


class JarSession:
    """In-memory JAR editor supporting BB3U multipart container archives and signature stripping."""

    def __init__(self, jar_path: str) -> None:
        self.jar_path = jar_path
        self._order: List[str] = []
        self._files: Dict[str, bytes] = {}
        self._name_map: Dict[str, str] = {}

        with zipfile.ZipFile(jar_path, "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                name = info.filename
                self._order.append(name)
                self._files[name] = zf.read(name)
                self._name_map[name.lstrip("/").lower()] = name

    def is_bbd2_engine_jar(self) -> bool:
        """Detect legacy 128x160 BB3U builds powered by the BBD2 engine (/l, /si flat header)."""
        if self.resolve_name("l") is None or self.resolve_name("si") is None:
            return False
        if any(self.resolve_name(k) is not None for k in ("14", "16", "19", "22", "23")):
            return False
        raw = self.read_file("l")
        if len(raw) < 10:
            return False
        w = struct.unpack_from("<H", raw, 0)[0]
        if w < 2 or 2 + 4 * w > len(raw):
            return False
        first_off = struct.unpack_from("<I", raw, 2)[0]
        last_off = struct.unpack_from("<I", raw, 2 + 4 * (w - 1))[0]
        return first_off == 0 and (2 + 4 * w + last_off == len(raw))

    def list_files(self) -> List[str]:
        return list(self._order)

    def resolve_name(self, logical_name: str) -> Optional[str]:
        return self._name_map.get(logical_name.lstrip("/").lower())

    def read_file(self, name: str) -> bytes:
        actual = self.resolve_name(name)
        if actual is None:
            raise KeyError("File '%s' not found in JAR." % name)
        return self._files[actual]

    def write_file(self, name: str, data: bytes) -> str:
        actual = self.resolve_name(name)
        if actual is None:
            actual = name.lstrip("/")
            self._order.append(actual)
            self._name_map[actual.lower()] = actual
        self._files[actual] = bytes(data)
        return actual

    def delete_file(self, name: str) -> bool:
        actual = self.resolve_name(name)
        if actual is None:
            return False
        self._files.pop(actual, None)
        self._name_map.pop(actual.lstrip("/").lower(), None)
        if actual in self._order:
            self._order.remove(actual)
        return True

    def read_multipart_archive(
        self, logical_name: str
    ) -> Tuple[str, List[bytes], List[int], List[int]]:
        """Read a BB3U base archive and all its split parts (.1, .2, ...)."""
        actual = self.resolve_name(logical_name)
        if actual is None:
            raise KeyError("Archive '%s' not found in JAR." % logical_name)
        base_raw = self._files[actual]
        _, num_parts, _ = parse_bb3u_header(base_raw)
        parts = [base_raw]
        for w in range(1, num_parts):
            p_actual = self.resolve_name("%s.%d" % (actual, w))
            if p_actual is None:
                raise KeyError("Missing split archive part '%s.%d'." % (actual, w))
            parts.append(self._files[p_actual])
        payloads, part_starts, prefixes = read_multipart_archive_bytes(parts, return_meta=True)
        return actual, payloads, part_starts, prefixes

    def write_multipart_archive(
        self,
        logical_name: str,
        payloads: Sequence[bytes],
        part_starts: Optional[Sequence[int]] = None,
        prefixes: Optional[Sequence[int]] = None,
    ) -> None:
        """Write a BB3U base archive and its split parts back into the JAR session."""
        actual = self.resolve_name(logical_name) or logical_name.lstrip("/")
        part_blobs = write_multipart_archive_bytes(payloads, part_starts=part_starts, prefixes=prefixes)
        for w, blob in enumerate(part_blobs):
            target = actual if w == 0 else "%s.%d" % (actual, w)
            self.write_file(target, blob)

        # Remove any stale extra parts if part count shrank
        w = len(part_blobs)
        while self.resolve_name("%s.%d" % (actual, w)) is not None:
            self.delete_file("%s.%d" % (actual, w))
            w += 1

    def save_jar(self, output_path: str, strip_signatures: bool = True) -> List[str]:
        stripped: List[str] = []
        parent = os.path.dirname(os.path.abspath(output_path))
        if parent:
            os.makedirs(parent, exist_ok=True)

        with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for name in self._order:
                low = name.upper()
                if strip_signatures and low.startswith("META-INF/") and low.endswith((".SF", ".RSA", ".DSA")):
                    stripped.append(name)
                    continue
                zf.writestr(name, self._files[name])
        return stripped
