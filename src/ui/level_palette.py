from typing import Callable, Dict, Optional, Tuple

from Qt import QtCore, QtGui, QtWidgets

from src.level_codec import LevelArchiveModel
from src.sprite_loader import BrickTilesetResolver


class LevelPalettePanel(QtWidgets.QGroupBox):
    brush_changed = QtCore.Signal(int, int, int)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__("Brick Palette", parent)
        self.setMinimumWidth(175)
        self._resolver: Optional[BrickTilesetResolver] = None
        self._active_tile_id = 0
        self._stamp_w = 1
        self._stamp_h = 1
        self._last_args: Optional[Tuple] = None

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 6, 4, 4)
        layout.setSpacing(4)

        stamp_row = QtWidgets.QHBoxLayout()
        stamp_row.addWidget(QtWidgets.QLabel("W:"))
        self.spin_w = QtWidgets.QSpinBox()
        self.spin_w.setRange(1, 23)
        self.spin_w.setEnabled(False)
        self.spin_w.valueChanged.connect(self._on_spin_changed)
        stamp_row.addWidget(self.spin_w)

        stamp_row.addWidget(QtWidgets.QLabel("H:"))
        self.spin_h = QtWidgets.QSpinBox()
        self.spin_h.setRange(1, 20)
        self.spin_h.setEnabled(False)
        self.spin_h.valueChanged.connect(self._on_spin_changed)
        stamp_row.addWidget(self.spin_h)
        layout.addLayout(stamp_row)

        self.chk_hide_empty = QtWidgets.QCheckBox("Hide empty blocks")
        self.chk_hide_empty.setChecked(True)
        self.chk_hide_empty.setToolTip("Hide blocks without sprite graphics in /11[3]")
        self.chk_hide_empty.toggled.connect(self._on_hide_empty_toggled)
        layout.addWidget(self.chk_hide_empty)

        self.list_widget = QtWidgets.QListWidget()
        self.list_widget.setIconSize(QtCore.QSize(32, 20))
        self.list_widget.currentItemChanged.connect(self._on_item_changed)
        layout.addWidget(self.list_widget)

    def populate(
        self,
        level_model: LevelArchiveModel,
        resolver: Optional[BrickTilesetResolver],
        palette_idx: int,
        fallback_color_fn: Callable[[int, Dict[int, Dict[str, int]]], QtGui.QColor],
    ) -> None:
        self._last_args = (level_model, resolver, palette_idx, fallback_color_fn)
        self._resolver = resolver
        attrs_map = {int(a["tile_id"]): a for a in level_model.brick_attributes}
        prev_tile, prev_w, prev_h = self._active_tile_id, self._stamp_w, self._stamp_h

        self.list_widget.blockSignals(True)
        self.list_widget.clear()

        empty_item = QtWidgets.QListWidgetItem("[000] Empty (Eraser)")
        empty_item.setData(QtCore.Qt.UserRole, 0)
        self.list_widget.addItem(empty_item)

        brick_ids = (
            resolver.get_canonical_palette_bricks()
            if resolver is not None
            else [t for t in sorted(attrs_map.keys()) if int(attrs_map[t]["shape_variant"]) not in (0, 14, 15)]
        )

        selected_item = empty_item
        for tid in brick_ids:
            info = attrs_map[tid]
            pm = QtGui.QPixmap()
            size_tag = "1x1"
            if resolver is not None:
                _, _, def_w, _, _, def_h = resolver.get_stamp_constraints(tid)
                size_tag = resolver.get_size_mode_label(tid)
                pm = resolver.get_brick_pixmap(tid, def_w, def_h, palette_idx)
                if self.chk_hide_empty.isChecked() and pm.isNull():
                    continue
            item = QtWidgets.QListWidgetItem("[%03d] M:%d V:%d (%s)" % (tid, info["material_type"], info["shape_variant"], size_tag))
            item.setData(QtCore.Qt.UserRole, tid)
            if not pm.isNull():
                item.setIcon(QtGui.QIcon(pm.scaled(32, 20, QtCore.Qt.KeepAspectRatio, QtCore.Qt.FastTransformation)))
            else:
                sw = QtGui.QPixmap(20, 20)
                sw.fill(fallback_color_fn(tid, attrs_map))
                item.setIcon(QtGui.QIcon(sw))
            self.list_widget.addItem(item)
            if tid == prev_tile:
                selected_item = item

        self.list_widget.setCurrentItem(selected_item)
        self.list_widget.blockSignals(False)
        sel_tid = int(selected_item.data(QtCore.Qt.UserRole))
        self._sync_controls(sel_tid, prev_w if sel_tid == prev_tile else None, prev_h if sel_tid == prev_tile else None)

    def select_brick(self, tile_id: int, preferred_w: Optional[int] = None, preferred_h: Optional[int] = None) -> None:
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            if int(item.data(QtCore.Qt.UserRole)) == tile_id:
                self.list_widget.blockSignals(True)
                self.list_widget.setCurrentItem(item)
                self.list_widget.blockSignals(False)
                break
        self._sync_controls(tile_id, preferred_w, preferred_h)

    def _sync_controls(self, tile_id: int, preferred_w: Optional[int] = None, preferred_h: Optional[int] = None) -> None:
        self._active_tile_id = tile_id
        self.spin_w.blockSignals(True)
        self.spin_h.blockSignals(True)
        if tile_id <= 0 or self._resolver is None:
            self.spin_w.setRange(1, 1)
            self.spin_h.setRange(1, 1)
            self.spin_w.setValue(1)
            self.spin_h.setValue(1)
            self.spin_w.setEnabled(False)
            self.spin_h.setEnabled(False)
            self._stamp_w, self._stamp_h = 1, 1
        else:
            min_w, max_w, def_w, min_h, max_h, def_h = self._resolver.get_stamp_constraints(tile_id)
            tw = def_w if preferred_w is None else max(min_w, min(max_w, preferred_w))
            th = def_h if preferred_h is None else max(min_h, min(max_h, preferred_h))
            self.spin_w.setRange(min_w, max_w)
            self.spin_h.setRange(min_h, max_h)
            self.spin_w.setValue(tw)
            self.spin_h.setValue(th)
            self.spin_w.setEnabled(max_w > min_w)
            self.spin_h.setEnabled(max_h > min_h)
            self._stamp_w, self._stamp_h = tw, th
        self.spin_w.blockSignals(False)
        self.spin_h.blockSignals(False)
        self.brush_changed.emit(self._active_tile_id, self._stamp_w, self._stamp_h)

    def _on_item_changed(self, current: Optional[QtWidgets.QListWidgetItem], _: Optional[QtWidgets.QListWidgetItem]) -> None:
        if current is not None:
            self._sync_controls(int(current.data(QtCore.Qt.UserRole)))

    def _on_spin_changed(self, _: int) -> None:
        self._stamp_w = self.spin_w.value()
        self._stamp_h = self.spin_h.value()
        self.brush_changed.emit(self._active_tile_id, self._stamp_w, self._stamp_h)

    def _on_hide_empty_toggled(self, _: bool) -> None:
        if self._last_args is not None:
            self.populate(*self._last_args)
