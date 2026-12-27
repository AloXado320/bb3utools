import struct
from typing import Any, Dict, List, Optional, Sequence, Tuple

from parser import read_archive_bytes, write_multipart_archive_bytes


CAMPAIGN_START_INDEX = 2
CAMPAIGN_LEVEL_COUNT = 36  # 5 worlds x 7 stages (0..34) + Boss (35)
CAMPAIGN_END_INDEX = CAMPAIGN_START_INDEX + CAMPAIGN_LEVEL_COUNT  # 38 (exclusive)
TILESET_MAP_INDEX = 38
EXTRA_MODE_INDICES: Dict[int, str] = {
    39: "Arcade / Extra Strips (3-row pool)",
    40: "Versus Center Strips (3-row pool)",
    41: "Versus Player Strips (6-row pool)",
}

FULL_CAMPAIGN_COUNT = 63      # 7 worlds x 9 stages (0..62, every 9th is boss)
FULL_BONUS_COUNT = 17         # 63..79 (archive indices 65..81)
FULL_TILESET_MAP_INDEX = 82
FULL_SUBGRID_START = 83
FULL_SUBGRID_END = 102        # 83..101 (moving_group OP22 sub-grids)
FULL_DOOR_SUBGRID_START = 106 # 106+ (OP03 dynamic group sub-grids)
FULL_EXTRA_MODE_INDICES: Dict[int, str] = {
    102: "Arcade / Extra Strips (16-bit)",
    103: "Versus Player Strips (16-bit)",
    104: "Versus Center Strips (16-bit)",
    105: "Brick Rush Strips (16-bit)",
}

FULL_FIXED_OPCODE_SIZES: Dict[int, int] = {
    1: 3,
    3: 9,
    14: 11, 15: 11, 16: 11,
    20: 15, 21: 11, 22: 25,
    32: 17, 33: 15,
    34: 21, 35: 21, 36: 21,
    39: 15, 40: 13, 41: 15,
    45: 13, 46: 17, 47: 9,
    48: 33,
    49: 7, 50: 7, 51: 7, 52: 17, 53: 7, 54: 11,
    80: 19, 81: 17, 82: 13, 83: 17, 84: 9, 85: 13,
}

# Documented Full (/16, GT-S8000) level event opcodes. Field offsets are relative
# to the start of the event record; names/kinds were reconstructed from the
# event parser in java/gts8000/i_gts8000.java (i.a(byte[], int) and handlers).
# Each entry: (description, [(offset, kind, label), ...]).
FULL_OPCODE_META: Dict[int, Tuple[str, List[Tuple[int, str, str]]]] = {
    1: ("Control Marker", [(1, "u8", "a"), (2, "u8", "b")]),
    3: ("Special Spawn / Trigger", [
        (1, "u8", "id"), (2, "u16", "x"), (4, "u16", "y"), (7, "u16", "p0"),
    ]),
    14: ("Overlay / Decal", [
        (2, "u16", "x"), (4, "u16", "y"), (7, "u16", "w"), (9, "u16", "h"),
    ]),
    15: ("Overlay / UI Sprite", [
        (2, "u16", "x"), (4, "u16", "y"), (7, "u16", "w"), (9, "u16", "h"),
    ]),
    16: ("Sprite Marker", [
        (2, "u16", "x"), (4, "u16", "y"), (7, "u16", "w"), (9, "u16", "h"),
    ]),
    20: ("Power-Up Drop", [
        (1, "u8", "unk0"), (2, "s16", "x"), (4, "s16", "y"),
        (6, "u8", "unk1"), (7, "u16", "item"), (9, "u16", "p0"),
        (11, "u16", "p1"), (13, "u16", "p2"),
    ]),
    21: ("Star / Gift", [
        (1, "u8", "unk0"), (2, "s16", "x"), (4, "s16", "y"),
        (6, "u8", "unk1"), (7, "u16", "item"), (9, "u16", "p0"),
    ]),
    22: ("Moving Brick Group", [
        (1, "u8", "id"), (2, "u16", "x"), (4, "u16", "y"),
        (6, "u8", "unk1"), (7, "u16", "mode"), (9, "u16", "p1"),
        (11, "u16", "p2"), (13, "u16", "p3"), (15, "u16", "p4"),
        (17, "u16", "p5"), (19, "s16", "p6"), (21, "s16", "p7"),
        (23, "s16", "p8"),
    ]),
    32: ("Pool-2 Inline Params", [
        (7, "u16", "p0"), (9, "u16", "p1"), (11, "u16", "p2"),
        (13, "u16", "p3"), (15, "u16", "p4"),
    ]),
    33: ("Trigger Rectangle (AP)", [
        (7, "u16", "x"), (9, "u16", "y"), (11, "u16", "w"), (13, "u16", "h"),
    ]),
    34: ("Paddle Spawner (type 1)", [
        (1, "u8", "id"), (2, "u16", "x"), (4, "u16", "y"),
        (9, "u16", "travel"), (11, "u16", "is_main"), (13, "u16", "size"),
        (15, "u16", "orient"), (17, "u16", "is_ai"), (19, "u16", "active"),
    ]),
    35: ("Paddle Spawner (type 0)", [
        (1, "u8", "id"), (2, "u16", "x"), (4, "u16", "y"),
        (9, "u16", "travel"), (11, "u16", "is_main"), (13, "u16", "size"),
        (15, "u16", "orient"), (17, "u16", "is_ai"), (19, "u16", "active"),
    ]),
    36: ("Camera / Arena Bounds", [
        (2, "u16", "x"), (4, "u16", "y"), (7, "u16", "p0"),
        (9, "u16", "p1"), (11, "u16", "p2"), (13, "u16", "p3"),
        (15, "u16", "p4"), (17, "u16", "p5"), (19, "u16", "p6"),
    ]),
    39: ("Death / Laser Barrier", [
        (1, "u8", "id"), (2, "u16", "x"), (4, "u16", "y"),
        (7, "u16", "w"), (9, "u16", "h"), (11, "u16", "delay"), (13, "u16", "active"),
    ]),
    40: ("Spawn Entity", [
        (1, "u8", "id"), (2, "u16", "x"), (4, "u16", "y"),
        (7, "u16", "w"), (9, "u16", "h"), (11, "u16", "type"),
    ]),
    41: ("Path Node / Waypoint", [
        (2, "u16", "x"), (4, "u16", "y"), (7, "u16", "p0"),
        (9, "u16", "p1"), (11, "u16", "p2"), (13, "u16", "p3"),
    ]),
    45: ("Spawn Kinematic Object", [
        (1, "u8", "id"), (2, "u16", "x"), (4, "u16", "y"),
        (7, "u16", "p0"), (9, "u16", "flag1"), (11, "u16", "flag2"),
    ]),
    46: ("Spawn Effect / Decoration", [
        (1, "u8", "id"), (2, "u16", "x"), (4, "u16", "y"),
        (7, "u16", "p0"), (9, "u16", "type"), (11, "u16", "p1"),
        (13, "u16", "p2"), (15, "u16", "p3"),
    ]),
    47: ("Gravity / Magnet Orb", [
        (1, "u8", "id"), (2, "u16", "x"), (4, "u16", "y"), (7, "u16", "active"),
    ]),
    48: ("Enemy / Boss Spawner", [
        (1, "u8", "id"), (2, "u16", "x"), (4, "u16", "y"),
        (7, "u16", "active"), (9, "u16", "enemy_type"), (11, "s16", "patrol_dx"),
        (13, "s16", "patrol_dy"), (15, "u16", "patrol_w"), (17, "u16", "patrol_h"),
        (19, "u16", "p6"), (21, "u16", "p7"), (23, "u16", "p8"),
        (25, "u16", "p9"), (27, "u16", "p10"), (29, "u16", "p11"),
        (31, "u16", "p12"),
    ]),
    49: ("Point / Checkpoint 49", [
        (1, "u8", "id"), (2, "u16", "x"), (4, "u16", "y"),
    ]),
    50: ("Point / Target 50", [(2, "u16", "x"), (4, "u16", "y")]),
    51: ("Point / Target 51", [(2, "u16", "x"), (4, "u16", "y")]),
    52: ("Area Effect / Spawn (op52)", [
        (1, "u8", "id"), (2, "u16", "x"), (4, "u16", "y"),
        (7, "u16", "w"), (9, "u16", "h"), (11, "u16", "p0"),
        (13, "u16", "p1"), (15, "u16", "p2"),
    ]),
    53: ("Path Point (op53)", [(2, "u16", "x"), (4, "u16", "y")]),
    54: ("Region Activate / Spawn (op54)", [
        (1, "u8", "id"), (2, "u16", "x"), (4, "u16", "y"),
        (7, "u16", "w"), (9, "u16", "h"),
    ]),
    80: ("Ball Trigger Zone (op80)", [
        (1, "u8", "id"), (2, "u16", "x"), (4, "u16", "y"),
        (7, "u16", "active"), (9, "u16", "mode"), (11, "u16", "w"),
        (13, "u16", "h"), (15, "u16", "count"), (17, "u16", "script_id"),
    ]),
    81: ("Kinematic / Platform (op81)", [
        (1, "u8", "id"), (2, "u16", "x"), (4, "u16", "y"),
        (7, "u16", "w"), (9, "u16", "h"), (11, "u16", "p0"),
        (13, "u16", "p1"), (15, "u16", "p2"),
    ]),
    82: ("Special Spawn (op82)", [
        (1, "u8", "id"), (7, "u16", "p0"), (9, "u16", "p1"), (11, "u16", "p2"),
    ]),
    83: ("Region Spawn (op83)", [
        (1, "u8", "id"), (2, "u16", "x"), (4, "u16", "y"),
        (7, "u16", "w"), (9, "u16", "h"), (11, "u16", "p0"),
        (13, "u16", "p1"), (15, "u16", "p2"),
    ]),
    84: ("Switch / Special (op84)", [(1, "u8", "id"), (7, "u16", "p0")]),
    85: ("Spawn (op85)", [
        (1, "u8", "id"), (2, "u16", "x"), (4, "u16", "y"),
        (7, "u16", "p0"), (9, "u16", "p1"), (11, "u16", "p2"),
    ]),
    100: ("Script Trigger", [
        (1, "u8", "script_id"), (2, "u16", "x"), (4, "u16", "y"),
        (6, "u8", "count"),
    ]),
}

# Inner bytecode verbs used inside opcode 100 scripts (a_gts8000.java).
FULL_SCRIPT_VERBS: Dict[int, str] = {
    105: "Toggle object 105",
    106: "Toggle object 106",
    107: "Spawn/update floating object 107",
    108: "Toggle object 108",
    109: "Wait for object(s)",
    110: "Stop matching kinematic object",
    111: "Wait counter",
    112: "Toggle object 112",
    113: "Destroy objects by id",
    114: "Toggle object 114",
    115: "Set object 115 param",
    116: "Set kinematic param",
    117: "Set kinematic target",
    118: "Set control object (assign)",
    119: "Set control state",
    120: "Set control object (release)",
    121: "Set object 121 param",
    122: "Set kinematic value",
    123: "Enable/disable object",
    124: "Kill object",
    125: "Hide/remove object",
}


def decode_full_opcode_fields(opcode: int, data: bytes) -> Dict[str, Any]:
    """Decode a Full (/16, GT-S8000) event record into named uint8/uint16 fields."""
    meta = FULL_OPCODE_META.get(int(opcode))
    out: Dict[str, Any] = {}
    if meta is None:
        return out
    for off, kind, label in meta[1]:
        if kind == "u8":
            if off < len(data):
                out[label] = data[off]
        elif kind == "s16":
            if off + 2 <= len(data):
                out[label] = struct.unpack_from("<h", data, off)[0]
        else:
            if off + 2 <= len(data):
                out[label] = struct.unpack_from("<H", data, off)[0]
    return out


def encode_full_opcode_fields(opcode: int, base_data: bytes, values: Dict[str, Any]) -> bytes:
    """Patch named uint8/uint16/int16 fields into a Full (/16) event byte buffer."""
    op = int(opcode) & 0xFF
    exp_size = FULL_FIXED_OPCODE_SIZES.get(op, len(base_data))
    buf = bytearray(base_data)
    if len(buf) < exp_size:
        buf.extend(b"\x00" * (exp_size - len(buf)))
    if buf:
        buf[0] = op
    meta = FULL_OPCODE_META.get(op)
    if meta is not None:
        for off, kind, label in meta[1]:
            if label not in values:
                continue
            val = int(values[label])
            if kind == "u8" and off < len(buf):
                buf[off] = val & 0xFF
            elif kind == "s16" and off + 2 <= len(buf):
                struct.pack_into("<h", buf, off, max(-32768, min(32767, val)))
            elif off + 2 <= len(buf):
                struct.pack_into("<H", buf, off, val & 0xFFFF)
    return bytes(buf)


POWERUP_NAMES: Dict[int, str] = {
    1: "Extra Life",
    2: "Speed Up",
    3: "Slow Down",
    4: "Expand Paddle",
    5: "Shrink Paddle",
    6: "Multi-Ball",
    7: "Bonus Cash",
    8: "Laser",
    9: "Barrier / Shield",
    10: "Magnet / Catch",
    11: "Invert Controls",
    12: "Big Ball",
    13: "Split Ball",
    14: "Small Ball",
    15: "Rocket / Missile",
    17: "Fireball / Through",
    18: "Powerball",
    19: "Explosive Ball",
    20: "Merge / Special Paddle",
    21: "Super Charge",
    22: "Debuff 22",
    23: "Debuff 23",
    24: "Debuff 24",
    25: "Extra Time (+10s)",
    51: "Star",
}


def decode_grid(raw: bytes, width: int, height: int) -> List[List[int]]:
    """Decode BB3U byte grid: 0xFF -> 0 (empty), otherwise (byte + 1) & 0xFF."""
    grid: List[List[int]] = []
    for r in range(height):
        row: List[int] = []
        base = r * width
        for c in range(width):
            b = raw[base + c]
            row.append(0 if b == 255 else ((b + 1) & 0xFF))
        grid.append(row)
    return grid


def encode_grid(grid: Sequence[Sequence[int]], width: int, height: int) -> bytes:
    """Encode tile grid back to BB3U raw bytes: 0 -> 0xFF, otherwise (val - 1) & 0xFF."""
    out = bytearray(width * height)
    idx = 0
    for r in range(height):
        row = grid[r]
        for c in range(width):
            val = int(row[c]) & 0xFF
            out[idx] = 255 if val == 0 else ((val - 1) & 0xFF)
            idx += 1
    return bytes(out)


def decode_brick_attributes(raw: bytes) -> List[Dict[str, int]]:
    """Decode /14[0]: 1 byte per tile_id (low nibble = material, high nibble = variant)."""
    attrs: List[Dict[str, int]] = []
    for i, b in enumerate(raw):
        attrs.append({
            "tile_id": i + 1,
            "raw_byte": b,
            "material_type": b & 0x0F,
            "shape_variant": (b >> 4) & 0x0F,
        })
    return attrs


def encode_brick_attributes(attrs: Sequence[Dict[str, int]]) -> bytes:
    """Serialize brick_attributes back to /14[0]."""
    out = bytearray(len(attrs))
    for i, item in enumerate(attrs):
        if "raw_byte" in item:
            out[i] = int(item["raw_byte"]) & 0xFF
        else:
            mat = int(item.get("material_type", 0)) & 0x0F
            var = int(item.get("shape_variant", 0)) & 0x0F
            out[i] = (var << 4) | mat
    return bytes(out)


def decode_brick_properties(raw: bytes) -> List[Dict[str, Any]]:
    """Decode /14[1] tagged rule records (k_ne600.java case 2)."""
    records: List[Dict[str, Any]] = []
    pos = 0
    n = len(raw)

    while pos < n:
        tag = raw[pos]
        pos += 1
        rec: Dict[str, Any] = {"tag": tag}

        if tag == 9:
            if pos + 5 > n:
                break
            p0, p1 = struct.unpack_from("<HH", raw, pos)
            pos += 4
            count = raw[pos]
            pos += 1
            rec["prefix"] = [p0, p1]
        else:
            if pos >= n:
                break
            count = raw[pos]
            pos += 1

        rec["count"] = count
        if pos + (count * 2) > n:
            avail = (n - pos) // 2
            vals = list(struct.unpack_from("<%dh" % avail, raw, pos))
            pos += avail * 2
            rec["values"] = vals
            records.append(rec)
            break

        vals = list(struct.unpack_from("<%dh" % count, raw, pos))
        pos += count * 2
        rec["values"] = vals
        records.append(rec)

    return records


def encode_brick_properties(records: Sequence[Dict[str, Any]]) -> bytes:
    """Serialize tagged rule records back to /14[1]."""
    out = bytearray()
    for rec in records:
        tag = int(rec["tag"]) & 0xFF
        vals = [int(v) for v in rec.get("values", [])]
        count = len(vals)
        out.append(tag)
        if tag == 9:
            pref = rec.get("prefix", [0, 0])
            out.extend(struct.pack("<HH", int(pref[0]) & 0xFFFF, int(pref[1]) & 0xFFFF))
        out.append(count & 0xFF)
        if count > 0:
            out.extend(struct.pack("<%dh" % count, *vals))
    return bytes(out)


def _decode_level_events(raw: bytes, tile_px: int = 10) -> List[Dict[str, Any]]:
    """Decode BB3U event stream after the 3-byte post-grid gap (k.e(int) in k_ne600.java)."""
    events: List[Dict[str, Any]] = []
    pos = 0
    n = len(raw)

    while pos < n:
        op = raw[pos]

        if op in (20, 21):
            if pos + 9 > n:
                events.append({"type": "raw_tail", "hex": raw[pos:].hex()})
                break
            unk0 = raw[pos + 1]
            raw_x, raw_y = struct.unpack_from("<hh", raw, pos + 2)
            unk1 = raw[pos + 6]
            raw_item = struct.unpack_from("<H", raw, pos + 7)[0]
            tail6 = list(raw[pos + 9 : min(n, pos + 15)])
            is_star = (op == 21)
            item_id = raw_item + 1 + (50 if is_star else 0)
            events.append({
                "type": "star" if is_star else "powerup",
                "opcode": op,
                "unk0": unk0,
                "raw_x": raw_x,
                "raw_y": raw_y,
                "x": int(raw_x / tile_px),
                "y": int(raw_y / tile_px),
                "unk1": unk1,
                "item_id": item_id,
                "tail6": tail6,
            })
            pos += 9 + len(tail6)
            continue

        if op == 22:
            if pos + 25 > n:
                events.append({"type": "raw_tail", "hex": raw[pos:].hex()})
                break
            unk0 = raw[pos + 1]
            x, y = struct.unpack_from("<HH", raw, pos + 2)
            unk1 = raw[pos + 6]
            params = list(struct.unpack_from("<9H", raw, pos + 7))
            events.append({
                "type": "moving_group",
                "opcode": 22,
                "unk0": unk0,
                "x": x,
                "y": y,
                "unk1": unk1,
                "params": params,
            })
            pos += 25
            continue

        if op == 30:
            if pos + 11 > n:
                events.append({"type": "raw_tail", "hex": raw[pos:].hex()})
                break
            unk0 = raw[pos + 1]
            x, y = struct.unpack_from("<hh", raw, pos + 2)
            tail5 = list(raw[pos + 6 : pos + 11])
            events.append({
                "type": "marker_30",
                "opcode": 30,
                "unk0": unk0,
                "x": x,
                "y": y,
                "tail5": tail5,
            })
            pos += 11
            continue

        if op == 31:
            if pos + 25 > n:
                events.append({"type": "raw_tail", "hex": raw[pos:].hex()})
                break
            unk0 = raw[pos + 1]
            x, y = struct.unpack_from("<hh", raw, pos + 2)
            unk1 = raw[pos + 6]
            params = list(struct.unpack_from("<9H", raw, pos + 7))
            events.append({
                "type": "special_31",
                "opcode": 31,
                "unk0": unk0,
                "x": x,
                "y": y,
                "unk1": unk1,
                "params": params,
            })
            pos += 25
            continue

        if op == 8:
            if pos + 2 > n:
                events.append({"type": "raw_tail", "hex": raw[pos:].hex()})
                break
            count = raw[pos + 1]
            end = pos + 2 + (count * 2)
            if end > n:
                events.append({"type": "raw_tail", "hex": raw[pos:].hex()})
                break
            values = list(struct.unpack_from("<%dh" % count, raw, pos + 2))
            events.append({
                "type": "waypoint_path",
                "opcode": 8,
                "values": values,
            })
            pos = end
            continue

        if op == 1:
            if pos + 3 > n:
                events.append({"type": "raw_tail", "hex": raw[pos:].hex()})
                break
            events.append({
                "type": "marker_1",
                "opcode": 1,
                "data": list(raw[pos + 1 : pos + 3]),
            })
            pos += 3
            continue

        # Unknown opcode: preserve remaining bytes verbatim
        events.append({"type": "raw_tail", "hex": raw[pos:].hex()})
        break

    return events


def _encode_level_events(events: Sequence[Dict[str, Any]], tile_px: int = 10) -> bytes:
    """Serialize BB3U event list back to binary stream."""
    out = bytearray()
    for ev in events:
        etype = ev.get("type", "")

        if etype in ("powerup", "star"):
            is_star = (etype == "star")
            op = 21 if is_star else 20
            unk0 = int(ev.get("unk0", 0)) & 0xFF
            raw_x = int(ev.get("raw_x", int(ev.get("x", 0)) * tile_px))
            raw_y = int(ev.get("raw_y", int(ev.get("y", 0)) * tile_px))
            unk1 = int(ev.get("unk1", 0)) & 0xFF
            item_id = int(ev.get("item_id", 51 if is_star else 1))
            raw_item = max(0, item_id - 1 - (50 if is_star else 0))
            tail6 = list(ev.get("tail6", [0, 0, 0, 0, 0, 0]))
            out.append(op)
            out.append(unk0)
            out.extend(struct.pack("<hh", raw_x, raw_y))
            out.append(unk1)
            out.extend(struct.pack("<H", raw_item & 0xFFFF))
            out.extend(int(b) & 0xFF for b in tail6)

        elif etype == "moving_group":
            params = [int(p) & 0xFFFF for p in ev.get("params", [0] * 9)]
            params = (params + [0] * 9)[:9]
            out.append(22)
            out.append(int(ev.get("unk0", 0)) & 0xFF)
            out.extend(struct.pack("<HH", int(ev.get("x", 0)) & 0xFFFF, int(ev.get("y", 0)) & 0xFFFF))
            out.append(int(ev.get("unk1", 0)) & 0xFF)
            out.extend(struct.pack("<9H", *params))

        elif etype == "marker_30":
            tail5 = (list(ev.get("tail5", [0] * 5)) + [0] * 5)[:5]
            out.append(30)
            out.append(int(ev.get("unk0", 0)) & 0xFF)
            out.extend(struct.pack("<hh", int(ev.get("x", 0)), int(ev.get("y", 0))))
            out.extend(int(b) & 0xFF for b in tail5)

        elif etype == "special_31":
            params = [int(p) & 0xFFFF for p in ev.get("params", [0] * 9)]
            params = (params + [0] * 9)[:9]
            out.append(31)
            out.append(int(ev.get("unk0", 0)) & 0xFF)
            out.extend(struct.pack("<hh", int(ev.get("x", 0)), int(ev.get("y", 0))))
            out.append(int(ev.get("unk1", 0)) & 0xFF)
            out.extend(struct.pack("<9H", *params))

        elif etype == "waypoint_path":
            vals = [int(v) for v in ev.get("values", [])]
            out.append(8)
            out.append(len(vals) & 0xFF)
            if vals:
                out.extend(struct.pack("<%dh" % len(vals), *vals))

        elif etype == "marker_1":
            data = (list(ev.get("data", [0, 0])) + [0, 0])[:2]
            out.append(1)
            out.extend(int(b) & 0xFF for b in data)

        elif etype == "raw_tail":
            hex_str = ev.get("hex", "")
            if hex_str:
                out.extend(bytes.fromhex(hex_str))

    return bytes(out)


def decode_campaign_level(
    raw: bytes,
    level_index: int,
    archive_index: int,
    tile_px: Optional[int] = None,
) -> Dict[str, Any]:
    """Decode a single BB3U campaign level entry (/14[2..37])."""
    if len(raw) < 5:
        raise ValueError("Level %d buffer too small (%d bytes)." % (level_index, len(raw)))

    width = raw[0]
    height = raw[1]
    num_waves = raw[2]
    num_moving = raw[3]
    header_byte4 = raw[4]

    grid_size = width * height
    pos = 5
    base_grid = decode_grid(raw[pos : pos + grid_size], width, height)
    pos += grid_size

    waves: List[List[List[int]]] = []
    for _ in range(num_waves):
        waves.append(decode_grid(raw[pos : pos + grid_size], width, height))
        pos += grid_size

    moving_layers: List[List[List[int]]] = []
    for _ in range(num_moving):
        moving_layers.append(decode_grid(raw[pos : pos + grid_size], width, height))
        pos += grid_size

    post_grid_gap = list(raw[pos : pos + 3]) if pos + 3 <= len(raw) else []
    events: List[Dict[str, Any]] = []
    if pos + 3 < len(raw):
        events = _decode_level_events(raw[pos + 3 :], tile_px=tile_px)

    if level_index == 35:
        world, stage = 5, 8  # Boss stage
    else:
        world = (level_index // 7) + 1
        stage = (level_index % 7) + 1

    return {
        "level_index": level_index,
        "archive_index": archive_index,
        "world": world,
        "stage": stage,
        "is_boss": (level_index == 35),
        "width": width,
        "height": height,
        "header_byte4": header_byte4,
        "base_grid": base_grid,
        "waves": waves,
        "moving_layers": moving_layers,
        "post_grid_gap": post_grid_gap,
        "events": events,
    }


def encode_campaign_level(lvl: Dict[str, Any], tile_px: int = 10) -> bytes:
    """Encode a campaign level dictionary back to BB3U binary format."""
    width = int(lvl["width"])
    height = int(lvl["height"])
    waves = lvl.get("waves", [])
    moving = lvl.get("moving_layers", [])
    header_byte4 = int(lvl.get("header_byte4", 0)) & 0xFF

    out = bytearray([
        width & 0xFF,
        height & 0xFF,
        len(waves) & 0xFF,
        len(moving) & 0xFF,
        header_byte4,
    ])
    out.extend(encode_grid(lvl["base_grid"], width, height))
    for w_grid in waves:
        out.extend(encode_grid(w_grid, width, height))
    for m_grid in moving:
        out.extend(encode_grid(m_grid, width, height))

    events = lvl.get("events", [])
    gap = lvl.get("post_grid_gap", [])
    if gap or events:
        gap3 = (list(gap) + [0, 0, 0])[:3]
        out.extend(int(b) & 0xFF for b in gap3)
        out.extend(_encode_level_events(events, tile_px=tile_px))

    return bytes(out)


def decode_tileset_map(raw: bytes) -> Dict[str, Any]:
    """Decode /14[38] tileset layout map (4-byte header + w*h grid)."""
    if len(raw) < 4:
        return {"width": 0, "height": 0, "header_extra": [0, 0], "grid": []}
    w = raw[0]
    h = raw[1]
    extra = [raw[2], raw[3]]
    grid = decode_grid(raw[4 : 4 + (w * h)], w, h)
    tail = raw[4 + (w * h) :].hex()
    return {
        "width": w,
        "height": h,
        "header_extra": extra,
        "grid": grid,
        "tail_hex": tail,
    }


def encode_tileset_map(tmap: Dict[str, Any]) -> bytes:
    """Serialize tileset layout map back to /14[38]."""
    w = int(tmap["width"])
    h = int(tmap["height"])
    extra = (list(tmap.get("header_extra", [0, 0])) + [0, 0])[:2]
    out = bytearray([w & 0xFF, h & 0xFF, int(extra[0]) & 0xFF, int(extra[1]) & 0xFF])
    out.extend(encode_grid(tmap["grid"], w, h))
    tail_hex = tmap.get("tail_hex", "")
    if tail_hex:
        out.extend(bytes.fromhex(tail_hex))
    return bytes(out)


def decode_extra_mode_pool(raw: bytes, entry_index: int) -> Dict[str, Any]:
    """Decode /14[39..41] arcade/versus strip pools (5-byte header + w*h grid)."""
    if len(raw) < 5:
        return {"entry_index": entry_index, "width": 0, "height": 0, "header_extra": [0, 0, 0], "grid": []}
    w = raw[0]
    h = raw[1]
    extra = [raw[2], raw[3], raw[4]]
    grid = decode_grid(raw[5 : 5 + (w * h)], w, h)
    tail = raw[5 + (w * h) :].hex()
    return {
        "entry_index": entry_index,
        "name": EXTRA_MODE_INDICES.get(entry_index, "Extra Pool #%d" % entry_index),
        "width": w,
        "height": h,
        "header_extra": extra,
        "grid": grid,
        "tail_hex": tail,
    }


def encode_extra_mode_pool(pool: Dict[str, Any]) -> bytes:
    """Serialize extra mode strip pool back to /14[39..41]."""
    w = int(pool["width"])
    h = int(pool["height"])
    extra = (list(pool.get("header_extra", [0, 0, 0])) + [0, 0, 0])[:3]
    out = bytearray([
        w & 0xFF,
        h & 0xFF,
        int(extra[0]) & 0xFF,
        int(extra[1]) & 0xFF,
        int(extra[2]) & 0xFF,
    ])
    out.extend(encode_grid(pool["grid"], w, h))
    tail_hex = pool.get("tail_hex", "")
    if tail_hex:
        out.extend(bytes.fromhex(tail_hex))
    return bytes(out)


def decode_grid_16(raw: bytes, width: int, height: int) -> List[List[int]]:
    """Decode BB3U Full 16-bit LE grid: 0xFFFF -> 0, otherwise (val + 1) & 0xFFFF."""
    grid: List[List[int]] = []
    pos = 0
    for _ in range(height):
        row: List[int] = []
        for _ in range(width):
            v = struct.unpack_from("<H", raw, pos)[0]
            pos += 2
            row.append(0 if v == 0xFFFF else ((v + 1) & 0xFFFF))
        grid.append(row)
    return grid


def encode_grid_16(grid: Sequence[Sequence[int]], width: int, height: int) -> bytes:
    """Encode tile grid back to BB3U Full 16-bit LE raw bytes."""
    out = bytearray(width * height * 2)
    pos = 0
    for r in range(height):
        row = grid[r]
        for c in range(width):
            v = int(row[c]) & 0xFFFF
            struct.pack_into("<H", out, pos, 0xFFFF if v == 0 else ((v - 1) & 0xFFFF))
            pos += 2
    return bytes(out)


def _decode_full_events(raw: bytes, tile_px: int = 20) -> List[Dict[str, Any]]:
    """Decode BB3U Full (/16) event stream including scripting opcodes >= 100."""
    events: List[Dict[str, Any]] = []
    pos = 0
    n = len(raw)

    while pos < n:
        op = raw[pos]
        if op >= 100:
            if pos + 7 > n:
                events.append({"type": "raw_tail", "hex": raw[pos:].hex()})
                break
            cnt = raw[pos + 6]
            size = 7 + (cnt * 2)
            if pos + size > n:
                events.append({"type": "raw_tail", "hex": raw[pos:].hex()})
                break
            events.append({
                "type": "script_op",
                "opcode": op,
                "script_id": raw[pos + 1],
                "x": struct.unpack_from("<H", raw, pos + 2)[0],
                "y": struct.unpack_from("<H", raw, pos + 4)[0],
                "count": cnt,
                "hex": raw[pos : pos + size].hex(),
            })
            pos += size
            continue

        if op in (20, 21):
            size = 15 if op == 20 else 11
            if pos + 9 > n:
                events.append({"type": "raw_tail", "hex": raw[pos:].hex()})
                break
            unk0 = raw[pos + 1]
            raw_x, raw_y = struct.unpack_from("<hh", raw, pos + 2)
            unk1 = raw[pos + 6]
            raw_item = struct.unpack_from("<H", raw, pos + 7)[0]
            tail = list(raw[pos + 9 : min(n, pos + size)])
            is_star = (op == 21)
            item_id = raw_item + 1 + (50 if is_star else 0)
            events.append({
                "type": "star" if is_star else "powerup",
                "opcode": op,
                "unk0": unk0,
                "raw_x": raw_x,
                "raw_y": raw_y,
                "x": int(raw_x / tile_px),
                "y": int(raw_y / tile_px),
                "unk1": unk1,
                "item_id": item_id,
                "tail6": tail,
            })
            pos += 9 + len(tail)
            continue

        size = FULL_FIXED_OPCODE_SIZES.get(op)
        if size is None or pos + size > n:
            events.append({"type": "raw_tail", "hex": raw[pos:].hex()})
            break

        chunk = raw[pos : pos + size]
        ev_dict: Dict[str, Any] = {"type": "full_op_%d" % op, "opcode": op, "hex": chunk.hex()}
        if size >= 6 and op not in (1, 32, 33):
            ex, ey = struct.unpack_from("<hh", chunk, 2)
            ev_dict["x"] = ex
            ev_dict["y"] = ey
        events.append(ev_dict)
        pos += size

    return events


def _encode_full_events(events: Sequence[Dict[str, Any]], tile_px: int = 20) -> bytes:
    out = bytearray()
    for ev in events:
        etype = ev.get("type", "")
        if etype in ("powerup", "star"):
            is_star = (etype == "star")
            op = 21 if is_star else 20
            raw_x = int(ev.get("raw_x", int(ev.get("x", 0)) * tile_px))
            raw_y = int(ev.get("raw_y", int(ev.get("y", 0)) * tile_px))
            raw_item = max(0, int(ev.get("item_id", 51 if is_star else 1)) - 1 - (50 if is_star else 0))
            tail = list(ev.get("tail6", [0, 0] if is_star else [0, 0, 0, 0, 0, 0]))
            out.append(op)
            out.append(int(ev.get("unk0", 0)) & 0xFF)
            out.extend(struct.pack("<hh", raw_x, raw_y))
            out.append(int(ev.get("unk1", 0)) & 0xFF)
            out.extend(struct.pack("<H", raw_item & 0xFFFF))
            out.extend(int(b) & 0xFF for b in tail)
        elif "hex" in ev and ev["hex"]:
            out.extend(bytes.fromhex(ev["hex"]))
    return bytes(out)


def decode_full_level(raw: bytes, level_index: int, archive_index: int, tile_px: int = 20) -> Dict[str, Any]:
    """Decode a BB3U Full (/16[2..81]) 16-bit level with embedded background tilemap layers."""
    width = raw[0]
    height = raw[1]
    b2, b3, num_bg = raw[2], raw[3], raw[4]
    pos = 5
    grid_bytes = width * height * 2
    base_grid = decode_grid_16(raw[pos : pos + grid_bytes], width, height)
    pos += grid_bytes

    bg_layers: List[Dict[str, Any]] = []
    for _ in range(num_bg):
        bw, bh = raw[pos], raw[pos + 1]
        pos += 2
        bdata = list(raw[pos : pos + (bw * bh)])
        pos += bw * bh
        bg_layers.append({"width": bw, "height": bh, "tiles": bdata})

    events = _decode_full_events(raw[pos:], tile_px=tile_px) if pos < len(raw) else []

    is_bonus = level_index >= FULL_CAMPAIGN_COUNT
    if is_bonus:
        world, stage, is_boss = 0, (level_index - FULL_CAMPAIGN_COUNT) + 1, False
    else:
        world = (level_index // 9) + 1
        stage = (level_index % 9) + 1
        is_boss = (stage == 9)

    return {
        "format": "full",
        "level_index": level_index,
        "archive_index": archive_index,
        "world": world,
        "stage": stage,
        "is_boss": is_boss,
        "is_bonus": is_bonus,
        "width": width,
        "height": height,
        "header_extra": [b2, b3],
        "base_grid": base_grid,
        "bg_layers": bg_layers,
        "waves": [],
        "moving_layers": [],
        "events": events,
    }


def encode_full_level(lvl: Dict[str, Any], tile_px: int = 20) -> bytes:
    w, h = int(lvl["width"]), int(lvl["height"])
    extra = (list(lvl.get("header_extra", [0, 0])) + [0, 0])[:2]
    bg_layers = lvl.get("bg_layers", [])
    out = bytearray([w & 0xFF, h & 0xFF, int(extra[0]) & 0xFF, int(extra[1]) & 0xFF, len(bg_layers) & 0xFF])
    out.extend(encode_grid_16(lvl["base_grid"], w, h))
    for bg in bg_layers:
        out.append(int(bg["width"]) & 0xFF)
        out.append(int(bg["height"]) & 0xFF)
        out.extend(int(t) & 0xFF for t in bg["tiles"])
    out.extend(_encode_full_events(lvl.get("events", []), tile_px=tile_px))
    return bytes(out)


def decode_tileset_map_16(raw: bytes) -> Dict[str, Any]:
    """Decode /16[82] tileset layout map (5-byte header + 16-bit w*h grid)."""
    if len(raw) < 5:
        return {"width": 0, "height": 0, "header_extra": [0, 0, 0], "grid": [], "tail_hex": ""}
    w, h = raw[0], raw[1]
    extra = [raw[2], raw[3], raw[4]]
    end = 5 + (w * h * 2)
    return {
        "width": w,
        "height": h,
        "header_extra": extra,
        "grid": decode_grid_16(raw[5:end], w, h),
        "tail_hex": raw[end:].hex(),
    }


def encode_tileset_map_16(tmap: Dict[str, Any]) -> bytes:
    w, h = int(tmap["width"]), int(tmap["height"])
    extra = (list(tmap.get("header_extra", [0, 0, 0])) + [0, 0, 0])[:3]
    out = bytearray([w & 0xFF, h & 0xFF, int(extra[0]) & 0xFF, int(extra[1]) & 0xFF, int(extra[2]) & 0xFF])
    out.extend(encode_grid_16(tmap["grid"], w, h))
    if tmap.get("tail_hex"):
        out.extend(bytes.fromhex(tmap["tail_hex"]))
    return bytes(out)


def decode_extra_mode_pool_16(raw: bytes, entry_index: int, name: Optional[str] = None) -> Dict[str, Any]:
    """Decode /16[102..105] 16-bit arcade/versus/rush strip pools."""
    if len(raw) < 5:
        return {"entry_index": entry_index, "width": 0, "height": 0, "header_extra": [0, 0, 0], "grid": []}
    w, h = raw[0], raw[1]
    extra = [raw[2], raw[3], raw[4]]
    end = 5 + (w * h * 2)
    return {
        "entry_index": entry_index,
        "name": name or FULL_EXTRA_MODE_INDICES.get(entry_index, "Extra Pool #%d" % entry_index),
        "width": w,
        "height": h,
        "header_extra": extra,
        "grid": decode_grid_16(raw[5:end], w, h),
        "tail_hex": raw[end:].hex(),
    }


def encode_extra_mode_pool_16(pool: Dict[str, Any]) -> bytes:
    return encode_tileset_map_16(pool)


def _is_pure_tileset_map_16(raw: bytes) -> bool:
    """Return True if raw bytes match a standalone 16-bit tileset map (5-byte header, 0 bg layers, exact size)."""
    if not raw or len(raw) < 5:
        return False
    w, h = raw[0], raw[1]
    return w > 0 and h > 0 and raw[4] == 0 and len(raw) == 5 + (w * h * 2)


class LevelArchiveModel:
    """In-memory model for BB3U Lite (/14) and Full (/16) level archives."""

    def __init__(
        self,
        raw_entries: List[bytes],
        tile_px: int = 10,
        part_starts: Optional[List[int]] = None,
        prefixes: Optional[List[int]] = None,
    ) -> None:
        self.raw_entries: List[bytes] = list(raw_entries)
        self.is_full: bool = len(raw_entries) >= 83
        self.tile_px: int = int(tile_px) if (tile_px is not None and int(tile_px) > 0) else (20 if self.is_full else 10)
        self.part_starts: List[int] = list(part_starts) if part_starts else [0]
        self.prefixes: List[int] = list(prefixes) if prefixes else [0] * len(raw_entries)
        full_off = 0
        if self.is_full:
            if len(raw_entries) > 80 and _is_pure_tileset_map_16(raw_entries[80]):
                full_off = -2
        self.tileset_index: int = (FULL_TILESET_MAP_INDEX + full_off) if self.is_full else TILESET_MAP_INDEX
        self.subgrid_start: int = (FULL_SUBGRID_START + full_off) if self.is_full else len(raw_entries)
        self.subgrid_end: int = (FULL_SUBGRID_END + full_off) if self.is_full else len(raw_entries)
        self.door_subgrid_start: int = (FULL_DOOR_SUBGRID_START + full_off) if self.is_full else len(raw_entries)

        self.brick_attributes: List[Dict[str, int]] = (
            decode_brick_attributes(raw_entries[0]) if len(raw_entries) > 0 and raw_entries[0] else []
        )
        self.brick_properties: List[Dict[str, Any]] = (
            decode_brick_properties(raw_entries[1]) if len(raw_entries) > 1 and raw_entries[1] else []
        )

        self.levels: List[Dict[str, Any]] = []
        if self.is_full:
            end_idx = min(self.tileset_index, len(raw_entries))
        else:
            end_idx = min(CAMPAIGN_END_INDEX, len(raw_entries))
        for arch_idx in range(CAMPAIGN_START_INDEX, end_idx):
            blob = raw_entries[arch_idx]
            if not blob:
                continue
            lvl_idx = arch_idx - CAMPAIGN_START_INDEX
            if self.is_full:
                self.levels.append(decode_full_level(blob, lvl_idx, arch_idx, tile_px=self.tile_px))
            else:
                self.levels.append(decode_campaign_level(blob, lvl_idx, arch_idx, tile_px=self.tile_px))

        if self.is_full:
            self.tileset_map = (
                decode_tileset_map_16(raw_entries[self.tileset_index])
                if len(raw_entries) > self.tileset_index and raw_entries[self.tileset_index]
                else None
            )
        else:
            self.tileset_map = (
                decode_tileset_map(raw_entries[TILESET_MAP_INDEX])
                if len(raw_entries) > TILESET_MAP_INDEX and raw_entries[TILESET_MAP_INDEX]
                else None
            )

        self.moving_subgrids: Dict[int, Dict[str, Any]] = {}
        self.door_subgrids: Dict[int, Dict[str, Any]] = {}
        self.extra_modes: Dict[int, Dict[str, Any]] = {}
        if self.is_full:
            for idx in range(self.subgrid_start, min(self.subgrid_end, len(raw_entries))):
                if raw_entries[idx] and len(raw_entries[idx]) >= 5:
                    self.moving_subgrids[idx - self.subgrid_start] = decode_tileset_map_16(raw_entries[idx])
            for idx in range(self.door_subgrid_start, len(raw_entries)):
                if raw_entries[idx] and len(raw_entries[idx]) >= 5:
                    self.door_subgrids[idx - self.door_subgrid_start] = decode_tileset_map_16(raw_entries[idx])
            for base_idx, pool_name in FULL_EXTRA_MODE_INDICES.items():
                idx = base_idx + full_off
                if 0 <= idx < len(raw_entries) and raw_entries[idx]:
                    self.extra_modes[idx] = decode_extra_mode_pool_16(raw_entries[idx], idx, name=pool_name)
        else:
            for idx in EXTRA_MODE_INDICES:
                if idx < len(raw_entries) and raw_entries[idx]:
                    self.extra_modes[idx] = decode_extra_mode_pool(raw_entries[idx], idx)

    def to_entry_payloads(self) -> List[bytes]:
        entries = list(self.raw_entries)
        if len(entries) > 0:
            entries[0] = encode_brick_attributes(self.brick_attributes)
        if len(entries) > 1:
            entries[1] = encode_brick_properties(self.brick_properties)
        for lvl in self.levels:
            a_idx = int(lvl["archive_index"])
            if 0 <= a_idx < len(entries):
                if self.is_full:
                    entries[a_idx] = encode_full_level(lvl, tile_px=self.tile_px)
                else:
                    entries[a_idx] = encode_campaign_level(lvl, tile_px=self.tile_px)
        ts_idx = self.tileset_index
        if self.tileset_map is not None and ts_idx < len(entries):
            if self.is_full:
                entries[ts_idx] = encode_tileset_map_16(self.tileset_map)
            else:
                entries[ts_idx] = encode_tileset_map(self.tileset_map)
        if self.is_full:
            for sid, sub in self.moving_subgrids.items():
                if 0 <= self.subgrid_start + sid < len(entries):
                    entries[self.subgrid_start + sid] = encode_tileset_map_16(sub)
            for did, sub in getattr(self, "door_subgrids", {}).items():
                if 0 <= self.door_subgrid_start + did < len(entries):
                    entries[self.door_subgrid_start + did] = encode_tileset_map_16(sub)
        for idx, pool in self.extra_modes.items():
            if 0 <= idx < len(entries):
                if self.is_full:
                    entries[idx] = encode_extra_mode_pool_16(pool)
                else:
                    entries[idx] = encode_extra_mode_pool(pool)
        return entries


def decode_levels_entries(
    entries: Sequence[bytes],
    tile_px: Optional[int] = None,
    part_starts: Optional[List[int]] = None,
    prefixes: Optional[List[int]] = None,
) -> LevelArchiveModel:
    return LevelArchiveModel(list(entries), tile_px=tile_px, part_starts=part_starts, prefixes=prefixes)


def decode_levels_bytes(raw: bytes, tile_px: int = 10) -> LevelArchiveModel:
    return LevelArchiveModel(read_archive_bytes(raw), tile_px=tile_px)


def encode_levels_bytes(model: LevelArchiveModel) -> bytes:
    parts = write_multipart_archive_bytes(
        model.to_entry_payloads(),
        part_starts=model.part_starts,
        prefixes=model.prefixes,
    )
    return parts[0]
