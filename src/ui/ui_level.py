import copy
import json
import os
from typing import Any, Dict, List, Optional, Tuple

from Qt import QtCore, QtGui, QtWidgets

from src.level_codec import LevelArchiveModel
from src.sprite_loader import BrickTilesetResolver
from src.ui.event_editor import EventEditorDialog, default_event_for_type
from src.ui.level_canvas import LevelCanvasWidget, SnapshotHistory, fallback_color_for_tile
from src.ui.level_inspector import LevelInspectorPanel
from src.ui.level_palette import LevelPalettePanel


QAction = getattr(QtGui, "QAction", None) or QtWidgets.QAction


class LevelEditorTab(QtWidgets.QWidget):
    """BB3U Level Editor tab (Campaign L00..L35 + Extra Mode Pools /14[39..41])."""

    modified = QtCore.Signal()
    history_changed = QtCore.Signal()
    status_message = QtCore.Signal(str)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self._archive_buffers: Dict[str, List[bytes]] = {}
        self._level_model: Optional[LevelArchiveModel] = None
        self._resolver: Optional[BrickTilesetResolver] = None
        self._bg_cache: Dict[int, QtGui.QPixmap] = {}
        self._histories: Dict[str, SnapshotHistory] = {}
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        row1 = QtWidgets.QHBoxLayout()
        row1.addWidget(QtWidgets.QLabel("Level:"))
        self.level_combo = QtWidgets.QComboBox()
        self.level_combo.setMinimumWidth(165)
        self.level_combo.currentIndexChanged.connect(self._on_level_selected)
        row1.addWidget(self.level_combo)

        row1.addWidget(QtWidgets.QLabel("Layer:"))
        self.layer_combo = QtWidgets.QComboBox()
        self.layer_combo.setMinimumWidth(100)
        self.layer_combo.currentIndexChanged.connect(self._on_layer_selected)
        row1.addWidget(self.layer_combo)

        self.btn_layers = QtWidgets.QPushButton("Layers")
        self.btn_layers.setMenu(self._build_layers_menu())
        row1.addWidget(self.btn_layers)

        row1.addWidget(QtWidgets.QLabel("Scale:"))
        self.scale_combo = QtWidgets.QComboBox()
        for f in (1, 2, 3, 4, 5, 6):
            self.scale_combo.addItem("%dx" % f, f)
        self.scale_combo.currentIndexChanged.connect(lambda _: self.canvas.set_scale(int(self.scale_combo.currentData())))
        row1.addWidget(self.scale_combo)
        row1.addStretch(1)

        btn_imp = QtWidgets.QPushButton("Import JSON...")
        btn_imp.clicked.connect(self.action_import_level_json)
        row1.addWidget(btn_imp)

        btn_exp = QtWidgets.QPushButton("Export JSON...")
        btn_exp.clicked.connect(self.action_export_level_json)
        row1.addWidget(btn_exp)
        layout.addLayout(row1)

        row2 = QtWidgets.QHBoxLayout()
        row2.addWidget(QtWidgets.QLabel("Pal:"))
        self.palette_combo = QtWidgets.QComboBox()
        self.palette_combo.addItem("Auto (World)", -1)
        self.palette_combo.currentIndexChanged.connect(lambda _: self._on_layer_selected(self.layer_combo.currentIndex()))
        row2.addWidget(self.palette_combo)

        self.chk_bg = QtWidgets.QCheckBox("BG")
        self.chk_bg.setChecked(True)
        self.chk_bg.toggled.connect(self._on_view_options_changed)
        row2.addWidget(self.chk_bg)

        self.chk_guides = QtWidgets.QCheckBox("Guides")
        self.chk_guides.setChecked(True)
        self.chk_guides.toggled.connect(self._on_view_options_changed)
        row2.addWidget(self.chk_guides)

        self.chk_ids = QtWidgets.QCheckBox("IDs")
        self.chk_ids.toggled.connect(self._on_view_options_changed)
        row2.addWidget(self.chk_ids)
        row2.addStretch(1)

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
        self.palette_panel.brush_changed.connect(self.canvas.set_brush if hasattr(self, "canvas") else lambda *_: None)
        splitter.addWidget(self.palette_panel)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(False)
        scroll.setAlignment(QtCore.Qt.AlignCenter)
        scroll.setMinimumWidth(250)
        self.canvas = LevelCanvasWidget()
        self.canvas.cell_selected.connect(self._on_cell_selected)
        self.canvas.brick_picked.connect(self._on_brick_picked)
        self.canvas.about_to_modify.connect(self._record_undo_state)
        self.canvas.grid_modified.connect(self._on_canvas_grid_modified)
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

    def _build_layers_menu(self) -> QtWidgets.QMenu:
        menu = QtWidgets.QMenu(self)
        act_wave = QAction("Add Wave Layer", self)
        act_wave.triggered.connect(lambda: self._add_layer("wave", False))
        menu.addAction(act_wave)

        act_mov = QAction("Add Moving Layer", self)
        act_mov.triggered.connect(lambda: self._add_layer("moving", False))
        menu.addAction(act_mov)

        act_mov_wp = QAction("Add Moving Layer + Waypoint Path", self)
        act_mov_wp.triggered.connect(lambda: self._add_layer("moving", True))
        menu.addAction(act_mov_wp)

        menu.addSeparator()
        act_clear = QAction("Clear Current Layer", self)
        act_clear.triggered.connect(self._clear_current_layer)
        menu.addAction(act_clear)

        self.act_layer_delete = QAction("Delete Current Layer", self)
        self.act_layer_delete.triggered.connect(self._delete_current_layer)
        menu.addAction(self.act_layer_delete)
        return menu

    def load_data(
        self,
        archive_buffers: Dict[str, List[bytes]],
        level_model: Optional[LevelArchiveModel],
        resolver: Optional[BrickTilesetResolver],
    ) -> None:
        self._archive_buffers = archive_buffers
        self._level_model = level_model
        self._resolver = resolver
        self._bg_cache.clear()
        self._histories.clear()

        self.palette_combo.blockSignals(True)
        self.palette_combo.clear()
        self.palette_combo.addItem("Auto (World)", -1)
        if resolver is not None:
            for p_idx in range(resolver.sprite.num_palettes):
                self.palette_combo.addItem("Palette %d" % p_idx, p_idx)
        self.palette_combo.blockSignals(False)

        self.level_combo.blockSignals(True)
        self.level_combo.clear()
        if level_model is not None:
            for pos, lvl in enumerate(level_model.levels):
                idx = int(lvl["level_index"])
                lbl = "L35 (W5-Boss)" if lvl.get("is_boss") else "L%02d (W%d-S%d)" % (idx, lvl["world"], lvl["stage"])
                self.level_combo.addItem(lbl, ("campaign", pos))
            for e_idx, pool in sorted(level_model.extra_modes.items()):
                self.level_combo.addItem("/14[%d] %s" % (e_idx, pool["name"]), ("extra", e_idx))
        self.level_combo.blockSignals(False)

        if self.level_combo.count() > 0:
            self._on_level_selected(0)
        else:
            self.canvas.set_level_view([], [], {})
            self._sync_history_buttons()

    def _current_target(self) -> Tuple[Optional[str], Optional[Dict[str, Any]]]:
        if self._level_model is None or self.level_combo.count() == 0:
            return None, None
        kind, key = self.level_combo.currentData()
        if kind == "campaign" and 0 <= key < len(self._level_model.levels):
            return "campaign", self._level_model.levels[key]
        if kind == "extra" and key in self._level_model.extra_modes:
            return "extra", self._level_model.extra_modes[key]
        return None, None

    def _attrs_map(self) -> Dict[int, Dict[str, int]]:
        if not self._level_model:
            return {}
        return {int(a["tile_id"]): a for a in self._level_model.brick_attributes}

    def _current_history(self) -> Optional[SnapshotHistory]:
        if self.level_combo.count() == 0:
            return None
        key = str(self.level_combo.currentData())
        if key not in self._histories:
            self._histories[key] = SnapshotHistory(50)
        return self._histories[key]

    def _capture_snapshot(self) -> Dict[str, Any]:
        kind, obj = self._current_target()
        if obj is None:
            return {}
        if kind == "extra":
            return {"kind": "extra", "grid": copy.deepcopy(obj["grid"])}
        return {
            "kind": "campaign",
            "base_grid": copy.deepcopy(obj["base_grid"]),
            "waves": copy.deepcopy(obj.get("waves", [])),
            "moving_layers": copy.deepcopy(obj.get("moving_layers", [])),
            "events": copy.deepcopy(obj.get("events", [])),
            "layer": self.layer_combo.currentData() if self.layer_combo.count() > 0 else ("base", 0),
        }

    def _apply_snapshot(self, snap: Dict[str, Any]) -> None:
        kind, obj = self._current_target()
        if obj is None or not snap:
            return
        if kind == "extra":
            obj["grid"] = snap["grid"]
            self._rebuild_layer_combo(("base", 0))
        else:
            obj["base_grid"] = snap["base_grid"]
            obj["waves"] = snap["waves"]
            obj["moving_layers"] = snap["moving_layers"]
            obj["events"] = snap["events"]
            self._rebuild_layer_combo(snap.get("layer", ("base", 0)))
            self.inspector_panel.update_events_list(obj.get("events", []))
        self.modified.emit()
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
                self.status_message.emit("Undo level edit.")

    def redo(self) -> None:
        h = self._current_history()
        if h and h.can_redo():
            nxt = h.redo(self._capture_snapshot())
            if nxt:
                self._apply_snapshot(nxt)
                self.status_message.emit("Redo level edit.")

    def _get_world_bg_pixmap(self, world_idx: int) -> QtGui.QPixmap:
        bg_idx = self._resolver.get_world_bg_index(world_idx) if self._resolver else world_idx
        if bg_idx in self._bg_cache:
            return self._bg_cache[bg_idx]
        pm = QtGui.QPixmap()
        for name, entries in self._archive_buffers.items():
            if name.lstrip("/").lower() == "7" and 0 <= bg_idx < len(entries) and entries[bg_idx]:
                pm = QtGui.QPixmap.fromImage(QtGui.QImage.fromData(entries[bg_idx], "PNG"))
                break
        self._bg_cache[bg_idx] = pm
        return pm

    def refresh_backgrounds(self) -> None:
        self._bg_cache.clear()
        self._on_layer_selected(self.layer_combo.currentIndex())

    def _rebuild_layer_combo(self, select_layer: Tuple[str, int] = ("base", 0)) -> None:
        kind, obj = self._current_target()
        self.layer_combo.blockSignals(True)
        self.layer_combo.clear()
        if kind == "extra" and obj is not None:
            self.layer_combo.addItem("Strip Pool", ("base", 0))
            self.btn_layers.setEnabled(False)
        elif kind == "campaign" and obj is not None:
            self.btn_layers.setEnabled(True)
            self.layer_combo.addItem("Base Grid", ("base", 0))
            for i in range(len(obj.get("waves", []))):
                self.layer_combo.addItem("Wave %d" % (i + 1), ("wave", i))
            for i in range(len(obj.get("moving_layers", []))):
                self.layer_combo.addItem("Moving %d" % (i + 1), ("moving", i))
        target_i = 0
        for i in range(self.layer_combo.count()):
            if self.layer_combo.itemData(i) == select_layer:
                target_i = i
                break
        self.layer_combo.setCurrentIndex(target_i)
        self.layer_combo.blockSignals(False)
        self._on_layer_selected(target_i)

    def _on_level_selected(self, _: int) -> None:
        kind, obj = self._current_target()
        if obj is None:
            return
        self._rebuild_layer_combo(("base", 0))
        self.inspector_panel.update_events_list(obj.get("events", []) if kind == "campaign" else [])
        self._sync_history_buttons()

    def _on_layer_selected(self, _: int) -> None:
        kind, obj = self._current_target()
        if obj is None or self._level_model is None or self.layer_combo.count() == 0:
            return
        if kind == "extra":
            grid = obj["grid"]
            events = []
            world_idx = 0
        else:
            lkind, sub = self.layer_combo.currentData()
            grid = obj["base_grid"] if lkind == "base" else (obj["waves"][sub] if lkind == "wave" else obj["moving_layers"][sub])
            events = obj.get("events", [])
            world_idx = max(0, int(obj["world"]) - 1)
            self.act_layer_delete.setEnabled(lkind != "base")

        sel_pal = self.palette_combo.currentData()
        pal_idx = int(sel_pal) if (sel_pal is not None and int(sel_pal) >= 0) else (
            self._resolver.get_world_palette(world_idx) if self._resolver else 0
        )
        self.palette_panel.populate(self._level_model, self._resolver, pal_idx, fallback_color_for_tile)
        self.canvas.set_level_view(
            grid, events, self._attrs_map(),
            resolver=self._resolver, bg_pixmap=self._get_world_bg_pixmap(world_idx), palette_idx=pal_idx,
        )

    def _add_layer(self, kind: str, with_wp: bool) -> None:
        t_kind, lvl = self._current_target()
        if t_kind != "campaign" or lvl is None:
            return
        self._record_undo_state()
        key = "waves" if kind == "wave" else "moving_layers"
        layers = lvl.setdefault(key, [])
        w, h = int(lvl["width"]), int(lvl["height"])
        layers.append([[0 for _ in range(w)] for _ in range(h)])
        if kind == "moving" and with_wp:
            lvl.setdefault("events", []).append(default_event_for_type("waypoint_path"))
            self.inspector_panel.update_events_list(lvl["events"])
        self._rebuild_layer_combo((kind, len(layers) - 1))
        self.modified.emit()

    def _clear_current_layer(self) -> None:
        if not self.canvas.grid:
            return
        self._record_undo_state()
        for r in range(len(self.canvas.grid)):
            for c in range(len(self.canvas.grid[r])):
                self.canvas.grid[r][c] = 0
        self.canvas.update()
        self.modified.emit()

    def _delete_current_layer(self) -> None:
        t_kind, lvl = self._current_target()
        if t_kind != "campaign" or lvl is None:
            return
        lkind, sub = self.layer_combo.currentData()
        if lkind == "base":
            return
        self._record_undo_state()
        layers = lvl.get("waves" if lkind == "wave" else "moving_layers", [])
        if 0 <= sub < len(layers):
            layers.pop(sub)
        self._rebuild_layer_combo(("base", 0))
        self.modified.emit()

    def _on_view_options_changed(self, _: bool) -> None:
        self.canvas.show_background = self.chk_bg.isChecked()
        self.canvas.show_event_guides = self.chk_guides.isChecked()
        self.canvas.show_tile_ids = self.chk_ids.isChecked()
        self.canvas.update()

    def _on_brick_picked(self, tile_id: int, span_w: int, span_h: int) -> None:
        self.palette_panel.select_brick(tile_id, preferred_w=span_w, preferred_h=span_h)

    def _on_canvas_grid_modified(self) -> None:
        if self.canvas.selected_cell is not None:
            self._on_cell_selected(*self.canvas.selected_cell)
        self.modified.emit()

    def _on_cell_selected(self, col: int, row: int) -> None:
        t_kind, obj = self._current_target()
        if obj is None or not self.canvas.grid:
            return
        matched = None
        if t_kind == "campaign":
            for ev in obj.get("events", []):
                if ev.get("type") in ("powerup", "star") and int(ev.get("x", -1)) == col and int(ev.get("y", -1)) == row:
                    matched = ev
                    break
        self.inspector_panel.update_cell(col, row, self.canvas.grid[row][col], self.canvas.find_brick_covering(col, row), matched)

    def _on_inspector_tile_changed(self, value: int) -> None:
        if self.canvas.selected_cell is None:
            return
        col, row = self.canvas.selected_cell
        if self.canvas.grid[row][col] != value:
            self._record_undo_state()
            self.canvas.grid[row][col] = value
            self.canvas.update()
            self.modified.emit()

    def _on_apply_cell_event(self, ev_type: str, item_id: int) -> None:
        t_kind, lvl = self._current_target()
        if t_kind != "campaign" or lvl is None or self.canvas.selected_cell is None:
            return
        self._record_undo_state()
        col, row = self.canvas.selected_cell
        events = [
            ev for ev in lvl.get("events", [])
            if not (ev.get("type") in ("powerup", "star") and int(ev.get("x", -1)) == col and int(ev.get("y", -1)) == row)
        ]
        if ev_type in ("powerup", "star"):
            tp = self._level_model.tile_px if self._level_model else 10
            ev = default_event_for_type(ev_type, tile_px=tp)
            ev.update({"x": col, "y": row, "raw_x": col * tp, "raw_y": row * tp, "item_id": item_id})
            events.append(ev)
        lvl["events"] = events
        self.canvas.events = events
        self.inspector_panel.update_events_list(events)
        self.canvas.update()
        self.modified.emit()

    def _on_add_event(self) -> None:
        t_kind, lvl = self._current_target()
        if t_kind != "campaign" or lvl is None:
            return
        dlg = EventEditorDialog(is_new=True, tile_px=self._level_model.tile_px if self._level_model else 10, parent=self)
        if (dlg.exec_() if hasattr(dlg, "exec_") else dlg.exec()) != QtWidgets.QDialog.Accepted:
            return
        self._record_undo_state()
        lvl.setdefault("events", []).append(dlg.get_event())
        self.canvas.events = lvl["events"]
        self.inspector_panel.update_events_list(lvl["events"], select_row=len(lvl["events"]) - 1)
        self.canvas.update()
        self.modified.emit()

    def _on_edit_event(self, row: int) -> None:
        t_kind, lvl = self._current_target()
        if t_kind != "campaign" or lvl is None:
            return
        events = lvl.get("events", [])
        if not (0 <= row < len(events)):
            return
        dlg = EventEditorDialog(event_data=events[row], is_new=False, tile_px=self._level_model.tile_px if self._level_model else 10, parent=self)
        if (dlg.exec_() if hasattr(dlg, "exec_") else dlg.exec()) != QtWidgets.QDialog.Accepted:
            return
        self._record_undo_state()
        events[row] = dlg.get_event()
        self.inspector_panel.update_events_list(events, select_row=row)
        self.canvas.update()
        self.modified.emit()

    def _on_delete_event(self, row: int) -> None:
        t_kind, lvl = self._current_target()
        if t_kind != "campaign" or lvl is None:
            return
        events = lvl.get("events", [])
        if not (0 <= row < len(events)):
            return
        self._record_undo_state()
        events.pop(row)
        self.inspector_panel.update_events_list(events, select_row=min(row, len(events) - 1))
        self.canvas.update()
        self.modified.emit()

    def action_export_level_json(self) -> None:
        t_kind, obj = self._current_target()
        if obj is None:
            return
        default = "bb3u_level_%02d.json" % obj["level_index"] if t_kind == "campaign" else "bb3u_pool_%d.json" % obj["entry_index"]
        out_path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export Level JSON", default, "JSON Files (*.json)")
        if out_path:
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(obj, f, indent=2)
            self.status_message.emit("Exported to '%s'." % out_path)

    def action_import_level_json(self) -> None:
        t_kind, obj = self._current_target()
        if obj is None or self._level_model is None:
            return
        in_path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Import Level JSON", "", "JSON Files (*.json)")
        if not in_path:
            return
        try:
            with open(in_path, "r", encoding="utf-8") as f:
                imp = json.load(f)
            self._record_undo_state()
            if t_kind == "extra":
                obj["grid"] = imp["grid"]
                obj["width"] = len(imp["grid"][0])
                obj["height"] = len(imp["grid"])
            else:
                obj["base_grid"] = imp["base_grid"]
                obj["waves"] = imp.get("waves", [])
                obj["moving_layers"] = imp.get("moving_layers", [])
                obj["events"] = imp.get("events", [])
                obj["width"] = len(imp["base_grid"][0])
                obj["height"] = len(imp["base_grid"])
            self._on_level_selected(self.level_combo.currentIndex())
            self.modified.emit()
            self.status_message.emit("Imported '%s'." % os.path.basename(in_path))
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Import Level Error", str(exc))
