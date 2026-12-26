import json
import math
import os
from typing import Dict, List, Optional, Tuple

from Qt import QtCore, QtGui, QtWidgets

from src.sprite_loader import BB3UFontGlyphMap, BSprite, is_valid_bsprite
from src.ui.ui_images import ImagePreviewWidget
from src.ui.ui_strings import _render_bb3u_text

def _event_xy(event) -> Tuple[int, int]:
    if hasattr(event, "position"):
        pt = event.position()
        return int(pt.x()), int(pt.y())
    return int(event.x()), int(event.y())


class GlyphSheetPickerWidget(QtWidgets.QWidget):
    """Clickable grid of all frames in the selected BB3U font BSprite (/2[0..1])."""

    glyph_picked = QtCore.Signal(int)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self._thumbs: List[QtGui.QPixmap] = []
        self._selected_glyph = -1
        self._cols = 8
        self._cell_w = 34
        self._cell_h = 38
        self.setMouseTracking(True)

    def set_font(self, sprite: Optional[BSprite], palette_idx: int) -> None:
        self._thumbs.clear()
        total = len(sprite.frame_fmod_count) if sprite is not None else 0
        max_w, max_h = self._cell_w - 6, self._cell_h - 14
        for idx in range(total):
            img = sprite.render_frame(idx, palette_idx)
            if not img.isNull():
                pm = QtGui.QPixmap.fromImage(img)
                if pm.width() > max_w or pm.height() > max_h:
                    pm = pm.scaled(max_w, max_h, QtCore.Qt.KeepAspectRatio, QtCore.Qt.FastTransformation)
                self._thumbs.append(pm)
            else:
                self._thumbs.append(QtGui.QPixmap())
        rows = max(1, math.ceil(max(1, total) / float(self._cols)))
        self.setMinimumSize(self._cols * self._cell_w + 4, rows * self._cell_h + 4)
        self.resize(self.minimumSize())
        self.update()

    def set_selected_glyph(self, glyph_idx: int) -> None:
        if self._selected_glyph != glyph_idx:
            self._selected_glyph = glyph_idx
            self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() != QtCore.Qt.LeftButton:
            return
        x, y = _event_xy(event)
        col, row = (x - 2) // self._cell_w, (y - 2) // self._cell_h
        if 0 <= col < self._cols and row >= 0:
            idx = row * self._cols + col
            if 0 <= idx < len(self._thumbs):
                self.glyph_picked.emit(idx)

    def paintEvent(self, event) -> None:
        painter = QtGui.QPainter(self)
        clip = event.rect()
        painter.fillRect(clip, QtGui.QColor("#181B22"))
        total = len(self._thumbs)
        if total == 0:
            painter.setPen(QtGui.QColor("#8E99A8"))
            painter.drawText(self.rect(), QtCore.Qt.AlignCenter, "No font sprite loaded")
            return

        painter.setFont(QtGui.QFont("Consolas", 7))
        first_row = max(0, (clip.top() - 2) // self._cell_h)
        last_row = min((total - 1) // self._cols, (clip.bottom() - 2) // self._cell_h + 1)
        max_h = self._cell_h - 14

        for row in range(first_row, last_row + 1):
            ry = row * self._cell_h + 2
            for col in range(self._cols):
                idx = row * self._cols + col
                if idx >= total:
                    break
                rx = col * self._cell_w + 2
                is_sel = idx == self._selected_glyph
                painter.fillRect(rx, ry, self._cell_w - 2, self._cell_h - 2, QtGui.QColor("#2E436E" if is_sel else "#212630"))
                painter.setPen(QtGui.QPen(QtGui.QColor("#00E5FF" if is_sel else "#333B4A"), 2 if is_sel else 1))
                painter.drawRect(rx, ry, self._cell_w - 2, self._cell_h - 2)
                painter.setPen(QtGui.QColor("#AAB4C2"))
                painter.drawText(rx + 2, ry + 10, "#%d" % idx)
                pm = self._thumbs[idx]
                if not pm.isNull():
                    painter.drawPixmap(rx + (self._cell_w - 2 - pm.width()) // 2, ry + 11 + (max_h - pm.height()) // 2, pm)


class FontGlyphMapDialog(QtWidgets.QDialog):
    """Non-modal editor for BB3U /2[2] Unicode glyph hash table with /2[0..1] preview."""

    glyph_map_modified = QtCore.Signal(str, int, bytes)
    open_sprite_requested = QtCore.Signal(str, int, str, int)
    status_message = QtCore.Signal(str)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Font Glyph Map Editor (/2[2])")
        self.setMinimumSize(700, 500)
        self.resize(780, 560)

        self._archive_buffers: Dict[str, List[bytes]] = {}
        self._arc2_name = ""
        self._glyph_map: Optional[BB3UFontGlyphMap] = None
        self._font_sprite: Optional[BSprite] = None
        self._codepoints: List[int] = []
        self._icon_cache: Dict[int, QtGui.QIcon] = {}
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        row1 = QtWidgets.QHBoxLayout()
        row1.addWidget(QtWidgets.QLabel("Font:"))
        self.font_combo = QtWidgets.QComboBox()
        self.font_combo.currentIndexChanged.connect(self._on_font_changed)
        row1.addWidget(self.font_combo)

        self.btn_edit_font = QtWidgets.QPushButton("Edit in Sprites ->")
        self.btn_edit_font.setEnabled(False)
        self.btn_edit_font.clicked.connect(self._on_edit_font_clicked)
        row1.addWidget(self.btn_edit_font)

        row1.addWidget(QtWidgets.QLabel("Pal:"))
        self.palette_combo = QtWidgets.QComboBox()
        self.palette_combo.currentIndexChanged.connect(self._on_display_changed)
        row1.addWidget(self.palette_combo)
        row1.addStretch(1)

        btn_imp = QtWidgets.QPushButton("Import JSON...")
        btn_imp.clicked.connect(self.action_import_json)
        row1.addWidget(btn_imp)

        btn_exp = QtWidgets.QPushButton("Export JSON...")
        btn_exp.clicked.connect(self.action_export_json)
        row1.addWidget(btn_exp)
        layout.addLayout(row1)

        row2 = QtWidgets.QHBoxLayout()
        row2.addWidget(QtWidgets.QLabel("Filter:"))
        self.filter_edit = QtWidgets.QLineEdit()
        self.filter_edit.setPlaceholderText("Filter by char, hex (U+0041), or frame #...")
        self.filter_edit.textChanged.connect(self._apply_filter)
        row2.addWidget(self.filter_edit, 1)

        self.lbl_info = QtWidgets.QLabel("No /2 archive loaded.")
        row2.addWidget(self.lbl_info)
        layout.addLayout(row2)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)

        self.table = QtWidgets.QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Unicode", "Char", "Frame #", "Preview"])
        self.table.setIconSize(QtCore.QSize(22, 22))
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.table.verticalHeader().setDefaultSectionSize(24)
        self.table.setColumnWidth(0, 96)
        self.table.setColumnWidth(2, 64)
        self.table.setColumnWidth(3, 56)
        self.table.horizontalHeader().setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        self.table.currentCellChanged.connect(self._on_row_selected)
        self.table.itemChanged.connect(self._on_table_item_changed)
        splitter.addWidget(self.table)

        right_box = QtWidgets.QGroupBox("Font Frames (Click to Assign)")
        rl = QtWidgets.QVBoxLayout(right_box)
        rl.setContentsMargins(4, 6, 4, 4)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(False)
        self.glyph_picker = GlyphSheetPickerWidget()
        self.glyph_picker.glyph_picked.connect(self._on_glyph_picked)
        scroll.setWidget(self.glyph_picker)
        rl.addWidget(scroll)
        splitter.addWidget(right_box)

        splitter.setSizes([415, 335])
        layout.addWidget(splitter, 1)

        preview_box = QtWidgets.QGroupBox("Text Preview")
        pv_lay = QtWidgets.QVBoxLayout(preview_box)
        pv_lay.setContentsMargins(4, 6, 4, 4)
        pv_lay.setSpacing(4)

        pv_bar = QtWidgets.QHBoxLayout()
        pv_bar.addWidget(QtWidgets.QLabel("Test:"))
        self.preview_text_edit = QtWidgets.QLineEdit("CONTINUE 0123456789 !?")
        self.preview_text_edit.textChanged.connect(self._refresh_text_preview)
        pv_bar.addWidget(self.preview_text_edit, 1)

        pv_bar.addWidget(QtWidgets.QLabel("Scale:"))
        self.preview_scale_combo = QtWidgets.QComboBox()
        for f in (1, 2, 3, 4):
            self.preview_scale_combo.addItem("%dx" % f, f)
        self.preview_scale_combo.setCurrentIndex(1)
        self.preview_scale_combo.currentIndexChanged.connect(self._refresh_text_preview)
        pv_bar.addWidget(self.preview_scale_combo)
        pv_lay.addLayout(pv_bar)

        pv_scroll = QtWidgets.QScrollArea()
        pv_scroll.setWidgetResizable(False)
        pv_scroll.setAlignment(QtCore.Qt.AlignCenter)
        pv_scroll.setFixedHeight(96)
        self.text_preview = ImagePreviewWidget()
        self.text_preview.set_scale(2)
        pv_scroll.setWidget(self.text_preview)
        pv_lay.addWidget(pv_scroll)
        layout.addWidget(preview_box)

    def load_archives(self, buffers: Dict[str, List[bytes]]) -> None:
        self._archive_buffers = buffers
        self._arc2_name = ""
        self._glyph_map = None
        self._font_sprite = None
        self._icon_cache.clear()

        self.font_combo.blockSignals(True)
        self.font_combo.clear()
        for name, entries in buffers.items():
            if name.lstrip("/").lower() == "2":
                self._arc2_name = name
                if len(entries) > 2 and entries[2]:
                    self._glyph_map = BB3UFontGlyphMap(entries[2])
                for idx in (0, 1):
                    if idx < len(entries) and entries[idx] and is_valid_bsprite(entries[idx]):
                        self.font_combo.addItem("/2[%d] %s" % (idx, "Primary" if idx == 0 else "Secondary"), idx)
                break
        self.font_combo.blockSignals(False)

        if self.font_combo.count() > 0:
            self._on_font_changed(0)
        else:
            self.btn_edit_font.setEnabled(False)
            self._populate_table()
            self.glyph_picker.set_font(None, 0)
            self._refresh_text_preview()

    def _current_palette_idx(self) -> int:
        return int(self.palette_combo.currentData()) if self.palette_combo.count() > 0 else 0

    def _on_font_changed(self, _: int) -> None:
        if self.font_combo.count() == 0 or not self._arc2_name:
            self._font_sprite = None
            self.btn_edit_font.setEnabled(False)
            return
        idx = int(self.font_combo.currentData())
        try:
            self._font_sprite = BSprite(self._archive_buffers[self._arc2_name][idx])
        except Exception:
            self._font_sprite = None
            self.btn_edit_font.setEnabled(False)
            return

        self.btn_edit_font.setEnabled(True)
        self.palette_combo.blockSignals(True)
        self.palette_combo.clear()
        for p in range(max(1, self._font_sprite.num_palettes)):
            self.palette_combo.addItem(str(p), p)
        self.palette_combo.blockSignals(False)
        self._on_display_changed(0)

    def _on_edit_font_clicked(self) -> None:
        if self.font_combo.count() == 0 or self._font_sprite is None:
            return
        entry_idx = int(self.font_combo.currentData())
        row = self.table.currentRow()
        frame_idx = 0
        if self._glyph_map is not None and 0 <= row < len(self._codepoints):
            frame_idx = self._glyph_map.lookup(self._codepoints[row])
        self.open_sprite_requested.emit("2", entry_idx, "Frames", frame_idx)

    def _on_display_changed(self, _: int) -> None:
        self._icon_cache.clear()
        self.glyph_picker.set_font(self._font_sprite, self._current_palette_idx())
        self._populate_table()
        self._refresh_text_preview()

    def _refresh_text_preview(self, *_: object) -> None:
        scale = int(self.preview_scale_combo.currentData()) if self.preview_scale_combo.count() > 0 else 2
        img = _render_bb3u_text(
            self.preview_text_edit.text(),
            self._font_sprite,
            self._glyph_map,
            base_pal=self._current_palette_idx(),
            max_width=0,
        )
        self.text_preview.set_scale(scale)
        self.text_preview.set_image(img)
        if not img.isNull():
            w = max(16, img.width() * scale + 8)
            h = max(16, img.height() * scale + 8)
            self.text_preview.setMinimumSize(w, h)
            self.text_preview.resize(w, h)

    def _icon_for_frame(self, frame_idx: int) -> QtGui.QIcon:
        if frame_idx in self._icon_cache:
            return self._icon_cache[frame_idx]
        icon = QtGui.QIcon()
        if self._font_sprite is not None:
            img = self._font_sprite.render_frame(frame_idx, self._current_palette_idx())
            if not img.isNull():
                pm = QtGui.QPixmap.fromImage(img)
                if pm.width() > 22 or pm.height() > 22:
                    pm = pm.scaled(22, 22, QtCore.Qt.KeepAspectRatio, QtCore.Qt.FastTransformation)
                icon = QtGui.QIcon(pm)
        self._icon_cache[frame_idx] = icon
        return icon

    def _populate_table(self) -> None:
        self.table.blockSignals(True)
        self._codepoints = sorted(self._glyph_map.char_to_frame.keys()) if self._glyph_map else []
        self.table.setRowCount(len(self._codepoints))
        self.lbl_info.setText(
            "/2[2]: %d chars (mod=%d)" % (len(self._codepoints), self._glyph_map.hash_mod)
            if self._glyph_map else "No /2[2] glyph map found."
        )
        for row, cp in enumerate(self._codepoints):
            fr = self._glyph_map.char_to_frame[cp]
            c_item = QtWidgets.QTableWidgetItem("U+%04X (%d)" % (cp, cp))
            c_item.setFlags(c_item.flags() & ~QtCore.Qt.ItemIsEditable)
            ch_item = QtWidgets.QTableWidgetItem(chr(cp) if cp >= 32 else "<%02X>" % cp)
            ch_item.setFlags(ch_item.flags() & ~QtCore.Qt.ItemIsEditable)
            f_item = QtWidgets.QTableWidgetItem(str(fr))
            f_item.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            p_item = QtWidgets.QTableWidgetItem()
            p_item.setFlags(p_item.flags() & ~QtCore.Qt.ItemIsEditable)
            p_item.setIcon(self._icon_for_frame(fr))
            self.table.setItem(row, 0, c_item)
            self.table.setItem(row, 1, ch_item)
            self.table.setItem(row, 2, f_item)
            self.table.setItem(row, 3, p_item)
        self.table.blockSignals(False)
        self._apply_filter(self.filter_edit.text())

    def _apply_filter(self, query: str) -> None:
        needle = query.strip().lower()
        for row in range(self.table.rowCount()):
            if not needle:
                self.table.setRowHidden(row, False)
                continue
            hit = any(self.table.item(row, c) and needle in self.table.item(row, c).text().lower() for c in (0, 1, 2))
            self.table.setRowHidden(row, not hit)

    def _on_row_selected(self, row: int, _: int, __: int, ___: int) -> None:
        if self._glyph_map and 0 <= row < len(self._codepoints):
            self.glyph_picker.set_selected_glyph(self._glyph_map.char_to_frame[self._codepoints[row]])

    def _set_row_frame(self, row: int, new_frame: int) -> None:
        if not self._glyph_map or not self._arc2_name or not (0 <= row < len(self._codepoints)):
            return
        cp = self._codepoints[row]
        if self._glyph_map.char_to_frame.get(cp) == new_frame:
            return
        self._glyph_map.char_to_frame[cp] = new_frame
        self.table.blockSignals(True)
        self.table.item(row, 2).setText(str(new_frame))
        self.table.item(row, 3).setIcon(self._icon_for_frame(new_frame))
        self.table.blockSignals(False)
        self.glyph_picker.set_selected_glyph(new_frame)

        blob = self._glyph_map.to_bytes()
        self._archive_buffers[self._arc2_name][2] = blob
        self.glyph_map_modified.emit(self._arc2_name, 2, blob)
        self._refresh_text_preview()
        self.status_message.emit("Mapped U+%04X -> frame #%d in /2[2]." % (cp, new_frame))

    def _on_table_item_changed(self, item: QtWidgets.QTableWidgetItem) -> None:
        if item.column() != 2 or not self._glyph_map:
            return
        row = item.row()
        try:
            val = int(item.text().strip())
            if not (0 <= val <= 65535):
                raise ValueError()
        except ValueError:
            self.table.blockSignals(True)
            item.setText(str(self._glyph_map.char_to_frame[self._codepoints[row]]))
            self.table.blockSignals(False)
            return
        self._set_row_frame(row, val)

    def _on_glyph_picked(self, frame_idx: int) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self._set_row_frame(row, frame_idx)

    def action_export_json(self) -> None:
        if not self._glyph_map:
            return
        out_path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export Glyph Map", "bb3u_glyph_map.json", "JSON Files (*.json)")
        if out_path:
            payload = {"hash_mod": self._glyph_map.hash_mod, "map": {str(k): v for k, v in self._glyph_map.char_to_frame.items()}}
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
            self.status_message.emit("Exported glyph map to '%s'." % out_path)

    def action_import_json(self) -> None:
        if not self._glyph_map or not self._arc2_name:
            return
        in_path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Import Glyph Map", "", "JSON Files (*.json)")
        if not in_path:
            return
        try:
            with open(in_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._glyph_map.hash_mod = int(data.get("hash_mod", self._glyph_map.hash_mod))
            self._glyph_map.char_to_frame = {int(k): int(v) for k, v in data["map"].items()}
            blob = self._glyph_map.to_bytes()
            self._archive_buffers[self._arc2_name][2] = blob
            self._populate_table()
            self.glyph_map_modified.emit(self._arc2_name, 2, blob)
            self._refresh_text_preview()
            self.status_message.emit("Imported glyph map from '%s'." % os.path.basename(in_path))
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Import Glyph Map Error", str(exc))
