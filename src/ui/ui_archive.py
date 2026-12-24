from typing import Dict, List, Optional

from Qt import QtCore, QtWidgets

from parser import detect_extension
from src.level_codec import (
    CAMPAIGN_END_INDEX,
    CAMPAIGN_START_INDEX,
    EXTRA_MODE_INDICES,
    TILESET_MAP_INDEX,
)


ARC2_LABELS: Dict[int, str] = {
    0: "Font BSprite (Primary a[2])",
    1: "Font BSprite (Secondary a[3])",
    2: "Unicode Glyph Hash Table (f.a)",
}

ARC3_LABELS: Dict[int, str] = {
    0: "Audio Track #00",
    1: "BGM: Title / Menu / Shop",
    2: "BGM: World Map",
    3: "BGM: Stage Theme A",
    4: "BGM: Stage Theme B",
    5: "BGM: Stage Theme C",
    6: "BGM: Boss Theme",
    7: "SFX: Stage Clear",
    8: "SFX: Game Over",
    9: "SFX: Menu Toggle",
    10: "SFX: Score Tally Loop",
}

ARC11_LABELS: Dict[int, str] = {
    0: "Paddle / Core Sprite (a[48])",
    1: "Explosion / FX (a[54])",
    3: "Brick Tileset (Main a[56])",
    4: "Curved Bricks (a[57])",
    5: "Falling / Crushing Block (a[61])",
    6: "Break FX (a[63])",
    7: "Debris Particles (a[64])",
    8: "HUD Frame (a[65])",
    10: "Life Icon (a[67])",
    16: "Mystery Brick Overlay (a[78])",
    17: "Switch Bricks (a[79])",
    23: "Board Border Frame (a[96])",
    24: "Laser Shot (a[98])",
    25: "Laser Glow (a[99])",
    26: "Power-Up Capsules (a[16])",
    27: "Power-Up HUD Icons (a[17])",
    29: "Star Collectible (a[19])",
    34: "Shop & UI Icons (a[9])",
    35: "Boss Sprite (a[100])",
}

ARC13_LABELS: Dict[int, str] = {
    0: "Menu Sprite (a[13])",
    1: "Dialog Borders (b[1])",
    2: "Menu Buttons (b[2])",
    3: "Menu Graphic (a[11])",
    4: "Touch Arrows & Buttons (a[102])",
    5: "World Map Thumbnails (a[46])",
    6: "World Map Frame (a[47])",
}


def describe_archive_entry(archive_name: str, idx: int, blob: bytes, ext: str) -> str:
    if not blob:
        return "Empty slot"

    logical = archive_name.lstrip("/").lower()

    if logical == "2":
        return ARC2_LABELS.get(idx, "Font Data #%02d" % idx)
    if logical == "3":
        return ARC3_LABELS.get(idx, "Audio Track #%02d (%s)" % (idx, ext))
    if logical == "4":
        return "Gameloft Logo BSprite" if idx == 0 else "Logo Entry #%02d" % idx
    if logical == "5":
        return "Title / Splash PNG" if idx == 0 else "Splash Entry #%02d" % idx
    if logical == "6":
        return "Main Menu Background PNG" if idx == 0 else "Menu BG #%02d" % idx
    if logical == "7":
        return "World %d Background PNG" % (idx + 1)
    if logical == "8":
        return "Character Portrait #%d PNG" % idx
    if logical == "9":
        if idx == 0:
            return "Trig Table (Atan)"
        if idx == 1:
            return "Trig Table (Cos/Sin)"
    if logical == "10":
        if idx < 20:
            return "Trophy / Gift Sprite #%02d" % idx
        return "Shop Icon Sprite #%02d" % idx
    if logical == "11":
        return ARC11_LABELS.get(idx, "In-Game BSprite #%02d" % idx)
    if logical == "13":
        return ARC13_LABELS.get(idx, "Menu BSprite #%02d" % idx)
    if logical == "14":
        if idx == 0:
            return "Brick Attributes (tile -> mat/var)"
        if idx == 1:
            return "Global Rules (Bricks, Worlds, Shop)"
        if CAMPAIGN_START_INDEX <= idx < CAMPAIGN_END_INDEX:
            lvl = idx - CAMPAIGN_START_INDEX
            if lvl == 35:
                return "Boss Level L35 (W5-Boss)"
            return "Campaign L%02d (W%d-S%d)" % (lvl, (lvl // 7) + 1, (lvl % 7) + 1)
        if idx == TILESET_MAP_INDEX:
            return "Tileset Layout Map (/11[3])"
        if idx in EXTRA_MODE_INDICES:
            return EXTRA_MODE_INDICES[idx]
        return "Level Data #%02d" % idx
    if len(logical) == 2 and logical.isalpha():
        return "Language String Bank #%02d" % idx

    return "Entry #%02d" % idx


class ArchiveManagerTab(QtWidgets.QWidget):
    """Inspect, filter, export, and replace entries inside BB3U multipart container archives."""

    modified = QtCore.Signal()
    archive_entry_replaced = QtCore.Signal(str, int)
    status_message = QtCore.Signal(str)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.archive_buffers: Dict[str, List[bytes]] = {}
        self.archive_meta: Dict[str, Dict[str, List[int]]] = {}
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(4)
        bar.addWidget(QtWidgets.QLabel("Archive:"))

        self.archive_combo = QtWidgets.QComboBox()
        self.archive_combo.setMinimumWidth(110)
        self.archive_combo.currentIndexChanged.connect(self._on_archive_changed)
        bar.addWidget(self.archive_combo)

        bar.addWidget(QtWidgets.QLabel("Filter:"))
        self.filter_edit = QtWidgets.QLineEdit()
        self.filter_edit.setPlaceholderText("Search track, role, index, or type...")
        self.filter_edit.textChanged.connect(self._filter_table)
        bar.addWidget(self.filter_edit, 1)

        btn_replace = QtWidgets.QPushButton("Replace Entry...")
        btn_replace.clicked.connect(self.action_replace_entry)
        bar.addWidget(btn_replace)

        btn_export = QtWidgets.QPushButton("Export Entry...")
        btn_export.clicked.connect(self.action_export_entry)
        bar.addWidget(btn_export)
        layout.addLayout(bar)

        self.table = QtWidgets.QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Index", "Description / Role", "Type", "Size (Bytes)", "Status"])
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(4, QtWidgets.QHeaderView.ResizeToContents)
        layout.addWidget(self.table)

    def current_archive_name(self) -> str:
        data = self.archive_combo.currentData()
        return str(data) if data is not None else ""

    def load_archives(
        self,
        buffers: Dict[str, List[bytes]],
        meta: Optional[Dict[str, Dict[str, List[int]]]] = None,
    ) -> None:
        self.archive_buffers = buffers
        self.archive_meta = meta or {}
        self.archive_combo.blockSignals(True)
        self.archive_combo.clear()
        for name in buffers.keys():
            parts = len(self.archive_meta.get(name, {}).get("part_starts", [0]))
            label = "/%s (%dp)" % (name.lstrip("/"), parts) if parts > 1 else "/%s" % name.lstrip("/")
            self.archive_combo.addItem(label, name)
        self.archive_combo.blockSignals(False)

        if self.archive_combo.count() > 0:
            self._populate_table(self.current_archive_name())
        else:
            self.table.setRowCount(0)

    def _on_archive_changed(self, _: int) -> None:
        self._populate_table(self.current_archive_name())

    def _populate_table(self, archive_name: str) -> None:
        payloads = self.archive_buffers.get(archive_name, [])
        self.table.setRowCount(len(payloads))
        for idx, blob in enumerate(payloads):
            size = len(blob)
            ext = ".empty" if size == 0 else detect_extension(blob)
            desc = describe_archive_entry(archive_name, idx, blob, ext)
            status = "Empty" if size == 0 else "Active"

            self.table.setItem(idx, 0, QtWidgets.QTableWidgetItem("%02d" % idx))
            self.table.setItem(idx, 1, QtWidgets.QTableWidgetItem(desc))
            self.table.setItem(idx, 2, QtWidgets.QTableWidgetItem(ext))
            self.table.setItem(idx, 3, QtWidgets.QTableWidgetItem(str(size)))
            self.table.setItem(idx, 4, QtWidgets.QTableWidgetItem(status))

        self._filter_table(self.filter_edit.text())

    def _filter_table(self, query: str) -> None:
        needle = query.strip().lower()
        for row in range(self.table.rowCount()):
            if not needle:
                self.table.setRowHidden(row, False)
                continue
            matched = any(
                self.table.item(row, col) is not None and needle in self.table.item(row, col).text().lower()
                for col in (0, 1, 2)
            )
            self.table.setRowHidden(row, not matched)

    def action_replace_entry(self) -> None:
        archive_name = self.current_archive_name()
        row = self.table.currentRow()
        if not archive_name or row < 0:
            QtWidgets.QMessageBox.information(self, "Select Entry", "Select an archive and entry row first.")
            return

        in_path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Replace /%s[%02d]" % (archive_name.lstrip("/"), row), "", "All Files (*)"
        )
        if not in_path:
            return
        try:
            with open(in_path, "rb") as f:
                new_data = f.read()
            self.archive_buffers[archive_name][row] = new_data
            self._populate_table(archive_name)
            self.modified.emit()
            self.archive_entry_replaced.emit(archive_name, row)
            self.status_message.emit(
                "Replaced '/%s[%02d]' (%d bytes)." % (archive_name.lstrip("/"), row, len(new_data))
            )
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Replace Entry Error", str(exc))

    def action_export_entry(self) -> None:
        archive_name = self.current_archive_name()
        row = self.table.currentRow()
        if not archive_name or row < 0:
            return
        blob = self.archive_buffers[archive_name][row]
        ext = ".empty" if not blob else detect_extension(blob)
        default_name = "%s_entry_%02d%s" % (archive_name.lstrip("/"), row, ext)
        out_path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export Entry", default_name, "All Files (*)")
        if not out_path:
            return
        with open(out_path, "wb") as f:
            f.write(blob)
        self.status_message.emit("Exported '%s' (%d bytes)." % (default_name, len(blob)))
