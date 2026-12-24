from typing import Dict, List, Optional, Tuple

from Qt import QtCore, QtGui, QtWidgets

from src.sprite_loader import BSprite, build_contact_sheet_image, is_valid_bsprite


TRANSFORM_LABELS: Tuple[Tuple[int, str], ...] = (
    (0, "0 - None"),
    (1, "1 - Flip H"),
    (2, "2 - Flip V"),
    (3, "3 - Flip HV (180)"),
    (4, "4 - Rot 90"),
    (5, "5 - Flip H + Rot 90"),
    (6, "6 - Flip H + Rot 270"),
    (7, "7 - Rot 270"),
)


class SpritePreviewWidget(QtWidgets.QWidget):
    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self._image = QtGui.QImage()
        self._origin: Optional[Tuple[int, int]] = None
        self._show_origin = True
        self._scale = 2
        self.setMinimumSize(220, 200)

    def set_image(self, img: QtGui.QImage, origin: Optional[Tuple[int, int]] = None) -> None:
        self._image = img
        self._origin = origin
        self._update_bounds()
        self.update()

    def set_show_origin(self, enabled: bool) -> None:
        self._show_origin = enabled
        self.update()

    def set_scale(self, factor: int) -> None:
        self._scale = max(1, min(8, factor))
        self._update_bounds()
        self.update()

    def _update_bounds(self) -> None:
        if self._image.isNull():
            self.setMinimumSize(220, 200)
            self.resize(220, 200)
            return
        w = max(220, self._image.width() * self._scale + 36)
        h = max(200, self._image.height() * self._scale + 36)
        self.setMinimumSize(w, h)
        self.resize(w, h)

    def paintEvent(self, event) -> None:
        painter = QtGui.QPainter(self)
        tile = 8
        c1 = QtGui.QColor("#232730")
        c2 = QtGui.QColor("#2D323E")
        for y in range(0, self.height(), tile):
            for x in range(0, self.width(), tile):
                painter.fillRect(x, y, tile, tile, c1 if ((x // tile + y // tile) % 2 == 0) else c2)

        if self._image.isNull():
            painter.setPen(QtGui.QColor("#9AA4B2"))
            painter.drawText(self.rect(), QtCore.Qt.AlignCenter, "No image for selected item")
            return

        dw = self._image.width() * self._scale
        dh = self._image.height() * self._scale
        ox = (self.width() - dw) // 2
        oy = (self.height() - dh) // 2

        painter.drawPixmap(ox, oy, dw, dh, QtGui.QPixmap.fromImage(self._image))
        painter.setPen(QtGui.QPen(QtGui.QColor("#5C677A"), 1, QtCore.Qt.DashLine))
        painter.drawRect(ox, oy, dw, dh)

        if self._show_origin and self._origin is not None:
            px = ox + self._origin[0] * self._scale
            py = oy + self._origin[1] * self._scale
            painter.setPen(QtGui.QPen(QtGui.QColor(0, 229, 255, 190), 1))
            painter.drawLine(px - 10, py, px + 10, py)
            painter.drawLine(px, py - 10, px, py + 10)
            painter.drawEllipse(px - 2, py - 2, 4, 4)


class PaletteSwatchesWidget(QtWidgets.QWidget):
    color_clicked = QtCore.Signal(int)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self._colors: List[int] = []
        self._swatch_size = 22
        self._cols = 8
        self.setMouseTracking(True)

    def set_colors(self, colors: List[int]) -> None:
        self._colors = list(colors)
        rows = max(1, (len(self._colors) + self._cols - 1) // self._cols)
        self.setMinimumSize(self._cols * self._swatch_size + 4, rows * self._swatch_size + 4)
        self.resize(self.minimumSize())
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() != QtCore.Qt.LeftButton:
            return
        pt = event.position() if hasattr(event, "position") else event
        col = int(pt.x()) // self._swatch_size
        row = int(pt.y()) // self._swatch_size
        if 0 <= col < self._cols and row >= 0:
            idx = row * self._cols + col
            if 0 <= idx < len(self._colors):
                self.color_clicked.emit(idx)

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
            painter.setPen(QtGui.QColor("#111318"))
            painter.drawRect(rx, ry, sz - 2, sz - 2)


class SpriteEditorTab(QtWidgets.QWidget):
    """BB3U BSprite viewer, animation player, palette editor, module replacer, and frame/anim editor."""

    sprite_modified = QtCore.Signal(str, int, bytes)
    status_message = QtCore.Signal(str)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self._archive_buffers: Dict[str, List[bytes]] = {}
        self._current_archive = ""
        self._current_entry = -1
        self._sprite: Optional[BSprite] = None
        self._anim_step = 0
        self._anim_tick = 0
        self._pending_emit_reason: Optional[str] = None

        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(55)
        self._timer.timeout.connect(self._on_anim_tick)

        self._debounce_timer = QtCore.QTimer(self)
        self._debounce_timer.setSingleShot(True)
        self._debounce_timer.setInterval(220)
        self._debounce_timer.timeout.connect(self._flush_pending_emit)

        self._build_ui()

    def _build_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        row1 = QtWidgets.QHBoxLayout()
        row1.setSpacing(4)
        row1.addWidget(QtWidgets.QLabel("Archive:"))
        self.archive_combo = QtWidgets.QComboBox()
        self.archive_combo.setMinimumWidth(65)
        self.archive_combo.currentTextChanged.connect(self._on_archive_changed)
        row1.addWidget(self.archive_combo)

        row1.addWidget(QtWidgets.QLabel("Entry:"))
        self.entry_combo = QtWidgets.QComboBox()
        self.entry_combo.setMinimumWidth(185)
        self.entry_combo.currentIndexChanged.connect(self._on_entry_changed)
        row1.addWidget(self.entry_combo)

        row1.addWidget(QtWidgets.QLabel("View:"))
        self.view_combo = QtWidgets.QComboBox()
        self.view_combo.addItems(["Frames", "Animations", "Modules"])
        self.view_combo.currentIndexChanged.connect(self._on_view_mode_changed)
        row1.addWidget(self.view_combo)

        row1.addWidget(QtWidgets.QLabel("Pal:"))
        self.palette_combo = QtWidgets.QComboBox()
        self.palette_combo.currentIndexChanged.connect(self._on_palette_changed)
        row1.addWidget(self.palette_combo)

        row1.addWidget(QtWidgets.QLabel("Scale:"))
        self.scale_combo = QtWidgets.QComboBox()
        for f in (1, 2, 3, 4, 6):
            self.scale_combo.addItem("%dx" % f, f)
        self.scale_combo.setCurrentIndex(1)
        self.scale_combo.currentIndexChanged.connect(self._on_scale_changed)
        row1.addWidget(self.scale_combo)
        row1.addStretch(1)
        layout.addLayout(row1)

        row2 = QtWidgets.QHBoxLayout()
        row2.setSpacing(4)
        self.btn_play = QtWidgets.QPushButton("Play")
        self.btn_play.setEnabled(False)
        self.btn_play.clicked.connect(self._toggle_anim_playback)
        row2.addWidget(self.btn_play)

        self.chk_origin = QtWidgets.QCheckBox("Origin")
        self.chk_origin.setChecked(True)
        self.chk_origin.toggled.connect(self.preview_origin_toggled)
        row2.addWidget(self.chk_origin)
        row2.addStretch(1)

        self.btn_replace_mod = QtWidgets.QPushButton("Mod PNG...")
        self.btn_replace_mod.setEnabled(False)
        self.btn_replace_mod.clicked.connect(self.action_replace_module_png)
        row2.addWidget(self.btn_replace_mod)

        btn_export_png = QtWidgets.QPushButton("Exp PNG...")
        btn_export_png.clicked.connect(self.action_export_current_png)
        row2.addWidget(btn_export_png)

        btn_export_sheet = QtWidgets.QPushButton("Sheet...")
        btn_export_sheet.clicked.connect(self.action_export_sheet)
        row2.addWidget(btn_export_sheet)
        layout.addLayout(row2)

        self.lbl_info = QtWidgets.QLabel("Open a JAR file to browse BB3U BSprite resources.")
        layout.addWidget(self.lbl_info)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)

        left_box = QtWidgets.QGroupBox("Items")
        left_layout = QtWidgets.QVBoxLayout(left_box)
        left_layout.setContentsMargins(4, 6, 4, 4)
        self.item_list = QtWidgets.QListWidget()
        self.item_list.currentRowChanged.connect(self._on_item_selected)
        left_layout.addWidget(self.item_list)
        splitter.addWidget(left_box)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(False)
        scroll.setAlignment(QtCore.Qt.AlignCenter)
        self.preview = SpritePreviewWidget()
        scroll.setWidget(self.preview)
        splitter.addWidget(scroll)

        self.right_tabs = QtWidgets.QTabWidget()
        self.right_tabs.setMinimumWidth(220)
        self.right_tabs.addTab(self._build_palette_panel(), "Palette")
        self.right_tabs.addTab(self._build_structure_panel(), "Frame / Anim")
        splitter.addWidget(self.right_tabs)

        splitter.setSizes([155, 375, 245])
        layout.addWidget(splitter, 1)

    def _build_palette_panel(self) -> QtWidgets.QWidget:
        panel = QtWidgets.QWidget()
        pal_layout = QtWidgets.QVBoxLayout(panel)
        pal_layout.setContentsMargins(4, 4, 4, 4)
        pal_layout.setSpacing(4)
        self.lbl_pal_hint = QtWidgets.QLabel("Click any swatch to edit ARGB.")
        self.lbl_pal_hint.setWordWrap(True)
        pal_layout.addWidget(self.lbl_pal_hint)
        pal_scroll = QtWidgets.QScrollArea()
        pal_scroll.setWidgetResizable(False)
        self.swatches = PaletteSwatchesWidget()
        self.swatches.color_clicked.connect(self._on_swatch_clicked)
        pal_scroll.setWidget(self.swatches)
        pal_layout.addWidget(pal_scroll, 1)
        return panel

    def _build_structure_panel(self) -> QtWidgets.QWidget:
        self.struct_stack = QtWidgets.QStackedWidget()

        # Page 0: Frames
        fmod_page = QtWidgets.QWidget()
        fl = QtWidgets.QVBoxLayout(fmod_page)
        fl.setContentsMargins(4, 4, 4, 4)
        fl.setSpacing(4)
        self.lbl_fmod_header = QtWidgets.QLabel("Frame Modules:")
        fl.addWidget(self.lbl_fmod_header)
        self.fmod_list = QtWidgets.QListWidget()
        self.fmod_list.currentRowChanged.connect(self._on_fmod_row_selected)
        fl.addWidget(self.fmod_list, 1)

        f_btns = QtWidgets.QHBoxLayout()
        self.btn_fmod_add = QtWidgets.QPushButton("+")
        self.btn_fmod_add.clicked.connect(self._on_fmod_add)
        self.btn_fmod_del = QtWidgets.QPushButton("-")
        self.btn_fmod_del.clicked.connect(self._on_fmod_del)
        self.btn_fmod_up = QtWidgets.QPushButton("Up")
        self.btn_fmod_up.clicked.connect(lambda: self._on_fmod_move(-1))
        self.btn_fmod_dn = QtWidgets.QPushButton("Dn")
        self.btn_fmod_dn.clicked.connect(lambda: self._on_fmod_move(1))
        for b in (self.btn_fmod_add, self.btn_fmod_del, self.btn_fmod_up, self.btn_fmod_dn):
            f_btns.addWidget(b)
        fl.addLayout(f_btns)

        fform = QtWidgets.QFormLayout()
        self.spin_fmod_target = QtWidgets.QSpinBox()
        self.spin_fmod_target.setRange(0, 1023)
        self.spin_fmod_target.valueChanged.connect(self._on_fmod_field_changed)
        fform.addRow("Mod/Frm ID:", self.spin_fmod_target)

        self.chk_fmod_sub = QtWidgets.QCheckBox("Sub-Frame (0x10)")
        self.chk_fmod_sub.toggled.connect(self._on_fmod_field_changed)
        fform.addRow("", self.chk_fmod_sub)

        f_off = QtWidgets.QHBoxLayout()
        self.spin_fmod_ox = QtWidgets.QSpinBox()
        self.spin_fmod_ox.setRange(-32768, 32767)
        self.spin_fmod_ox.valueChanged.connect(self._on_fmod_field_changed)
        self.spin_fmod_oy = QtWidgets.QSpinBox()
        self.spin_fmod_oy.setRange(-32768, 32767)
        self.spin_fmod_oy.valueChanged.connect(self._on_fmod_field_changed)
        f_off.addWidget(QtWidgets.QLabel("X:"))
        f_off.addWidget(self.spin_fmod_ox)
        f_off.addWidget(QtWidgets.QLabel("Y:"))
        f_off.addWidget(self.spin_fmod_oy)
        fform.addRow("Offset:", f_off)

        self.combo_fmod_tr = QtWidgets.QComboBox()
        for code, desc in TRANSFORM_LABELS:
            self.combo_fmod_tr.addItem(desc, code)
        self.combo_fmod_tr.currentIndexChanged.connect(self._on_fmod_field_changed)
        fform.addRow("Transform:", self.combo_fmod_tr)
        fl.addLayout(fform)
        self.struct_stack.addWidget(fmod_page)

        # Page 1: Animations
        af_page = QtWidgets.QWidget()
        al = QtWidgets.QVBoxLayout(af_page)
        al.setContentsMargins(4, 4, 4, 4)
        al.setSpacing(4)
        self.lbl_aframe_header = QtWidgets.QLabel("Anim Frames:")
        al.addWidget(self.lbl_aframe_header)
        self.aframe_list = QtWidgets.QListWidget()
        self.aframe_list.currentRowChanged.connect(self._on_aframe_row_selected)
        al.addWidget(self.aframe_list, 1)

        a_btns = QtWidgets.QHBoxLayout()
        self.btn_af_add = QtWidgets.QPushButton("+")
        self.btn_af_add.clicked.connect(self._on_aframe_add)
        self.btn_af_del = QtWidgets.QPushButton("-")
        self.btn_af_del.clicked.connect(self._on_aframe_del)
        self.btn_af_up = QtWidgets.QPushButton("Up")
        self.btn_af_up.clicked.connect(lambda: self._on_aframe_move(-1))
        self.btn_af_dn = QtWidgets.QPushButton("Dn")
        self.btn_af_dn.clicked.connect(lambda: self._on_aframe_move(1))
        for b in (self.btn_af_add, self.btn_af_del, self.btn_af_up, self.btn_af_dn):
            a_btns.addWidget(b)
        al.addLayout(a_btns)

        aform = QtWidgets.QFormLayout()
        self.spin_af_frame = QtWidgets.QSpinBox()
        self.spin_af_frame.setRange(0, 1023)
        self.spin_af_frame.valueChanged.connect(self._on_aframe_field_changed)
        aform.addRow("Frame ID:", self.spin_af_frame)

        self.spin_af_dur = QtWidgets.QSpinBox()
        self.spin_af_dur.setRange(0, 255)
        self.spin_af_dur.valueChanged.connect(self._on_aframe_field_changed)
        aform.addRow("Duration:", self.spin_af_dur)

        a_off = QtWidgets.QHBoxLayout()
        self.spin_af_ox = QtWidgets.QSpinBox()
        self.spin_af_ox.setRange(-32768, 32767)
        self.spin_af_ox.valueChanged.connect(self._on_aframe_field_changed)
        self.spin_af_oy = QtWidgets.QSpinBox()
        self.spin_af_oy.setRange(-32768, 32767)
        self.spin_af_oy.valueChanged.connect(self._on_aframe_field_changed)
        a_off.addWidget(QtWidgets.QLabel("X:"))
        a_off.addWidget(self.spin_af_ox)
        a_off.addWidget(QtWidgets.QLabel("Y:"))
        a_off.addWidget(self.spin_af_oy)
        aform.addRow("Offset:", a_off)

        self.combo_af_tr = QtWidgets.QComboBox()
        for code, desc in TRANSFORM_LABELS:
            self.combo_af_tr.addItem(desc, code)
        self.combo_af_tr.currentIndexChanged.connect(self._on_aframe_field_changed)
        aform.addRow("Transform:", self.combo_af_tr)
        al.addLayout(aform)
        self.struct_stack.addWidget(af_page)

        # Page 2: Module info
        mod_page = QtWidgets.QWidget()
        ml = QtWidgets.QVBoxLayout(mod_page)
        self.lbl_mod_details = QtWidgets.QLabel("Select a module to view details.")
        self.lbl_mod_details.setWordWrap(True)
        self.lbl_mod_details.setAlignment(QtCore.Qt.AlignTop | QtCore.Qt.AlignLeft)
        ml.addWidget(self.lbl_mod_details, 1)
        self.struct_stack.addWidget(mod_page)
        return self.struct_stack

    def preview_origin_toggled(self, checked: bool) -> None:
        self.preview.set_show_origin(checked)

    def hideEvent(self, event) -> None:
        self._flush_pending_emit()
        super().hideEvent(event)

    def load_archives(self, buffers: Dict[str, List[bytes]]) -> None:
        self._flush_pending_emit()
        self._stop_anim()
        self._archive_buffers = buffers
        self._sprite = None

        self.archive_combo.blockSignals(True)
        self.archive_combo.clear()
        for name, entries in buffers.items():
            if any(e and is_valid_bsprite(e) for e in entries):
                self.archive_combo.addItem(name)
        self.archive_combo.blockSignals(False)

        if self.archive_combo.count() > 0:
            self._on_archive_changed(self.archive_combo.currentText())
        else:
            self.entry_combo.clear()
            self.item_list.clear()
            self.preview.set_image(QtGui.QImage())
            self.swatches.set_colors([])
            self._refresh_structure_inspector()
            self._update_action_states()

    def select_entry(self, archive_name: str, entry_idx: int, view_mode: str = "Frames", item_idx: int = 0) -> bool:
        target = archive_name.lstrip("/").lower()
        for i in range(self.archive_combo.count()):
            if self.archive_combo.itemText(i).lstrip("/").lower() == target:
                self.archive_combo.setCurrentIndex(i)
                break
        else:
            return False
        for i in range(self.entry_combo.count()):
            if int(self.entry_combo.itemData(i)) == entry_idx:
                self.entry_combo.setCurrentIndex(i)
                break
        else:
            return False
        m_idx = self.view_combo.findText(view_mode)
        if m_idx >= 0:
            self.view_combo.setCurrentIndex(m_idx)
        if 0 <= item_idx < self.item_list.count():
            self.item_list.setCurrentRow(item_idx)
        return True

    def _on_archive_changed(self, archive_name: str) -> None:
        self._flush_pending_emit()
        self._stop_anim()
        self._current_archive = archive_name
        entries = self._archive_buffers.get(archive_name, [])

        self.entry_combo.blockSignals(True)
        self.entry_combo.clear()
        for idx, blob in enumerate(entries):
            if blob and is_valid_bsprite(blob):
                sp = BSprite(blob)
                lbl = "[%02d] %df/%dm/%dp" % (idx, len(sp.frame_fmod_count), sp.num_modules, sp.num_palettes)
                self.entry_combo.addItem(lbl, idx)
        self.entry_combo.blockSignals(False)

        if self.entry_combo.count() > 0:
            self._on_entry_changed(0)
        else:
            self._sprite = None
            self.item_list.clear()
            self.preview.set_image(QtGui.QImage())
            self.swatches.set_colors([])
            self._refresh_structure_inspector()
            self._update_action_states()

    def _update_action_states(self) -> None:
        mode = self.view_combo.currentText()
        has_sp = self._sprite is not None
        is_idx = bool(has_sp and (self._sprite.flags & 0x1000000) != 0)
        self.btn_play.setEnabled(mode == "Animations" and has_sp and len(self._sprite.anim_aframe_count) > 0)
        self.btn_replace_mod.setEnabled(mode == "Modules" and is_idx)

    def _on_entry_changed(self, _: int) -> None:
        self._flush_pending_emit()
        self._stop_anim()
        if self.entry_combo.count() == 0:
            return
        self._current_entry = int(self.entry_combo.currentData())
        self._sprite = BSprite(self._archive_buffers[self._current_archive][self._current_entry])

        lo, hi = self._sprite._fmod_offset_limits()
        self.spin_fmod_ox.setRange(lo, hi)
        self.spin_fmod_oy.setRange(lo, hi)

        self.palette_combo.blockSignals(True)
        self.palette_combo.clear()
        for p_idx in range(self._sprite.num_palettes):
            self.palette_combo.addItem(str(p_idx), p_idx)
        self.palette_combo.blockSignals(False)

        self.lbl_info.setText(
            "/%s[%02d] - %s" % (self._current_archive.lstrip("/"), self._current_entry, self._sprite.format_summary())
        )
        self._refresh_item_list()
        self._refresh_palette_swatches()

    def _current_palette_idx(self) -> int:
        return int(self.palette_combo.currentData()) if self.palette_combo.count() > 0 else 0

    def _on_view_mode_changed(self, _: int) -> None:
        self._stop_anim()
        self._refresh_item_list()

    def _on_palette_changed(self, _: int) -> None:
        self._refresh_palette_swatches()
        self._render_current_selection()

    def _on_scale_changed(self, _: int) -> None:
        self.preview.set_scale(int(self.scale_combo.currentData()))

    def _refresh_palette_swatches(self) -> None:
        if self._sprite is None or not self._sprite.palettes:
            self.swatches.set_colors([])
            return
        self.swatches.set_colors(self._sprite.palettes[self._current_palette_idx()])

    def _refresh_item_list(self) -> None:
        self.item_list.blockSignals(True)
        self.item_list.clear()
        mode = self.view_combo.currentText()
        if self._sprite is not None:
            if mode == "Frames":
                for i, cnt in enumerate(self._sprite.frame_fmod_count):
                    self.item_list.addItem("Frame #%03d (%d)" % (i, cnt))
            elif mode == "Animations":
                for i, cnt in enumerate(self._sprite.anim_aframe_count):
                    self.item_list.addItem("Anim #%02d (%df)" % (i, cnt))
            else:
                for i in range(self._sprite.num_modules):
                    self.item_list.addItem("Mod #%03d (%dx%d)" % (i, self._sprite.mod_w[i], self._sprite.mod_h[i]))
        self.item_list.blockSignals(False)
        self._update_action_states()

        if self.item_list.count() > 0:
            self.item_list.setCurrentRow(0)
            self._on_item_selected(0)
        else:
            self.preview.set_image(QtGui.QImage())
            self._refresh_structure_inspector()

    def _on_item_selected(self, _: int) -> None:
        self._anim_step = 0
        self._anim_tick = 0
        self._refresh_structure_inspector()
        self._render_current_selection()

    def _current_rendered_image_and_origin(self) -> Tuple[QtGui.QImage, Optional[Tuple[int, int]]]:
        row = self.item_list.currentRow()
        if self._sprite is None or row < 0:
            return QtGui.QImage(), None
        pal = self._current_palette_idx()
        mode = self.view_combo.currentText()
        if mode == "Frames":
            img, ox, oy = self._sprite.render_frame_with_origin(row, pal)
            return img, (ox, oy)
        if mode == "Animations":
            img, ox, oy = self._sprite.render_anim_frame_with_origin(row, self._anim_step, pal)
            return img, (ox, oy)
        return self._sprite.get_module_image(row, pal), None

    def _render_current_selection(self) -> None:
        img, origin = self._current_rendered_image_and_origin()
        self.preview.set_image(img, origin)

    def _refresh_structure_inspector(self, select_subrow: int = 0) -> None:
        mode = self.view_combo.currentText()
        row = self.item_list.currentRow()
        if mode == "Frames":
            self.struct_stack.setCurrentIndex(0)
            self.fmod_list.blockSignals(True)
            self.fmod_list.clear()
            has_f = self._sprite is not None and 0 <= row < len(self._sprite.frame_fmod_count)
            self.btn_fmod_add.setEnabled(has_f)
            if has_f:
                entries = self._sprite.get_frame_entries(row)
                self.lbl_fmod_header.setText("Frame #%03d Modules (%d):" % (row, len(entries)))
                for i, e in enumerate(entries):
                    k = "Frm" if e["is_subframe"] else "Mod"
                    self.fmod_list.addItem("[%d] %s #%d (%d,%d)" % (i, k, e["target"], e["ox"], e["oy"]))
                if entries:
                    self.fmod_list.setCurrentRow(max(0, min(select_subrow, len(entries) - 1)))
            self.fmod_list.blockSignals(False)
            self._on_fmod_row_selected(self.fmod_list.currentRow())
        elif mode == "Animations":
            self.struct_stack.setCurrentIndex(1)
            self.aframe_list.blockSignals(True)
            self.aframe_list.clear()
            has_a = self._sprite is not None and 0 <= row < len(self._sprite.anim_aframe_count)
            self.btn_af_add.setEnabled(has_a)
            if has_a:
                entries = self._sprite.get_anim_entries(row)
                self.lbl_aframe_header.setText("Anim #%02d Frames (%d):" % (row, len(entries)))
                for i, e in enumerate(entries):
                    self.aframe_list.addItem("[%d] F#%03d d=%d (%d,%d)" % (i, e["frame_id"], e["dur"], e["ox"], e["oy"]))
                if entries:
                    self.aframe_list.setCurrentRow(max(0, min(select_subrow, len(entries) - 1)))
            self.aframe_list.blockSignals(False)
            self._load_aframe_form_for_row(self.aframe_list.currentRow())
        else:
            self.struct_stack.setCurrentIndex(2)
            if self._sprite is None or not (0 <= row < self._sprite.num_modules):
                self.lbl_mod_details.setText("Select a module to view details.")
                return
            mt = self._sprite.mod_type[row]
            t_lbl = {0: "Image", 253: "Marker (253)", 254: "Solid Rect (254)"}.get(mt, str(mt))
            lines = [
                "Module #%03d (%s)" % (row, t_lbl),
                "Size: %d x %d px" % (self._sprite.mod_w[row], self._sprite.mod_h[row]),
            ]
            if mt == 0 and row < len(self._sprite.module_chunks):
                lines.append("Encoded Chunk: %d bytes" % len(self._sprite.module_chunks[row]))
            elif mt == 254:
                lines.append("Color: #%08X" % self._sprite.mod_color[row])
            self.lbl_mod_details.setText("\n".join(lines))

    def _on_fmod_row_selected(self, local_idx: int) -> None:
        frame_idx = self.item_list.currentRow()
        entries = self._sprite.get_frame_entries(frame_idx) if self._sprite and frame_idx >= 0 else []
        ok = 0 <= local_idx < len(entries)
        for w in (self.spin_fmod_target, self.chk_fmod_sub, self.spin_fmod_ox, self.spin_fmod_oy, self.combo_fmod_tr, self.btn_fmod_del, self.btn_fmod_up, self.btn_fmod_dn):
            w.setEnabled(ok)
        if not ok:
            return
        e = entries[local_idx]
        for w in (self.spin_fmod_target, self.chk_fmod_sub, self.spin_fmod_ox, self.spin_fmod_oy, self.combo_fmod_tr):
            w.blockSignals(True)
        self.spin_fmod_target.setValue(int(e["target"]))
        self.chk_fmod_sub.setChecked(bool(e["is_subframe"]))
        self.spin_fmod_ox.setValue(int(e["ox"]))
        self.spin_fmod_oy.setValue(int(e["oy"]))
        self.combo_fmod_tr.setCurrentIndex(max(0, self.combo_fmod_tr.findData(int(e["transform"]))))
        for w in (self.spin_fmod_target, self.chk_fmod_sub, self.spin_fmod_ox, self.spin_fmod_oy, self.combo_fmod_tr):
            w.blockSignals(False)

    def _on_fmod_field_changed(self, *_: object) -> None:
        f_idx, l_idx = self.item_list.currentRow(), self.fmod_list.currentRow()
        if self._sprite is None or f_idx < 0 or l_idx < 0:
            return
        self._sprite.update_frame_entry(
            f_idx, l_idx, self.spin_fmod_target.value(), self.spin_fmod_ox.value(),
            self.spin_fmod_oy.value(), int(self.combo_fmod_tr.currentData()), self.chk_fmod_sub.isChecked(),
        )
        self._render_current_selection()
        self._commit_changes("Updated frame #%d" % f_idx, debounce=True)

    def _on_fmod_add(self) -> None:
        f_idx = self.item_list.currentRow()
        if self._sprite is None or f_idx < 0:
            return
        new_l = self._sprite.add_frame_entry(f_idx, 0, 0, 0, 0, False)
        self._refresh_structure_inspector(select_subrow=new_l)
        self._render_current_selection()
        self._commit_changes("Added fmod to frame #%d" % f_idx)

    def _on_fmod_del(self) -> None:
        f_idx, l_idx = self.item_list.currentRow(), self.fmod_list.currentRow()
        if self._sprite is None or f_idx < 0 or l_idx < 0:
            return
        self._sprite.remove_frame_entry(f_idx, l_idx)
        self._refresh_structure_inspector(select_subrow=max(0, l_idx - 1))
        self._render_current_selection()
        self._commit_changes("Removed fmod from frame #%d" % f_idx)

    def _on_fmod_move(self, delta: int) -> None:
        f_idx, l_idx = self.item_list.currentRow(), self.fmod_list.currentRow()
        if self._sprite is None or f_idx < 0 or l_idx < 0:
            return
        nl = self._sprite.move_frame_entry(f_idx, l_idx, delta)
        if nl != l_idx:
            self._refresh_structure_inspector(select_subrow=nl)
            self._render_current_selection()
            self._commit_changes("Reordered fmod in frame #%d" % f_idx)

    def _load_aframe_form_for_row(self, local_idx: int) -> None:
        a_idx = self.item_list.currentRow()
        entries = self._sprite.get_anim_entries(a_idx) if self._sprite and a_idx >= 0 else []
        ok = 0 <= local_idx < len(entries)
        for w in (self.spin_af_frame, self.spin_af_dur, self.spin_af_ox, self.spin_af_oy, self.combo_af_tr, self.btn_af_del, self.btn_af_up, self.btn_af_dn):
            w.setEnabled(ok)
        if not ok:
            return
        e = entries[local_idx]
        for w in (self.spin_af_frame, self.spin_af_dur, self.spin_af_ox, self.spin_af_oy, self.combo_af_tr):
            w.blockSignals(True)
        self.spin_af_frame.setValue(e["frame_id"])
        self.spin_af_dur.setValue(e["dur"])
        self.spin_af_ox.setValue(e["ox"])
        self.spin_af_oy.setValue(e["oy"])
        self.combo_af_tr.setCurrentIndex(max(0, self.combo_af_tr.findData(e["transform"])))
        for w in (self.spin_af_frame, self.spin_af_dur, self.spin_af_ox, self.spin_af_oy, self.combo_af_tr):
            w.blockSignals(False)

    def _on_aframe_row_selected(self, local_idx: int) -> None:
        self._stop_anim()
        if local_idx >= 0:
            self._anim_step = local_idx
        self._load_aframe_form_for_row(local_idx)
        self._render_current_selection()

    def _on_aframe_field_changed(self, *_: object) -> None:
        a_idx, l_idx = self.item_list.currentRow(), self.aframe_list.currentRow()
        if self._sprite is None or a_idx < 0 or l_idx < 0:
            return
        self._sprite.update_anim_entry(
            a_idx, l_idx, self.spin_af_frame.value(), self.spin_af_dur.value(),
            self.spin_af_ox.value(), self.spin_af_oy.value(), int(self.combo_af_tr.currentData()),
        )
        self._anim_step = l_idx
        self._render_current_selection()
        self._commit_changes("Updated anim #%d" % a_idx, debounce=True)

    def _on_aframe_add(self) -> None:
        a_idx = self.item_list.currentRow()
        if self._sprite is None or a_idx < 0:
            return
        self._stop_anim()
        nl = self._sprite.add_anim_entry(a_idx, 0, 2, 0, 0, 0)
        self._anim_step = nl
        self._refresh_structure_inspector(select_subrow=nl)
        self._render_current_selection()
        self._commit_changes("Added step to anim #%d" % a_idx)

    def _on_aframe_del(self) -> None:
        a_idx, l_idx = self.item_list.currentRow(), self.aframe_list.currentRow()
        if self._sprite is None or a_idx < 0 or l_idx < 0:
            return
        self._stop_anim()
        self._sprite.remove_anim_entry(a_idx, l_idx)
        self._refresh_structure_inspector(select_subrow=max(0, l_idx - 1))
        self._render_current_selection()
        self._commit_changes("Removed step from anim #%d" % a_idx)

    def _on_aframe_move(self, delta: int) -> None:
        a_idx, l_idx = self.item_list.currentRow(), self.aframe_list.currentRow()
        if self._sprite is None or a_idx < 0 or l_idx < 0:
            return
        self._stop_anim()
        nl = self._sprite.move_anim_entry(a_idx, l_idx, delta)
        if nl != l_idx:
            self._anim_step = nl
            self._refresh_structure_inspector(select_subrow=nl)
            self._render_current_selection()
            self._commit_changes("Reordered anim #%d" % a_idx)

    def _stop_anim(self) -> None:
        self._timer.stop()
        self.btn_play.setText("Play")

    def _toggle_anim_playback(self) -> None:
        if self._timer.isActive():
            self._stop_anim()
        else:
            self._timer.start()
            self.btn_play.setText("Stop")

    def _on_anim_tick(self) -> None:
        row = self.item_list.currentRow()
        if self._sprite is None or row < 0 or row >= len(self._sprite.anim_aframe_count):
            self._stop_anim()
            return
        cnt = self._sprite.anim_aframe_count[row]
        if cnt <= 1:
            return
        dur = max(1, self._sprite.aframe_dur[self._sprite.anim_aframe_start[row] + (self._anim_step % cnt)])
        self._anim_tick += 1
        if self._anim_tick >= dur:
            self._anim_tick = 0
            self._anim_step = (self._anim_step + 1) % cnt
            self._render_current_selection()

    def _flush_pending_emit(self) -> None:
        self._debounce_timer.stop()
        if self._pending_emit_reason is None or not self._current_archive or self._current_entry < 0:
            self._pending_emit_reason = None
            return
        reason = self._pending_emit_reason
        self._pending_emit_reason = None
        payload = self._archive_buffers[self._current_archive][self._current_entry]
        self.sprite_modified.emit(self._current_archive, self._current_entry, payload)
        self.status_message.emit("%s (%dB)." % (reason, len(payload)))

    def _commit_changes(self, reason: str, debounce: bool = False) -> None:
        if self._sprite is None or not self._current_archive or self._current_entry < 0:
            return
        blob = self._sprite.to_bytes()
        self._archive_buffers[self._current_archive][self._current_entry] = blob
        if debounce:
            self._pending_emit_reason = reason
            self._debounce_timer.start()
            return
        self._debounce_timer.stop()
        self._pending_emit_reason = None
        self.sprite_modified.emit(self._current_archive, self._current_entry, blob)
        self.status_message.emit("%s (%dB)." % (reason, len(blob)))

    def _on_swatch_clicked(self, color_idx: int) -> None:
        if self._sprite is None:
            return
        pal = self._current_palette_idx()
        argb = self._sprite.palettes[pal][color_idx]
        init = QtGui.QColor((argb >> 16) & 0xFF, (argb >> 8) & 0xFF, argb & 0xFF, (argb >> 24) & 0xFF)
        chosen = QtWidgets.QColorDialog.getColor(init, self, "Edit Color #%d" % color_idx, QtWidgets.QColorDialog.ShowAlphaChannel)
        if not chosen.isValid():
            return
        new_argb = (chosen.alpha() << 24) | (chosen.red() << 16) | (chosen.green() << 8) | chosen.blue()
        self._sprite.set_palette_color(pal, color_idx, new_argb)
        self._refresh_palette_swatches()
        self._render_current_selection()
        self._commit_changes("Updated palette %d color #%d" % (pal, color_idx))

    def action_replace_module_png(self) -> None:
        row = self.item_list.currentRow()
        if self._sprite is None or row < 0 or self.view_combo.currentText() != "Modules":
            return
        in_path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Replace Module #%03d" % row, "", "PNG Images (*.png);;All Files (*)"
        )
        if not in_path:
            return
        try:
            img = QtGui.QImage(in_path)
            if img.isNull():
                raise ValueError("Could not load PNG.")
            self._sprite.replace_module_image(row, img, self._current_palette_idx())
            self._refresh_item_list()
            self.item_list.setCurrentRow(row)
            self._commit_changes("Replaced module #%03d" % row)
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Replace Module Error", str(exc))

    def action_export_current_png(self) -> None:
        img, _ = self._current_rendered_image_and_origin()
        if img.isNull():
            return
        default = "%s_%02d_%s_%03d.png" % (
            self._current_archive.lstrip("/"), self._current_entry,
            self.view_combo.currentText().lower(), self.item_list.currentRow(),
        )
        out_path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export PNG", default, "PNG Images (*.png)")
        if out_path:
            img.save(out_path, "PNG")
            self.status_message.emit("Exported '%s'." % out_path)

    def action_export_sheet(self) -> None:
        if self._sprite is None:
            return
        pal = self._current_palette_idx()
        default = "%s_%02d_pal%d.png" % (self._current_archive.lstrip("/"), self._current_entry, pal)
        out_path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export Contact Sheet", default, "PNG Images (*.png)")
        if out_path:
            build_contact_sheet_image(self._sprite, pal).save(out_path, "PNG")
            self.status_message.emit("Exported '%s'." % out_path)
