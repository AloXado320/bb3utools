import copy
import json
import os
import struct
from typing import Any, Dict, List, Optional, Tuple

from Qt import QtCore, QtWidgets

from src.level_codec import FULL_DOOR_SUBGRID_START, FULL_SUBGRID_START, LevelArchiveModel
from src.sprite_loader import BrickTilesetResolver
from src.ui.event_editor import EventEditorDialog, default_event_for_type
from src.ui.level_canvas import LevelCanvasWidget, SnapshotHistory, fallback_color_for_tile
from src.ui.level_inspector import LevelInspectorPanel
from src.ui.level_palette import LevelPalettePanel


class MovingSubgridTab(QtWidgets.QWidget):
    """Editor for BB3U moving_group sub-grids (/16[83..101]), door sub-grids (/16[106+]), and extra pools."""

    subgrid_modified = QtCore.Signal()
    history_changed = QtCore.Signal()
    status_message = QtCore.Signal(str)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self._level_model: Optional[LevelArchiveModel] = None
        self._resolver: Optional[BrickTilesetResolver] = None
        self._usage_map: Dict[Tuple[str, int], List[int]] = {}
        self._histories: Dict[Tuple[str, int], SnapshotHistory] = {}
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        row1 = QtWidgets.QHBoxLayout()
        row1.addWidget(QtWidgets.QLabel("Grid:"))
        self.subgrid_combo = QtWidgets.QComboBox()
        self.subgrid_combo.setMinimumWidth(240)
        self.subgrid_combo.currentIndexChanged.connect(self._on_entry_selected)
        row1.addWidget(self.subgrid_combo)

        row1.addWidget(QtWidgets.QLabel("Scale:"))
        self.scale_combo = QtWidgets.QComboBox()
        for f in (1, 2, 3, 4, 5, 6):
            self.scale_combo.addItem("%dx" % f, f)
        self.scale_combo.setCurrentIndex(0)
        self.scale_combo.currentIndexChanged.connect(lambda _: self.canvas.set_scale(int(self.scale_combo.currentData())))
        row1.addWidget(self.scale_combo)
        row1.addStretch(1)

        btn_imp = QtWidgets.QPushButton("Import JSON...")
        btn_imp.clicked.connect(self.action_import_json)
        row1.addWidget(btn_imp)

        btn_exp = QtWidgets.QPushButton("Export JSON...")
        btn_exp.clicked.connect(self.action_export_json)
        row1.addWidget(btn_exp)
        layout.addLayout(row1)

        row2 = QtWidgets.QHBoxLayout()
        row2.addWidget(QtWidgets.QLabel("W:"))
        self.spin_grid_w = QtWidgets.QSpinBox()
        self.spin_grid_w.setRange(1, 64)
        row2.addWidget(self.spin_grid_w)

        row2.addWidget(QtWidgets.QLabel("H:"))
        self.spin_grid_h = QtWidgets.QSpinBox()
        self.spin_grid_h.setRange(1, 255)
        row2.addWidget(self.spin_grid_h)

        btn_resize = QtWidgets.QPushButton("Resize")
        btn_resize.clicked.connect(self._on_resize_entry)
        row2.addWidget(btn_resize)

        btn_clear = QtWidgets.QPushButton("Clear")
        btn_clear.clicked.connect(self._on_clear_entry)
        row2.addWidget(btn_clear)

        row2.addWidget(QtWidgets.QLabel("Pal:"))
        self.palette_combo = QtWidgets.QComboBox()
        self.palette_combo.currentIndexChanged.connect(lambda _: self._on_entry_selected(self.subgrid_combo.currentIndex()))
        row2.addWidget(self.palette_combo)

        self.chk_ids = QtWidgets.QCheckBox("IDs")
        self.chk_ids.toggled.connect(self._on_view_options_changed)
        row2.addWidget(self.chk_ids)

        self.lbl_usage = QtWidgets.QLabel("")
        row2.addWidget(self.lbl_usage, 1)

        self.btn_undo = QtWidgets.QPushButton("Undo")
        self.btn_undo.setEnabled(False)
        self.btn_undo.clicked.connect(self.undo)
        row2.addWidget(self.btn_undo)

        self.btn_redo = QtWidgets.QPushButton("Redo")
        self.btn_redo.setEnabled(False)
        self.btn_redo.clicked.connect(self.redo)
        row2.addWidget(self.btn_redo)
        layout.addLayout(row2)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)

        self.palette_panel = LevelPalettePanel()
        splitter.addWidget(self.palette_panel)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(False)
        scroll.setAlignment(QtCore.Qt.AlignCenter)
        scroll.setMinimumWidth(250)

        self.canvas = LevelCanvasWidget()
        self.canvas.show_background = False
        self.canvas.show_moving_groups = False
        self.canvas.show_event_guides = False
        self.canvas.show_event_entities = False
        self.canvas.cell_selected.connect(self._on_cell_selected)
        self.canvas.brick_picked.connect(self._on_brick_picked)
        self.canvas.about_to_modify.connect(self._record_undo_state)
        self.canvas.grid_modified.connect(self._on_grid_modified)
        scroll.setWidget(self.canvas)
        splitter.addWidget(scroll)

        self.palette_panel.brush_changed.connect(self.canvas.set_brush)

        self.inspector_panel = LevelInspectorPanel()
        self.inspector_panel.raw_tile_changed.connect(self._on_inspector_tile_changed)
        self.inspector_panel.event_applied.connect(self._on_apply_cell_event)
        self.inspector_panel.event_selected.connect(self.canvas.set_selected_event)
        self.inspector_panel.event_add_requested.connect(self._on_add_event)
        self.inspector_panel.event_edit_requested.connect(self._on_edit_event)
        self.inspector_panel.event_delete_requested.connect(self._on_delete_event)
        splitter.addWidget(self.inspector_panel)

        splitter.setSizes([205, 370, 205])
        layout.addWidget(splitter, 1)

    def _compute_usage_map(self) -> Dict[Tuple[str, int], List[int]]:
        usage: Dict[Tuple[str, int], List[int]] = {}
        if self._level_model is None:
            return usage
        for lvl in self._level_model.levels:
            lvl_idx = int(lvl["level_index"])
            for ev in lvl.get("events", []):
                op = int(ev.get("opcode", -1))
                if op == 22 and ev.get("hex"):
                    raw = bytes.fromhex(ev["hex"])
                    if len(raw) >= 15:
                        sub_id = struct.unpack_from("<H", raw, 13)[0]
                        usage.setdefault(("subgrid", sub_id), [])
                        if lvl_idx not in usage[("subgrid", sub_id)]:
                            usage[("subgrid", sub_id)].append(lvl_idx)
                elif op == 3 and ev.get("hex"):
                    raw = bytes.fromhex(ev["hex"])
                    if len(raw) >= 9:
                        door_id = struct.unpack_from("<H", raw, 7)[0]
                        usage.setdefault(("door", door_id), [])
                        if lvl_idx not in usage[("door", door_id)]:
                            usage[("door", door_id)].append(lvl_idx)
        return usage

    def load_data(self, level_model: Optional[LevelArchiveModel], resolver: Optional[BrickTilesetResolver]) -> None:
        same = (level_model is self._level_model) and (level_model is not None)
        self._level_model = level_model
        self._resolver = resolver
        self._usage_map = self._compute_usage_map()
        if not same:
            self._histories.clear()

        self.palette_combo.blockSignals(True)
        self.palette_combo.clear()
        num_pals = resolver.sprite.num_palettes if resolver is not None else 1
        for p in range(num_pals):
            self.palette_combo.addItem(str(p), p)
        self.palette_combo.blockSignals(False)

        self._refresh_combo(keep_selected=same)

    def refresh_usage(self) -> None:
        if self._level_model is None:
            return
        self._usage_map = self._compute_usage_map()
        self._refresh_combo(keep_selected=True)

    def _current_entry(self) -> Optional[Tuple[str, int, Dict[str, Any]]]:
        if not self._level_model or self.subgrid_combo.count() == 0:
            return None
        kind, key_id = self.subgrid_combo.currentData()
        if kind == "subgrid":
            data = self._level_model.moving_subgrids.get(int(key_id))
        elif kind == "door":
            data = getattr(self._level_model, "door_subgrids", {}).get(int(key_id))
        else:
            data = self._level_model.extra_modes.get(int(key_id))
        return (kind, int(key_id), data) if data is not None else None

    def _current_history(self) -> Optional[SnapshotHistory]:
        cur = self._current_entry()
        if cur is None:
            return None
        key = (cur[0], cur[1])
        if key not in self._histories:
            self._histories[key] = SnapshotHistory(50)
        return self._histories[key]

    def _capture_snapshot(self) -> Dict[str, Any]:
        cur = self._current_entry()
        if cur is None:
            return {}
        _, _, d = cur
        return {"width": int(d["width"]), "height": int(d["height"]), "grid": copy.deepcopy(d["grid"]), "events": copy.deepcopy(d.get("events", []))}

    def _apply_snapshot(self, snap: Dict[str, Any]) -> None:
        cur = self._current_entry()
        if cur is None or not snap:
            return
        _, _, d = cur
        d["width"], d["height"], d["grid"], d["events"] = snap["width"], snap["height"], snap["grid"], snap["events"]
        self._refresh_combo(keep_selected=True)
        self.subgrid_modified.emit()
        self._sync_history_buttons()

    def _record_undo_state(self) -> None:
        h = self._current_history()
        if h is not None:
            h.push(self._capture_snapshot())
            self._sync_history_buttons()

    def _sync_history_buttons(self) -> None:
        self.btn_undo.setEnabled(self.can_undo())
        self.btn_redo.setEnabled(self.can_redo())
        self.history_changed.emit()

    def can_undo(self) -> bool:
        h = self._current_history()
        return h.can_undo() if h is not None else False

    def can_redo(self) -> bool:
        h = self._current_history()
        return h.can_redo() if h is not None else False

    def undo(self) -> None:
        h = self._current_history()
        if h and h.can_undo():
            prev = h.undo(self._capture_snapshot())
            if prev:
                self._apply_snapshot(prev)
                self.status_message.emit("Undo sub-grid edit.")

    def redo(self) -> None:
        h = self._current_history()
        if h and h.can_redo():
            nxt = h.redo(self._capture_snapshot())
            if nxt:
                self._apply_snapshot(nxt)
                self.status_message.emit("Redo sub-grid edit.")

    def _refresh_combo(self, keep_selected: bool) -> None:
        prev = self.subgrid_combo.currentData() if (keep_selected and self.subgrid_combo.count() > 0) else None
        self.subgrid_combo.blockSignals(True)
        self.subgrid_combo.clear()
        sel_idx = 0
        if self._level_model is not None:
            arc_tag = "/16" if getattr(self._level_model, "is_full", False) else "/14"
            for sid in sorted(self._level_model.moving_subgrids.keys()):
                sub = self._level_model.moving_subgrids[sid]
                used = self._usage_map.get(("subgrid", sid), [])
                utag = " (%d lvls)" % len(used) if used else ""
                lbl = "Mov %02d (%s[%d]) %dx%d%s" % (sid, arc_tag, FULL_SUBGRID_START + sid, sub["width"], sub["height"], utag)
                self.subgrid_combo.addItem(lbl, ("subgrid", sid))
                if prev == ("subgrid", sid):
                    sel_idx = self.subgrid_combo.count() - 1
            for did in sorted(getattr(self._level_model, "door_subgrids", {}).keys()):
                sub = self._level_model.door_subgrids[did]
                used = self._usage_map.get(("door", did), [])
                utag = " (%d lvls)" % len(used) if used else ""
                lbl = "Door %02d (%s[%d]) %dx%d%s" % (did, arc_tag, FULL_DOOR_SUBGRID_START + did, sub["width"], sub["height"], utag)
                self.subgrid_combo.addItem(lbl, ("door", did))
                if prev == ("door", did):
                    sel_idx = self.subgrid_combo.count() - 1
            for eid in sorted(self._level_model.extra_modes.keys()):
                mode = self._level_model.extra_modes[eid]
                lbl = "Pool %s[%d] %s (%dx%d)" % (arc_tag, eid, mode.get("name", ""), mode["width"], mode["height"])
                self.subgrid_combo.addItem(lbl, ("extra", eid))
                if prev == ("extra", eid):
                    sel_idx = self.subgrid_combo.count() - 1
        self.subgrid_combo.blockSignals(False)

        if self.subgrid_combo.count() > 0:
            self.subgrid_combo.setCurrentIndex(sel_idx)
            self._on_entry_selected(sel_idx)
        else:
            self.lbl_usage.setText("No sub-grids found.")
            self.canvas.set_level_view([], [], {})
            self._sync_history_buttons()

    def _attrs_map(self) -> Dict[int, Dict[str, int]]:
        if not self._level_model:
            return {}
        return {int(a["tile_id"]): a for a in self._level_model.brick_attributes}

    def _on_entry_selected(self, _: int) -> None:
        cur = self._current_entry()
        if cur is None or self._level_model is None:
            return
        kind, key_id, data = cur
        if kind in ("subgrid", "door"):
            used = self._usage_map.get((kind, key_id), [])
            self.lbl_usage.setText(("Used: " + ", ".join("L%02d" % n for n in used[:5])) if used else "Unused")
        else:
            self.lbl_usage.setText(str(data.get("name", "")))

        self.spin_grid_w.setValue(int(data["width"]))
        self.spin_grid_h.setValue(int(data["height"]))
        pal = int(self.palette_combo.currentData()) if self.palette_combo.count() > 0 else 0
        self.palette_panel.populate(self._level_model, self._resolver, pal, fallback_color_for_tile)
        self.canvas.set_level_view(data["grid"], data.get("events", []), self._attrs_map(), resolver=self._resolver, bg_pixmap=None, palette_idx=pal)
        self.inspector_panel.update_events_list(data.get("events", []))
        self._sync_history_buttons()

    def _on_view_options_changed(self, _: bool) -> None:
        self.canvas.show_tile_ids = self.chk_ids.isChecked()
        self.canvas.update()

    def _on_brick_picked(self, tid: int, sw: int, sh: int) -> None:
        self.palette_panel.select_brick(tid, preferred_w=sw, preferred_h=sh)

    def _on_grid_modified(self) -> None:
        if self.canvas.selected_cell is not None:
            self._on_cell_selected(*self.canvas.selected_cell)
        self.subgrid_modified.emit()

    def _on_clear_entry(self) -> None:
        if not self.canvas.grid:
            return
        self._record_undo_state()
        for r in range(len(self.canvas.grid)):
            for c in range(len(self.canvas.grid[r])):
                self.canvas.grid[r][c] = 0
        self.canvas.update()
        self.subgrid_modified.emit()

    def _on_resize_entry(self) -> None:
        cur = self._current_entry()
        if cur is None:
            return
        _, _, data = cur
        nw, nh = self.spin_grid_w.value(), self.spin_grid_h.value()
        ow, oh = int(data["width"]), int(data["height"])
        if nw == ow and nh == oh:
            return
        self._record_undo_state()
        new_grid = [[0 for _ in range(nw)] for _ in range(nh)]
        for r in range(min(oh, nh)):
            for c in range(min(ow, nw)):
                new_grid[r][c] = data["grid"][r][c]
        data["width"], data["height"], data["grid"] = nw, nh, new_grid
        self._refresh_combo(keep_selected=True)
        self.subgrid_modified.emit()

    def _on_cell_selected(self, col: int, row: int) -> None:
        cur = self._current_entry()
        if cur is None or not self.canvas.grid:
            return
        _, _, data = cur
        matched = next((ev for ev in data.get("events", []) if ev.get("type") in ("powerup", "star") and int(ev.get("x", -1)) == col and int(ev.get("y", -1)) == row), None)
        self.inspector_panel.update_cell(col, row, self.canvas.grid[row][col], self.canvas.find_brick_covering(col, row), matched)

    def _on_inspector_tile_changed(self, value: int) -> None:
        if self.canvas.selected_cell is None:
            return
        col, row = self.canvas.selected_cell
        if self.canvas.grid[row][col] != value:
            self._record_undo_state()
            self.canvas.grid[row][col] = value
            self.canvas.update()
            self.subgrid_modified.emit()

    def _on_apply_cell_event(self, ev_type: str, item_id: int) -> None:
        cur = self._current_entry()
        if cur is None or self.canvas.selected_cell is None:
            return
        self._record_undo_state()
        _, _, data = cur
        col, row = self.canvas.selected_cell
        events = [ev for ev in data.get("events", []) if not (ev.get("type") in ("powerup", "star") and int(ev.get("x", -1)) == col and int(ev.get("y", -1)) == row)]
        if ev_type in ("powerup", "star"):
            tp = self._level_model.tile_px if self._level_model else 20
            ev = default_event_for_type(ev_type, tile_px=tp)
            ev.update({"x": col, "y": row, "raw_x": col * tp, "raw_y": row * tp, "item_id": item_id})
            events.append(ev)
        data["events"] = events
        self.canvas.events = events
        self.inspector_panel.update_events_list(events)
        self.canvas.update()
        self.subgrid_modified.emit()

    def _on_add_event(self) -> None:
        cur = self._current_entry()
        if cur is None:
            return
        _, _, data = cur
        dlg = EventEditorDialog(is_new=True, tile_px=self._level_model.tile_px if self._level_model else 20, parent=self)
        if (dlg.exec_() if hasattr(dlg, "exec_") else dlg.exec()) != QtWidgets.QDialog.Accepted:
            return
        self._record_undo_state()
        data.setdefault("events", []).append(dlg.get_event())
        self.canvas.events = data["events"]
        self.inspector_panel.update_events_list(data["events"], select_row=len(data["events"]) - 1)
        self.canvas.update()
        self.subgrid_modified.emit()

    def _on_edit_event(self, row: int) -> None:
        cur = self._current_entry()
        if cur is None:
            return
        _, _, data = cur
        events = data.get("events", [])
        if not (0 <= row < len(events)):
            return
        dlg = EventEditorDialog(event_data=events[row], is_new=False, tile_px=self._level_model.tile_px if self._level_model else 20, parent=self)
        if (dlg.exec_() if hasattr(dlg, "exec_") else dlg.exec()) != QtWidgets.QDialog.Accepted:
            return
        self._record_undo_state()
        events[row] = dlg.get_event()
        self.inspector_panel.update_events_list(events, select_row=row)
        self.canvas.update()
        self.subgrid_modified.emit()

    def _on_delete_event(self, row: int) -> None:
        cur = self._current_entry()
        if cur is None:
            return
        _, _, data = cur
        events = data.get("events", [])
        if not (0 <= row < len(events)):
            return
        self._record_undo_state()
        events.pop(row)
        self.inspector_panel.update_events_list(events, select_row=min(row, len(events) - 1))
        self.canvas.update()
        self.subgrid_modified.emit()

    def action_export_json(self) -> None:
        cur = self._current_entry()
        if cur is None:
            return
        kind, key_id, data = cur
        out_path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export Grid JSON", "%s_%02d.json" % (kind, key_id), "JSON Files (*.json)")
        if out_path:
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            self.status_message.emit("Exported '%s'." % out_path)

    def action_import_json(self) -> None:
        cur = self._current_entry()
        if cur is None:
            return
        _, _, data = cur
        in_path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Import Grid JSON", "", "JSON Files (*.json)")
        if not in_path:
            return
        try:
            with open(in_path, "r", encoding="utf-8") as f:
                imp = json.load(f)
            self._record_undo_state()
            data["grid"] = imp["grid"]
            data["height"] = len(imp["grid"])
            data["width"] = len(imp["grid"][0]) if data["height"] > 0 else 0
            data["events"] = imp.get("events", [])
            self._refresh_combo(keep_selected=True)
            self.subgrid_modified.emit()
            self.status_message.emit("Imported '%s'." % os.path.basename(in_path))
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Import Error", str(exc))
