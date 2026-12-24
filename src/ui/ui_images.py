import os
from typing import Dict, List, Optional, Tuple

from Qt import QtCore, QtGui, QtWidgets

from src.jar_io import JarSession
from src.ui.ui_archive import describe_archive_entry


PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class ImagePreviewWidget(QtWidgets.QWidget):
    """Checkerboard canvas for previewing PNG or rendered font images."""

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self._image = QtGui.QImage()
        self._scale = 1
        self.setMinimumSize(240, 240)

    def set_image(self, img: QtGui.QImage) -> None:
        self._image = img
        self._update_bounds()
        self.update()

    def set_scale(self, factor: int) -> None:
        self._scale = max(1, min(6, factor))
        self._update_bounds()
        self.update()

    def _update_bounds(self) -> None:
        if self._image.isNull():
            self.setMinimumSize(240, 240)
            self.resize(240, 240)
            return
        w = max(240, self._image.width() * self._scale + 24)
        h = max(240, self._image.height() * self._scale + 24)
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
            painter.drawText(self.rect(), QtCore.Qt.AlignCenter, "Select a PNG image to preview")
            return

        dw = self._image.width() * self._scale
        dh = self._image.height() * self._scale
        ox = (self.width() - dw) // 2
        oy = (self.height() - dh) // 2

        painter.drawPixmap(ox, oy, dw, dh, QtGui.QPixmap.fromImage(self._image))
        painter.setPen(QtGui.QPen(QtGui.QColor("#5C677A"), 1, QtCore.Qt.DashLine))
        painter.drawRect(ox, oy, dw, dh)


class RootImagesTab(QtWidgets.QWidget):
    """Viewer/replacer for both standalone JAR PNGs and BB3U container-packed PNGs (/5, /6, /7, /8)."""

    image_modified = QtCore.Signal(str, int)  # (source_name, entry_idx or -1 for root file)
    status_message = QtCore.Signal(str)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self._jar_session: Optional[JarSession] = None
        self._archive_buffers: Dict[str, List[bytes]] = {}
        # Each item: (kind: "jar"|"arc", name: str, entry_idx: int, role: str)
        self._items: List[Tuple[str, str, int, str]] = []
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(4)
        bar.addWidget(QtWidgets.QLabel("Filter:"))
        self.filter_edit = QtWidgets.QLineEdit()
        self.filter_edit.setPlaceholderText("Filter by name or role...")
        self.filter_edit.textChanged.connect(self._filter_table)
        bar.addWidget(self.filter_edit, 1)

        bar.addWidget(QtWidgets.QLabel("Scale:"))
        self.scale_combo = QtWidgets.QComboBox()
        for f in (1, 2, 3, 4):
            self.scale_combo.addItem("%dx" % f, f)
        self.scale_combo.currentIndexChanged.connect(self._on_scale_changed)
        bar.addWidget(self.scale_combo)

        btn_replace = QtWidgets.QPushButton("Replace PNG...")
        btn_replace.clicked.connect(self.action_replace_png)
        bar.addWidget(btn_replace)

        btn_export = QtWidgets.QPushButton("Export PNG...")
        btn_export.clicked.connect(self.action_export_png)
        bar.addWidget(btn_export)

        btn_export_all = QtWidgets.QPushButton("Export All...")
        btn_export_all.clicked.connect(self.action_export_all)
        bar.addWidget(btn_export_all)
        layout.addLayout(bar)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)

        self.table = QtWidgets.QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Source", "Role", "Size (px)", "Bytes"])
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeToContents)
        self.table.currentCellChanged.connect(self._on_row_changed)
        splitter.addWidget(self.table)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(False)
        scroll.setAlignment(QtCore.Qt.AlignCenter)
        self.preview = ImagePreviewWidget()
        scroll.setWidget(self.preview)
        splitter.addWidget(scroll)

        splitter.setSizes([370, 410])
        layout.addWidget(splitter, 1)

    def load_data(self, session: Optional[JarSession], buffers: Dict[str, List[bytes]]) -> None:
        self._jar_session = session
        self._archive_buffers = buffers
        self._items.clear()

        if session is not None:
            for name in session.list_files():
                raw = session.read_file(name)
                if raw.startswith(PNG_SIGNATURE):
                    role = "MIDlet App Icon" if "icon" in name.lower() else "Standalone JAR PNG"
                    self._items.append(("jar", name, -1, role))

        for arch_name, entries in buffers.items():
            for idx, blob in enumerate(entries):
                if blob.startswith(PNG_SIGNATURE):
                    role = describe_archive_entry(arch_name, idx, blob, ".png")
                    self._items.append(("arc", arch_name, idx, role))

        self._populate_table()

    def _read_item_bytes(self, row: int) -> bytes:
        kind, name, idx, _ = self._items[row]
        if kind == "jar" and self._jar_session is not None:
            return self._jar_session.read_file(name)
        if kind == "arc":
            return self._archive_buffers[name][idx]
        return b""

    def _populate_table(self) -> None:
        self.table.blockSignals(True)
        self.table.setRowCount(len(self._items))
        for row, (kind, name, idx, role) in enumerate(self._items):
            raw = self._read_item_bytes(row)
            img = QtGui.QImage.fromData(raw, "PNG")
            dims = "%dx%d" % (img.width(), img.height()) if not img.isNull() else "?"
            src_lbl = name if kind == "jar" else "/%s[%02d]" % (name.lstrip("/"), idx)
            self.table.setItem(row, 0, QtWidgets.QTableWidgetItem(src_lbl))
            self.table.setItem(row, 1, QtWidgets.QTableWidgetItem(role))
            self.table.setItem(row, 2, QtWidgets.QTableWidgetItem(dims))
            self.table.setItem(row, 3, QtWidgets.QTableWidgetItem(str(len(raw))))
        self.table.blockSignals(False)
        self._filter_table(self.filter_edit.text())

        if self.table.rowCount() > 0:
            self.table.selectRow(0)
            self._show_row_preview(0)
        else:
            self.preview.set_image(QtGui.QImage())

    def _filter_table(self, query: str) -> None:
        needle = query.strip().lower()
        for row in range(self.table.rowCount()):
            if not needle:
                self.table.setRowHidden(row, False)
                continue
            s0 = self.table.item(row, 0).text().lower()
            s1 = self.table.item(row, 1).text().lower()
            self.table.setRowHidden(row, (needle not in s0) and (needle not in s1))

    def _on_scale_changed(self, _: int) -> None:
        self.preview.set_scale(int(self.scale_combo.currentData()))

    def _on_row_changed(self, current_row: int, _: int, __: int, ___: int) -> None:
        self._show_row_preview(current_row)

    def _show_row_preview(self, row: int) -> None:
        if not (0 <= row < len(self._items)):
            self.preview.set_image(QtGui.QImage())
            return
        self.preview.set_image(QtGui.QImage.fromData(self._read_item_bytes(row), "PNG"))

    def action_replace_png(self) -> None:
        row = self.table.currentRow()
        if not (0 <= row < len(self._items)):
            QtWidgets.QMessageBox.information(self, "Select Image", "Select a PNG row first.")
            return

        kind, name, idx, _ = self._items[row]
        src_lbl = name if kind == "jar" else "/%s[%02d]" % (name.lstrip("/"), idx)
        in_path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Replace '%s' with PNG" % src_lbl, "", "PNG Images (*.png);;All Files (*)"
        )
        if not in_path:
            return
        try:
            with open(in_path, "rb") as f:
                new_bytes = f.read()
            if not new_bytes.startswith(PNG_SIGNATURE):
                raise ValueError("Selected file is not a valid PNG image.")
            new_img = QtGui.QImage.fromData(new_bytes, "PNG")
            if new_img.isNull():
                raise ValueError("Could not decode PNG image.")

            if kind == "jar" and self._jar_session is not None:
                self._jar_session.write_file(name, new_bytes)
            else:
                self._archive_buffers[name][idx] = new_bytes

            self.table.item(row, 2).setText("%dx%d" % (new_img.width(), new_img.height()))
            self.table.item(row, 3).setText(str(len(new_bytes)))
            self.preview.set_image(new_img)
            self.image_modified.emit(name, idx)
            self.status_message.emit(
                "Replaced '%s' (%dx%d, %d bytes)." % (src_lbl, new_img.width(), new_img.height(), len(new_bytes))
            )
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Replace PNG Error", str(exc))

    def action_export_png(self) -> None:
        row = self.table.currentRow()
        if not (0 <= row < len(self._items)):
            return
        kind, name, idx, _ = self._items[row]
        default_name = (
            os.path.basename(name)
            if kind == "jar"
            else "%s_%02d.png" % (name.lstrip("/"), idx)
        )
        if not default_name.lower().endswith(".png"):
            default_name += ".png"
        out_path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export PNG", default_name, "PNG Images (*.png)")
        if not out_path:
            return
        with open(out_path, "wb") as f:
            f.write(self._read_item_bytes(row))
        self.status_message.emit("Exported '%s'." % out_path)

    def action_export_all(self) -> None:
        if not self._items:
            QtWidgets.QMessageBox.information(self, "No Images", "Open a JAR file first.")
            return
        out_dir = QtWidgets.QFileDialog.getExistingDirectory(self, "Export All PNGs To Folder")
        if not out_dir:
            return
        for row, (kind, name, idx, _) in enumerate(self._items):
            fname = name.lstrip("/") if kind == "jar" else "%s_%02d.png" % (name.lstrip("/"), idx)
            if not fname.lower().endswith(".png"):
                fname += ".png"
            target = os.path.join(out_dir, fname)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "wb") as f:
                f.write(self._read_item_bytes(row))
        self.status_message.emit("Exported %d PNGs to '%s'." % (len(self._items), out_dir))
