import json
import os
from typing import Any, Dict, List, Optional, Tuple

from Qt import QtCore, QtGui, QtWidgets

from src.level_codec import POWERUP_NAMES, LevelArchiveModel


RULE_CATEGORIES: Tuple[Tuple[str, str, Optional[int], str], ...] = (
    ("worlds", "Worlds (Tag 6)", 6, "BG: /7[val] | Palettes: Font(3), HUD(4), Bricks /11[3](5)"),
    ("bricks", "Bricks (Tag 2)", 2, "Behavior(5): 2=Bomb 3=Disp 4/5=1Way 6-9=Slope 12-14=Portal 15-18=Dir 19=Switch 20=Myst 21=Crush 30=Curved"),
    ("hp_tiers", "HP Tiers (Tag 13)", 13, "Damage ref: Normal=15, Mega=20, Small=10, Laser=10/20 | Elem(3): 0=Vulnerable"),
    ("powerups", "Power-Ups (Tag 3)", 3, "Aura(0): Capsule glow category | Tutorial(1): 1=Show first-pickup tip"),
    ("shop", "Shop & Stars (Tag 14)", 14, "Max Lv(2): 0=Consumable, 1=Single, 3=3-tier | Cost 1..3 (3..5): x1,000 | Stars (6..8)"),
    ("other", "Other / Raw Tags", None, "All remaining tags (e.g. tags 5, 7, 9, 12). Tag 9 includes prefix (P0, P1)."),
)

KNOWN_STRUCTURED_TAGS = {2, 3, 6, 13, 14}

CATEGORY_COLUMN_LABELS: Dict[str, Dict[int, str]] = {
    "worlds": {0: "Portrait /8", 1: "BG /7", 3: "Font Pal", 4: "HUD Pal", 5: "Brick Pal", 8: "Debris 1", 9: "Debris 2"},
    "bricks": {0: "ID", 1: "Mat", 2: "Var", 3: "HP Tier", 5: "Behavior", 6: "Rule W", 7: "Rule H", 8: "Ov k.a[70+v]", 9: "Idle Anim", 12: "Hit Anim 1", 13: "Hit Anim 2"},
    "hp_tiers": {0: "Tier ID", 1: "HP", 3: "Elem Flag"},
    "powerups": {0: "Aura Cat", 1: "Tutorial"},
    "shop": {0: "Item ID", 1: "Icon", 2: "Max Lv", 3: "Cost 1", 4: "Cost 2", 5: "Cost 3", 6: "Stars 1", 7: "Stars 2", 8: "Stars 3"},
}

BEHAVIOR_NAMES: Dict[int, str] = {
    2: "Explosive", 3: "Dispenser", 4: "One-Way Down", 5: "One-Way Up",
    6: "Slope TL", 7: "Slope TR", 8: "Slope BR", 9: "Slope BL",
    11: "Hollow Frame", 12: "Portal A", 13: "Portal B", 14: "Portal C",
    15: "Break Top", 16: "Break Bottom", 17: "Break Left", 18: "Break Right",
    19: "Switch Group", 20: "Mystery", 21: "Crusher", 30: "Curved",
}


class RulesEditorTab(QtWidgets.QWidget):
    """Tabular editor for /14[1] global rules."""

    rules_modified = QtCore.Signal()
    status_message = QtCore.Signal(str)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self._level_model: Optional[LevelArchiveModel] = None
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        bar = QtWidgets.QHBoxLayout()
        bar.addWidget(QtWidgets.QLabel("Section:"))
        self.category_combo = QtWidgets.QComboBox()
        self.category_combo.setMinimumWidth(165)
        for key, label, _, _ in RULE_CATEGORIES:
            self.category_combo.addItem(label, key)
        self.category_combo.currentIndexChanged.connect(self._on_category_changed)
        bar.addWidget(self.category_combo)

        bar.addWidget(QtWidgets.QLabel("Filter:"))
        self.filter_edit = QtWidgets.QLineEdit()
        self.filter_edit.setPlaceholderText("Filter rows...")
        self.filter_edit.textChanged.connect(self._apply_filter)
        bar.addWidget(self.filter_edit, 1)

        btn_imp = QtWidgets.QPushButton("Import JSON...")
        btn_imp.clicked.connect(self.action_import_json)
        bar.addWidget(btn_imp)

        btn_exp = QtWidgets.QPushButton("Export JSON...")
        btn_exp.clicked.connect(self.action_export_json)
        bar.addWidget(btn_exp)
        layout.addLayout(bar)

        self.lbl_hint = QtWidgets.QLabel("")
        self.lbl_hint.setWordWrap(True)
        layout.addWidget(self.lbl_hint)

        self.table = QtWidgets.QTableWidget(0, 0)
        self.table.setAlternatingRowColors(True)
        self.table.itemChanged.connect(self._on_item_changed)
        layout.addWidget(self.table, 1)
        self._update_hint()

    def load_model(self, level_model: Optional[LevelArchiveModel]) -> None:
        self._level_model = level_model
        self._populate_table()

    def _current_category_meta(self):
        return RULE_CATEGORIES[max(0, self.category_combo.currentIndex())]

    def _update_hint(self) -> None:
        self.lbl_hint.setText(self._current_category_meta()[3])

    def _on_category_changed(self, _: int) -> None:
        self._update_hint()
        self._populate_table()

    def _make_readonly_item(self, text: str, align_right: bool = False) -> QtWidgets.QTableWidgetItem:
        item = QtWidgets.QTableWidgetItem(text)
        item.setFlags(item.flags() & ~QtCore.Qt.ItemIsEditable)
        if align_right:
            item.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        return item

    def _make_disabled_item(self) -> QtWidgets.QTableWidgetItem:
        item = QtWidgets.QTableWidgetItem("")
        item.setFlags(item.flags() & ~QtCore.Qt.ItemIsEditable & ~QtCore.Qt.ItemIsEnabled)
        item.setBackground(QtGui.QColor("#20242C"))
        return item

    def _row_info_label(self, key: str, row_idx: int, rec: Dict[str, Any]) -> str:
        vals = rec.get("values", [])
        if key == "worlds":
            bg_id = int(vals[1]) if len(vals) > 1 else 0
            return "World %d (/7[%d])" % (row_idx + 1, bg_id)
        if key == "bricks":
            mat = int(vals[1]) if len(vals) > 1 else 0
            var = int(vals[2]) if len(vals) > 2 else 0
            beh = int(vals[5]) if len(vals) > 5 else 0
            suffix = (" " + BEHAVIOR_NAMES[beh]) if beh in BEHAVIOR_NAMES else ""
            return "f=%02d M:%d V:%d%s" % (row_idx, mat, var, suffix)
        if key == "hp_tiers":
            return "Tier %02d (HP=%d)" % (row_idx, int(vals[1]) if len(vals) > 1 else 0)
        if key == "powerups":
            item_id = row_idx + 1
            return "#%02d %s" % (item_id, POWERUP_NAMES.get(item_id, "Item %d" % item_id))
        if key == "shop":
            return "Upgrade #%02d" % row_idx
        return "Tag %s (cnt=%s)" % (rec.get("tag", "?"), rec.get("count", 0))

    def _populate_table(self) -> None:
        self.table.blockSignals(True)
        self.table.clear()
        if self._level_model is None or not self._level_model.brick_properties:
            self.table.setRowCount(0)
            self.table.setColumnCount(0)
            self.table.blockSignals(False)
            return

        key, _, tag_filter, _ = self._current_category_meta()
        records = self._level_model.brick_properties
        matched = [
            (i, r) for i, r in enumerate(records)
            if (int(r.get("tag", -1)) == tag_filter if tag_filter is not None else int(r.get("tag", -1)) not in KNOWN_STRUCTURED_TAGS)
        ]
        if not matched:
            self.table.setRowCount(0)
            self.table.setColumnCount(1)
            self.table.setHorizontalHeaderLabels(["No records for this section"])
            self.table.blockSignals(False)
            return

        has_prefix = any("prefix" in r for _, r in matched)
        max_vals = max((len(r.get("values", [])) for _, r in matched), default=0)
        col_labels = CATEGORY_COLUMN_LABELS.get(key, {})
        headers = ["Rec#", "Info"] + (["P0 (u16)", "P1 (u16)"] if has_prefix else [])
        headers += [col_labels.get(i, "v[%d]" % i) for i in range(max_vals)]

        self.table.setRowCount(len(matched))
        self.table.setColumnCount(len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        v_start = 4 if has_prefix else 2

        for row_i, (rec_idx, rec) in enumerate(matched):
            self.table.setItem(row_i, 0, self._make_readonly_item(str(rec_idx), align_right=True))
            self.table.setItem(row_i, 1, self._make_readonly_item(self._row_info_label(key, row_i, rec)))
            if has_prefix:
                pref = rec.get("prefix")
                for p_i in range(2):
                    if pref is not None and p_i < len(pref):
                        it = QtWidgets.QTableWidgetItem(str(int(pref[p_i])))
                        it.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                        it.setData(QtCore.Qt.UserRole, (rec_idx, "prefix", p_i, row_i))
                        self.table.setItem(row_i, 2 + p_i, it)
                    else:
                        self.table.setItem(row_i, 2 + p_i, self._make_disabled_item())
            vals = rec.get("values", [])
            for v_i in range(max_vals):
                if v_i < len(vals):
                    it = QtWidgets.QTableWidgetItem(str(int(vals[v_i])))
                    it.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                    it.setData(QtCore.Qt.UserRole, (rec_idx, "value", v_i, row_i))
                    self.table.setItem(row_i, v_start + v_i, it)
                else:
                    self.table.setItem(row_i, v_start + v_i, self._make_disabled_item())

        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
        self.table.blockSignals(False)
        self._apply_filter(self.filter_edit.text())

    def _apply_filter(self, query: str) -> None:
        needle = query.strip().lower()
        for row in range(self.table.rowCount()):
            if not needle:
                self.table.setRowHidden(row, False)
                continue
            hit = any(
                self.table.item(row, c) is not None and needle in self.table.item(row, c).text().lower()
                for c in range(min(3, self.table.columnCount()))
            )
            self.table.setRowHidden(row, not hit)

    def _on_item_changed(self, item: QtWidgets.QTableWidgetItem) -> None:
        if self._level_model is None:
            return
        meta = item.data(QtCore.Qt.UserRole)
        if not meta:
            return
        rec_idx, kind, sub_idx, row_i = meta
        rec = self._level_model.brick_properties[rec_idx]
        old_val = int(rec["prefix"][sub_idx]) if kind == "prefix" else int(rec["values"][sub_idx])
        try:
            new_val = int(item.text().strip())
        except ValueError:
            self.table.blockSignals(True)
            item.setText(str(old_val))
            self.table.blockSignals(False)
            return

        lo, hi = (0, 65535) if kind == "prefix" else (-32768, 32767)
        if not (lo <= new_val <= hi) or new_val == old_val:
            self.table.blockSignals(True)
            item.setText(str(old_val))
            self.table.blockSignals(False)
            return

        if kind == "prefix":
            rec["prefix"][sub_idx] = new_val
        else:
            rec["values"][sub_idx] = new_val

        key = self._current_category_meta()[0]
        self.table.blockSignals(True)
        self.table.item(row_i, 1).setText(self._row_info_label(key, row_i, rec))
        self.table.blockSignals(False)
        self.rules_modified.emit()
        self.status_message.emit("Updated /14[1] rec #%d: %d -> %d." % (rec_idx, old_val, new_val))

    def action_export_json(self) -> None:
        if self._level_model is None:
            return
        out_path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export Rules JSON", "bb3u_rules.json", "JSON Files (*.json)")
        if out_path:
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(self._level_model.brick_properties, f, indent=2)
            self.status_message.emit("Exported rules to '%s'." % out_path)

    def action_import_json(self) -> None:
        if self._level_model is None:
            return
        in_path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Import Rules JSON", "", "JSON Files (*.json)")
        if not in_path:
            return
        try:
            with open(in_path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            self._level_model.brick_properties = loaded
            self._populate_table()
            self.rules_modified.emit()
            self.status_message.emit("Imported %d rule records." % len(loaded))
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Import Rules Error", str(exc))
