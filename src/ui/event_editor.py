import copy
import struct
from typing import Any, Dict, List, Optional, Tuple

from Qt import QtWidgets

from src.level_codec import (
    FULL_FIXED_OPCODE_SIZES,
    FULL_OPCODE_META,
    FULL_SCRIPT_VERBS,
    POWERUP_NAMES,
    decode_full_opcode_fields,
    encode_full_opcode_fields,
)
from src.ui.moving_preview import FullEventPreviewWidget, MovingGroupPreviewWidget


EVENT_TYPES: List[Tuple[str, str]] = [
    ("powerup", "Power-Up Drop (opcode 20)"),
    ("star", "Star / Gift (opcode 21)"),
    ("moving_group", "Moving Brick Group (opcode 22)"),
    ("marker_30", "Marker / Anchor (opcode 30)"),
    ("special_31", "Special Config (opcode 31)"),
    ("waypoint_path", "Waypoint Path (opcode 8)"),
    ("marker_1", "Control Marker (opcode 1)"),
    ("full_op", "Full Level Opcode (GT-S8000)"),
    ("script_op", "Script Opcode (OP100 / 105..125)"),
    ("raw_tail", "Raw Tail Bytes"),
]

MOVING_MODES: List[Tuple[int, str]] = [
    (0, "0 - Vertical Conveyor"),
    (1, "1 - Horizontal Conveyor"),
    (2, "2 - Circular Orbit"),
    (3, "3 - Descending Group"),
    (4, "4 - Linked Orbit"),
]


def _u16_to_s16(val: int) -> int:
    v = int(val) & 0xFFFF
    return v - 65536 if v >= 32768 else v


def _s16_to_u16(val: int) -> int:
    return int(val) & 0xFFFF


def default_event_for_type(ev_type: str, tile_px: int = 10) -> Dict[str, Any]:
    tp = max(1, int(tile_px))
    if ev_type == "powerup":
        return {"type": "powerup", "opcode": 20, "unk0": 0, "x": 0, "y": 0, "raw_x": 0, "raw_y": 0, "unk1": 0, "item_id": 6, "tail6": [0] * 6}
    if ev_type == "star":
        return {"type": "star", "opcode": 21, "unk0": 0, "x": 0, "y": 0, "raw_x": 0, "raw_y": 0, "unk1": 0, "item_id": 51, "tail6": [0] * 6}
    if ev_type == "moving_group":
        return {"type": "moving_group", "opcode": 22, "unk0": 0, "x": 11 * tp, "y": 10 * tp, "unk1": 0, "params": [2, 45, 10, 0, 6, 40, 4 * tp, 0, 0]}
    if ev_type == "marker_30":
        return {"type": "marker_30", "opcode": 30, "unk0": 0, "x": 11 * tp, "y": 5 * tp, "tail5": [0] * 5}
    if ev_type == "special_31":
        return {"type": "special_31", "opcode": 31, "unk0": 0, "x": 0, "y": 0, "unk1": 0, "params": [0] * 9}
    if ev_type == "waypoint_path":
        return {"type": "waypoint_path", "opcode": 8, "values": [0] * 12}
    if ev_type == "marker_1":
        return {"type": "marker_1", "opcode": 1, "data": [0, 0]}
    if ev_type == "full_op":
        raw = encode_full_opcode_fields(45, b"", {"x": 10 * tp, "y": 10 * tp})
        return {"type": "full_op_45", "opcode": 45, "x": 10 * tp, "y": 10 * tp, "hex": raw.hex()}
    if ev_type == "script_op":
        raw = struct.pack("<BBHHB", 100, 0, 0, 0, 0)
        return {"type": "script_op", "opcode": 100, "script_id": 0, "x": 0, "y": 0, "count": 0, "hex": raw.hex()}
    return {"type": "raw_tail", "hex": ""}


class EventEditorDialog(QtWidgets.QDialog):
    def __init__(
        self,
        event_data: Optional[Dict[str, Any]] = None,
        is_new: bool = False,
        tile_px: int = 10,
        subgrids: Optional[Dict[int, Dict[str, Any]]] = None,
        door_subgrids: Optional[Dict[int, Dict[str, Any]]] = None,
        resolver: Any = None,
        world_idx: int = 0,
        board_size: Tuple[int, int] = (23, 20),
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add Event" if is_new else "Edit Event")
        self.setModal(True)
        self._is_new = is_new
        self._tile_px = max(1, int(tile_px))
        self._subgrids = subgrids or {}
        self._door_subgrids = door_subgrids or {}
        self._resolver = resolver
        self._world_idx = int(world_idx)
        self._board_size = board_size
        self._page_index: Dict[str, int] = {}
        self._raw_op_original: Optional[Tuple[str, int]] = None
        self._full_op_is_mg = False
        self._full_op_base_bytes = b""
        self._full_op_spins: Dict[str, QtWidgets.QSpinBox] = {}
        self._event = (
            copy.deepcopy(event_data)
            if event_data is not None
            else default_event_for_type("powerup", tile_px=self._tile_px)
        )
        self._build_ui()
        self._load_event(self._event)

    @staticmethod
    def _make_spin(lo: int, hi: int, val: int = 0) -> QtWidgets.QSpinBox:
        sp = QtWidgets.QSpinBox()
        sp.setRange(lo, hi)
        sp.setValue(val)
        return sp

    def _build_ui(self) -> None:
        self.setMinimumWidth(420)
        layout = QtWidgets.QVBoxLayout(self)

        type_row = QtWidgets.QHBoxLayout()
        type_row.addWidget(QtWidgets.QLabel("Event Type:"))
        self.type_combo = QtWidgets.QComboBox()
        for key, label in EVENT_TYPES:
            self.type_combo.addItem(label, key)
        self.type_combo.setEnabled(self._is_new)
        self.type_combo.currentIndexChanged.connect(self._on_type_changed)
        type_row.addWidget(self.type_combo, 1)
        layout.addLayout(type_row)

        self.stack = QtWidgets.QStackedWidget()
        layout.addWidget(self.stack, 1)

        # Power-Up / Star
        p_item = QtWidgets.QWidget()
        f_item = QtWidgets.QFormLayout(p_item)
        self.item_x = self._make_spin(-3276, 3276)
        self.item_y = self._make_spin(-3276, 3276)
        self.item_preset = QtWidgets.QComboBox()
        self.item_preset.addItem("(Custom ID)", -1)
        for pid, pname in sorted(POWERUP_NAMES.items()):
            self.item_preset.addItem("%02d - %s" % (pid, pname), pid)
        self.item_id = self._make_spin(1, 65536, 6)
        self.item_preset.currentIndexChanged.connect(self._on_item_preset_changed)
        self.item_id.valueChanged.connect(self._sync_item_preset)
        f_item.addRow("Tile X:", self.item_x)
        f_item.addRow("Tile Y:", self.item_y)
        f_item.addRow("Preset:", self.item_preset)
        f_item.addRow("Item ID:", self.item_id)
        idx_item = self.stack.addWidget(p_item)
        self._page_index["powerup"] = idx_item
        self._page_index["star"] = idx_item

        # Moving Group (22)
        p_mg = QtWidgets.QWidget()
        mg_outer = QtWidgets.QHBoxLayout(p_mg)
        mg_outer.setContentsMargins(0, 0, 0, 0)
        f_mg = QtWidgets.QFormLayout()
        self.mg_x = self._make_spin(0, 65535)
        self.mg_y = self._make_spin(0, 65535)
        self.mg_mode = QtWidgets.QComboBox()
        for code, desc in MOVING_MODES:
            self.mg_mode.addItem(desc, code)
        self.mg_params = [self._make_spin(-32768, 32767) for _ in range(8)]
        f_mg.addRow("Anchor X (px):", self.mg_x)
        f_mg.addRow("Anchor Y (px):", self.mg_y)
        f_mg.addRow("Mode (P0):", self.mg_mode)
        labels = ["Speed (P1):", "Damping (P2):", "Sub-Grid ID (P3):", "Count (P4):", "Impulse (P5):", "Spacing (P6):", "Bound1 (P7):", "Bound2 (P8):"]
        for lbl, sp in zip(labels, self.mg_params):
            f_mg.addRow(lbl, sp)
        mg_outer.addLayout(f_mg, 1)
        self.mg_preview = MovingGroupPreviewWidget(
            board_size=self._board_size, tile_px=self._tile_px,
            subgrids=self._subgrids, resolver=self._resolver, world_idx=self._world_idx, parent=p_mg,
        )
        mg_outer.addWidget(self.mg_preview, 1)
        for w in [self.mg_x, self.mg_y, *self.mg_params]:
            w.valueChanged.connect(self._sync_mg_preview)
        self.mg_mode.currentIndexChanged.connect(self._sync_mg_preview)
        self._page_index["moving_group"] = self.stack.addWidget(p_mg)

        # Marker 30
        p_m30 = QtWidgets.QWidget()
        f_m30 = QtWidgets.QFormLayout(p_m30)
        self.m30_x = self._make_spin(-32768, 32767)
        self.m30_y = self._make_spin(-32768, 32767)
        f_m30.addRow("X (px):", self.m30_x)
        f_m30.addRow("Y (px):", self.m30_y)
        self._page_index["marker_30"] = self.stack.addWidget(p_m30)

        # Special 31
        p_s31 = QtWidgets.QWidget()
        f_s31 = QtWidgets.QFormLayout(p_s31)
        self.s31_x = self._make_spin(-32768, 32767)
        self.s31_y = self._make_spin(-32768, 32767)
        self.s31_params = [self._make_spin(0, 65535) for _ in range(9)]
        f_s31.addRow("X (px):", self.s31_x)
        f_s31.addRow("Y (px):", self.s31_y)
        grid31 = QtWidgets.QGridLayout()
        for i, sp in enumerate(self.s31_params):
            grid31.addWidget(QtWidgets.QLabel("P%d:" % i), i // 3, (i % 3) * 2)
            grid31.addWidget(sp, i // 3, (i % 3) * 2 + 1)
        f_s31.addRow("Params:", grid31)
        self._page_index["special_31"] = self.stack.addWidget(p_s31)

        # Waypoint Path (8)
        p_wp = QtWidgets.QWidget()
        l_wp = QtWidgets.QVBoxLayout(p_wp)
        l_wp.addWidget(QtWidgets.QLabel("Signed 16-bit values (comma-separated):"))
        self.wp_edit = QtWidgets.QPlainTextEdit()
        self.wp_edit.setMaximumHeight(120)
        l_wp.addWidget(self.wp_edit)
        self._page_index["waypoint_path"] = self.stack.addWidget(p_wp)

        # Marker 1
        p_m1 = QtWidgets.QWidget()
        f_m1 = QtWidgets.QFormLayout(p_m1)
        self.m1_d0 = self._make_spin(0, 255)
        self.m1_d1 = self._make_spin(0, 255)
        f_m1.addRow("Byte 0:", self.m1_d0)
        f_m1.addRow("Byte 1:", self.m1_d1)
        self._page_index["marker_1"] = self.stack.addWidget(p_m1)

        # Full Level Opcode (structured fields from FULL_OPCODE_META)
        p_fo = QtWidgets.QWidget()
        l_fo = QtWidgets.QVBoxLayout(p_fo)
        l_fo.setContentsMargins(0, 0, 0, 0)
        fo_top = QtWidgets.QHBoxLayout()
        fo_top.addWidget(QtWidgets.QLabel("Opcode:"))
        self.fo_opcode_combo = QtWidgets.QComboBox()
        for op_code in sorted(FULL_OPCODE_META.keys()):
            if op_code in (20, 21, 100):
                continue
            self.fo_opcode_combo.addItem("OP%02d - %s" % (op_code, FULL_OPCODE_META[op_code][0]), op_code)
        self.fo_opcode_combo.setEnabled(self._is_new)
        self.fo_opcode_combo.currentIndexChanged.connect(self._on_full_op_changed)
        fo_top.addWidget(self.fo_opcode_combo, 1)
        l_fo.addLayout(fo_top)
        fo_body = QtWidgets.QHBoxLayout()
        fo_body.setContentsMargins(0, 0, 0, 0)
        fo_scroll = QtWidgets.QScrollArea()
        fo_scroll.setWidgetResizable(True)
        fo_scroll.setMinimumWidth(250)
        self.fo_fields_widget = QtWidgets.QWidget()
        self.fo_fields_form = QtWidgets.QFormLayout(self.fo_fields_widget)
        fo_scroll.setWidget(self.fo_fields_widget)
        fo_body.addWidget(fo_scroll, 1)
        self.fo_preview = FullEventPreviewWidget(
            resolver=self._resolver, door_subgrids=self._door_subgrids,
            world_idx=self._world_idx, tile_px=self._tile_px, parent=p_fo,
        )
        fo_body.addWidget(self.fo_preview, 1)
        l_fo.addLayout(fo_body, 1)
        self.fo_hex_preview = QtWidgets.QLineEdit()
        self.fo_hex_preview.setReadOnly(True)
        l_fo.addWidget(self.fo_hex_preview)
        self._page_index["full_op"] = self.stack.addWidget(p_fo)

        # Script Opcode (OP100 / 105..125)
        p_sc = QtWidgets.QWidget()
        f_sc = QtWidgets.QFormLayout(p_sc)
        self.sc_opcode = QtWidgets.QComboBox()
        self.sc_opcode.addItem("100 - Script Trigger (Header)", 100)
        for verb, desc in sorted(FULL_SCRIPT_VERBS.items()):
            self.sc_opcode.addItem("%d - %s" % (verb, desc), verb)
        self.sc_id = self._make_spin(0, 255)
        self.sc_x = self._make_spin(0, 65535)
        self.sc_y = self._make_spin(0, 65535)
        self.sc_words = QtWidgets.QPlainTextEdit()
        self.sc_words.setMaximumHeight(90)
        f_sc.addRow("Script Opcode:", self.sc_opcode)
        f_sc.addRow("Script ID:", self.sc_id)
        f_sc.addRow("X (px):", self.sc_x)
        f_sc.addRow("Y (px):", self.sc_y)
        f_sc.addRow("Words (int16, comma):", self.sc_words)
        self._page_index["script_op"] = self.stack.addWidget(p_sc)

        # Raw tail
        p_rt = QtWidgets.QWidget()
        l_rt = QtWidgets.QVBoxLayout(p_rt)
        self.rt_info = QtWidgets.QLabel("")
        self.rt_info.setWordWrap(True)
        l_rt.addWidget(self.rt_info)
        l_rt.addWidget(QtWidgets.QLabel("Raw Hex Payload:"))
        self.rt_hex = QtWidgets.QPlainTextEdit()
        self.rt_hex.setMaximumHeight(120)
        l_rt.addWidget(self.rt_hex)
        self._page_index["raw_tail"] = self.stack.addWidget(p_rt)

        btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        btns.accepted.connect(self._on_accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _sync_mg_preview(self, *_: object) -> None:
        self.mg_preview.set_params(
            x=self.mg_x.value(),
            y=self.mg_y.value(),
            mode=int(self.mg_mode.currentData() or 0),
            speed=self.mg_params[0].value(),
            damping=self.mg_params[1].value(),
            subgrid_id=self.mg_params[2].value(),
            count=self.mg_params[3].value(),
            impulse=self.mg_params[4].value(),
            spacing=self.mg_params[5].value(),
        )

    def _rebuild_full_op_fields(self, opcode: int, data: bytes) -> None:
        while self.fo_fields_form.count():
            item = self.fo_fields_form.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self._full_op_spins.clear()
        self._full_op_base_bytes = bytes(data)
        meta = FULL_OPCODE_META.get(opcode)
        fields = decode_full_opcode_fields(opcode, data)
        if meta is not None:
            for _off, kind, label in meta[1]:
                if kind == "u8":
                    sp = self._make_spin(0, 255, int(fields.get(label, 0)))
                elif kind == "s16":
                    sp = self._make_spin(-32768, 32767, int(fields.get(label, 0)))
                else:
                    sp = self._make_spin(0, 65535, int(fields.get(label, 0)))
                sp.valueChanged.connect(self._update_full_op_hex_preview)
                self._full_op_spins[label] = sp
                self.fo_fields_form.addRow("%s (%s):" % (label, kind), sp)
        self._update_full_op_hex_preview()

    def _update_full_op_hex_preview(self, *_: object) -> None:
        op = int(self.fo_opcode_combo.currentData() or 1)
        vals = {k: sp.value() for k, sp in self._full_op_spins.items()}
        raw = encode_full_opcode_fields(op, self._full_op_base_bytes, vals)
        self.fo_hex_preview.setText(raw.hex(" "))
        self.fo_preview.set_event(op, vals)

    def _on_full_op_changed(self, _: int) -> None:
        if not self._is_new:
            return
        op = int(self.fo_opcode_combo.currentData() or 1)
        raw = encode_full_opcode_fields(op, b"\x00" * FULL_FIXED_OPCODE_SIZES.get(op, 7), {})
        self._rebuild_full_op_fields(op, raw)

    def _on_item_preset_changed(self, _: int) -> None:
        pid = self.item_preset.currentData()
        if pid is not None and int(pid) > 0:
            self.item_id.blockSignals(True)
            self.item_id.setValue(int(pid))
            self.item_id.blockSignals(False)

    def _sync_item_preset(self, val: int) -> None:
        idx = self.item_preset.findData(int(val))
        self.item_preset.blockSignals(True)
        self.item_preset.setCurrentIndex(idx if idx >= 0 else 0)
        self.item_preset.blockSignals(False)

    def _load_event(self, ev: Dict[str, Any]) -> None:
        orig_type = str(ev.get("type", "raw_tail"))
        self._raw_op_original = None
        self._full_op_is_mg = False
        ev_type = orig_type
        if ev_type not in self._page_index:
            if orig_type.startswith("full_op_") or "opcode" in ev:
                try:
                    op = int(ev.get("opcode", -1))
                except (TypeError, ValueError):
                    op = -1
                self._raw_op_original = (orig_type, op)
                if op == 22:
                    self._full_op_is_mg = True
                    ev_type = "moving_group"
                elif op >= 100:
                    ev_type = "script_op"
                elif op in FULL_OPCODE_META:
                    ev_type = "full_op"
                else:
                    ev_type = "raw_tail"
            else:
                ev_type = "raw_tail"
        c_idx = self.type_combo.findData(ev_type)
        if c_idx >= 0:
            self.type_combo.blockSignals(True)
            self.type_combo.setCurrentIndex(c_idx)
            self.type_combo.blockSignals(False)
        self.stack.setCurrentIndex(self._page_index[ev_type])

        if ev_type in ("powerup", "star"):
            self.item_id.setMinimum(51 if ev_type == "star" else 1)
            self.item_x.setValue(int(ev.get("x", 0)))
            self.item_y.setValue(int(ev.get("y", 0)))
            self.item_id.setValue(int(ev.get("item_id", 51 if ev_type == "star" else 6)))
            self._sync_item_preset(self.item_id.value())
        elif ev_type == "moving_group":
            if self._full_op_is_mg and ev.get("hex"):
                raw = bytes.fromhex(str(ev.get("hex", "")))
                self._full_op_base_bytes = raw
                if len(raw) >= 25:
                    ax, ay = struct.unpack_from("<HH", raw, 2)
                    p = list(struct.unpack_from("<9H", raw, 7))
                else:
                    ax, ay, p = 0, 0, [0] * 9
            else:
                ax, ay = int(ev.get("x", 0)), int(ev.get("y", 0))
                p = (list(ev.get("params", [])) + [0] * 9)[:9]
            self.mg_x.setValue(ax)
            self.mg_y.setValue(ay)
            m_idx = self.mg_mode.findData(int(p[0]))
            self.mg_mode.setCurrentIndex(max(0, m_idx))
            for i, sp in enumerate(self.mg_params):
                sp.setValue(_u16_to_s16(int(p[i + 1])))
            self._sync_mg_preview()
        elif ev_type == "marker_30":
            self.m30_x.setValue(int(ev.get("x", 0)))
            self.m30_y.setValue(int(ev.get("y", 0)))
        elif ev_type == "special_31":
            p = (list(ev.get("params", [])) + [0] * 9)[:9]
            self.s31_x.setValue(int(ev.get("x", 0)))
            self.s31_y.setValue(int(ev.get("y", 0)))
            for i, sp in enumerate(self.s31_params):
                sp.setValue(int(p[i]))
        elif ev_type == "waypoint_path":
            self.wp_edit.setPlainText(", ".join(str(int(v)) for v in ev.get("values", [])))
        elif ev_type == "marker_1":
            d = (list(ev.get("data", [])) + [0, 0])[:2]
            self.m1_d0.setValue(int(d[0]))
            self.m1_d1.setValue(int(d[1]))
        elif ev_type == "full_op":
            op = int(ev.get("opcode", 45))
            try:
                data = bytes.fromhex(str(ev.get("hex", "")))
            except ValueError:
                data = b""
            idx_op = self.fo_opcode_combo.findData(op)
            self.fo_opcode_combo.blockSignals(True)
            if idx_op >= 0:
                self.fo_opcode_combo.setCurrentIndex(idx_op)
            self.fo_opcode_combo.blockSignals(False)
            self._rebuild_full_op_fields(op, data)
        elif ev_type == "script_op":
            try:
                data = bytes.fromhex(str(ev.get("hex", "")))
            except ValueError:
                data = b""
            op = data[0] if len(data) > 0 else int(ev.get("opcode", 100))
            if self.sc_opcode.findData(op) < 0:
                self.sc_opcode.addItem("%d - Custom Script Op" % op, op)
            self.sc_opcode.setCurrentIndex(self.sc_opcode.findData(op))
            self.sc_id.setValue(data[1] if len(data) > 1 else int(ev.get("script_id", 0)))
            sx, sy = struct.unpack_from("<HH", data, 2) if len(data) >= 6 else (int(ev.get("x", 0)), int(ev.get("y", 0)))
            self.sc_x.setValue(sx)
            self.sc_y.setValue(sy)
            cnt = data[6] if len(data) > 6 else 0
            words = list(struct.unpack_from("<%dh" % cnt, data, 7)) if (cnt > 0 and len(data) >= 7 + cnt * 2) else []
            self.sc_words.setPlainText(", ".join(str(w) for w in words))
        elif ev_type == "raw_tail":
            self.rt_hex.setPlainText(str(ev.get("hex", "")))
            try:
                data = bytes.fromhex(str(ev.get("hex", "")))
            except ValueError:
                data = b""
            if self._raw_op_original is not None:
                orig_type, op = self._raw_op_original
                if op == 100 or orig_type == "script_op":
                    fields = decode_full_opcode_fields(100, data)
                    info = "[OP100] %s — script_id=%s @(%s,%s) words=%s" % (
                        FULL_OPCODE_META[100][0],
                        fields.get("script_id", 0),
                        fields.get("x", 0),
                        fields.get("y", 0),
                        fields.get("count", 0),
                    )
                else:
                    meta = FULL_OPCODE_META.get(op)
                    name = meta[0] if meta is not None else "Unknown Full opcode"
                    fields = decode_full_opcode_fields(op, data)
                    kv = ", ".join("%s=%s" % (k, v) for k, v in fields.items())
                    info = "[OP%d] %s — %s" % (op, name, kv)
                self.rt_info.setText(info)
            else:
                self.rt_info.setText("Raw event bytes (hex).")

    def _on_type_changed(self, _: int) -> None:
        self._raw_op_original = None
        self.rt_info.setText("")
        self._load_event(default_event_for_type(str(self.type_combo.currentData()), tile_px=self._tile_px))

    def _build_event_dict(self) -> Dict[str, Any]:
        ev_type = str(self.type_combo.currentData())
        out = copy.deepcopy(self._event) if self._event.get("type") == ev_type else default_event_for_type(ev_type, self._tile_px)
        if ev_type in ("powerup", "star"):
            x, y = self.item_x.value(), self.item_y.value()
            out.update({"x": x, "y": y, "raw_x": x * self._tile_px, "raw_y": y * self._tile_px, "item_id": self.item_id.value()})
        elif ev_type == "moving_group":
            ax, ay = self.mg_x.value(), self.mg_y.value()
            params = [int(self.mg_mode.currentData())] + [_s16_to_u16(sp.value()) for sp in self.mg_params]
            if self._full_op_is_mg:
                buf = bytearray(self._full_op_base_bytes if len(self._full_op_base_bytes) >= 25 else bytes(25))
                buf[0] = 22
                struct.pack_into("<HH", buf, 2, ax & 0xFFFF, ay & 0xFFFF)
                struct.pack_into("<9H", buf, 7, *params)
                out = copy.deepcopy(self._event)
                out["type"] = "full_op_22"
                out["opcode"] = 22
                out["x"], out["y"] = ax, ay
                out["hex"] = bytes(buf).hex()
            else:
                out["x"], out["y"] = ax, ay
                out["params"] = params
        elif ev_type == "marker_30":
            out["x"] = self.m30_x.value()
            out["y"] = self.m30_y.value()
        elif ev_type == "special_31":
            out["x"] = self.s31_x.value()
            out["y"] = self.s31_y.value()
            out["params"] = [sp.value() for sp in self.s31_params]
        elif ev_type == "waypoint_path":
            txt = self.wp_edit.toPlainText().strip()
            vals = [int(tok.strip()) for tok in txt.replace("\n", ",").split(",") if tok.strip()] if txt else []
            out["values"] = vals
        elif ev_type == "marker_1":
            out["data"] = [self.m1_d0.value(), self.m1_d1.value()]
        elif ev_type == "full_op":
            op = int(self.fo_opcode_combo.currentData() or 1)
            vals = {k: sp.value() for k, sp in self._full_op_spins.items()}
            raw = encode_full_opcode_fields(op, self._full_op_base_bytes, vals)
            out = copy.deepcopy(self._event) if (not self._is_new and self._raw_op_original is not None) else {}
            out["type"] = "full_op_%d" % op
            out["opcode"] = op
            out["hex"] = raw.hex()
            if "x" in vals and "y" in vals:
                out["x"], out["y"] = int(vals["x"]), int(vals["y"])
        elif ev_type == "script_op":
            op = int(self.sc_opcode.currentData() or 100)
            sid, sx, sy = self.sc_id.value(), self.sc_x.value(), self.sc_y.value()
            txt = self.sc_words.toPlainText().strip()
            words = [int(tok.strip()) for tok in txt.replace("\n", ",").split(",") if tok.strip()] if txt else []
            raw = bytearray(struct.pack("<BBHHB", op & 0xFF, sid & 0xFF, sx & 0xFFFF, sy & 0xFFFF, len(words) & 0xFF))
            if words:
                raw.extend(struct.pack("<%dh" % len(words), *words))
            out = {
                "type": "script_op",
                "opcode": op,
                "script_id": sid,
                "x": sx, "y": sy, "count": len(words),
                "hex": bytes(raw).hex(),
            }
        else:
            hex_clean = "".join(self.rt_hex.toPlainText().split())
            bytes.fromhex(hex_clean)
            if self._raw_op_original is not None and not self._is_new:
                orig_type, op = self._raw_op_original
                out = copy.deepcopy(self._event)
                out["type"] = orig_type
                if op >= 0:
                    out["opcode"] = op
                out["hex"] = hex_clean.lower()
            else:
                out = {"type": "raw_tail", "hex": hex_clean.lower()}
        return out

    def _on_accept(self) -> None:
        try:
            self._event = self._build_event_dict()
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Invalid Event Data", str(exc))
            return
        self.accept()

    def get_event(self) -> Dict[str, Any]:
        return copy.deepcopy(self._event)
