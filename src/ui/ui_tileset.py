from typing import Any, Dict, List, Optional, Set, Tuple

from Qt import QtCore, QtGui, QtWidgets

from src.level_codec import LevelArchiveModel
from src.sprite_loader import (
    ARC11_BRICK_TILESET_ENTRY,
    ARC11_CURVED_BRICK_ENTRY,
    ARC11_FALLING_BLOCK_ENTRY,
    ARC11_MYSTERY_ENTRY,
    ARC11_SWITCH_ENTRY,
    BSprite,
    BrickTilesetResolver,
)
from src.ui.level_canvas import fallback_color_for_tile
from src.ui.ui_rules import BEHAVIOR_NAMES


BLOCK_FILTER_OPTIONS: Tuple[Tuple[str, str], ...] = (
    ("all", "All Blocks"),
    ("tileset", "Tileset (/11[3])"),
    ("hybrid", "Hybrid (/11[3] + Sprite)"),
    ("sprite_only", "Sprite-Only (/11[XX])"),
)


def _event_xy(event) -> Tuple[int, int]:
    if hasattr(event, "position"):
        pt = event.position()
        return int(pt.x()), int(pt.y())
    return int(event.x()), int(event.y())


class BlockPalettePickerWidget(QtWidgets.QWidget):
    """Clickable palette swatch grid: single-click selects brush color, double-click edits ARGB."""

    color_selected = QtCore.Signal(int)
    color_edit_requested = QtCore.Signal(int)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self._colors: List[int] = []
        self._selected_idx = 0
        self._swatch_size = 22
        self._cols = 8
        self.setMouseTracking(True)

    def set_colors(self, colors: List[int], selected_idx: Optional[int] = None) -> None:
        self._colors = list(colors)
        if selected_idx is not None:
            self._selected_idx = max(0, min(selected_idx, max(0, len(self._colors) - 1)))
        rows = max(1, (len(self._colors) + self._cols - 1) // self._cols)
        self.setMinimumSize(self._cols * self._swatch_size + 4, rows * self._swatch_size + 4)
        self.resize(self.minimumSize())
        self.update()

    def set_selected_index(self, idx: int) -> None:
        if 0 <= idx < len(self._colors) and self._selected_idx != idx:
            self._selected_idx = idx
            self.update()

    def _index_at(self, x: int, y: int) -> int:
        col = (x - 2) // self._swatch_size
        row = (y - 2) // self._swatch_size
        if 0 <= col < self._cols and row >= 0:
            idx = row * self._cols + col
            if 0 <= idx < len(self._colors):
                return idx
        return -1

    def mousePressEvent(self, event) -> None:
        if event.button() != QtCore.Qt.LeftButton:
            return
        idx = self._index_at(*_event_xy(event))
        if idx >= 0:
            self._selected_idx = idx
            self.update()
            self.color_selected.emit(idx)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() != QtCore.Qt.LeftButton:
            return
        idx = self._index_at(*_event_xy(event))
        if idx >= 0:
            self.color_edit_requested.emit(idx)

    def paintEvent(self, event) -> None:
        painter = QtGui.QPainter(self)
        painter.fillRect(self.rect(), QtGui.QColor("#181B22"))
        sz = self._swatch_size
        for idx, argb in enumerate(self._colors):
            col, row = idx % self._cols, idx // self._cols
            rx, ry = col * sz + 2, row * sz + 2
            half = (sz - 2) // 2
            painter.fillRect(rx, ry, sz - 2, sz - 2, QtGui.QColor("#444444"))
            painter.fillRect(rx, ry, half, half, QtGui.QColor("#777777"))
            painter.fillRect(rx + half, ry + half, half, half, QtGui.QColor("#777777"))
            painter.fillRect(
                rx, ry, sz - 2, sz - 2,
                QtGui.QColor((argb >> 16) & 0xFF, (argb >> 8) & 0xFF, argb & 0xFF, (argb >> 24) & 0xFF),
            )
            painter.setPen(QtGui.QPen(QtGui.QColor("#00FF99"), 2) if idx == self._selected_idx else QtGui.QColor("#111318"))
            painter.drawRect(rx, ry, sz - 2, sz - 2)


class BlockPixelCanvasWidget(QtWidgets.QWidget):
    """Zoomable pixel canvas editing a block's /11[3] tile patch with optional /11[XX] sprite overlay."""

    pixel_painted = QtCore.Signal(int, int, bool)
    pixel_picked = QtCore.Signal(int, int)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self._image = QtGui.QImage()
        self._overlay_image = QtGui.QImage()
        self._overlay_offset = (0, 0)
        self._patch_cols = 1
        self._patch_rows = 1
        self._tile_px = 10
        self._zoom = 8
        self._show_grid = True
        self._show_overlay = True
        self._editable = False
        self._has_content = False
        self._painting = False
        self._erase_mode = False
        self._hover_px: Optional[Tuple[int, int]] = None
        self.setMouseTracking(True)
        self.setMinimumSize(220, 200)

    def set_patch_view(
        self,
        image: QtGui.QImage,
        patch_cols: int,
        patch_rows: int,
        editable: bool,
        overlay_image: Optional[QtGui.QImage] = None,
        overlay_offset: Tuple[int, int] = (0, 0),
        has_content: bool = True,
        tile_px: int = 10,
    ) -> None:
        self._image = image
        self._overlay_image = overlay_image if overlay_image is not None else QtGui.QImage()
        self._overlay_offset = overlay_offset
        self._patch_cols = max(1, patch_cols)
        self._patch_rows = max(1, patch_rows)
        self._tile_px = max(1, int(tile_px))
        self._editable = editable
        self._has_content = has_content
        self._update_bounds()
        self.update()

    def set_zoom(self, zoom: int) -> None:
        self._zoom = max(2, min(16, zoom))
        self._update_bounds()
        self.update()

    def set_show_grid(self, show: bool) -> None:
        self._show_grid = show
        self.update()

    def set_show_overlay(self, show: bool) -> None:
        self._show_overlay = show
        self._update_bounds()
        self.update()

    def _content_bounds(self) -> Tuple[int, int, int, int]:
        pw, ph = self._patch_cols * self._tile_px, self._patch_rows * self._tile_px
        min_x, min_y, max_x, max_y = 0, 0, pw, ph
        if self._show_overlay and not self._overlay_image.isNull():
            ox, oy = self._overlay_offset
            min_x = min(min_x, ox)
            min_y = min(min_y, oy)
            max_x = max(max_x, ox + self._overlay_image.width())
            max_y = max(max_y, oy + self._overlay_image.height())
        return min_x, min_y, max_x, max_y

    def _update_bounds(self) -> None:
        if not self._has_content:
            self.setMinimumSize(220, 200)
            self.resize(220, 200)
            return
        min_x, min_y, max_x, max_y = self._content_bounds()
        w = max(220, (max_x - min_x) * self._zoom + 32)
        h = max(200, (max_y - min_y) * self._zoom + 32)
        self.setMinimumSize(w, h)
        self.resize(w, h)

    def _image_origin(self) -> Tuple[int, int]:
        min_x, min_y, max_x, max_y = self._content_bounds()
        box_left = (self.width() - (max_x - min_x) * self._zoom) // 2
        box_top = (self.height() - (max_y - min_y) * self._zoom) // 2
        return box_left - min_x * self._zoom, box_top - min_y * self._zoom

    def _pixel_at(self, mx: int, my: int) -> Optional[Tuple[int, int]]:
        if self._image.isNull():
            return None
        ox, oy = self._image_origin()
        px, py = (mx - ox) // self._zoom, (my - oy) // self._zoom
        if 0 <= px < self._image.width() and 0 <= py < self._image.height():
            return px, py
        return None

    def mousePressEvent(self, event) -> None:
        if not self._editable:
            return
        pt = self._pixel_at(*_event_xy(event))
        if pt is None:
            return
        if event.button() == QtCore.Qt.LeftButton:
            self._painting = True
            self._erase_mode = False
            self.pixel_painted.emit(pt[0], pt[1], False)
        elif event.button() == QtCore.Qt.RightButton:
            self._painting = True
            self._erase_mode = True
            self.pixel_painted.emit(pt[0], pt[1], True)
        elif event.button() == QtCore.Qt.MiddleButton:
            self.pixel_picked.emit(pt[0], pt[1])

    def mouseMoveEvent(self, event) -> None:
        pt = self._pixel_at(*_event_xy(event))
        if pt != self._hover_px:
            self._hover_px = pt
            self.update()
        if self._painting and self._editable and pt is not None:
            self.pixel_painted.emit(pt[0], pt[1], self._erase_mode)

    def mouseReleaseEvent(self, event) -> None:
        self._painting = False

    def leaveEvent(self, event) -> None:
        self._hover_px = None
        self.update()

    def paintEvent(self, event) -> None:
        painter = QtGui.QPainter(self)
        tile = 8
        c1, c2 = QtGui.QColor("#232730"), QtGui.QColor("#2D323E")
        for y in range(0, self.height(), tile):
            for x in range(0, self.width(), tile):
                painter.fillRect(x, y, tile, tile, c1 if ((x // tile + y // tile) % 2 == 0) else c2)

        if not self._has_content:
            painter.setPen(QtGui.QColor("#9AA4B2"))
            painter.drawText(self.rect(), QtCore.Qt.AlignCenter, "Select a block to edit its tileset graphics")
            return

        ox, oy = self._image_origin()
        z = self._zoom
        pw, ph = self._patch_cols * self._tile_px, self._patch_rows * self._tile_px
        dw, dh = pw * z, ph * z

        if not self._image.isNull():
            painter.drawPixmap(ox, oy, self._image.width() * z, self._image.height() * z, QtGui.QPixmap.fromImage(self._image))

        if self._show_grid and z >= 4:
            painter.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 32), 1))
            for x in range(pw + 1):
                painter.drawLine(ox + x * z, oy, ox + x * z, oy + dh)
            for y in range(ph + 1):
                painter.drawLine(ox, oy + y * z, ox + dw, oy + y * z)

        painter.setPen(QtGui.QPen(QtGui.QColor(0, 229, 255, 165), 1, QtCore.Qt.DashLine))
        for tc in range(1, self._patch_cols):
            painter.drawLine(ox + tc * self._tile_px * z, oy, ox + tc * self._tile_px * z, oy + dh)
        for tr in range(1, self._patch_rows):
            painter.drawLine(ox, oy + tr * self._tile_px * z, ox + dw, oy + tr * self._tile_px * z)

        painter.setPen(QtGui.QPen(QtGui.QColor("#6E7B91"), 1))
        painter.drawRect(ox, oy, dw, dh)

        if self._show_overlay and not self._overlay_image.isNull():
            ov_x, ov_y = self._overlay_offset
            painter.save()
            if self._editable:
                painter.setOpacity(0.85)
            painter.drawPixmap(
                ox + ov_x * z, oy + ov_y * z,
                self._overlay_image.width() * z, self._overlay_image.height() * z,
                QtGui.QPixmap.fromImage(self._overlay_image),
            )
            painter.restore()

        if self._editable and self._hover_px is not None:
            hx, hy = self._hover_px
            painter.setPen(QtGui.QPen(QtGui.QColor("#00FF99"), 2))
            painter.drawRect(ox + hx * z, oy + hy * z, z, z)


class NewBlockDialog(QtWidgets.QDialog):
    """Dialog to register a new block in /14[0], /14[1] (tag 2), /14[38], and /11[3]."""

    SIZE_MODES: Tuple[Tuple[str, int, int, int, int], ...] = (
        ("1x1 (Fixed single tile)", 1, 1, 1, 1),
        ("Wx1 (Horizontal stretchable, 3 tiles)", 0, 1, 3, 1),
        ("1xH (Vertical stretchable, 3 tiles)", 1, 0, 1, 3),
        ("WxH (2D stretchable, 3x3 tiles)", 0, 0, 3, 3),
    )

    def __init__(
        self,
        existing_pairs: Set[Tuple[int, int]],
        hp_tiers: List[Tuple[int, int]],
        num_colors: int,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Create New Block")
        self.setMinimumWidth(360)
        self._existing_pairs = existing_pairs

        default_mat, default_var = 0, 1
        for m in range(16):
            for v in range(1, 14):
                if (m, v) not in existing_pairs:
                    default_mat, default_var = m, v
                    break
            else:
                continue
            break

        layout = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()

        self.spin_mat = QtWidgets.QSpinBox()
        self.spin_mat.setRange(0, 15)
        self.spin_mat.setValue(default_mat)
        form.addRow("Material (0..15):", self.spin_mat)

        self.spin_var = QtWidgets.QSpinBox()
        self.spin_var.setRange(1, 13)
        self.spin_var.setValue(default_var)
        form.addRow("Shape Variant (1..13):", self.spin_var)

        self.combo_size = QtWidgets.QComboBox()
        for label, rw, rh, pw, ph in self.SIZE_MODES:
            self.combo_size.addItem(label, (rw, rh, pw, ph))
        form.addRow("Size Mode:", self.combo_size)

        self.combo_hp = QtWidgets.QComboBox()
        for tier_idx, hp in hp_tiers:
            self.combo_hp.addItem("Tier %02d (HP=%d)" % (tier_idx, hp), tier_idx)
        form.addRow("HP Tier (tag 13):", self.combo_hp)

        self.combo_beh = QtWidgets.QComboBox()
        self.combo_beh.addItem("0 - Normal Brick", 0)
        for b_id, b_name in sorted(BEHAVIOR_NAMES.items()):
            self.combo_beh.addItem("%d - %s" % (b_id, b_name), b_id)
        form.addRow("Behavior (col 5):", self.combo_beh)

        self.spin_fill = QtWidgets.QSpinBox()
        self.spin_fill.setRange(0, max(0, num_colors - 1))
        self.spin_fill.setValue(min(1, max(0, num_colors - 1)))
        form.addRow("Initial Fill Color Idx:", self.spin_fill)
        layout.addLayout(form)

        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _on_accept(self) -> None:
        pair = (self.spin_mat.value(), self.spin_var.value())
        if pair in self._existing_pairs:
            QtWidgets.QMessageBox.warning(
                self, "Pair Already Exists",
                "(Material %d, Variant %d) is already defined in /14[1]." % pair,
            )
            return
        self.accept()

    def get_config(self) -> Dict[str, int]:
        rw, rh, pw, ph = self.combo_size.currentData()
        return {
            "mat": self.spin_mat.value(),
            "var": self.spin_var.value(),
            "rule_w": rw,
            "rule_h": rh,
            "patch_w": pw,
            "patch_h": ph,
            "hp_tier": int(self.combo_hp.currentData()) if self.combo_hp.count() > 0 else 0,
            "behavior": int(self.combo_beh.currentData()),
            "fill_color": self.spin_fill.value(),
        }


class TilesetBlockEditorTab(QtWidgets.QWidget):
    """Visual BB3U Tileset & Block Editor (/11[3] + /14[1] + /14[38])."""

    tileset_modified = QtCore.Signal()
    open_sprite_requested = QtCore.Signal(str, int, str, int)
    status_message = QtCore.Signal(str)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self._level_model: Optional[LevelArchiveModel] = None
        self._resolver: Optional[BrickTilesetResolver] = None
        self._arc11_entries: Optional[List[bytes]] = None
        self._ts_sprite: Optional[BSprite] = None
        self._selected_tile_id = -1
        self._active_color_idx = 1
        self._patch_tiles: List[List[int]] = []
        self._current_ext_target: Optional[Tuple[str, int, str, int]] = None
        self._pending_sync = False

        self._sync_timer = QtCore.QTimer(self)
        self._sync_timer.setSingleShot(True)
        self._sync_timer.setInterval(250)
        self._sync_timer.timeout.connect(self._flush_pending_sync)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(4)
        self.btn_new_block = QtWidgets.QPushButton("+ New Block...")
        self.btn_new_block.clicked.connect(self.action_new_block)
        bar.addWidget(self.btn_new_block)

        bar.addWidget(QtWidgets.QLabel("Pal:"))
        self.palette_combo = QtWidgets.QComboBox()
        self.palette_combo.currentIndexChanged.connect(self._on_palette_changed)
        bar.addWidget(self.palette_combo)

        bar.addWidget(QtWidgets.QLabel("Zoom:"))
        self.zoom_combo = QtWidgets.QComboBox()
        for z in (2, 4, 6, 8, 10, 12):
            self.zoom_combo.addItem("%dx" % z, z)
        self.zoom_combo.setCurrentIndex(3)
        self.zoom_combo.currentIndexChanged.connect(lambda _: self.pixel_canvas.set_zoom(int(self.zoom_combo.currentData())))
        bar.addWidget(self.zoom_combo)

        self.chk_grid = QtWidgets.QCheckBox("Grid")
        self.chk_grid.setChecked(True)
        self.chk_grid.toggled.connect(lambda c: self.pixel_canvas.set_show_grid(c))
        bar.addWidget(self.chk_grid)

        self.chk_overlay = QtWidgets.QCheckBox("Overlay")
        self.chk_overlay.setChecked(True)
        self.chk_overlay.toggled.connect(lambda c: self.pixel_canvas.set_show_overlay(c))
        bar.addWidget(self.chk_overlay)
        bar.addStretch(1)

        self.btn_import_png = QtWidgets.QPushButton("Import PNG...")
        self.btn_import_png.clicked.connect(self.action_import_block_png)
        bar.addWidget(self.btn_import_png)

        self.btn_export_png = QtWidgets.QPushButton("Export PNG...")
        self.btn_export_png.clicked.connect(self.action_export_block_png)
        bar.addWidget(self.btn_export_png)
        layout.addLayout(bar)

        self.lbl_patch_info = QtWidgets.QLabel("Open a JAR file to inspect and edit tileset blocks.")
        layout.addWidget(self.lbl_patch_info)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)

        self.left_box = QtWidgets.QGroupBox("Blocks (/14[1] + /14[38])")
        left_layout = QtWidgets.QVBoxLayout(self.left_box)
        left_layout.setContentsMargins(4, 6, 4, 4)
        left_layout.setSpacing(4)

        self.filter_combo = QtWidgets.QComboBox()
        for key, label in BLOCK_FILTER_OPTIONS:
            self.filter_combo.addItem(label, key)
        self.filter_combo.currentIndexChanged.connect(lambda _: self._populate_block_list(self._selected_tile_id))
        left_layout.addWidget(self.filter_combo)

        self.block_list = QtWidgets.QListWidget()
        self.block_list.setIconSize(QtCore.QSize(32, 20))
        self.block_list.currentItemChanged.connect(self._on_block_selected)
        left_layout.addWidget(self.block_list, 1)
        splitter.addWidget(self.left_box)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(False)
        scroll.setAlignment(QtCore.Qt.AlignCenter)
        self.pixel_canvas = BlockPixelCanvasWidget()
        self.pixel_canvas.pixel_painted.connect(self._on_pixel_painted)
        self.pixel_canvas.pixel_picked.connect(self._on_pixel_picked)
        scroll.setWidget(self.pixel_canvas)
        splitter.addWidget(scroll)

        right_widget = QtWidgets.QWidget()
        right_widget.setMinimumWidth(215)
        rl = QtWidgets.QVBoxLayout(right_widget)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(4)

        pal_box = QtWidgets.QGroupBox("Brush Palette (Dbl-Click Edit)")
        pl = QtWidgets.QVBoxLayout(pal_box)
        pl.setContentsMargins(4, 6, 4, 4)
        self.lbl_brush = QtWidgets.QLabel("Brush Color: #1")
        pl.addWidget(self.lbl_brush)

        pal_scroll = QtWidgets.QScrollArea()
        pal_scroll.setWidgetResizable(False)
        self.palette_picker = BlockPalettePickerWidget()
        self.palette_picker.color_selected.connect(self._on_brush_color_selected)
        self.palette_picker.color_edit_requested.connect(self._on_edit_palette_color)
        pal_scroll.setWidget(self.palette_picker)
        pl.addWidget(pal_scroll, 1)
        rl.addWidget(pal_box, 1)

        rule_box = QtWidgets.QGroupBox("Block Rules (tag 2)")
        rf = QtWidgets.QFormLayout(rule_box)
        rf.setContentsMargins(6, 6, 6, 6)
        rf.setSpacing(4)

        self.combo_hp_tier = QtWidgets.QComboBox()
        self.combo_hp_tier.currentIndexChanged.connect(self._on_rule_field_changed)
        rf.addRow("HP Tier:", self.combo_hp_tier)

        self.combo_behavior = QtWidgets.QComboBox()
        self.combo_behavior.addItem("0 - Normal", 0)
        for b_id, b_name in sorted(BEHAVIOR_NAMES.items()):
            self.combo_behavior.addItem("%d - %s" % (b_id, b_name), b_id)
        self.combo_behavior.currentIndexChanged.connect(self._on_rule_field_changed)
        rf.addRow("Behavior:", self.combo_behavior)

        size_row = QtWidgets.QHBoxLayout()
        self.spin_rule_w = QtWidgets.QSpinBox()
        self.spin_rule_w.setRange(0, 23)
        self.spin_rule_w.valueChanged.connect(self._on_rule_field_changed)
        self.spin_rule_h = QtWidgets.QSpinBox()
        self.spin_rule_h.setRange(0, 20)
        self.spin_rule_h.valueChanged.connect(self._on_rule_field_changed)
        size_row.addWidget(QtWidgets.QLabel("W:"))
        size_row.addWidget(self.spin_rule_w)
        size_row.addWidget(QtWidgets.QLabel("H:"))
        size_row.addWidget(self.spin_rule_h)
        rf.addRow("Rule (0=Var):", size_row)

        self.spin_overlay = QtWidgets.QSpinBox()
        self.spin_overlay.setRange(-1, 64)
        self.spin_overlay.valueChanged.connect(self._on_rule_field_changed)
        rf.addRow("Ov k.a[70+v]:", self.spin_overlay)

        self.btn_edit_sprite = QtWidgets.QPushButton("Edit Sprite in Sprites ->")
        self.btn_edit_sprite.setEnabled(False)
        self.btn_edit_sprite.clicked.connect(self._on_jump_to_sprite)
        rf.addRow(self.btn_edit_sprite)

        rl.addWidget(rule_box)
        splitter.addWidget(right_widget)
        splitter.setSizes([205, 350, 225])
        layout.addWidget(splitter, 1)

    def hideEvent(self, event) -> None:
        self._flush_pending_sync()
        super().hideEvent(event)

    def load_data(
        self,
        level_model: Optional[LevelArchiveModel],
        resolver: Optional[BrickTilesetResolver],
        arc11_entries: Optional[List[bytes]],
    ) -> None:
        self._sync_timer.stop()
        self._pending_sync = False
        prev_tile = self._selected_tile_id
        prev_pal = self._current_palette_idx()

        self._level_model = level_model
        self._resolver = resolver
        self._arc11_entries = arc11_entries
        self._ts_sprite = None

        ts_idx = self._ts_entry_idx()
        if arc11_entries is not None and len(arc11_entries) > ts_idx and arc11_entries[ts_idx]:
            try:
                self._ts_sprite = BSprite(arc11_entries[ts_idx])
            except Exception:
                self._ts_sprite = None

        if self._level_model is not None and getattr(self._level_model, "is_full", False):
            self.left_box.setTitle("Blocks (/16[1] + /16[82])")
        else:
            self.left_box.setTitle("Blocks (/14[1] + /14[38])")

        has_data = self._level_model is not None and self._ts_sprite is not None
        self.btn_new_block.setEnabled(has_data and (self._ts_sprite.flags & 0x1000000) != 0)

        self.palette_combo.blockSignals(True)
        self.palette_combo.clear()
        if self._ts_sprite is not None:
            for p_idx in range(self._ts_sprite.num_palettes):
                self.palette_combo.addItem(str(p_idx), p_idx)
            if 0 <= prev_pal < self.palette_combo.count():
                self.palette_combo.setCurrentIndex(prev_pal)
        self.palette_combo.blockSignals(False)

        self._populate_hp_tiers()
        self._refresh_palette_picker()
        self._populate_block_list(select_tile_id=prev_tile)

    def _ts_entry_idx(self) -> int:
        return self._resolver.si_tileset_entry if self._resolver is not None else ARC11_BRICK_TILESET_ENTRY

    def _sprite_arc_name(self) -> str:
        return self._resolver.sprite_archive_name if self._resolver is not None else "11"

    def _current_palette_idx(self) -> int:
        return int(self.palette_combo.currentData()) if self.palette_combo.count() > 0 else 0

    def _tile_px(self) -> int:
        return self._resolver.tile_px if self._resolver is not None else 10

    def _hp_tiers_list(self) -> List[Tuple[int, int]]:
        tiers: List[Tuple[int, int]] = []
        if self._level_model is None:
            return tiers
        idx = 0
        for rec in self._level_model.brick_properties:
            if int(rec.get("tag", -1)) == 13:
                vals = rec.get("values", [])
                tiers.append((idx, int(vals[1]) if len(vals) > 1 else 0))
                idx += 1
        return tiers

    def _populate_hp_tiers(self) -> None:
        self.combo_hp_tier.blockSignals(True)
        self.combo_hp_tier.clear()
        for tier_idx, hp in self._hp_tiers_list():
            self.combo_hp_tier.addItem("Tier %02d (HP=%d)" % (tier_idx, hp), tier_idx)
        self.combo_hp_tier.blockSignals(False)

    def _refresh_palette_picker(self) -> None:
        if self._ts_sprite is None or not self._ts_sprite.palettes:
            self.palette_picker.set_colors([])
            return
        pal = self._ts_sprite.palettes[self._current_palette_idx()]
        self._active_color_idx = max(0, min(self._active_color_idx, len(pal) - 1))
        self.palette_picker.set_colors(pal, selected_idx=self._active_color_idx)
        self._update_brush_label()

    def _update_brush_label(self) -> None:
        if self._ts_sprite is None or not self._ts_sprite.palettes:
            self.lbl_brush.setText("Brush: None")
            return
        pal = self._ts_sprite.palettes[self._current_palette_idx()]
        argb = pal[self._active_color_idx] if self._active_color_idx < len(pal) else 0
        self.lbl_brush.setText("Brush: #%d (#%08X)" % (self._active_color_idx, argb))

    def _resolve_external_sprite_target(self, tile_id: int) -> Optional[Tuple[str, int, str, int]]:
        if self._resolver is None:
            return None
        bdef = self._resolver.get_brick_def(tile_id)
        if not bdef:
            return None
        arc_name = self._sprite_arc_name()
        is_full = getattr(self._resolver, "profile", "lite") == "full"
        hp_tier = bdef[3] if len(bdef) > 3 else -1
        beh = bdef[5] if len(bdef) > 5 else -1
        if is_full and hp_tier == 12:
            if beh == 29:
                return (arc_name, 48, "Animations", 1)
            if beh == 21:
                return (arc_name, 16, "Frames", 0)
        elif hp_tier == 12:
            return (arc_name, self._resolver.si_falling_entry, "Animations", 1)
        if beh == 19:
            return (arc_name, self._resolver.si_switch_entry, "Frames", 0)
        if is_full and len(bdef) > 8 and int(bdef[8]) >= 0:
            handle_entry = {62: 25, 64: 26, 66: 27, 70: 28}.get(62 + int(bdef[8]))
            if handle_entry is not None:
                return (arc_name, handle_entry, "Frames", 0)
        if beh == 20 and self._resolver.si_mystery_entry >= 0:
            return (arc_name, self._resolver.si_mystery_entry, "Frames", 0)
        if beh == 30:
            attr = self._resolver.attrs_by_id.get(tile_id)
            f_idx = (
                self._resolver.brick_index_by_pair.get((int(attr["material_type"]), int(attr["shape_variant"])), -1)
                if attr else -1
            )
            n6 = (f_idx - 12) if f_idx > 134 else f_idx
            if 123 <= n6 <= 134:
                base = 0 if n6 <= 126 else (8 if n6 <= 130 else 24)
                step = 2 if n6 <= 126 else 4
                quad = (n6 - 123) % 4
                return (arc_name, self._resolver.si_curved_entry, "Frames", base + quad * step + (40 if hp_tier == 4 else 0))
            return (arc_name, self._resolver.si_curved_entry, "Frames", 0)
        if is_full and (beh == 22 or hp_tier == 13):
            return (arc_name, 9, "Frames", 0)
        if is_full and beh == 32:
            attr = self._resolver.attrs_by_id.get(tile_id)
            f_idx = (
                self._resolver.brick_index_by_pair.get((int(attr["material_type"]), int(attr["shape_variant"])), -1)
                if attr else -1
            )
            return (arc_name, 44, "Animations", max(0, (f_idx - 148) * 3))
        return None

    def _patch_has_base_graphics(self, tile_id: int, patch_tiles: List[List[int]]) -> bool:
        if self._resolver is None or self._ts_sprite is None or not patch_tiles:
            return False
        bdef = self._resolver.get_brick_def(tile_id)
        if bdef and len(bdef) > 3 and bdef[3] == 12:
            return False
        for row in patch_tiles:
            for tid in row:
                if tid > 0 and (tid - 1) < len(self._ts_sprite.frame_fmod_count):
                    if self._ts_sprite.frame_fmod_count[tid - 1] > 0:
                        return True
        return False

    def _classify_block(self, tile_id: int) -> Tuple[str, Optional[Tuple[str, int, str, int]]]:
        ext = self._resolve_external_sprite_target(tile_id)
        patch = self._compute_patch_tiles(tile_id)
        has_base = self._patch_has_base_graphics(tile_id, patch)
        if ext is None:
            return "tileset", None
        return ("hybrid", ext) if has_base else ("sprite_only", ext)

    def _compose_overlay_qimage(self, tile_id: int, pw: int, ph: int) -> Tuple[QtGui.QImage, Tuple[int, int]]:
        if self._resolver is None:
            return QtGui.QImage(), (0, 0)
        bdef = self._resolver.get_brick_def(tile_id)
        if not bdef:
            return QtGui.QImage(), (0, 0)
        is_full = getattr(self._resolver, "profile", "lite") == "full"
        tp = self._tile_px()
        hp_tier = bdef[3] if len(bdef) > 3 else -1
        beh = bdef[5] if len(bdef) > 5 else -1
        parts: List[Tuple[QtGui.QImage, int, int]] = []

        if is_full and hp_tier == 12:
            if beh == 29:
                sp = self._resolver.get_arc11_sprite(48)
                if sp is not None:
                    parts.extend(sp.collect_anim_render_parts(1, 0, (pw * tp) // 2, (ph * tp) // 2, 0))
            elif beh == 21:
                sp = self._resolver.get_arc11_sprite(16)
                if sp is not None:
                    parts.extend(sp.collect_frame_render_parts(0, 0, 0, 0))
        elif hp_tier == 12:
            sp = self._resolver.get_arc11_sprite(self._resolver.si_falling_entry)
            if sp is not None:
                parts.extend(sp.collect_anim_render_parts(1, 0, 0, 0, 0))
        elif beh == 19:
            sp = self._resolver.get_arc11_sprite(self._resolver.si_switch_entry)
            if sp is not None:
                is_vert = ph > pw
                count = ph if is_vert else pw
                base = 6 if is_vert else 0
                for k in range(count):
                    fid = base + (0 if k == 0 else (2 if k == count - 1 else 1))
                    parts.extend(sp.collect_frame_render_parts(fid, 0 if is_vert else k * tp, k * tp if is_vert else 0, 0))
        elif is_full and len(bdef) > 8 and int(bdef[8]) >= 0:
            handle_entry = {62: 25, 64: 26, 66: 27, 70: 28}.get(62 + int(bdef[8]))
            sp = self._resolver.get_arc11_sprite(handle_entry) if handle_entry is not None else None
            if sp is not None:
                ox_p, oy_p = ((pw * tp) // 2, (ph * tp) // 2) if beh in (20, 31) else (0, 0)
                parts.extend(sp.collect_frame_render_parts(0, ox_p, oy_p, 0))
        elif beh == 20 and self._resolver.si_mystery_entry >= 0:
            sp = self._resolver.get_arc11_sprite(self._resolver.si_mystery_entry)
            if sp is not None:
                parts.extend(sp.collect_frame_render_parts(0, (pw * tp) // 2, (ph * tp) // 2, 0))
        elif is_full and (beh == 22 or hp_tier == 13):
            sp = self._resolver.get_arc11_sprite(9)
            if sp is not None:
                im = sp.render_frame(0, 0)
                if not im.isNull():
                    return im, ((pw * tp - im.width()) // 2, (ph * tp - im.height()) // 2)
        elif beh in (30, 32):
            render = self._resolver.get_brick_render(tile_id, pw, ph, 0)
            if not render.pixmap.isNull():
                return render.pixmap.toImage(), (render.offset_x, render.offset_y)

        if not parts:
            return QtGui.QImage(), (0, 0)
        min_x = min(x for _, x, _ in parts)
        min_y = min(y for _, _, y in parts)
        max_x = max(x + im.width() for im, x, _ in parts)
        max_y = max(y + im.height() for im, _, y in parts)
        if max_x <= min_x or max_y <= min_y:
            return QtGui.QImage(), (0, 0)
        canvas = QtGui.QImage(max_x - min_x, max_y - min_y, QtGui.QImage.Format_ARGB32)
        canvas.fill(0x00000000)
        p = QtGui.QPainter(canvas)
        for im, x, y in parts:
            p.drawImage(x - min_x, y - min_y, im)
        p.end()
        return canvas, (min_x, min_y)

    def _populate_block_list(self, select_tile_id: int = -1) -> None:
        self.block_list.blockSignals(True)
        self.block_list.clear()
        if self._level_model is None or self._resolver is None:
            self.block_list.blockSignals(False)
            self._selected_tile_id = -1
            self.pixel_canvas.set_patch_view(QtGui.QImage(), 1, 1, False, has_content=False)
            self._set_rule_controls_enabled(False)
            return

        attrs_map = {int(a["tile_id"]): a for a in self._level_model.brick_attributes}
        pal_idx = self._current_palette_idx()
        fmode = str(self.filter_combo.currentData()) if self.filter_combo.count() > 0 else "all"

        selected_item = None
        for tid in self._resolver.get_canonical_palette_bricks():
            kind, ext = self._classify_block(tid)
            if fmode != "all" and kind != fmode:
                continue
            info = attrs_map[tid]
            _, _, def_w, _, _, def_h = self._resolver.get_stamp_constraints(tid)
            size_lbl = self._resolver.get_size_mode_label(tid)
            pm = self._resolver.get_brick_pixmap(tid, def_w, def_h, pal_idx)
            badge = (" +/%s[%02d]" % (ext[0], ext[1])) if ext is not None else ""
            item = QtWidgets.QListWidgetItem("[%03d] M:%d V:%d (%s)%s" % (tid, info["material_type"], info["shape_variant"], size_lbl, badge))
            item.setData(QtCore.Qt.UserRole, tid)
            if not pm.isNull():
                item.setIcon(QtGui.QIcon(pm.scaled(32, 20, QtCore.Qt.KeepAspectRatio, QtCore.Qt.FastTransformation)))
            else:
                sw = QtGui.QPixmap(20, 20)
                sw.fill(fallback_color_for_tile(tid, attrs_map))
                item.setIcon(QtGui.QIcon(sw))
            self.block_list.addItem(item)
            if tid == select_tile_id:
                selected_item = item

        if selected_item is None and self.block_list.count() > 0:
            selected_item = self.block_list.item(0)
        if selected_item is not None:
            self.block_list.setCurrentItem(selected_item)
        self.block_list.blockSignals(False)
        self._on_block_selected(selected_item, None)

    def _find_tag2_record(self, mat: int, var: int) -> Optional[Dict[str, Any]]:
        if self._level_model is None:
            return None
        for rec in self._level_model.brick_properties:
            if int(rec.get("tag", -1)) == 2:
                vals = rec.get("values", [])
                if len(vals) >= 7 and int(vals[1]) == mat and int(vals[2]) == var:
                    return rec
        return None

    def _set_rule_controls_enabled(self, enabled: bool) -> None:
        for w in (self.combo_hp_tier, self.combo_behavior, self.spin_rule_w, self.spin_rule_h, self.spin_overlay):
            w.setEnabled(enabled)

    def _compute_patch_tiles(self, tile_id: int) -> List[List[int]]:
        if self._resolver is None or not self._resolver.tileset_grid:
            return []
        attr = self._resolver.attrs_by_id.get(tile_id)
        rule = self._resolver.get_brick_rule(tile_id)
        bdef = self._resolver.get_brick_def(tile_id)
        if not attr or rule is None:
            return []
        is_full = getattr(self._resolver, "profile", "lite") == "full"
        if is_full and bdef is not None and len(bdef) > 3 and int(bdef[3]) == 16:
            return [[tile_id]]
        anchor = self._resolver._patch_lookup.get(int(attr["raw_byte"]) & 0xFF)
        if anchor is None:
            return []
        n7, n8 = anchor
        mat, var = int(attr["material_type"]), int(attr["shape_variant"])
        rw, rh = rule
        if 7 <= var <= 10 and (mat in (1, 2, 3, 4, 7, 9) if is_full else mat < 5):
            pw, ph = (1, 2) if (rw == 1 and rh == 2) else (2, 1)
        else:
            pw, ph = (3 if rw == 0 else max(1, min(3, rw)), 3 if rh == 0 else max(1, min(3, rh)))
        grid = self._resolver.tileset_grid
        rows_n, cols_n = len(grid), len(grid[0])
        return [
            [int(grid[n8 + dy][n7 + dx]) if (0 <= n8 + dy < rows_n and 0 <= n7 + dx < cols_n) else 0 for dx in range(pw)]
            for dy in range(ph)
        ]

    def _compose_patch_qimage(self) -> QtGui.QImage:
        if self._ts_sprite is None or not self._patch_tiles:
            return QtGui.QImage()
        tp = self._tile_px()
        ph, pw = len(self._patch_tiles), len(self._patch_tiles[0])
        pal_idx = self._current_palette_idx()
        canvas = QtGui.QImage(pw * tp, ph * tp, QtGui.QImage.Format_ARGB32)
        canvas.fill(0x00000000)
        p = QtGui.QPainter(canvas)
        for ry in range(ph):
            for cx in range(pw):
                tid = self._patch_tiles[ry][cx]
                if tid > 0:
                    im, ox, oy = self._ts_sprite.render_frame_with_origin(tid - 1, pal_idx)
                    if not im.isNull():
                        p.drawImage(cx * tp - ox, ry * tp - oy, im)
        p.end()
        return canvas

    def _on_block_selected(self, current: Optional[QtWidgets.QListWidgetItem], _: Optional[QtWidgets.QListWidgetItem]) -> None:
        self._flush_pending_sync()
        if current is None or self._resolver is None or self._ts_sprite is None:
            self._selected_tile_id = -1
            self._patch_tiles = []
            self._current_ext_target = None
            self.pixel_canvas.set_patch_view(QtGui.QImage(), 1, 1, False, has_content=False)
            self._set_rule_controls_enabled(False)
            self.btn_edit_sprite.setEnabled(False)
            return

        tid = int(current.data(QtCore.Qt.UserRole))
        self._selected_tile_id = tid
        attr = self._resolver.attrs_by_id.get(tid)
        if attr is None:
            return
        self._load_rule_form(self._find_tag2_record(int(attr["material_type"]), int(attr["shape_variant"])))

        kind, ext = self._classify_block(tid)
        self._current_ext_target = ext
        self._patch_tiles = self._compute_patch_tiles(tid)
        is_idx = (self._ts_sprite.flags & 0x1000000) != 0

        if ext is not None:
            self.btn_edit_sprite.setEnabled(True)
            self.btn_edit_sprite.setText("Edit /%s[%02d] in Sprites ->" % (ext[0], ext[1]))
        else:
            self.btn_edit_sprite.setEnabled(False)
            self.btn_edit_sprite.setText("No External /%s Sprite" % self._sprite_arc_name())

        ph, pw = (len(self._patch_tiles), len(self._patch_tiles[0])) if self._patch_tiles else (
            self._resolver.get_stamp_constraints(tid)[5], self._resolver.get_stamp_constraints(tid)[2]
        )
        tp = self._tile_px()
        ov_img, ov_off = self._compose_overlay_qimage(tid, pw, ph)

        if kind in ("tileset", "hybrid") and self._patch_tiles:
            self.pixel_canvas.set_patch_view(
                self._compose_patch_qimage(), pw, ph, editable=is_idx,
                overlay_image=ov_img, overlay_offset=ov_off, has_content=True, tile_px=tp,
            )
            self.btn_import_png.setEnabled(is_idx)
            self.btn_export_png.setEnabled(True)
            self.lbl_patch_info.setText("Block #%03d [%s] (%dx%d, %dx%d px)" % (tid, kind.upper(), pw, ph, pw * tp, ph * tp))
        else:
            empty = QtGui.QImage(pw * tp, ph * tp, QtGui.QImage.Format_ARGB32)
            empty.fill(0x00000000)
            self.pixel_canvas.set_patch_view(
                empty, pw, ph, editable=False, overlay_image=ov_img, overlay_offset=ov_off, has_content=True, tile_px=tp,
            )
            self.btn_import_png.setEnabled(False)
            self.btn_export_png.setEnabled(not ov_img.isNull())
            self.lbl_patch_info.setText("Block #%03d [SPRITE-ONLY] (%dx%d)" % (tid, pw, ph))

    def _on_jump_to_sprite(self) -> None:
        if self._current_ext_target is not None:
            self.open_sprite_requested.emit(*self._current_ext_target)

    def _load_rule_form(self, rec: Optional[Dict[str, Any]]) -> None:
        if rec is None:
            self._set_rule_controls_enabled(False)
            return
        vals = rec.get("values", [])
        self._set_rule_controls_enabled(True)
        widgets = (self.combo_hp_tier, self.combo_behavior, self.spin_rule_w, self.spin_rule_h, self.spin_overlay)
        for w in widgets:
            w.blockSignals(True)
        hp_val = int(vals[3]) if len(vals) > 3 else 0
        hp_idx = self.combo_hp_tier.findData(hp_val)
        if hp_idx < 0:
            self.combo_hp_tier.addItem("Tier %d" % hp_val, hp_val)
            hp_idx = self.combo_hp_tier.count() - 1
        self.combo_hp_tier.setCurrentIndex(hp_idx)

        beh_val = int(vals[5]) if len(vals) > 5 else 0
        beh_idx = self.combo_behavior.findData(beh_val)
        if beh_idx < 0:
            self.combo_behavior.addItem("%d - Custom" % beh_val, beh_val)
            beh_idx = self.combo_behavior.count() - 1
        self.combo_behavior.setCurrentIndex(beh_idx)

        self.spin_rule_w.setValue(int(vals[6]) if len(vals) > 6 else 1)
        self.spin_rule_h.setValue(int(vals[7]) if len(vals) > 7 else 1)
        self.spin_overlay.setValue(int(vals[8]) if len(vals) > 8 else -1)
        for w in widgets:
            w.blockSignals(False)

    def _on_palette_changed(self, _: int) -> None:
        self._refresh_palette_picker()
        self._populate_block_list(self._selected_tile_id)

    def _on_brush_color_selected(self, color_idx: int) -> None:
        self._active_color_idx = color_idx
        self._update_brush_label()

    def _on_edit_palette_color(self, color_idx: int) -> None:
        if self._ts_sprite is None:
            return
        pal = self._current_palette_idx()
        argb = self._ts_sprite.palettes[pal][color_idx]
        init = QtGui.QColor((argb >> 16) & 0xFF, (argb >> 8) & 0xFF, argb & 0xFF, (argb >> 24) & 0xFF)
        lbl = "/%s[%d]" % (self._sprite_arc_name(), self._ts_entry_idx())
        chosen = QtWidgets.QColorDialog.getColor(init, self, "Edit %s Color #%d" % (lbl, color_idx), QtWidgets.QColorDialog.ShowAlphaChannel)
        if not chosen.isValid():
            return
        new_argb = (chosen.alpha() << 24) | (chosen.red() << 16) | (chosen.green() << 8) | chosen.blue()
        self._ts_sprite.set_palette_color(pal, color_idx, new_argb)
        self._refresh_palette_picker()
        self._commit_ts_sprite_now("Updated %s pal %d color #%d." % (lbl, pal, color_idx))

    def _on_pixel_painted(self, px: int, py: int, is_erase: bool) -> None:
        if self._ts_sprite is None or not self._patch_tiles:
            return
        tp = self._tile_px()
        tc, tr, lx, ly = px // tp, py // tp, px % tp, py % tp
        if not (0 <= tr < len(self._patch_tiles) and 0 <= tc < len(self._patch_tiles[0])):
            return
        tid = self._patch_tiles[tr][tc]
        if tid <= 0:
            return
        pal = self._current_palette_idx()
        mod_id = self._ts_sprite.ensure_dedicated_tile_module(tid - 1, palette_idx=pal, tile_w=tp, tile_h=tp)
        c_idx = self._ts_sprite.find_transparent_index(pal) if is_erase else self._active_color_idx
        if not self._ts_sprite.set_module_pixel_index(mod_id, lx, ly, c_idx):
            return
        ph, pw = len(self._patch_tiles), len(self._patch_tiles[0])
        ov_img, ov_off = self._compose_overlay_qimage(self._selected_tile_id, pw, ph)
        self.pixel_canvas.set_patch_view(
            self._compose_patch_qimage(), pw, ph, editable=True,
            overlay_image=ov_img, overlay_offset=ov_off, has_content=True, tile_px=tp,
        )
        self._schedule_sync()

    def _on_pixel_picked(self, px: int, py: int) -> None:
        if self._ts_sprite is None or not self._patch_tiles:
            return
        tp = self._tile_px()
        tc, tr, lx, ly = px // tp, py // tp, px % tp, py % tp
        if not (0 <= tr < len(self._patch_tiles) and 0 <= tc < len(self._patch_tiles[0])):
            return
        tid = self._patch_tiles[tr][tc]
        if tid <= 0:
            return
        entries = self._ts_sprite.get_frame_entries(tid - 1)
        if not entries or entries[0]["is_subframe"]:
            return
        c_idx = self._ts_sprite.get_module_pixel_index(int(entries[0]["target"]), lx, ly)
        self._active_color_idx = c_idx
        self.palette_picker.set_selected_index(c_idx)
        self._update_brush_label()

    def _schedule_sync(self) -> None:
        if self._arc11_entries is not None and self._ts_sprite is not None:
            self._arc11_entries[self._ts_entry_idx()] = self._ts_sprite.to_bytes()
            self._pending_sync = True
            self._sync_timer.start()

    def _flush_pending_sync(self) -> None:
        self._sync_timer.stop()
        if not self._pending_sync:
            return
        self._pending_sync = False
        self.tileset_modified.emit()
        self.status_message.emit("Saved pixel edits for block #%03d to /%s[%d]." % (self._selected_tile_id, self._sprite_arc_name(), self._ts_entry_idx()))

    def _commit_ts_sprite_now(self, msg: str) -> None:
        self._sync_timer.stop()
        self._pending_sync = False
        if self._arc11_entries is not None and self._ts_sprite is not None:
            self._arc11_entries[self._ts_entry_idx()] = self._ts_sprite.to_bytes()
        self.tileset_modified.emit()
        self.status_message.emit(msg)

    def _on_rule_field_changed(self, *_: object) -> None:
        if self._resolver is None or self._selected_tile_id <= 0:
            return
        attr = self._resolver.attrs_by_id.get(self._selected_tile_id)
        if attr is None:
            return
        rec = self._find_tag2_record(int(attr["material_type"]), int(attr["shape_variant"]))
        if rec is None:
            return
        vals = rec["values"]
        if len(vals) > 3:
            vals[3] = int(self.combo_hp_tier.currentData())
        if len(vals) > 5:
            vals[5] = int(self.combo_behavior.currentData())
        if len(vals) > 6:
            vals[6] = self.spin_rule_w.value()
        if len(vals) > 7:
            vals[7] = self.spin_rule_h.value()
        if len(vals) > 8:
            vals[8] = self.spin_overlay.value()
        self.tileset_modified.emit()
        self.status_message.emit("Updated /14[1] rules for block #%03d." % self._selected_tile_id)

    def action_export_block_png(self) -> None:
        if self._selected_tile_id <= 0:
            return
        kind, _ = self._classify_block(self._selected_tile_id)
        img = self._compose_patch_qimage() if (kind in ("tileset", "hybrid") and self._patch_tiles) else self.pixel_canvas._overlay_image
        if img.isNull():
            return
        out_path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export Block PNG", "block_%03d_pal%d.png" % (self._selected_tile_id, self._current_palette_idx()), "PNG Images (*.png)"
        )
        if out_path:
            img.save(out_path, "PNG")
            self.status_message.emit("Exported '%s'." % out_path)

    def action_import_block_png(self) -> None:
        if self._ts_sprite is None or not self._patch_tiles:
            return
        tp = self._tile_px()
        ph, pw = len(self._patch_tiles), len(self._patch_tiles[0])
        exp_w, exp_h = pw * tp, ph * tp
        in_path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Import %dx%d Block PNG" % (exp_w, exp_h), "", "PNG Images (*.png);;All Files (*)"
        )
        if not in_path:
            return
        try:
            img = QtGui.QImage(in_path)
            if img.isNull() or img.width() != exp_w or img.height() != exp_h:
                raise ValueError("Image must be a valid %dx%d PNG." % (exp_w, exp_h))
            pal = self._current_palette_idx()
            for ry in range(ph):
                for cx in range(pw):
                    tid = self._patch_tiles[ry][cx]
                    if tid > 0:
                        mod_id = self._ts_sprite.ensure_dedicated_tile_module(tid - 1, palette_idx=pal, tile_w=tp, tile_h=tp)
                        self._ts_sprite.replace_module_image(mod_id, img.copy(cx * tp, ry * tp, tp, tp), pal)
            self._commit_ts_sprite_now("Imported PNG into block #%03d." % self._selected_tile_id)
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Import Block PNG Error", str(exc))

    def action_new_block(self) -> None:
        if self._level_model is None or self._ts_sprite is None or self._level_model.tileset_map is None:
            return
        existing = set()
        tag2_len, max_id = 16, 0
        for rec in self._level_model.brick_properties:
            if int(rec.get("tag", -1)) == 2:
                v = rec.get("values", [])
                if len(v) >= 8:
                    existing.add((int(v[1]), int(v[2])))
                    tag2_len = max(tag2_len, len(v))
                    max_id = max(max_id, int(v[0]))

        dlg = NewBlockDialog(existing, self._hp_tiers_list(), self._ts_sprite.colors_per_palette, self)
        if (dlg.exec_() if hasattr(dlg, "exec_") else dlg.exec()) != QtWidgets.QDialog.Accepted:
            return

        cfg = dlg.get_config()
        pw, ph, mat, var = cfg["patch_w"], cfg["patch_h"], cfg["mat"], cfg["var"]
        next_tid = len(self._ts_sprite.frame_fmod_count) + 1
        max_tid = 65534 if getattr(self._level_model, "is_full", False) else 254
        if next_tid + pw * ph - 1 > max_tid:
            QtWidgets.QMessageBox.warning(self, "Limit", "Not enough free tile IDs (max %d)." % max_tid)
            return

        tile_ids = list(range(next_tid, next_tid + pw * ph))
        self._ts_sprite.ensure_frame_count(max(tile_ids))

        attrs = self._level_model.brick_attributes
        while len(attrs) < max(tile_ids):
            attrs.append({"tile_id": len(attrs) + 1, "raw_byte": 0, "material_type": 0, "shape_variant": 0})

        ts_map = self._level_model.tileset_map
        ts_grid = ts_map["grid"]
        ts_w = max(int(ts_map["width"]), pw)
        if ts_w > int(ts_map["width"]):
            for row in ts_grid:
                row.extend([0] * (ts_w - len(row)))
            ts_map["width"] = ts_w
        start_row = len(ts_grid)
        for _ in range(ph):
            ts_grid.append([0] * ts_w)
        ts_map["height"] = len(ts_grid)

        fill_c = cfg["fill_color"]
        tp = self._tile_px()
        idx_c = 0
        for dy in range(ph):
            for dx in range(pw):
                tid = tile_ids[idx_c]
                idx_c += 1
                cvar = var if (dx == 0 and dy == 0) else (14 if (dy == 0 and dx == pw - 1 and cfg["rule_w"] == 0) else (15 if (dx == 0 and dy == ph - 1 and cfg["rule_h"] == 0) else 0))
                raw_b = ((cvar & 0x0F) << 4) | (mat & 0x0F)
                attrs[tid - 1] = {"tile_id": tid, "raw_byte": raw_b, "material_type": mat, "shape_variant": cvar}
                ts_grid[start_row + dy][dx] = tid
                mod_id = self._ts_sprite.add_blank_module(tp, tp, fill_index=fill_c)
                self._ts_sprite.add_frame_entry(tid - 1, target=mod_id, ox=0, oy=0, transform=0, is_subframe=False)

        new_vals = [0] * tag2_len
        new_vals[0], new_vals[1], new_vals[2], new_vals[3] = max_id + 1, mat, var, cfg["hp_tier"]
        new_vals[5], new_vals[6], new_vals[7] = cfg["behavior"], cfg["rule_w"], cfg["rule_h"]
        for c_i in (8, 10, 12):
            if c_i < tag2_len:
                new_vals[c_i] = -1
        self._level_model.brick_properties.append({"tag": 2, "count": tag2_len, "values": new_vals})

        self._selected_tile_id = tile_ids[0]
        self._commit_ts_sprite_now("Created block #%03d (M:%d V:%d) in /14 + /11[3]." % (tile_ids[0], mat, var))
