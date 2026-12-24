from typing import Any, Dict, List, Optional, Tuple

from Qt import QtCore, QtWidgets

from src.level_codec import POWERUP_NAMES


def format_event_summary(ev: Dict[str, Any]) -> str:
    ev_type = str(ev.get("type", "unknown"))
    if ev_type in ("powerup", "star"):
        item_id = int(ev.get("item_id", 0))
        desc = POWERUP_NAMES.get(item_id, "Item %d" % item_id)
        return "(%d,%d) [%s] %s" % (ev.get("x", 0), ev.get("y", 0), ev_type.upper(), desc)
    if ev_type == "moving_group":
        p = ev.get("params", [0] * 9)
        return "[MOVING] m=%d n=%d @(%d,%d)" % (p[0] if p else 0, p[4] if len(p) > 4 else 0, ev.get("x", 0), ev.get("y", 0))
    if ev_type == "waypoint_path":
        vals = ev.get("values", [])
        spd = vals[2] if len(vals) > 2 else 0
        loop = "Loop" if (len(vals) > 11 and vals[11] == 1) else "PingPong"
        return "[PATH] spd=%d %s (%d vals)" % (spd, loop, len(vals))
    if ev_type == "marker_1":
        return "[MARKER_1] data=%r" % (ev.get("data", [0, 0]),)
    if ev_type == "marker_30":
        return "[MARKER_30] @(%d,%d)" % (ev.get("x", 0), ev.get("y", 0))
    if ev_type == "special_31":
        return "[SPECIAL_31] @(%d,%d)" % (ev.get("x", 0), ev.get("y", 0))
    if ev_type == "raw_tail":
        return "[RAW_TAIL] %d bytes" % (len(str(ev.get("hex", ""))) // 2)
    return "[%s]" % ev_type


class LevelInspectorPanel(QtWidgets.QGroupBox):
    raw_tile_changed = QtCore.Signal(int)
    event_applied = QtCore.Signal(str, int)
    event_selected = QtCore.Signal(int)
    event_add_requested = QtCore.Signal()
    event_edit_requested = QtCore.Signal(int)
    event_delete_requested = QtCore.Signal(int)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__("Cell & Events", parent)
        self.setMinimumWidth(190)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 6, 4, 4)
        layout.setSpacing(4)

        self.lbl_cell = QtWidgets.QLabel("Cell: None")
        layout.addWidget(self.lbl_cell)

        self.lbl_brick = QtWidgets.QLabel("Brick: None")
        self.lbl_brick.setWordWrap(True)
        layout.addWidget(self.lbl_brick)

        form = QtWidgets.QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(4)

        self.spin_raw_id = QtWidgets.QSpinBox()
        self.spin_raw_id.setRange(0, 255)
        self.spin_raw_id.valueChanged.connect(self.raw_tile_changed.emit)
        form.addRow("Raw ID:", self.spin_raw_id)

        self.combo_ev_type = QtWidgets.QComboBox()
        self.combo_ev_type.addItems(["none", "powerup", "star"])
        form.addRow("Type:", self.combo_ev_type)

        self.combo_item_id = QtWidgets.QComboBox()
        for item_id, label in sorted(POWERUP_NAMES.items()):
            self.combo_item_id.addItem("%d - %s" % (item_id, label), item_id)
        for gift_id in range(52, 72):
            self.combo_item_id.addItem("%d - Gift #%d" % (gift_id, gift_id - 51), gift_id)
        form.addRow("Item:", self.combo_item_id)
        layout.addLayout(form)

        btn_apply = QtWidgets.QPushButton("Apply Cell Item")
        btn_apply.clicked.connect(self._on_apply_clicked)
        layout.addWidget(btn_apply)

        layout.addWidget(QtWidgets.QLabel("Level Events (Dbl-click edit):"))
        self.events_list = QtWidgets.QListWidget()
        self.events_list.currentRowChanged.connect(self.event_selected.emit)
        self.events_list.itemDoubleClicked.connect(lambda _: self._on_edit_clicked())
        layout.addWidget(self.events_list, 1)

        ev_btns = QtWidgets.QHBoxLayout()
        btn_add = QtWidgets.QPushButton("Add...")
        btn_add.clicked.connect(self.event_add_requested.emit)
        btn_edit = QtWidgets.QPushButton("Edit...")
        btn_edit.clicked.connect(self._on_edit_clicked)
        btn_del = QtWidgets.QPushButton("Del")
        btn_del.clicked.connect(self._on_delete_clicked)
        for b in (btn_add, btn_edit, btn_del):
            ev_btns.addWidget(b)
        layout.addLayout(ev_btns)

    def update_cell(
        self,
        col: int,
        row: int,
        raw_tile_id: int,
        covered_brick: Optional[Tuple[int, int, int, int, int]],
        matched_event: Optional[Dict[str, Any]],
    ) -> None:
        self.lbl_cell.setText("Cell: (%d, %d)" % (col, row))
        if covered_brick is not None:
            self.lbl_brick.setText("Brick: #%d (%dx%d) @ (%d,%d)" % (covered_brick[2], covered_brick[3], covered_brick[4], covered_brick[0], covered_brick[1]))
        else:
            self.lbl_brick.setText("Brick: None")

        self.spin_raw_id.blockSignals(True)
        self.spin_raw_id.setValue(raw_tile_id)
        self.spin_raw_id.blockSignals(False)

        if matched_event is None:
            self.combo_ev_type.setCurrentText("none")
        else:
            self.combo_ev_type.setCurrentText(str(matched_event["type"]))
            idx = self.combo_item_id.findData(int(matched_event["item_id"]))
            if idx >= 0:
                self.combo_item_id.setCurrentIndex(idx)

    def update_events_list(self, events: List[Dict[str, Any]], select_row: int = -1) -> None:
        self.events_list.blockSignals(True)
        self.events_list.clear()
        for ev in events:
            self.events_list.addItem(format_event_summary(ev))
        if 0 <= select_row < len(events):
            self.events_list.setCurrentRow(select_row)
        self.events_list.blockSignals(False)
        self.event_selected.emit(self.events_list.currentRow())

    def _on_apply_clicked(self) -> None:
        self.event_applied.emit(self.combo_ev_type.currentText(), int(self.combo_item_id.currentData()))

    def _on_edit_clicked(self) -> None:
        row = self.events_list.currentRow()
        if row >= 0:
            self.event_edit_requested.emit(row)

    def _on_delete_clicked(self) -> None:
        row = self.events_list.currentRow()
        if row >= 0:
            self.event_delete_requested.emit(row)
