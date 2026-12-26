import json
import os
import re
from typing import Dict, List, Optional, Tuple

from Qt import QtCore, QtGui, QtWidgets

from src.sprite_loader import BB3UFontGlyphMap, BSprite, is_valid_bsprite
from src.string_codec import StringArchiveModel, StringBank
from src.ui.ui_images import ImagePreviewWidget


_HEX_TAG_RE = re.compile(r"<HEX:([0-9A-Fa-f]{2})>")


def _render_bb3u_text(
    text: str,
    sprite: Optional[BSprite],
    glyph_map: Optional[BB3UFontGlyphMap],
    base_pal: int = 0,
    max_width: int = 0,
) -> QtGui.QImage:
    if sprite is None or glyph_map is None or not text:
        return QtGui.QImage()

    num_pals = max(1, sprite.num_palettes)
    cur_pal = max(0, min(base_pal, num_pals - 1))

    # Convert <HEX:XX> tags to characters for control-code parsing
    expanded = _HEX_TAG_RE.sub(lambda m: chr(int(m.group(1), 16)), text)

    glyph_cache: Dict[Tuple[int, int], QtGui.QImage] = {}

    def get_frame(fid: int, pal: int) -> QtGui.QImage:
        key = (fid, pal)
        im = glyph_cache.get(key)
        if im is None:
            im = sprite.render_frame(fid, pal)
            glyph_cache[key] = im
        return im

    lines: List[List[Tuple[Optional[QtGui.QImage], int]]] = [[]]
    cur_w = 0
    space_w = 5
    line_h = max(10, (sprite.mod_h[0] & 0xFF) if sprite.mod_h else 10)

    i = 0
    n = len(expanded)
    while i < n:
        ch = expanded[i]
        cp = ord(ch)
        i += 1
        if ch == "\n":
            lines.append([])
            cur_w = 0
            continue
        if ch == "\\" and i < n:
            nxt = ord(expanded[i]) - 48
            i += 1
            if 0 <= nxt < num_pals:
                cur_pal = nxt
            continue
        if cp == 1 and i < n:
            p = ord(expanded[i])
            i += 1
            cur_pal = base_pal if p == 255 else max(0, min(p, num_pals - 1))
            continue
        if cp == 32:
            if max_width > 0 and cur_w + space_w > max_width:
                lines.append([])
                cur_w = 0
            lines[-1].append((None, space_w))
            cur_w += space_w
            continue
        if cp < 32:
            continue

        fid = glyph_map.lookup(cp)
        im = get_frame(fid, cur_pal)
        adv = (im.width() + 1) if not im.isNull() else space_w
        if not im.isNull():
            line_h = max(line_h, im.height())
        if max_width > 0 and cur_w > 0 and cur_w + adv > max_width:
            lines.append([])
            cur_w = 0
        lines[-1].append((None if im.isNull() else im, adv))
        cur_w += adv

    pad = 8
    content_w = max((sum(a for _, a in ln) for ln in lines), default=1)
    box_w = max(max_width, content_w) if max_width > 0 else content_w
    canvas = QtGui.QImage(max(1, box_w + pad * 2), max(1, len(lines) * (line_h + 2) + pad * 2), QtGui.QImage.Format_ARGB32)
    canvas.fill(0x00000000)

    painter = QtGui.QPainter(canvas)
    if max_width > 0:
        painter.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 65), 1, QtCore.Qt.DashLine))
        painter.drawRect(pad - 2, pad - 2, max_width + 3, len(lines) * (line_h + 2) + 3)

    y = pad
    for ln in lines:
        x = pad
        for im, adv in ln:
            if im is not None:
                painter.drawImage(x, y, im)
            x += adv
        y += line_h + 2
    painter.end()
    return canvas


class StringTableModel(QtCore.QAbstractTableModel):
    string_edited = QtCore.Signal()

    def __init__(self, parent: Optional[QtCore.QObject] = None) -> None:
        super().__init__(parent)
        self._strings: List[str] = []
        self._id_base = 0
        self._visible: List[int] = []
        self._filter = ""

    def set_strings(self, strings: List[str], id_base: int = 0, filter_text: str = "") -> None:
        self.beginResetModel()
        self._strings = strings
        self._id_base = id_base
        self._filter = filter_text.strip().lower()
        self._rebuild()
        self.endResetModel()

    def set_filter(self, filter_text: str) -> None:
        needle = filter_text.strip().lower()
        if needle == self._filter:
            return
        self.beginResetModel()
        self._filter = needle
        self._rebuild()
        self.endResetModel()

    def _rebuild(self) -> None:
        if not self._filter:
            self._visible = list(range(len(self._strings)))
            return
        n = self._filter
        self._visible = [
            idx for idx, txt in enumerate(self._strings)
            if n in str(idx) or n in str(self._id_base + idx) or n in txt.lower()
        ]

    def real_index(self, view_row: int) -> int:
        return self._visible[view_row] if 0 <= view_row < len(self._visible) else -1

    def notify_string_updated(self, view_row: int) -> None:
        if 0 <= view_row < len(self._visible):
            idx = self.index(view_row, 1)
            self.dataChanged.emit(idx, idx, [QtCore.Qt.DisplayRole])

    def rowCount(self, parent: Optional[QtCore.QModelIndex] = None) -> int:
        return 0 if (parent is not None and parent.isValid()) else len(self._visible)

    def columnCount(self, parent: Optional[QtCore.QModelIndex] = None) -> int:
        return 0 if (parent is not None and parent.isValid()) else 2

    def headerData(self, section: int, orientation: QtCore.Qt.Orientation, role: int = QtCore.Qt.DisplayRole):
        if role == QtCore.Qt.DisplayRole and orientation == QtCore.Qt.Horizontal:
            return "ID" if section == 0 else "Text (UTF-8 + <HEX:XX>)"
        return None

    def data(self, index: QtCore.QModelIndex, role: int = QtCore.Qt.DisplayRole):
        if not index.isValid():
            return None
        real_idx = self.real_index(index.row())
        if real_idx < 0:
            return None
        if role == QtCore.Qt.DisplayRole:
            if index.column() == 0:
                return str(self._id_base + real_idx)
            return self._strings[real_idx].replace("\n", " / ")
        if role == QtCore.Qt.TextAlignmentRole and index.column() == 0:
            return QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter
        return None


class StringEditorTab(QtWidgets.QWidget):
    modified = QtCore.Signal()
    status_message = QtCore.Signal(str)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.string_model: Optional[StringArchiveModel] = None
        self._archive_buffers: Dict[str, List[bytes]] = {}
        self._glyph_map: Optional[BB3UFontGlyphMap] = None
        self._font_sprite: Optional[BSprite] = None
        self._cur_view_row = -1
        self._cur_real_idx = -1
        self._updating = False
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        bar = QtWidgets.QHBoxLayout()
        bar.addWidget(QtWidgets.QLabel("Bank:"))
        self.bank_combo = QtWidgets.QComboBox()
        self.bank_combo.setMinimumWidth(190)
        self.bank_combo.currentIndexChanged.connect(self._refresh_table)
        bar.addWidget(self.bank_combo)

        bar.addWidget(QtWidgets.QLabel("Filter:"))
        self.filter_edit = QtWidgets.QLineEdit()
        self.filter_edit.setPlaceholderText("Search text or ID (e.g. 2074)...")
        self.filter_edit.textChanged.connect(self._filter_table)
        bar.addWidget(self.filter_edit, 1)

        btn_imp = QtWidgets.QPushButton("Import JSON...")
        btn_imp.clicked.connect(self.action_import_json)
        bar.addWidget(btn_imp)

        btn_exp = QtWidgets.QPushButton("Export JSON...")
        btn_exp.clicked.connect(self.action_export_json)
        bar.addWidget(btn_exp)
        layout.addLayout(bar)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        self._table_model = StringTableModel(self)
        self.table = QtWidgets.QTableView()
        self.table.setModel(self._table_model)
        self.table.setWordWrap(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Fixed)
        self.table.verticalHeader().setDefaultSectionSize(22)
        self.table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        self.table.setColumnWidth(0, 56)
        self.table.selectionModel().currentRowChanged.connect(self._on_row_changed)
        splitter.addWidget(self.table)

        right = QtWidgets.QWidget()
        r_lay = QtWidgets.QVBoxLayout(right)
        r_lay.setContentsMargins(2, 0, 0, 0)
        r_lay.setSpacing(4)

        self.lbl_entry = QtWidgets.QLabel("Entry: None")
        r_lay.addWidget(self.lbl_entry)

        self.text_edit = QtWidgets.QPlainTextEdit()
        self.text_edit.setMaximumHeight(130)
        self.text_edit.textChanged.connect(self._on_text_edited)
        r_lay.addWidget(self.text_edit)

        pbar = QtWidgets.QHBoxLayout()
        pbar.addWidget(QtWidgets.QLabel("Font:"))
        self.font_combo = QtWidgets.QComboBox()
        self.font_combo.currentIndexChanged.connect(self._on_font_changed)
        pbar.addWidget(self.font_combo)

        pbar.addWidget(QtWidgets.QLabel("Pal:"))
        self.pal_spin = QtWidgets.QSpinBox()
        self.pal_spin.setRange(0, 0)
        self.pal_spin.valueChanged.connect(self._refresh_preview)
        pbar.addWidget(self.pal_spin)

        pbar.addWidget(QtWidgets.QLabel("Scale:"))
        self.scale_combo = QtWidgets.QComboBox()
        for f in (1, 2, 3, 4):
            self.scale_combo.addItem("%dx" % f, f)
        self.scale_combo.setCurrentIndex(1)
        self.scale_combo.currentIndexChanged.connect(self._on_scale_changed)
        pbar.addWidget(self.scale_combo)

        pbar.addWidget(QtWidgets.QLabel("Wrap:"))
        self.wrap_spin = QtWidgets.QSpinBox()
        self.wrap_spin.setRange(0, 480)
        self.wrap_spin.setValue(300)
        self.wrap_spin.setSuffix(" px")
        self.wrap_spin.setSpecialValueText("Off")
        self.wrap_spin.valueChanged.connect(self._refresh_preview)
        pbar.addWidget(self.wrap_spin)
        r_lay.addLayout(pbar)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(False)
        scroll.setAlignment(QtCore.Qt.AlignCenter)
        self.preview = ImagePreviewWidget()
        self.preview.set_scale(2)
        scroll.setWidget(self.preview)
        r_lay.addWidget(scroll, 1)

        splitter.addWidget(right)
        splitter.setSizes([340, 480])
        layout.addWidget(splitter, 1)

    def load_font_archives(self, buffers: Dict[str, List[bytes]]) -> None:
        self._archive_buffers = buffers
        self._glyph_map = None
        self._font_sprite = None
        self.font_combo.blockSignals(True)
        self.font_combo.clear()

        for name, entries in buffers.items():
            if name.lstrip("/").lower() == "2":
                if len(entries) > 2 and entries[2]:
                    self._glyph_map = BB3UFontGlyphMap(entries[2])
                for idx in (0, 1):
                    if idx < len(entries) and entries[idx] and is_valid_bsprite(entries[idx]):
                        role = "Primary" if idx == 0 else "Secondary"
                        self.font_combo.addItem("/2[%d] %s" % (idx, role), (name, idx))
        self.font_combo.blockSignals(False)
        self._on_font_changed(0)

    def load_model(self, model: Optional[StringArchiveModel]) -> None:
        self.string_model = model
        self.bank_combo.blockSignals(True)
        self.bank_combo.clear()
        if model is not None:
            for pos, bank in enumerate(model.banks):
                lbl = "/%s[%d] Bank %d [%d] (%s)" % (
                    bank.archive_name.lstrip("/"), bank.entry_index, bank.bank_id, len(bank.strings), bank.preview
                )
                self.bank_combo.addItem(lbl, pos)
        self.bank_combo.blockSignals(False)
        self._refresh_table()

    def _current_bank(self) -> Optional[StringBank]:
        if self.string_model is None or self.bank_combo.count() == 0:
            return None
        pos = int(self.bank_combo.currentData())
        return self.string_model.banks[pos] if 0 <= pos < len(self.string_model.banks) else None

    def _refresh_table(self, *_: object) -> None:
        bank = self._current_bank()
        if bank is not None:
            self._table_model.set_strings(bank.strings, bank.id_base, self.filter_edit.text())
        else:
            self._table_model.set_strings([], 0, "")
        self.table.scrollToTop()
        if self._table_model.rowCount() > 0:
            self.table.selectRow(0)
            self._show_row(0)
        else:
            self._show_row(-1)

    def _filter_table(self, query: str) -> None:
        self._table_model.set_filter(query)
        if self._table_model.rowCount() > 0:
            self.table.selectRow(0)
            self._show_row(0)
        else:
            self._show_row(-1)

    def _on_row_changed(self, current: QtCore.QModelIndex, _prev: QtCore.QModelIndex) -> None:
        self._show_row(current.row() if current.isValid() else -1)

    def _show_row(self, view_row: int) -> None:
        self._updating = True
        bank = self._current_bank()
        real_idx = self._table_model.real_index(view_row)
        self._cur_view_row = view_row
        self._cur_real_idx = real_idx

        if bank is None or not (0 <= real_idx < len(bank.strings)):
            self.lbl_entry.setText("Entry: None")
            self.text_edit.setPlainText("")
            self.preview.set_image(QtGui.QImage())
            self._updating = False
            return

        txt = bank.strings[real_idx]
        self.lbl_entry.setText("ID %d (idx %03d, %d bytes)" % (bank.id_base + real_idx, real_idx, len(txt.encode("utf-8"))))
        self.text_edit.setPlainText(txt)
        self._updating = False
        self._refresh_preview()

    def _on_text_edited(self) -> None:
        if self._updating:
            return
        bank = self._current_bank()
        if bank is None or not (0 <= self._cur_real_idx < len(bank.strings)):
            return
        new_txt = self.text_edit.toPlainText()
        if bank.strings[self._cur_real_idx] != new_txt:
            bank.strings[self._cur_real_idx] = new_txt
            self._table_model.notify_string_updated(self._cur_view_row)
            self.modified.emit()
        self._refresh_preview()

    def _on_font_changed(self, _: int = 0) -> None:
        if self.font_combo.count() == 0:
            self._font_sprite = None
            self.pal_spin.setRange(0, 0)
            self._refresh_preview()
            return
        arch_name, idx = self.font_combo.currentData()
        try:
            self._font_sprite = BSprite(self._archive_buffers[arch_name][idx])
            self.pal_spin.blockSignals(True)
            self.pal_spin.setRange(0, max(0, self._font_sprite.num_palettes - 1))
            self.pal_spin.blockSignals(False)
        except Exception:
            self._font_sprite = None
        self._refresh_preview()

    def _on_scale_changed(self, _: int) -> None:
        self._refresh_preview()

    def _refresh_preview(self, *_: object) -> None:
        scale = int(self.scale_combo.currentData()) if self.scale_combo.count() > 0 else 2
        bank = self._current_bank()
        if bank is None or not (0 <= self._cur_real_idx < len(bank.strings)):
            self.preview.set_scale(scale)
            self.preview.set_image(QtGui.QImage())
            return
        img = _render_bb3u_text(
            bank.strings[self._cur_real_idx], self._font_sprite, self._glyph_map,
            base_pal=self.pal_spin.value(), max_width=self.wrap_spin.value(),
        )
        self.preview.set_scale(scale)
        self.preview.set_image(img)
        if not img.isNull():
            w = max(16, img.width() * scale + 8)
            h = max(16, img.height() * scale + 8)
            self.preview.setMinimumSize(w, h)
            self.preview.resize(w, h)

    def action_export_json(self) -> None:
        bank = self._current_bank()
        if bank is None:
            return
        default = "strings_%s_b%d.json" % (bank.archive_name.lstrip("/"), bank.bank_id)
        out_path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export Strings JSON", default, "JSON Files (*.json)")
        if out_path:
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(bank.strings, f, ensure_ascii=False, indent=2)
            self.status_message.emit("Exported %d strings to '%s'." % (len(bank.strings), out_path))

    def action_import_json(self) -> None:
        bank = self._current_bank()
        if bank is None:
            return
        in_path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Import Strings JSON", "", "JSON Files (*.json)")
        if not in_path:
            return
        try:
            with open(in_path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if not isinstance(loaded, list) or not all(isinstance(s, str) for s in loaded):
                raise ValueError("Expected a JSON array of strings.")
            bank.strings = loaded
            self._refresh_table()
            self.modified.emit()
            self.status_message.emit("Imported %d strings from '%s'." % (len(loaded), os.path.basename(in_path)))
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Import Strings Error", str(exc))
