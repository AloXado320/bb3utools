import struct
from typing import Dict, List, Optional, Sequence, Tuple

from Qt import QtCore, QtGui


# Standard Gameloft BSprite transforms (0..7)
_TRANS_FLIP_H = (1, 0, 3, 2, 6, 7, 4, 5)
_TRANS_FLIP_V = (2, 3, 0, 1, 5, 4, 7, 6)
_TRANS_ROT90 = (4, 5, 6, 7, 3, 2, 1, 0)

def _apply_transform(img: QtGui.QImage, transform: int) -> QtGui.QImage:
    t = transform & 7
    if t == 0 or img.isNull():
        return img
    if t == 1:
        return img.mirrored(True, False)
    if t == 2:
        return img.mirrored(False, True)
    if t == 3:
        return img.mirrored(True, True)
    # l_gt8000.java i[]={0,2,1,3,5,7,4,6}: 4=Rot90, 5=FlipH+Rot90, 6=FlipH+Rot270, 7=Rot270
    if t == 4:
        return img.transformed(QtGui.QTransform().rotate(90))
    if t == 5:
        return img.mirrored(True, False).transformed(QtGui.QTransform().rotate(90))
    if t == 6:
        return img.mirrored(True, False).transformed(QtGui.QTransform().rotate(270))
    return img.transformed(QtGui.QTransform().rotate(270))


def _argb_to_4444(argb: int) -> int:
    a = ((argb >> 24) & 0xFF) >> 4
    r = ((argb >> 16) & 0xFF) >> 4
    g = ((argb >> 8) & 0xFF) >> 4
    b = (argb & 0xFF) >> 4
    return (a << 12) | (r << 8) | (g << 4) | b


def _4444_to_argb(val: int) -> int:
    a = ((val >> 12) & 0xF) * 17
    r = ((val >> 8) & 0xF) * 17
    g = ((val >> 4) & 0xF) * 17
    b = (val & 0xF) * 17
    return (a << 24) | (r << 16) | (g << 8) | b


def _argb_to_565(argb: int) -> int:
    if ((argb >> 24) & 0xFF) < 128:
        return 0xF81F
    r = ((argb >> 16) & 0xFF) >> 3
    g = ((argb >> 8) & 0xFF) >> 2
    b = (argb & 0xFF) >> 3
    val = (r << 11) | (g << 5) | b
    return 0xF81E if val == 0xF81F else val


def _565_to_argb(val: int) -> int:
    if val == 0xF81F:
        return 0x00000000
    r = ((val >> 11) & 0x1F) << 3
    g = ((val >> 5) & 0x3F) << 2
    b = (val & 0x1F) << 3
    return 0xFF000000 | (r << 16) | (g << 8) | b


def _1555_to_argb(val: int) -> int:
    a = 0xFF if (val & 0x8000) else 0x00
    r = ((val >> 10) & 0x1F) << 3
    g = ((val >> 5) & 0x1F) << 3
    b = (val & 0x1F) << 3
    return (a << 24) | (r << 16) | (g << 8) | b


def is_valid_bsprite(raw: bytes) -> bool:
    """Heuristic check for a BB3U BSprite binary (f_ne600.java)."""
    if len(raw) < 16 or raw.startswith(b"\x89PNG"):
        return False
    try:
        ver, flags, num_mods = struct.unpack_from("<HIH", raw, 0)
        if ver > 0x0FFF or num_mods > 2048:
            return False
        if (flags & 0x21000000) == 0 and num_mods > 0:
            return False
        BSprite(raw)
        return True
    except Exception:
        return False


class BSprite:
    """Decoder, renderer, and lossless round-trip encoder for BB3U BSprite (f_ne600.java)."""

    def __init__(self, raw: bytes) -> None:
        self.raw = bytes(raw)
        self.version = 0
        self.flags = 0
        self.num_modules = 0

        # Module tables
        self.mod_type: List[int] = []
        self.mod_x: List[int] = []
        self.mod_y: List[int] = []
        self.mod_w: List[int] = []
        self.mod_h: List[int] = []
        self.mod_color: List[int] = []
        self.mod_extra: List[int] = []
        self.mod_extra_bytes: List[bytes] = []

        # Frame-modules
        self.fmod_id: List[int] = []
        self.fmod_ox: List[int] = []
        self.fmod_oy: List[int] = []
        self.fmod_flags: List[int] = []

        # Optional collision rects (flags & 0x8000)
        self.num_rects = 0
        self.rects_raw = b""
        self.frame_rect_counts: List[int] = []

        # Frames
        self.frame_fmod_count: List[int] = []
        self.frame_fmod_start: List[int] = []
        self.frame_bboxes_raw = b""

        # Anim-frames
        self.aframe_id: List[int] = []
        self.aframe_dur: List[int] = []
        self.aframe_ox: List[int] = []
        self.aframe_oy: List[int] = []
        self.aframe_flags: List[int] = []

        # Animations
        self.anim_aframe_count: List[int] = []
        self.anim_aframe_start: List[int] = []

        # Palettes & pixels
        self.pal_format = 17476
        self.num_palettes = 0
        self.num_colors = 0
        self.palettes: List[List[int]] = []
        self.data_format = 22018
        self.rle_mask = 0
        self.rle_shift = 0
        self.module_chunks: List[bytes] = []

        # Embedded PNG atlas data (flags & 0x20000000, optional multi-sheet 0x40000000)
        self.png_sheets: List[bytes] = []
        self.png_pal_blobs: List[bytes] = []
        self.png_sheet_colors: List[int] = []

        self._mod_cache: Dict[Tuple[int, int], QtGui.QImage] = {}
        self._sheet_cache: Dict[Tuple[int, int], QtGui.QImage] = {}
        self._parse(self.raw)

    @property
    def fmod_offset_bytes(self) -> int:
        return 2 if (self.flags & 0x400) != 0 else 1

    def _fmod_offset_limits(self) -> Tuple[int, int]:
        return (-32768, 32767) if (self.flags & 0x400) != 0 else (-128, 127)

    def _aframe_offset_limits(self) -> Tuple[int, int]:
        return (-32768, 32767) if (self.flags & 0x40000) != 0 else (-128, 127)

    def _parse(self, data: bytes) -> None:
        pos = 0
        self.version = struct.unpack_from("<H", data, pos)[0]
        pos += 2
        self.flags = struct.unpack_from("<I", data, pos)[0]
        pos += 4
        self.num_modules = struct.unpack_from("<H", data, pos)[0]
        pos += 2

        has_mod_xy = (self.flags & 0x20) != 0
        has_mod_xy8 = (not has_mod_xy) and ((self.flags & 0x02) != 0)
        has_mod_wh16 = (self.flags & 0x10) != 0
        has_mod_flag4 = (self.flags & 0x04) != 0

        # 1. Modules
        for _ in range(self.num_modules):
            mtype = data[pos]
            pos += 1
            mx = my = mw = mh = mcol = mext = 0
            extra_raw = b""
            has_wh = True
            if mtype == 0:
                if has_mod_flag4:
                    mext = data[pos]
                    pos += 1
                if has_mod_xy:
                    mx, my = struct.unpack_from("<hh", data, pos)
                    pos += 4
                elif has_mod_xy8:
                    mx = data[pos]
                    my = data[pos + 1]
                    pos += 2
            elif mtype in (255, 254, 248):
                mcol = struct.unpack_from("<I", data, pos)[0]
                pos += 4
            elif mtype == 253:
                pass
            elif mtype in (252, 251):
                mcol = struct.unpack_from("<I", data, pos)[0]
                pos += 4
            elif mtype in (250, 249):
                mcol = struct.unpack_from("<I", data, pos)[0]
                pos += 4
                has_wh = False
                extra_raw = data[pos : pos + 8]
                pos += 8
            elif mtype == 247:
                mcol = struct.unpack_from("<I", data, pos)[0]
                pos += 4
                extra_raw = data[pos : pos + 5]
                pos += 5

            if has_wh:
                if has_mod_wh16:
                    mw, mh = struct.unpack_from("<hh", data, pos)
                    pos += 4
                else:
                    mw = data[pos]
                    mh = data[pos + 1]
                    pos += 2

            if mtype in (252, 251):
                extra_raw = data[pos : pos + 4]
                pos += 4

            self.mod_type.append(mtype)
            self.mod_x.append(mx)
            self.mod_y.append(my)
            self.mod_w.append(mw)
            self.mod_h.append(mh)
            self.mod_color.append(mcol)
            self.mod_extra.append(mext)
            self.mod_extra_bytes.append(extra_raw)

        # 2. Frame-modules
        num_fmods = struct.unpack_from("<H", data, pos)[0]
        pos += 2
        wide = (self.flags & 0x400) != 0
        for _ in range(num_fmods):
            fid = data[pos]
            pos += 1
            if wide:
                ox, oy = struct.unpack_from("<hh", data, pos)
                pos += 4
            else:
                ox, oy = struct.unpack_from("<bb", data, pos)
                pos += 2
            fl = data[pos]
            pos += 1
            self.fmod_id.append(fid)
            self.fmod_ox.append(ox)
            self.fmod_oy.append(oy)
            self.fmod_flags.append(fl)

        # 3. Collision rects (optional)
        if (self.flags & 0x8000) != 0:
            self.num_rects = struct.unpack_from("<H", data, pos)[0]
            pos += 2
            rect_bytes = (self.num_rects * 8) if wide else (self.num_rects * 4)
            self.rects_raw = data[pos : pos + rect_bytes]
            pos += rect_bytes

        # 4. Frames
        num_frames = struct.unpack_from("<H", data, pos)[0]
        pos += 2
        for _ in range(num_frames):
            cnt = data[pos]
            start = struct.unpack_from("<H", data, pos + 1)[0]
            pos += 3
            self.frame_fmod_count.append(cnt)
            self.frame_fmod_start.append(start)
            if (self.flags & 0x8000) != 0:
                self.frame_rect_counts.append(data[pos])
                pos += 1

        if num_frames > 0 and (self.flags & 0x1000) == 0:
            bbox_len = (num_frames * 8) if wide else (num_frames * 4)
            self.frame_bboxes_raw = data[pos : pos + bbox_len]
            pos += bbox_len

        # 5. Anim-frames
        num_aframes = struct.unpack_from("<H", data, pos)[0]
        pos += 2
        af_wide = (self.flags & 0x40000) != 0
        for _ in range(num_aframes):
            af_id = data[pos]
            af_dur = data[pos + 1]
            pos += 2
            if af_wide:
                ox, oy = struct.unpack_from("<hh", data, pos)
                pos += 4
            else:
                ox, oy = struct.unpack_from("<bb", data, pos)
                pos += 2
            af_fl = data[pos]
            pos += 1
            self.aframe_id.append(af_id)
            self.aframe_dur.append(af_dur)
            self.aframe_ox.append(ox)
            self.aframe_oy.append(oy)
            self.aframe_flags.append(af_fl)

        # 6. Animations
        num_anims = struct.unpack_from("<H", data, pos)[0]
        pos += 2
        for _ in range(num_anims):
            cnt = data[pos]
            start = struct.unpack_from("<H", data, pos + 1)[0]
            pos += 3
            self.anim_aframe_count.append(cnt)
            self.anim_aframe_start.append(start)

        if self.num_modules <= 0:
            return

        if (self.flags & 0x20000000) != 0 and (self.flags & 0x01000000) == 0:
            multi = (self.flags & 0x40000000) != 0
            num_sheets = data[pos] if multi else 1
            if multi:
                pos += 1
            size_u32 = (self.flags & 0x80) != 0
            for _ in range(num_sheets):
                if multi:
                    pos += 4
                if size_u32:
                    plen = struct.unpack_from("<I", data, pos)[0]
                    pos += 4
                else:
                    plen = struct.unpack_from("<H", data, pos)[0]
                    pos += 2
                png_bytes = data[pos : pos + plen]
                pos += plen
                num_pals = data[pos]
                num_cols = data[pos + 1] or 256
                pos += 2
                n6 = num_cols * 3 + 4  # PLTE payload + CRC
                n5 = num_cols + 4      # tRNS payload + CRC
                n4 = n6 + n5
                pal0 = png_bytes[41 : 41 + n6] + png_bytes[41 + n6 + 8 : 41 + n6 + 8 + n5]
                extra_len = max(0, num_pals - 1) * n4
                extra = data[pos : pos + extra_len]
                pos += extra_len
                self.png_sheets.append(png_bytes)
                self.png_pal_blobs.append(pal0 + extra)
                self.png_sheet_colors.append(num_cols)
                self.num_palettes = num_pals
                self.num_colors = num_cols
            if self.png_sheets and self.png_pal_blobs:
                nc = self.png_sheet_colors[0]
                n6 = nc * 3 + 4
                n4 = n6 + nc + 4
                blob = self.png_pal_blobs[0]
                for pi in range(self.num_palettes):
                    base = pi * n4
                    plte = blob[base : base + nc * 3]
                    trns = blob[base + n6 : base + n6 + nc]
                    pal = []
                    for ci in range(nc):
                        a = trns[ci] if ci < len(trns) else 255
                        r, g, b = plte[ci * 3], plte[ci * 3 + 1], plte[ci * 3 + 2]
                        pal.append((a << 24) | (r << 16) | (g << 8) | b)
                    self.palettes.append(pal)
            return

        if (self.flags & 0x01000000) == 0:
            return

        # 7. Palettes
        self.pal_format = struct.unpack_from("<h", data, pos)[0]
        pos += 2
        self.num_palettes = data[pos]
        self.num_colors = data[pos + 1] or 256
        pos += 2

        for _ in range(self.num_palettes):
            pal: List[int] = []
            for _ in range(self.num_colors):
                if self.pal_format == -30584:  # 0x8888 ARGB8888
                    pal.append(struct.unpack_from("<I", data, pos)[0])
                    pos += 4
                elif self.pal_format == -30712:  # 0x8808 RGB888
                    r, g, b = data[pos], data[pos + 1], data[pos + 2]
                    pos += 3
                    rgb = r | (g << 8) | (b << 16)
                    pal.append(0x00000000 if rgb == 0xFF00FF else (0xFF000000 | rgb))
                else:
                    raw_c = struct.unpack_from("<H", data, pos)[0]
                    pos += 2
                    if self.pal_format == 17476:
                        pal.append(_4444_to_argb(raw_c))
                    elif self.pal_format == 25861:
                        pal.append(_565_to_argb(raw_c))
                    elif self.pal_format == 21781:
                        pal.append(_1555_to_argb(raw_c))
                    else:
                        pal.append(0xFF000000)
            self.palettes.append(pal)

        # 8. Pixel data
        self.data_format = struct.unpack_from("<h", data, pos)[0]
        pos += 2
        if self.data_format in (25840, -22976):
            v = self.num_colors - 1
            mask = 1
            shift = 0
            while v != 0:
                v >>= 1
                mask <<= 1
                shift += 1
            self.rle_mask = mask - 1
            self.rle_shift = shift

        size_u32 = (self.flags & 0x80) != 0
        for _ in range(self.num_modules):
            if size_u32:
                clen = struct.unpack_from("<I", data, pos)[0]
                pos += 4
            else:
                clen = struct.unpack_from("<H", data, pos)[0]
                pos += 2
            self.module_chunks.append(data[pos : pos + clen])
            pos += clen

    def to_bytes(self) -> bytes:
        out = bytearray()
        out.extend(struct.pack("<HIH", self.version, self.flags, self.num_modules))
        wide = (self.flags & 0x400) != 0

        for i in range(self.num_modules):
            mt = self.mod_type[i]
            out.append(mt & 0xFF)
            if mt == 0:
                out.extend(struct.pack("<hh", self.mod_x[i], self.mod_y[i]))
            elif mt == 254:
                out.extend(struct.pack("<I", self.mod_color[i] & 0xFFFFFFFF))
            out.extend(struct.pack("<hh", self.mod_w[i], self.mod_h[i]))

        out.extend(struct.pack("<H", len(self.fmod_id)))
        for i in range(len(self.fmod_id)):
            out.append(self.fmod_id[i] & 0xFF)
            if wide:
                out.extend(struct.pack("<hh", self.fmod_ox[i], self.fmod_oy[i]))
            else:
                out.append(self.fmod_ox[i] & 0xFF)
                out.append(self.fmod_oy[i] & 0xFF)
            out.append(self.fmod_flags[i] & 0xFF)

        if (self.flags & 0x8000) != 0:
            out.extend(struct.pack("<H", self.num_rects))
            out.extend(self.rects_raw)

        out.extend(struct.pack("<H", len(self.frame_fmod_count)))
        for i in range(len(self.frame_fmod_count)):
            out.append(self.frame_fmod_count[i] & 0xFF)
            out.extend(struct.pack("<H", self.frame_fmod_start[i] & 0xFFFF))
            if (self.flags & 0x8000) != 0:
                rc = self.frame_rect_counts[i] if i < len(self.frame_rect_counts) else 0
                out.append(rc & 0xFF)

        if len(self.frame_fmod_count) > 0 and (self.flags & 0x1000) == 0:
            out.extend(self.frame_bboxes_raw)

        out.extend(struct.pack("<H", len(self.aframe_id)))
        for i in range(len(self.aframe_id)):
            out.append(self.aframe_id[i] & 0xFF)
            out.append(self.aframe_dur[i] & 0xFF)
            out.extend(struct.pack("<hh", self.aframe_ox[i], self.aframe_oy[i]))
            out.append(self.aframe_flags[i] & 0xFF)

        out.extend(struct.pack("<H", len(self.anim_aframe_count)))
        for i in range(len(self.anim_aframe_count)):
            out.append(self.anim_aframe_count[i] & 0xFF)
            out.extend(struct.pack("<H", self.anim_aframe_start[i] & 0xFFFF))

        if self.num_modules > 0 and (self.flags & 0x1000000) != 0:
            out.extend(struct.pack("<HBB", self.pal_format, self.num_palettes, self.num_colors & 0xFF))
            for pal in self.palettes:
                for argb in pal:
                    if self.pal_format == 17476:
                        out.extend(struct.pack("<H", _argb_to_4444(argb)))
                    else:
                        out.extend(struct.pack("<H", _argb_to_565(argb)))
            out.extend(struct.pack("<H", self.data_format))
            for chunk in self.module_chunks:
                out.extend(struct.pack("<H", len(chunk)))
                out.extend(chunk)

        return bytes(out)

    def clear_cache(self) -> None:
        self._mod_cache.clear()
        self._sheet_cache.clear()

    def format_summary(self) -> str:
        if self.png_sheets:
            return "v%d | %d mods, %d frames, %d anims | %d pals x %d (PNG Atlas x%d)" % (
                self.version, self.num_modules, len(self.frame_fmod_count), len(self.anim_aframe_count), self.num_palettes, self.num_colors, len(self.png_sheets)
            )
        pf = "ARGB4444" if self.pal_format == 17476 else ("RGB565" if self.pal_format == 25861 else hex(self.pal_format))
        df_map = {25840: "I64RLE", 10225: "I256RLE", 5632: "4bpp", 1024: "2bpp", 512: "1bpp", 22018: "8bpp"}
        df = df_map.get(self.data_format, hex(self.data_format))
        return (
            "v%d | %d mods, %d frames, %d anims | %d pals x %d (%s, %s)"
            % (
                self.version,
                self.num_modules,
                len(self.frame_fmod_count),
                len(self.anim_aframe_count),
                self.num_palettes,
                self.num_colors,
                pf,
                df,
            )
        )

    def _decode_indices(self, mod_idx: int) -> List[int]:
        w = self.mod_w[mod_idx] & 0xFF
        h = self.mod_h[mod_idx] & 0xFF
        total = w * h
        if total <= 0 or mod_idx >= len(self.module_chunks):
            return []
        chunk = self.module_chunks[mod_idx]
        out: List[int] = []
        n = 0
        clen = len(chunk)
        fmt = self.data_format

        if fmt == 25840:
            mask = self.rle_mask
            shift = self.rle_shift
            while len(out) < total and n < clen:
                b = chunk[n]
                n += 1
                cidx = b & mask
                run = (b >> shift) + 1
                out.extend([cidx] * run)
        elif fmt == 10225:
            while len(out) < total and n < clen:
                b = chunk[n]
                n += 1
                if b > 127:
                    if n >= clen:
                        break
                    cidx = chunk[n]
                    n += 1
                    out.extend([cidx] * (b - 128))
                else:
                    out.append(b)
        elif fmt == 22258:  # I256RLE (l_gt8000.java)
            while len(out) < total and n < clen:
                b = struct.unpack_from("<b", chunk, n)[0]
                n += 1
                if b < 0:
                    cnt = b + 128
                    out.extend(chunk[n : n + cnt])
                    n += cnt
                else:
                    if n >= clen:
                        break
                    cidx = chunk[n]
                    n += 1
                    out.extend([cidx] * b)
        elif fmt == 5632:
            while len(out) < total and n < clen:
                b = chunk[n]
                n += 1
                out.append((b >> 4) & 0xF)
                out.append(b & 0xF)
        elif fmt == 1024:
            while len(out) < total and n < clen:
                b = chunk[n]
                n += 1
                out.extend([(b >> 6) & 3, (b >> 4) & 3, (b >> 2) & 3, b & 3])
        elif fmt == 512:
            while len(out) < total and n < clen:
                b = chunk[n]
                n += 1
                out.extend([(b >> s) & 1 for s in range(7, -1, -1)])
        elif fmt == 22018:
            out = list(chunk[:total])
        elif fmt == -23198:  # A256_I256
            for i in range(1, min(clen, total * 2), 2):
                out.append(chunk[i])
        elif fmt == -23978:  # A256_I256RLE (color indices stream)
            while len(out) < total and n < clen:
                b = chunk[n]
                n += 1
                if b > 127:
                    cnt = b - 128
                    out.extend(chunk[n : n + cnt])
                    n += cnt
                else:
                    if n >= clen:
                        break
                    out.extend([chunk[n]] * b)
                    n += 1

        if len(out) < total:
            out.extend([0] * (total - len(out)))
        return out[:total]

    def _encode_indices(self, indices: Sequence[int]) -> bytes:
        fmt = self.data_format
        out = bytearray()
        total = len(indices)

        if fmt == 25840:
            max_run = (255 >> self.rle_shift) + 1
            i = 0
            while i < total:
                c = indices[i] & self.rle_mask
                run = 1
                while i + run < total and run < max_run and (indices[i + run] & self.rle_mask) == c:
                    run += 1
                out.append(((run - 1) << self.rle_shift) | c)
                i += run
        elif fmt == 10225:
            i = 0
            while i < total:
                c = indices[i] & 0xFF
                run = 1
                while i + run < total and run < 127 and (indices[i + run] & 0xFF) == c:
                    run += 1
                if run > 1 or c > 127:
                    out.append(128 + run)
                    out.append(c)
                else:
                    out.append(c)
                i += run
        elif fmt == 5632:
            for i in range(0, total, 2):
                hi = indices[i] & 0xF
                lo = (indices[i + 1] & 0xF) if i + 1 < total else 0
                out.append((hi << 4) | lo)
        elif fmt == 1024:
            for i in range(0, total, 4):
                b = 0
                for k in range(4):
                    if i + k < total:
                        b |= (indices[i + k] & 3) << (6 - k * 2)
                out.append(b)
        elif fmt == 512:
            for i in range(0, total, 8):
                b = 0
                for k in range(8):
                    if i + k < total:
                        b |= (indices[i + k] & 1) << (7 - k)
                out.append(b)
        else:
            out.extend(c & 0xFF for c in indices)

        return bytes(out)

    def get_module_image(self, mod_idx: int, pal_idx: int = 0) -> QtGui.QImage:
        if not (0 <= mod_idx < self.num_modules):
            return QtGui.QImage()
        pal_idx = max(0, min(pal_idx, max(0, self.num_palettes - 1)))
        key = (mod_idx, pal_idx)
        cached = self._mod_cache.get(key)
        if cached is not None:
            return cached

        mtype = self.mod_type[mod_idx]
        w = self.mod_w[mod_idx]
        h = self.mod_h[mod_idx]
        if w <= 0 or h <= 0:
            return QtGui.QImage()

        if mtype == 254:
            img = QtGui.QImage(w, h, QtGui.QImage.Format_ARGB32)
            col = 0xFF000000 | (self.mod_color[mod_idx] & 0xFFFFFF)
            img.fill(col)
            self._mod_cache[key] = img
            return img

        if mtype == 0 and self.png_sheets:
            s_idx = self.mod_extra[mod_idx] if (self.flags & 0x40000000) != 0 else 0
            if not (0 <= s_idx < len(self.png_sheets)):
                return QtGui.QImage()
            s_key = (s_idx, pal_idx)
            sheet_img = self._sheet_cache.get(s_key)
            if sheet_img is None:
                png_buf = bytearray(self.png_sheets[s_idx])
                if pal_idx > 0 and s_idx < len(self.png_pal_blobs):
                    nc = self.png_sheet_colors[s_idx]
                    n6 = nc * 3 + 4
                    n5 = nc + 4
                    n4 = n6 + n5
                    blob = self.png_pal_blobs[s_idx]
                    off = pal_idx * n4
                    if off + n4 <= len(blob) and 41 + n6 + 8 + n5 <= len(png_buf):
                        png_buf[41 : 41 + n6] = blob[off : off + n6]
                        png_buf[41 + n6 + 8 : 41 + n6 + 8 + n5] = blob[off + n6 : off + n4]
                sheet_img = QtGui.QImage.fromData(bytes(png_buf), "PNG").convertToFormat(QtGui.QImage.Format_ARGB32)
                self._sheet_cache[s_key] = sheet_img
            img = sheet_img.copy(self.mod_x[mod_idx], self.mod_y[mod_idx], w, h)
            self._mod_cache[key] = img
            return img

        if mtype != 0 or not self.palettes:
            return QtGui.QImage()

        w &= 0xFF
        h &= 0xFF
        if w <= 0 or h <= 0:
            return QtGui.QImage()

        pal = self.palettes[pal_idx]
        chunk = self.module_chunks[mod_idx] if mod_idx < len(self.module_chunks) else b""
        buf = bytearray(w * h * 4)
        if self.data_format in (-23198, -23978):
            total = w * h
            alphas: List[int] = []
            cidxs: List[int] = []
            if self.data_format == -23198:  # A256_I256
                for i in range(0, min(len(chunk), total * 2), 2):
                    alphas.append(chunk[i])
                    cidxs.append(chunk[i + 1])
            else:  # -23978 A256_I256RLE
                p = 0
                cl = len(chunk)
                while len(cidxs) < total and p < cl:
                    b = chunk[p]; p += 1
                    if b > 127:
                        cnt = b - 128
                        cidxs.extend(chunk[p : p + cnt]); p += cnt
                    else:
                        if p >= cl: break
                        cidxs.extend([chunk[p]] * b); p += 1
                while len(alphas) < total and p < cl:
                    b = chunk[p]; p += 1
                    if b == 254 and p + 1 < cl:
                        cnt, aval = chunk[p], chunk[p + 1]; p += 2
                        alphas.extend([aval] * cnt)
                    else:
                        alphas.append(b)
            for idx in range(min(total, len(cidxs))):
                rgb = (pal[cidxs[idx]] if cidxs[idx] < len(pal) else 0) & 0xFFFFFF
                a = alphas[idx] if idx < len(alphas) else 255
                argb = (a << 24) | rgb
                off = idx * 4
                buf[off] = argb & 0xFF
                buf[off + 1] = (argb >> 8) & 0xFF
                buf[off + 2] = (argb >> 16) & 0xFF
                buf[off + 3] = (argb >> 24) & 0xFF
        else:
            indices = self._decode_indices(mod_idx)
            for idx, cidx in enumerate(indices):
                argb = pal[cidx] if cidx < len(pal) else 0
                off = idx * 4
                buf[off] = argb & 0xFF
                buf[off + 1] = (argb >> 8) & 0xFF
                buf[off + 2] = (argb >> 16) & 0xFF
                buf[off + 3] = (argb >> 24) & 0xFF

        img = QtGui.QImage(bytes(buf), w, h, w * 4, QtGui.QImage.Format_ARGB32).copy()
        self._mod_cache[key] = img
        return img

    def set_palette_color(self, pal_idx: int, color_idx: int, argb: int) -> None:
        if not (0 <= pal_idx < len(self.palettes)):
            return
        if not (0 <= color_idx < len(self.palettes[pal_idx])):
            return
        if self.pal_format == 17476:
            snapped = _4444_to_argb(_argb_to_4444(argb))
        else:
            snapped = _565_to_argb(_argb_to_565(argb))
        self.palettes[pal_idx][color_idx] = snapped
        self.clear_cache()

    def replace_module_image(self, mod_idx: int, img: QtGui.QImage, pal_idx: int = 0) -> None:
        if not (0 <= mod_idx < self.num_modules) or self.mod_type[mod_idx] != 0:
            raise ValueError("Selected module is not an indexed image module.")
        if not self.palettes:
            raise ValueError("Sprite has no palettes.")

        conv = img.convertToFormat(QtGui.QImage.Format_ARGB32)
        w, h = conv.width(), conv.height()
        if w > 255 or h > 255:
            raise ValueError("Module dimensions must be <= 255x255 px.")

        pal = self.palettes[max(0, min(pal_idx, len(self.palettes) - 1))]
        trans_idx = next((i for i, c in enumerate(pal) if ((c >> 24) & 0xFF) < 128), 0)
        pal_rgb = [
            (((c >> 24) & 0xFF), ((c >> 16) & 0xFF), ((c >> 8) & 0xFF), (c & 0xFF))
            for c in pal
        ]

        indices: List[int] = []
        color_cache: Dict[int, int] = {}
        for y in range(h):
            for x in range(w):
                px = conv.pixel(x, y)
                cached = color_cache.get(px)
                if cached is not None:
                    indices.append(cached)
                    continue
                pa = (px >> 24) & 0xFF
                if pa < 128:
                    best = trans_idx
                else:
                    pr = (px >> 16) & 0xFF
                    pg = (px >> 8) & 0xFF
                    pb = px & 0xFF
                    best = 0
                    best_dist = 1 << 30
                    for idx, (ca, cr, cg, cb) in enumerate(pal_rgb):
                        if ca < 128:
                            continue
                        d = (pr - cr) ** 2 + (pg - cg) ** 2 + (pb - cb) ** 2
                        if d < best_dist:
                            best_dist = d
                            best = idx
                            if d == 0:
                                break
                color_cache[px] = best
                indices.append(best)

        self.mod_w[mod_idx] = w
        self.mod_h[mod_idx] = h
        self.module_chunks[mod_idx] = self._encode_indices(indices)
        self.clear_cache()

    def _collect_frame_draws(
        self,
        frame_idx: int,
        ox: int,
        oy: int,
        flags: int,
        pal_idx: int,
        out: List[Tuple[int, int, QtGui.QImage]],
        depth: int = 0,
    ) -> None:
        if depth > 6 or not (0 <= frame_idx < len(self.frame_fmod_count)):
            return
        cnt = self.frame_fmod_count[frame_idx]
        start = self.frame_fmod_start[frame_idx]
        for i in range(cnt):
            fi = start + i
            if fi >= len(self.fmod_id):
                break
            fl = self.fmod_flags[fi]
            target = self.fmod_id[fi] | ((fl & 0xC0) << 2)
            dx = self.fmod_ox[fi]
            dy = self.fmod_oy[fi]
            sub = (fl & 0x10) != 0

            if sub:
                nt = fl & 7
                if flags & 1:
                    nt = _TRANS_FLIP_H[nt]
                    dx = -dx
                if flags & 2:
                    nt = _TRANS_FLIP_V[nt]
                    dy = -dy
                if flags & 4:
                    nt = _TRANS_ROT90[nt]
                    dx, dy = -dy, dx
                self._collect_frame_draws(target, ox + dx, oy + dy, nt, pal_idx, out, depth + 1)
            else:
                if not (0 <= target < self.num_modules):
                    continue
                mw = self.mod_w[target] & 0xFF
                mh = self.mod_h[target] & 0xFF
                nt = fl & 7
                if nt & 4:
                    mw, mh = mh, mw
                if flags & 1:
                    nt = _TRANS_FLIP_H[nt]
                    dx = -dx - mw
                if flags & 2:
                    nt = _TRANS_FLIP_V[nt]
                    dy = -dy - mh
                if flags & 4:
                    nt = _TRANS_ROT90[nt]
                    dx, dy = -dy - mh, dx
                img = _apply_transform(self.get_module_image(target, pal_idx), nt)
                if not img.isNull():
                    out.append((ox + dx, oy + dy, img))

    def render_frame_with_origin(self, frame_idx: int, pal_idx: int = 0) -> Tuple[QtGui.QImage, int, int]:
        draws: List[Tuple[int, int, QtGui.QImage]] = []
        self._collect_frame_draws(frame_idx, 0, 0, 0, pal_idx, draws)
        if not draws:
            return QtGui.QImage(), 0, 0
        min_x = min(x for x, _, _ in draws)
        min_y = min(y for _, y, _ in draws)
        max_x = max(x + im.width() for x, _, im in draws)
        max_y = max(y + im.height() for _, y, im in draws)
        w = max(1, max_x - min_x)
        h = max(1, max_y - min_y)
        canvas = QtGui.QImage(w, h, QtGui.QImage.Format_ARGB32)
        canvas.fill(0x00000000)
        p = QtGui.QPainter(canvas)
        for x, y, im in draws:
            p.drawImage(x - min_x, y - min_y, im)
        p.end()
        return canvas, -min_x, -min_y

    def render_frame(self, frame_idx: int, pal_idx: int = 0, preserve_origin: bool = False) -> QtGui.QImage:
        img, _, _ = self.render_frame_with_origin(frame_idx, pal_idx)
        return img

    def render_anim_frame_with_origin(
        self, anim_idx: int, step_idx: int, pal_idx: int = 0
    ) -> Tuple[QtGui.QImage, int, int]:
        if not (0 <= anim_idx < len(self.anim_aframe_count)):
            return QtGui.QImage(), 0, 0
        cnt = self.anim_aframe_count[anim_idx]
        if cnt <= 0:
            return QtGui.QImage(), 0, 0
        af_i = self.anim_aframe_start[anim_idx] + (step_idx % cnt)
        if af_i >= len(self.aframe_id):
            return QtGui.QImage(), 0, 0
        fl = self.aframe_flags[af_i]
        fid = self.aframe_id[af_i] | ((fl & 0xC0) << 2)
        ox = self.aframe_ox[af_i]
        oy = self.aframe_oy[af_i]
        draws: List[Tuple[int, int, QtGui.QImage]] = []
        self._collect_frame_draws(fid, ox, oy, fl & 0xF, pal_idx, draws)
        if not draws:
            return QtGui.QImage(), 0, 0
        min_x = min(x for x, _, _ in draws)
        min_y = min(y for _, y, _ in draws)
        max_x = max(x + im.width() for x, _, im in draws)
        max_y = max(y + im.height() for _, y, im in draws)
        canvas = QtGui.QImage(max(1, max_x - min_x), max(1, max_y - min_y), QtGui.QImage.Format_ARGB32)
        canvas.fill(0x00000000)
        p = QtGui.QPainter(canvas)
        for x, y, im in draws:
            p.drawImage(x - min_x, y - min_y, im)
        p.end()
        return canvas, -min_x, -min_y

    # Frame & animation structure editing helpers (matching ui_sprites.py API)
    def get_frame_entries(self, frame_idx: int) -> List[Dict[str, object]]:
        if not (0 <= frame_idx < len(self.frame_fmod_count)):
            return []
        s = self.frame_fmod_start[frame_idx]
        c = self.frame_fmod_count[frame_idx]
        res = []
        for i in range(s, min(s + c, len(self.fmod_id))):
            fl = self.fmod_flags[i]
            res.append({
                "target": self.fmod_id[i] | ((fl & 0xC0) << 2),
                "ox": self.fmod_ox[i],
                "oy": self.fmod_oy[i],
                "transform": fl & 0xF,
                "is_subframe": bool(fl & 0x10),
            })
        return res

    def update_frame_entry(
        self, frame_idx: int, local_idx: int, target: int, ox: int, oy: int, transform: int, is_subframe: bool
    ) -> None:
        idx = self.frame_fmod_start[frame_idx] + local_idx
        self.fmod_id[idx] = target & 0xFF
        self.fmod_ox[idx] = ox
        self.fmod_oy[idx] = oy
        hi = ((target >> 8) & 3) << 6
        self.fmod_flags[idx] = hi | (0x10 if is_subframe else 0) | (transform & 0xF)

    def add_frame_entry(
        self, frame_idx: int, target: int, ox: int, oy: int, transform: int, is_subframe: bool
    ) -> int:
        pos = self.frame_fmod_start[frame_idx] + self.frame_fmod_count[frame_idx]
        hi = ((target >> 8) & 3) << 6
        fl = hi | (0x10 if is_subframe else 0) | (transform & 0xF)
        self.fmod_id.insert(pos, target & 0xFF)
        self.fmod_ox.insert(pos, ox)
        self.fmod_oy.insert(pos, oy)
        self.fmod_flags.insert(pos, fl)
        self.frame_fmod_count[frame_idx] += 1
        for i in range(len(self.frame_fmod_start)):
            if i != frame_idx and self.frame_fmod_start[i] >= pos:
                self.frame_fmod_start[i] += 1
        return self.frame_fmod_count[frame_idx] - 1

    def remove_frame_entry(self, frame_idx: int, local_idx: int) -> None:
        pos = self.frame_fmod_start[frame_idx] + local_idx
        self.fmod_id.pop(pos)
        self.fmod_ox.pop(pos)
        self.fmod_oy.pop(pos)
        self.fmod_flags.pop(pos)
        self.frame_fmod_count[frame_idx] -= 1
        for i in range(len(self.frame_fmod_start)):
            if i != frame_idx and self.frame_fmod_start[i] > pos:
                self.frame_fmod_start[i] -= 1

    def move_frame_entry(self, frame_idx: int, local_idx: int, delta: int) -> int:
        cnt = self.frame_fmod_count[frame_idx]
        new_idx = local_idx + delta
        if not (0 <= new_idx < cnt):
            return local_idx
        s = self.frame_fmod_start[frame_idx]
        a, b = s + local_idx, s + new_idx
        for arr in (self.fmod_id, self.fmod_ox, self.fmod_oy, self.fmod_flags):
            arr[a], arr[b] = arr[b], arr[a]
        return new_idx

    def get_anim_entries(self, anim_idx: int) -> List[Dict[str, int]]:
        if not (0 <= anim_idx < len(self.anim_aframe_count)):
            return []
        s = self.anim_aframe_start[anim_idx]
        c = self.anim_aframe_count[anim_idx]
        res = []
        for i in range(s, min(s + c, len(self.aframe_id))):
            fl = self.aframe_flags[i]
            res.append({
                "frame_id": self.aframe_id[i] | ((fl & 0xC0) << 2),
                "dur": self.aframe_dur[i],
                "ox": self.aframe_ox[i],
                "oy": self.aframe_oy[i],
                "transform": fl & 0xF,
            })
        return res

    def update_anim_entry(
        self, anim_idx: int, local_idx: int, frame_id: int, dur: int, ox: int, oy: int, transform: int
    ) -> None:
        idx = self.anim_aframe_start[anim_idx] + local_idx
        self.aframe_id[idx] = frame_id & 0xFF
        self.aframe_dur[idx] = dur & 0xFF
        self.aframe_ox[idx] = ox
        self.aframe_oy[idx] = oy
        hi = ((frame_id >> 8) & 3) << 6
        self.aframe_flags[idx] = hi | (transform & 0xF)

    def add_anim_entry(
        self, anim_idx: int, frame_id: int, dur: int, ox: int, oy: int, transform: int
    ) -> int:
        pos = self.anim_aframe_start[anim_idx] + self.anim_aframe_count[anim_idx]
        hi = ((frame_id >> 8) & 3) << 6
        self.aframe_id.insert(pos, frame_id & 0xFF)
        self.aframe_dur.insert(pos, dur & 0xFF)
        self.aframe_ox.insert(pos, ox)
        self.aframe_oy.insert(pos, oy)
        self.aframe_flags.insert(pos, hi | (transform & 0xF))
        self.anim_aframe_count[anim_idx] += 1
        for i in range(len(self.anim_aframe_start)):
            if i != anim_idx and self.anim_aframe_start[i] >= pos:
                self.anim_aframe_start[i] += 1
        return self.anim_aframe_count[anim_idx] - 1

    def remove_anim_entry(self, anim_idx: int, local_idx: int) -> None:
        pos = self.anim_aframe_start[anim_idx] + local_idx
        self.aframe_id.pop(pos)
        self.aframe_dur.pop(pos)
        self.aframe_ox.pop(pos)
        self.aframe_oy.pop(pos)
        self.aframe_flags.pop(pos)
        self.anim_aframe_count[anim_idx] -= 1
        for i in range(len(self.anim_aframe_start)):
            if i != anim_idx and self.anim_aframe_start[i] > pos:
                self.anim_aframe_start[i] -= 1

    def move_anim_entry(self, anim_idx: int, local_idx: int, delta: int) -> int:
        cnt = self.anim_aframe_count[anim_idx]
        new_idx = local_idx + delta
        if not (0 <= new_idx < cnt):
            return local_idx
        s = self.anim_aframe_start[anim_idx]
        a, b = s + local_idx, s + new_idx
        for arr in (self.aframe_id, self.aframe_dur, self.aframe_ox, self.aframe_oy, self.aframe_flags):
            arr[a], arr[b] = arr[b], arr[a]
        return new_idx

    @property
    def colors_per_palette(self) -> int:
        return self.num_colors

    def find_transparent_index(self, pal_idx: int = 0) -> int:
        if not self.palettes:
            return 0
        pal = self.palettes[max(0, min(pal_idx, len(self.palettes) - 1))]
        for idx, argb in enumerate(pal):
            if ((argb >> 24) & 0xFF) < 128:
                return idx
        return 0

    def get_module_pixel_index(self, mod_idx: int, x: int, y: int) -> int:
        if not (0 <= mod_idx < self.num_modules) or self.mod_type[mod_idx] != 0:
            return 0
        w = self.mod_w[mod_idx] & 0xFF
        h = self.mod_h[mod_idx] & 0xFF
        if not (0 <= x < w and 0 <= y < h):
            return 0
        indices = self._decode_indices(mod_idx)
        pos = y * w + x
        return indices[pos] if pos < len(indices) else 0

    def set_module_pixel_index(self, mod_idx: int, x: int, y: int, color_idx: int) -> bool:
        if not (0 <= mod_idx < self.num_modules) or self.mod_type[mod_idx] != 0:
            return False
        w = self.mod_w[mod_idx] & 0xFF
        h = self.mod_h[mod_idx] & 0xFF
        if not (0 <= x < w and 0 <= y < h):
            return False
        indices = self._decode_indices(mod_idx)
        pos = y * w + x
        if pos >= len(indices):
            return False
        c = max(0, min(int(color_idx), max(0, self.num_colors - 1)))
        if indices[pos] == c:
            return False
        indices[pos] = c
        self.module_chunks[mod_idx] = self._encode_indices(indices)
        self.clear_cache()
        return True

    def add_blank_module(self, w: int, h: int, fill_index: int = 0) -> int:
        c = max(0, min(int(fill_index), max(0, self.num_colors - 1)))
        self.mod_type.append(0)
        self.mod_x.append(0)
        self.mod_y.append(0)
        self.mod_w.append(w)
        self.mod_h.append(h)
        self.mod_color.append(0)
        self.mod_extra.append(0)
        self.module_chunks.append(self._encode_indices([c] * (w * h)))
        self.num_modules = len(self.mod_w)
        self.clear_cache()
        return self.num_modules - 1

    def ensure_frame_count(self, target_count: int) -> None:
        wide = (self.flags & 0x400) != 0
        bbox_unit = 8 if wide else 4
        while len(self.frame_fmod_count) < target_count:
            self.frame_fmod_count.append(0)
            self.frame_fmod_start.append(len(self.fmod_id))
            if (self.flags & 0x8000) != 0:
                self.frame_rect_counts.append(0)
            if (self.flags & 0x1000) == 0:
                self.frame_bboxes_raw += b"\x00" * bbox_unit

    def ensure_dedicated_tile_module(
        self, frame_idx: int, palette_idx: int = 0, tile_w: int = 10, tile_h: int = 10
    ) -> int:
        self.ensure_frame_count(frame_idx + 1)
        entries = self.get_frame_entries(frame_idx)
        if len(entries) == 1 and not entries[0]["is_subframe"]:
            mod_id = int(entries[0]["target"])
            if 0 <= mod_id < self.num_modules and self.mod_type[mod_id] == 0:
                refs = sum(
                    1
                    for i, fid in enumerate(self.fmod_id)
                    if (self.fmod_flags[i] & 0x10) == 0
                    and (fid | ((self.fmod_flags[i] & 0xC0) << 2)) == mod_id
                )
                if refs <= 1 and (self.mod_w[mod_id] & 0xFF) == tile_w and (self.mod_h[mod_id] & 0xFF) == tile_h:
                    return mod_id

        # Bake current frame into a dedicated module
        rendered = self.render_frame(frame_idx, palette_idx)
        canvas = QtGui.QImage(tile_w, tile_h, QtGui.QImage.Format_ARGB32)
        canvas.fill(0x00000000)
        if not rendered.isNull():
            p = QtGui.QPainter(canvas)
            p.drawImage(0, 0, rendered)
            p.end()
        new_mod = self.add_blank_module(tile_w, tile_h, self.find_transparent_index(palette_idx))
        self.replace_module_image(new_mod, canvas, palette_idx)

        while self.frame_fmod_count[frame_idx] > 0:
            self.remove_frame_entry(frame_idx, 0)
        self.add_frame_entry(frame_idx, target=new_mod, ox=0, oy=0, transform=0, is_subframe=False)
        return new_mod

    def collect_frame_render_parts(
        self, frame_idx: int, ox: int = 0, oy: int = 0, pal_idx: int = 0
    ) -> List[Tuple[QtGui.QImage, int, int]]:
        draws: List[Tuple[int, int, QtGui.QImage]] = []
        self._collect_frame_draws(frame_idx, ox, oy, 0, pal_idx, draws)
        return [(im, x, y) for x, y, im in draws]

    def collect_anim_render_parts(
        self, anim_idx: int, step_idx: int = 0, ox: int = 0, oy: int = 0, pal_idx: int = 0
    ) -> List[Tuple[QtGui.QImage, int, int]]:
        if not (0 <= anim_idx < len(self.anim_aframe_count)):
            return []
        cnt = self.anim_aframe_count[anim_idx]
        if cnt <= 0:
            return []
        af_i = self.anim_aframe_start[anim_idx] + (step_idx % cnt)
        if af_i >= len(self.aframe_id):
            return []
        fl = self.aframe_flags[af_i]
        fid = self.aframe_id[af_i] | ((fl & 0xC0) << 2)
        draws: List[Tuple[int, int, QtGui.QImage]] = []
        self._collect_frame_draws(fid, ox + self.aframe_ox[af_i], oy + self.aframe_oy[af_i], fl & 0xF, pal_idx, draws)
        return [(im, x, y) for x, y, im in draws]

def detect_tile_px(sprite_raw: Optional[bytes], default_px: int = 10) -> int:
    """Auto-detect native brick tile size (px) from the brick tileset BSprite (/11[3] or /9[10])."""
    if not sprite_raw:
        return default_px
    try:
        sp = BSprite(sprite_raw)
    except Exception:
        return default_px
    counts: Dict[int, int] = {}
    for i in range(sp.num_modules):
        if sp.mod_type[i] != 0:
            continue
        w, h = int(sp.mod_w[i]), int(sp.mod_h[i])
        if 4 <= w <= 40 and w == h:
            counts[w] = counts.get(w, 0) + 1
    return max(counts.items(), key=lambda kv: (kv[1], kv[0]))[0] if counts else default_px

ARC11_BRICK_TILESET_ENTRY = 3   # k.a[56]
ARC11_CURVED_BRICK_ENTRY = 4    # k.a[57]
ARC11_FALLING_BLOCK_ENTRY = 5   # k.a[61]
ARC11_MYSTERY_ENTRY = 16        # k.a[78]
ARC11_SWITCH_ENTRY = 17         # k.a[79]


class BrickRender:
    def __init__(self, pixmap: QtGui.QPixmap, offset_x: int = 0, offset_y: int = 0) -> None:
        self.pixmap = pixmap
        self.offset_x = offset_x
        self.offset_y = offset_y
        self.native_w = pixmap.width()
        self.native_h = pixmap.height()


class BrickTilesetResolver:
    """Resolves BB3U brick spans, tileset patches (/14[38] -> /11[3]), and world palettes (/14[1])."""

    def __init__(
        self,
        arc11_entries: Sequence[bytes],
        brick_attributes: Sequence[Dict[str, int]],
        brick_properties: Sequence[Dict[str, object]],
        tileset_map: Optional[Dict[str, object]],
        tile_px: int = 10,
        profile: str = "lite",
    ) -> None:
        self.arc11_entries = list(arc11_entries)
        self.tile_px = max(1, int(tile_px))
        self.profile = profile
        if profile == "full":
            self.sprite_archive_name = "9"
            self.si_tileset_entry = 10   # /9[10] a[50]
            self.si_curved_entry = 11    # /9[11] a[51]
            self.si_falling_entry = 16   # /9[16] a[56]
            self.si_mystery_entry = -1
            self.si_switch_entry = 29    # /9[29] a[71]
        else:
            self.sprite_archive_name = "11"
            self.si_tileset_entry = ARC11_BRICK_TILESET_ENTRY
            self.si_curved_entry = ARC11_CURVED_BRICK_ENTRY
            self.si_falling_entry = ARC11_FALLING_BLOCK_ENTRY
            self.si_mystery_entry = ARC11_MYSTERY_ENTRY
            self.si_switch_entry = ARC11_SWITCH_ENTRY
        self.compact_brick_defs = False

        self.sprite = BSprite(b"\x00" * 24)
        ts_idx = self.si_tileset_entry
        if len(self.arc11_entries) > ts_idx and self.arc11_entries[ts_idx]:
            raw_ts = self.arc11_entries[ts_idx]
            try:
                self.sprite = BSprite(raw_ts)
            except Exception as exc:
                print(
                    "[BB3U] Failed to parse /11[%d] (%d bytes, head=%s): %s"
                    % (ARC11_BRICK_TILESET_ENTRY, len(raw_ts), raw_ts[:32].hex(), exc)
                )
        self._aux_sprites: Dict[int, BSprite] = {}
        self._render_cache: Dict[Tuple[int, int, int, int], BrickRender] = {}

        self.attrs_by_id: Dict[int, Dict[str, int]] = {
            int(a["tile_id"]): a for a in brick_attributes
        }
        self.brick_defs_by_pair: Dict[Tuple[int, int], List[int]] = {}
        self.brick_index_by_pair: Dict[Tuple[int, int], int] = {}
        self.world_configs: List[List[int]] = []

        tag2_idx = 0
        for rec in brick_properties:
            tag = int(rec.get("tag", -1))
            vals = [int(v) for v in rec.get("values", [])]
            if tag == 2 and len(vals) >= 8:
                self.brick_defs_by_pair[(vals[1], vals[2])] = vals
                self.brick_index_by_pair[(vals[1], vals[2])] = tag2_idx
                tag2_idx += 1
            elif tag == 6 and len(vals) >= 6:
                self.world_configs.append(vals)

        self.tileset_grid: List[List[int]] = (
            list(tileset_map.get("grid", [])) if tileset_map else []
        )

        # Build anchor lookup matching k_ne600.java (last matching cell in tileset_grid)
        self._patch_lookup: Dict[int, Tuple[int, int]] = {}
        for r, row in enumerate(self.tileset_grid):
            for c, tid in enumerate(row):
                if tid > 0 and tid in self.attrs_by_id:
                    raw_b = int(self.attrs_by_id[tid]["raw_byte"]) & 0xFF
                    self._patch_lookup[raw_b] = (c, r)

        # Reverse lookup for stamping stretchable end-caps (var 14 / 15) and fill (var 0)
        self._tile_by_pair: Dict[Tuple[int, int], int] = {}
        for tid, attr in self.attrs_by_id.items():
            pair = (int(attr["material_type"]), int(attr["shape_variant"]))
            if pair not in self._tile_by_pair:
                self._tile_by_pair[pair] = tid

    def get_arc11_sprite(self, entry_idx: int) -> Optional[BSprite]:
        if entry_idx in self._aux_sprites:
            return self._aux_sprites[entry_idx]
        if 0 <= entry_idx < len(self.arc11_entries) and self.arc11_entries[entry_idx]:
            try:
                sp = BSprite(self.arc11_entries[entry_idx])
                self._aux_sprites[entry_idx] = sp
                return sp
            except Exception:
                return None
        return None

    def get_arc11_frame_image(self, entry_idx: int, frame_idx: int = 0, pal_idx: int = 0) -> QtGui.QImage:
        sp = self.get_arc11_sprite(entry_idx)
        if sp is None:
            return QtGui.QImage()
        return sp.render_frame(frame_idx, pal_idx)

    def get_world_palette(self, world_idx: int) -> int:
        if 0 <= world_idx < len(self.world_configs) and len(self.world_configs[world_idx]) > 5:
            p = int(self.world_configs[world_idx][5])
            return max(0, min(p, max(0, self.sprite.num_palettes - 1)))
        return 0

    def get_world_bg_index(self, world_idx: int) -> int:
        if 0 <= world_idx < len(self.world_configs) and len(self.world_configs[world_idx]) > 1:
            return int(self.world_configs[world_idx][1])
        return max(0, world_idx)

    def get_world_bg_palette(self, world_idx: int) -> int:
        if 0 <= world_idx < len(self.world_configs) and len(self.world_configs[world_idx]) > 14:
            return int(self.world_configs[world_idx][14])
        return 0

    def get_world_boost_palette(self, world_idx: int) -> int:
        if 0 <= world_idx < len(self.world_configs) and len(self.world_configs[world_idx]) > 16:
            return int(self.world_configs[world_idx][16])
        return 0

    def get_world_laser_palette(self, world_idx: int) -> int:
        if 0 <= world_idx < len(self.world_configs) and len(self.world_configs[world_idx]) > 15:
            return int(self.world_configs[world_idx][15])
        return 0

    def get_brick_def(self, tile_id: int) -> Optional[List[int]]:
        attr = self.attrs_by_id.get(tile_id)
        if not attr:
            return None
        return self.brick_defs_by_pair.get((int(attr["material_type"]), int(attr["shape_variant"])))

    def get_brick_rule(self, tile_id: int) -> Optional[Tuple[int, int]]:
        bdef = self.get_brick_def(tile_id)
        if not bdef or len(bdef) < 8:
            return None
        return int(bdef[6]), int(bdef[7])

    def get_canonical_palette_bricks(self) -> List[int]:
        seen = set()
        result: List[int] = []
        for tid in sorted(self.attrs_by_id.keys()):
            attr = self.attrs_by_id[tid]
            mat, var = int(attr["material_type"]), int(attr["shape_variant"])
            if var in (0, 14, 15):
                continue
            if (mat, var) in self.brick_defs_by_pair and (mat, var) not in seen:
                seen.add((mat, var))
                result.append(tid)
        return result

    def get_stamp_constraints(self, tile_id: int) -> Tuple[int, int, int, int, int, int]:
        rule = self.get_brick_rule(tile_id)
        if rule is None:
            return 1, 1, 1, 1, 1, 1
        rw, rh = rule
        min_w, max_w, def_w = (2, 23, 2) if rw == 0 else (max(1, rw), max(1, rw), max(1, rw))
        min_h, max_h, def_h = (2, 20, 2) if rh == 0 else (max(1, rh), max(1, rh), max(1, rh))
        return min_w, max_w, def_w, min_h, max_h, def_h

    def get_size_mode_label(self, tile_id: int) -> str:
        rule = self.get_brick_rule(tile_id)
        if rule is None:
            return "1x1"
        rw, rh = rule
        if rw == 0 and rh == 0:
            return "WxH"
        if rw == 0:
            return "Wx%d" % max(1, rh)
        if rh == 0:
            return "%dxH" % max(1, rw)
        return "%dx%d" % (rw, rh)

    def build_brick_stamp(self, tile_id: int, stamp_w: int, stamp_h: int) -> List[List[int]]:
        attr = self.attrs_by_id.get(tile_id)
        rule = self.get_brick_rule(tile_id)
        if not attr or rule is None:
            return [[tile_id]]
        mat = int(attr["material_type"])
        rw, rh = rule
        w = max(1, stamp_w if rw == 0 else rw)
        h = max(1, stamp_h if rh == 0 else rh)

        fill_tid = self._tile_by_pair.get((mat, 0), 0)
        cap_r_tid = self._tile_by_pair.get((mat, 14), tile_id)
        cap_b_tid = self._tile_by_pair.get((mat, 15), tile_id)

        mat_out = [[fill_tid for _ in range(w)] for _ in range(h)]
        mat_out[0][0] = tile_id
        if rw == 0 and w > 1:
            mat_out[0][w - 1] = cap_r_tid
        if rh == 0 and h > 1:
            mat_out[h - 1][0] = cap_b_tid
        return mat_out

    def extract_bricks_from_grid(self, grid: Sequence[Sequence[int]]) -> List[Tuple[int, int, int, int, int]]:
        """Mirror k.a(short[][], short[][], int) in k_ne600.java -> [(col, row, tile_id, span_w, span_h)]."""
        if not grid or not grid[0]:
            return []
        height = len(grid)
        width = len(grid[0])
        bricks: List[Tuple[int, int, int, int, int]] = []

        for r in range(height):
            for c in range(width):
                tid = int(grid[r][c])
                if tid <= 0:
                    continue
                attr = self.attrs_by_id.get(tid)
                if not attr:
                    continue
                bdef = self.brick_defs_by_pair.get((int(attr["material_type"]), int(attr["shape_variant"])))
                if not bdef:
                    continue

                rw, rh = int(bdef[6]), int(bdef[7])
                if rw == 0:
                    ec = c
                    while ec < width:
                        t2 = int(grid[r][ec])
                        a2 = self.attrs_by_id.get(t2)
                        if t2 > 0 and a2 and int(a2["shape_variant"]) == 14:
                            break
                        ec += 1
                    span_w = max(1, min(ec, width - 1) - c + 1)
                else:
                    span_w = max(1, rw)

                if rh == 0:
                    er = r
                    while er < height:
                        t2 = int(grid[er][c])
                        a2 = self.attrs_by_id.get(t2)
                        if t2 > 0 and a2 and int(a2["shape_variant"]) == 15:
                            break
                        er += 1
                    span_h = max(1, min(er, height - 1) - r + 1)
                else:
                    span_h = max(1, rh)

                bricks.append((c, r, tid, span_w, span_h))
        return bricks

    def get_brick_render(self, tile_id: int, span_w: int, span_h: int, pal_idx: int) -> BrickRender:
        key = (tile_id, span_w, span_h, pal_idx)
        cached = self._render_cache.get(key)
        if cached is not None:
            return cached

        tp = self.tile_px
        attr = self.attrs_by_id.get(tile_id)
        bdef = self.get_brick_def(tile_id)
        if not attr:
            return BrickRender(QtGui.QPixmap())

        mat, var = int(attr["material_type"]), int(attr["shape_variant"])
        raw_byte = int(attr["raw_byte"]) & 0xFF
        beh = int(bdef[5]) if bdef and len(bdef) > 5 else 0
        hp_tier = int(bdef[3]) if bdef and len(bdef) > 3 else 0

        # GT-S8000 (Full /16 + /9): rule type index 16 marks static background/wall
        # tiles. In i_gts8000.java these are pulled out of the tileset layout map
        # (i.a(short[][]) -> i.e[][]) and drawn directly as sprite frame tile_id-1
        # of /9[10] (a[50]); they intentionally have no anchor in /16[82].
        if self.profile == "full" and bdef is not None and len(bdef) > 3 and int(bdef[3]) == 16:
            img, ox, oy = self.sprite.render_frame_with_origin(tile_id - 1, pal_idx)
            if not img.isNull():
                res = BrickRender(QtGui.QPixmap.fromImage(img), -ox, -oy)
                self._render_cache[key] = res
                return res

        # GT-S8000 special rule type 12 pickups/spawn objects. They are not
        # rendered through the tileset map: behavior 29 uses /9[48] (star,
        # handle 88) centered on the cell; behavior 21 uses /9[16] (handle 56).
        if self.profile == "full" and bdef is not None and len(bdef) > 5 and int(bdef[3]) == 12:
            kind = int(bdef[5])
            if kind == 29:
                sp = self.get_arc11_sprite(48)
                if sp is not None:
                    if len(sp.anim_aframe_count) > 1:
                        img, _, _ = sp.render_anim_frame_with_origin(1, 0, 0)
                    else:
                        img = sp.render_frame(0, 0)
                    if not img.isNull():
                        off_x = (span_w * tp - img.width()) // 2
                        off_y = (span_h * tp - img.height()) // 2
                        res = BrickRender(QtGui.QPixmap.fromImage(img), off_x, off_y)
                        self._render_cache[key] = res
                        return res
            elif kind == 21:
                sp = self.get_arc11_sprite(16)
                if sp is not None:
                    if len(sp.anim_aframe_count) > 1:
                        img, ox, oy = sp.render_anim_frame_with_origin(1, 0, 0)
                    else:
                        img, ox, oy = sp.render_frame_with_origin(0, 0)
                    if not img.isNull():
                        res = BrickRender(QtGui.QPixmap.fromImage(img), -ox, -oy)
                        self._render_cache[key] = res
                        return res

        # GT-S8000 round bumper brick (#139, hp_tier == 13 / behavior == 22 -> /9[9])
        if self.profile == "full" and (beh == 22 or hp_tier == 13):
            sp = self.get_arc11_sprite(9)
            if sp is not None:
                img = sp.render_frame(0, 0)
                if not img.isNull():
                    off_x = (span_w * tp - img.width()) // 2
                    off_y = (span_h * tp - img.height()) // 2
                    res = BrickRender(QtGui.QPixmap.fromImage(img), off_x, off_y)
                    self._render_cache[key] = res
                    return res

        # GT-S8000 boost pad bricks (behavior == 32 -> /9[44] anim (f_idx - 148) * 3)
        if self.profile == "full" and beh == 32:
            f_idx = self.brick_index_by_pair.get((mat, var), -1)
            sp = self.get_arc11_sprite(44)
            if sp is not None and f_idx >= 148:
                anim_id = (f_idx - 148) * 3
                if 0 <= anim_id < len(sp.anim_aframe_count):
                    img, ox, oy = sp.render_anim_frame_with_origin(anim_id, 0, 0)
                    if not img.isNull():
                        res = BrickRender(QtGui.QPixmap.fromImage(img), tp - ox, tp - oy)
                        self._render_cache[key] = res
                        return res

        # Curved bricks (behavior == 30) drawn from /11[4] (k.a[57])
        if beh == 30:
            f_idx = self.brick_index_by_pair.get((mat, var), -1)
            n6 = (f_idx - 12) if f_idx > 134 else f_idx
            if 123 <= n6 <= 134:
                sp = self.get_arc11_sprite(self.si_curved_entry)
                if sp is not None:
                    if n6 <= 126:
                        n7, n8, n12 = 2, 3, 0
                    elif n6 <= 130:
                        n7, n8, n12 = 4, 5, 8
                    else:
                        n7, n8, n12 = 4, 8, 24

                    if n6 in (123, 127, 131):
                        dx, dy = -n8 + 1, 0
                    elif n6 in (124, 128, 132):
                        dx, dy, n12 = 1, -n8 + 1, n12 + n7
                    elif n6 in (125, 129, 133):
                        dx, dy, n12 = n8, 1, n12 + (n7 * 2)
                    else:
                        dx, dy, n12 = 0, n8, n12 + (n7 * 3)

                    parts: List[Tuple[QtGui.QImage, int, int]] = []
                    frame_off = 40 if hp_tier == 4 else 0
                    c_pal = max(0, min(pal_idx, max(0, sp.num_palettes - 1))) if self.profile == "full" else 0
                    for s in range(n7):
                        parts.extend(sp.collect_frame_render_parts(n12 + s + frame_off, dx * tp, dy * tp, c_pal))
                    if parts:
                        min_x = min(x for _, x, _ in parts)
                        min_y = min(y for _, _, y in parts)
                        max_x = max(x + im.width() for im, x, _ in parts)
                        max_y = max(y + im.height() for im, _, y in parts)
                        c_img = QtGui.QImage(max(1, max_x - min_x), max(1, max_y - min_y), QtGui.QImage.Format_ARGB32)
                        c_img.fill(0x00000000)
                        cp = QtGui.QPainter(c_img)
                        for im, x, y in parts:
                            cp.drawImage(x - min_x, y - min_y, im)
                        cp.end()
                        res = BrickRender(QtGui.QPixmap.fromImage(c_img), min_x, min_y)
                        self._render_cache[key] = res
                        return res

        # Switch / neon barrier bricks (behavior == 19 -> /9[29] or /11[17], preserves glow origin & vertical mode)
        if beh == 19:
            sp = self.get_arc11_sprite(self.si_switch_entry)
            if sp is not None:
                is_vert = span_h > span_w
                count = span_h if is_vert else span_w
                base = 6 if is_vert else 0
                parts: List[Tuple[QtGui.QImage, int, int]] = []
                for i in range(count):
                    fid = base + (0 if i == 0 else (2 if i == count - 1 else 1))
                    ox_i = 0 if is_vert else (i * tp)
                    oy_i = (i * tp) if is_vert else 0
                    parts.extend(sp.collect_frame_render_parts(fid, ox_i, oy_i, 0))
                if parts:
                    min_x = min(x for _, x, _ in parts)
                    min_y = min(y for _, _, y in parts)
                    max_x = max(x + im.width() for im, x, _ in parts)
                    max_y = max(y + im.height() for im, _, y in parts)
                    c_img = QtGui.QImage(max(1, max_x - min_x), max(1, max_y - min_y), QtGui.QImage.Format_ARGB32)
                    c_img.fill(0x00000000)
                    cp = QtGui.QPainter(c_img)
                    for im, x, y in parts:
                        cp.drawImage(x - min_x, y - min_y, im)
                    cp.end()
                    res = BrickRender(QtGui.QPixmap.fromImage(c_img), min_x, min_y)
                    self._render_cache[key] = res
                    return res

        canvas = QtGui.QImage(span_w * tp, span_h * tp, QtGui.QImage.Format_ARGB32)
        canvas.fill(0x00000000)
        p = QtGui.QPainter(canvas)
        drew_any = False

        if hp_tier == 12 and self.profile != "full":
            sp = self.get_arc11_sprite(self.si_falling_entry)
            if sp is not None:
                im = sp.render_frame(0, 0)
                if not im.isNull():
                    p.drawImage(0, 0, im)
                    drew_any = True
        else:
            anchor = self._patch_lookup.get(raw_byte)
            if anchor is not None and self.tileset_grid:
                n7, n8 = anchor
                rows_n = len(self.tileset_grid)
                cols_n = len(self.tileset_grid[0])
                stretchable = (
                    7 <= var <= 10 and (mat in (1, 2, 3, 4, 7, 9) if self.profile == "full" else mat < 5)
                )
                if stretchable:
                    if span_w > 1:
                        for dx in (0, 1):
                            if 0 <= n8 < rows_n and 0 <= n7 + dx < cols_n:
                                f_tid = int(self.tileset_grid[n8][n7 + dx])
                                if f_tid > 0:
                                    im, ox, oy = self.sprite.render_frame_with_origin(f_tid - 1, pal_idx)
                                    if not im.isNull():
                                        p.drawImage(dx * tp - ox, -oy, im)
                                        drew_any = True
                    else:
                        for dy in (0, 1):
                            if 0 <= n8 + dy < rows_n and 0 <= n7 < cols_n:
                                f_tid = int(self.tileset_grid[n8 + dy][n7])
                                if f_tid > 0:
                                    im, ox, oy = self.sprite.render_frame_with_origin(f_tid - 1, pal_idx)
                                    if not im.isNull():
                                        p.drawImage(-ox, dy * tp - oy, im)
                                        drew_any = True
                else:
                    for dx in range(span_w):
                        ix = 0 if dx == 0 else (2 if dx == span_w - 1 else 1)
                        for dy in range(span_h):
                            iy = 0 if dy == 0 else (2 if dy == span_h - 1 else 1)
                            tr, tc = n8 + iy, n7 + ix
                            if 0 <= tr < rows_n and 0 <= tc < cols_n:
                                f_tid = int(self.tileset_grid[tr][tc])
                                if f_tid > 0:
                                    im, ox, oy = self.sprite.render_frame_with_origin(f_tid - 1, pal_idx)
                                    if not im.isNull():
                                        p.drawImage(dx * tp - ox, dy * tp - oy, im)
                                        drew_any = True

        if beh == 20:
            sp = self.get_arc11_sprite(self.si_mystery_entry)
            if sp is not None:
                im = sp.render_frame(0, 0)
                if not im.isNull():
                    p.drawImage((span_w * tp - im.width()) // 2, (span_h * tp - im.height()) // 2, im)
                    drew_any = True

        # GT-S8000 attached brick effects (rule values[8] -> handle 62 + value).
        # In c_gts8000.java this creates an r(1) attached to the brick: centered
        # for behaviors 20/31, top-left aligned otherwise. Known handles:
        # 62 -> /9[25], 64 -> /9[26], 66 -> /9[27], 70 -> /9[28] (blue orb used
        # by the blue mystery bricks, tile 117).
        if self.profile == "full" and bdef is not None and len(bdef) > 8:
            effect_idx = int(bdef[8])
            if effect_idx >= 0:
                handle_entry = {62: 25, 64: 26, 66: 27, 70: 28, 71: 29}.get(62 + effect_idx)
                if handle_entry is not None:
                    sp = self.get_arc11_sprite(handle_entry)
                    if sp is not None:
                        anim_id = 0 if beh in (20, 31) else (int(bdef[9]) if len(bdef) > 9 else 0)
                        im = QtGui.QImage()
                        ox, oy = 0, 0
                        if 0 <= anim_id < len(sp.anim_aframe_count):
                            im, ox, oy = sp.render_anim_frame_with_origin(anim_id, 0, 0)
                        if im.isNull():
                            im, ox, oy = sp.render_frame_with_origin(0, 0)
                        if not im.isNull():
                            if beh in (20, 31):
                                ex = (span_w * tp) // 2 - ox
                                ey = (span_h * tp) // 2 - oy
                                if ox == 0 and oy == 0:
                                    ex = (span_w * tp - im.width()) // 2
                                    ey = (span_h * tp - im.height()) // 2
                            else:
                                ex, ey = -ox, -oy
                            p.drawImage(ex, ey, im)
                            drew_any = True

        p.end()
        pm = QtGui.QPixmap.fromImage(canvas) if drew_any else QtGui.QPixmap()
        res = BrickRender(pm, 0, 0)
        self._render_cache[key] = res
        return res

    def get_brick_pixmap(self, tile_id: int, span_w: int, span_h: int, pal_idx: int) -> QtGui.QPixmap:
        return self.get_brick_render(tile_id, span_w, span_h, pal_idx).pixmap

class BB3UFontGlyphMap:
    """Decodes BB3U /2[2] compressed short[] Unicode-to-frame hash table (f.a + f.d)."""

    def __init__(self, raw: bytes) -> None:
        self.raw = bytes(raw)
        self.hash_mod = 1
        self.char_to_frame: Dict[int, int] = {}
        self._parse(raw)

    def _parse(self, data: bytes) -> None:
        if len(data) < 2:
            return
        b0 = data[0]
        is_16bit = (b0 >> 4) != 0
        if (b0 & 8) != 0:
            count = struct.unpack_from("<H", data, 1)[0]
            pos = 3
        else:
            count = data[1]
            pos = 2

        if is_16bit:
            shorts = list(struct.unpack_from("<%dh" % count, data, pos))
        else:
            shorts = [data[pos + i] for i in range(count)]

        if not shorts:
            return
        self.hash_mod = max(1, int(shorts[0]))
        idx = 1
        for b_idx in range(self.hash_mod):
            if idx + 1 >= len(shorts):
                break
            ch = shorts[idx] & 0xFFFF
            fr = shorts[idx + 1] & 0xFFFF
            if (ch % self.hash_mod) == b_idx and ch not in self.char_to_frame:
                self.char_to_frame[ch] = fr
            idx += 2

        while idx + 1 < len(shorts):
            bucket = shorts[idx] & 0xFFFF
            extra_pairs = shorts[idx + 1] & 0xFFFF
            idx += 2
            for _ in range(extra_pairs):
                if idx + 1 >= len(shorts):
                    break
                ch = shorts[idx] & 0xFFFF
                fr = shorts[idx + 1] & 0xFFFF
                if (ch % self.hash_mod) == bucket and ch not in self.char_to_frame:
                    self.char_to_frame[ch] = fr
                idx += 2

    def lookup(self, codepoint: int) -> int:
        return self.char_to_frame.get(codepoint, 1)

    def to_bytes(self) -> bytes:
        """Serialize char_to_frame back into BB3U /2[2] compressed short[] hash table."""
        mod = max(1, int(self.hash_mod))
        buckets: List[List[Tuple[int, int]]] = [[] for _ in range(mod)]
        for cp, fr in sorted(self.char_to_frame.items()):
            buckets[cp % mod].append((cp & 0xFFFF, fr & 0xFFFF))

        shorts: List[int] = [mod]
        overflow: List[Tuple[int, List[Tuple[int, int]]]] = []
        for b_idx, pairs in enumerate(buckets):
            if pairs:
                shorts.append(pairs[0][0])
                shorts.append(pairs[0][1])
                if len(pairs) > 1:
                    overflow.append((b_idx, pairs[1:]))
            else:
                shorts.append(0)
                shorts.append(1)

        for b_idx, extra in overflow:
            shorts.append(b_idx)
            shorts.append(len(extra))
            for cp, fr in extra:
                shorts.append(cp)
                shorts.append(fr)

        count = len(shorts)
        out = bytearray()
        if count < 256:
            out.extend(struct.pack("<BB", 0x10, count))
        else:
            out.extend(struct.pack("<BH", 0x18, count))
        out.extend(struct.pack("<%dH" % count, *(s & 0xFFFF for s in shorts)))
        return bytes(out)

def build_contact_sheet_image(sprite: BSprite, pal_idx: int = 0) -> QtGui.QImage:
    """Build a contact sheet of all frames (or modules if no frames) for quick export."""
    count = len(sprite.frame_fmod_count)
    use_frames = count > 0
    if not use_frames:
        count = sprite.num_modules
    if count <= 0:
        return QtGui.QImage()

    imgs = [
        sprite.render_frame(i, pal_idx) if use_frames else sprite.get_module_image(i, pal_idx)
        for i in range(count)
    ]
    cell_w = max((im.width() for im in imgs if not im.isNull()), default=16) + 8
    cell_h = max((im.height() for im in imgs if not im.isNull()), default=16) + 8
    cols = min(16, max(1, int(count ** 0.5 + 0.5)))
    rows = (count + cols - 1) // cols

    sheet = QtGui.QImage(cols * cell_w, rows * cell_h, QtGui.QImage.Format_ARGB32)
    sheet.fill(0x00000000)
    p = QtGui.QPainter(sheet)
    for idx, im in enumerate(imgs):
        if im.isNull():
            continue
        r = idx // cols
        c = idx % cols
        p.drawImage(c * cell_w + (cell_w - im.width()) // 2, r * cell_h + (cell_h - im.height()) // 2, im)
    p.end()
    return sheet
