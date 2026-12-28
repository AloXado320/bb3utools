import os
import traceback
from typing import Dict, List, Optional

from Qt import QtGui, QtWidgets

from parser import discover_jar_archives
from src.jar_io import JarSession
from src.level_codec import LevelArchiveModel, decode_levels_entries
from src.sprite_loader import BrickTilesetResolver, detect_tile_px
from src.string_codec import discover_string_banks, encode_string_bank
from src.ui.ui_archive import ArchiveManagerTab
from src.ui.ui_font import FontGlyphMapDialog
from src.ui.ui_images import RootImagesTab
from src.ui.ui_level import LevelEditorTab
from src.ui.ui_rules import RulesEditorTab
from src.ui.ui_sprites import SpriteEditorTab
from src.ui.ui_strings import StringEditorTab
from src.ui.ui_subgrid import MovingSubgridTab
from src.ui.ui_tileset import TilesetBlockEditorTab

QAction = getattr(QtGui, "QAction", None) or QtWidgets.QAction


class MainWindow(QtWidgets.QMainWindow):
    """Block Breaker 3 Unlimited Modding Studio (bb3utools)."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Block Breaker 3 Unlimited - Modding Studio (bb3utools)")
        self.setMinimumSize(800, 600)
        self.resize(900, 640)
        self.setAcceptDrops(True)

        self.jar_session: Optional[JarSession] = None
        self.archive_meta: Dict[str, Dict[str, List[int]]] = {}
        self.level_model: Optional[LevelArchiveModel] = None
        self.tileset_resolver: Optional[BrickTilesetResolver] = None
        self.font_dialog: Optional[FontGlyphMapDialog] = None
        self.dirty = False

        self._build_menu()
        self._build_ui()

    def _build_menu(self) -> None:
        menu_bar = self.menuBar()
        file_menu = menu_bar.addMenu("&File")

        open_act = QAction("&Open JAR...", self)
        open_act.setShortcut("Ctrl+O")
        open_act.triggered.connect(self.action_open_jar)
        file_menu.addAction(open_act)

        save_act = QAction("&Save JAR As...", self)
        save_act.setShortcut("Ctrl+S")
        save_act.triggered.connect(self.action_save_jar)
        file_menu.addAction(save_act)

        file_menu.addSeparator()
        exit_act = QAction("E&xit", self)
        exit_act.triggered.connect(self.close)
        file_menu.addAction(exit_act)

        edit_menu = menu_bar.addMenu("&Edit")
        self.undo_act = QAction("&Undo", self)
        self.undo_act.setShortcut("Ctrl+Z")
        self.undo_act.setEnabled(False)
        self.undo_act.triggered.connect(self.action_undo)
        edit_menu.addAction(self.undo_act)

        self.redo_act = QAction("&Redo", self)
        self.redo_act.setShortcut("Ctrl+Y")
        self.redo_act.setEnabled(False)
        self.redo_act.triggered.connect(self.action_redo)
        edit_menu.addAction(self.redo_act)

        tools_menu = menu_bar.addMenu("&Tools")
        font_act = QAction("&Font Glyph Map (/2[2])...", self)
        font_act.setShortcut("Ctrl+G")
        font_act.triggered.connect(self.action_open_font_map)
        tools_menu.addAction(font_act)

    def action_open_font_map(self) -> None:
        if self.font_dialog is None:
            self.font_dialog = FontGlyphMapDialog(self)
            self.font_dialog.glyph_map_modified.connect(self._on_glyph_map_modified)
            self.font_dialog.open_sprite_requested.connect(self._on_open_sprite_requested)
            self.font_dialog.status_message.connect(self.statusBar().showMessage)
        self.font_dialog.load_archives(self.archive_tab.archive_buffers)
        self.font_dialog.show()
        self.font_dialog.raise_()
        self.font_dialog.activateWindow()

    def _on_glyph_map_modified(self, archive_name: str, _: int, __: bytes) -> None:
        self.dirty = True
        self.string_tab.load_font_archives(self.archive_tab.archive_buffers)

    def _update_undo_redo(self, *_: object) -> None:
        cur = self.tabs.currentWidget()
        if cur is self.level_tab:
            self.undo_act.setEnabled(self.level_tab.can_undo())
            self.redo_act.setEnabled(self.level_tab.can_redo())
        elif cur is self.subgrid_tab:
            self.undo_act.setEnabled(self.subgrid_tab.can_undo())
            self.redo_act.setEnabled(self.subgrid_tab.can_redo())
        else:
            self.undo_act.setEnabled(False)
            self.redo_act.setEnabled(False)

    def action_undo(self) -> None:
        cur = self.tabs.currentWidget()
        if cur in (self.level_tab, self.subgrid_tab):
            cur.undo()

    def action_redo(self) -> None:
        cur = self.tabs.currentWidget()
        if cur in (self.level_tab, self.subgrid_tab):
            cur.redo()

    def _build_ui(self) -> None:
        self.tabs = QtWidgets.QTabWidget()
        self.tabs.currentChanged.connect(self._update_undo_redo)
        self.setCentralWidget(self.tabs)

        self.level_tab = LevelEditorTab()
        self.level_tab.modified.connect(self._on_level_modified)
        self.level_tab.history_changed.connect(self._update_undo_redo)
        self.level_tab.status_message.connect(self.statusBar().showMessage)
        self.tabs.addTab(self.level_tab, "Levels")

        self.subgrid_tab = MovingSubgridTab()
        self.subgrid_tab.subgrid_modified.connect(self._on_subgrid_modified)
        self.subgrid_tab.history_changed.connect(self._update_undo_redo)
        self.subgrid_tab.status_message.connect(self.statusBar().showMessage)
        self.tabs.addTab(self.subgrid_tab, "Sub-Grids")

        self.blocks_tab = TilesetBlockEditorTab()
        self.blocks_tab.tileset_modified.connect(self._on_tileset_modified)
        self.blocks_tab.open_sprite_requested.connect(self._on_open_sprite_requested)
        self.blocks_tab.status_message.connect(self.statusBar().showMessage)
        self.tabs.addTab(self.blocks_tab, "Blocks")

        self.rules_tab = RulesEditorTab()
        self.rules_tab.rules_modified.connect(self._on_rules_modified)
        self.rules_tab.status_message.connect(self.statusBar().showMessage)
        self.tabs.addTab(self.rules_tab, "Rules")

        self.sprite_tab = SpriteEditorTab()
        self.sprite_tab.sprite_modified.connect(self._on_sprite_modified)
        self.sprite_tab.status_message.connect(self.statusBar().showMessage)
        self.tabs.addTab(self.sprite_tab, "Sprites")

        self.images_tab = RootImagesTab()
        self.images_tab.image_modified.connect(self._on_image_modified)
        self.images_tab.status_message.connect(self.statusBar().showMessage)
        self.tabs.addTab(self.images_tab, "Images")

        self.string_tab = StringEditorTab()
        self.string_tab.modified.connect(self._mark_dirty)
        self.string_tab.status_message.connect(self.statusBar().showMessage)
        self.tabs.addTab(self.string_tab, "Strings")

        self.archive_tab = ArchiveManagerTab()
        self.archive_tab.modified.connect(self._mark_dirty)
        self.archive_tab.archive_entry_replaced.connect(self._on_archive_entry_replaced)
        self.archive_tab.status_message.connect(self.statusBar().showMessage)
        self.tabs.addTab(self.archive_tab, "Archives")

        self.statusBar().showMessage("Ready. Use File -> Open JAR... or drag & drop a BB3U .jar file.")

    def _extract_dropped_jar(self, mime_data) -> Optional[str]:
        if mime_data is None or not mime_data.hasUrls():
            return None
        for url in mime_data.urls():
            if url.isLocalFile():
                p = url.toLocalFile()
                if p.lower().endswith(".jar") and os.path.isfile(p):
                    return p
        return None

    def dragEnterEvent(self, event) -> None:
        if self._extract_dropped_jar(event.mimeData()) is not None:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:
        p = self._extract_dropped_jar(event.mimeData())
        if p is not None:
            event.acceptProposedAction()
            self.load_jar_path(p)

    def _mark_dirty(self) -> None:
        self.dirty = True

    def _on_level_modified(self) -> None:
        self.dirty = True
        self.subgrid_tab.refresh_usage()

    def _on_subgrid_modified(self) -> None:
        self.dirty = True
        self.level_tab.refresh_moving_overlays()

    def _level_archive_key(self) -> Optional[str]:
        return (
            self._find_archive_key("23")
            or self._find_archive_key("22")
            or self._find_archive_key("21")
            or self._find_archive_key("19")
            or self._find_archive_key("16")
            or self._find_archive_key("14")
        )

    def _sprite_archive_key(self) -> str:
        is_full = bool(self.level_model and getattr(self.level_model, "is_full", False))
        return "9" if is_full else "11"

    def _detect_tile_px_for_buffers(self, buffers: Dict[str, List[bytes]], is_full: bool) -> int:
        sp_key = "9" if is_full else "11"
        ts_idx = 10 if is_full else 3
        for k, entries in buffers.items():
            if k.lstrip("/").lower() == sp_key and len(entries) > ts_idx and entries[ts_idx]:
                return detect_tile_px(entries[ts_idx], default_px=20 if is_full else 10)
        return 20 if is_full else 10

    def _rebuild_tileset_resolver(self) -> None:
        self.tileset_resolver = None
        if self.level_model is None:
            return
        is_full = getattr(self.level_model, "is_full", False)
        sp_arc = self._find_archive_entries("9" if is_full else "11")
        if sp_arc:
            self.tileset_resolver = BrickTilesetResolver(
                arc11_entries=sp_arc,
                brick_attributes=self.level_model.brick_attributes,
                brick_properties=self.level_model.brick_properties,
                tileset_map=self.level_model.tileset_map,
                tile_px=self.level_model.tile_px,
                profile="full" if is_full else "lite",
            )

    def _find_archive_key(self, logical: str) -> Optional[str]:
        low = logical.lstrip("/").lower()
        for k in self.archive_tab.archive_buffers.keys():
            if k.lstrip("/").lower() == low:
                return k
        return None

    def _find_archive_entries(self, logical: str) -> Optional[List[bytes]]:
        k = self._find_archive_key(logical)
        return self.archive_tab.archive_buffers.get(k) if k is not None else None

    def _on_rules_modified(self) -> None:
        self.dirty = True
        self._rebuild_tileset_resolver()
        self.level_tab.load_data(self.archive_tab.archive_buffers, self.level_model, self.tileset_resolver)
        self.subgrid_tab.load_data(self.level_model, self.tileset_resolver)
        self.blocks_tab.load_data(self.level_model, self.tileset_resolver, self._find_archive_entries(self._sprite_archive_key()))

    def _on_tileset_modified(self) -> None:
        self.dirty = True
        self._rebuild_tileset_resolver()
        self.level_tab.load_data(self.archive_tab.archive_buffers, self.level_model, self.tileset_resolver)
        self.subgrid_tab.load_data(self.level_model, self.tileset_resolver)
        self.blocks_tab.load_data(self.level_model, self.tileset_resolver, self._find_archive_entries(self._sprite_archive_key()))
        self.rules_tab.load_model(self.level_model)
        self.sprite_tab.load_archives(self.archive_tab.archive_buffers)

    def _on_open_sprite_requested(self, archive_name: str, entry_idx: int, view_mode: str, item_idx: int) -> None:
        if self.sprite_tab.select_entry(archive_name, entry_idx, view_mode, item_idx):
            self.tabs.setCurrentWidget(self.sprite_tab)
            self.statusBar().showMessage("Opened /%s[%02d] in Sprites." % (archive_name, entry_idx))

    def _on_sprite_modified(self, archive_name: str, _: int, __: bytes) -> None:
        self.dirty = True
        if self.archive_tab.current_archive_name() == archive_name:
            self.archive_tab._populate_table(archive_name)
        low = archive_name.lstrip("/").lower()
        sp_key = self._sprite_archive_key()
        if low == sp_key:
            self._rebuild_tileset_resolver()
            self.level_tab.load_data(self.archive_tab.archive_buffers, self.level_model, self.tileset_resolver)
            self.subgrid_tab.load_data(self.level_model, self.tileset_resolver)
            self.blocks_tab.load_data(self.level_model, self.tileset_resolver, self._find_archive_entries(sp_key))
        elif low == "2":
            self.string_tab.load_font_archives(self.archive_tab.archive_buffers)

    def _on_image_modified(self, source_name: str, entry_idx: int) -> None:
        self.dirty = True
        if entry_idx >= 0 and self.archive_tab.current_archive_name() == source_name:
            self.archive_tab._populate_table(source_name)
        if source_name.lstrip("/").lower() == "7":
            self.level_tab.refresh_backgrounds()

    def _on_archive_entry_replaced(self, archive_name: str, _: int) -> None:
        low = archive_name.lstrip("/").lower()
        buffers = self.archive_tab.archive_buffers
        lvl_key = self._level_archive_key()
        if lvl_key is not None and low == lvl_key.lstrip("/").lower():
            is_full = len(buffers[archive_name]) >= 83
            meta = self.archive_meta.get(archive_name, {})
            detected_px = self._detect_tile_px_for_buffers(buffers, is_full)
            self.level_model = decode_levels_entries(
                buffers[archive_name],
                tile_px=detected_px,
                part_starts=meta.get("part_starts"),
                prefixes=meta.get("prefixes"),
            )
            self._rebuild_tileset_resolver()
            self.rules_tab.load_model(self.level_model)
            self.level_tab.load_data(buffers, self.level_model, self.tileset_resolver, jar_session=self.jar_session)
            self.blocks_tab.load_data(self.level_model, self.tileset_resolver, self._find_archive_entries(self._sprite_archive_key()))
        elif low in ("2", "4", "8", "9", "10", "11", "12", "13", "15", "18", "21", "22"):
            self.sprite_tab.load_archives(buffers)
            if low == self._sprite_archive_key():
                self._rebuild_tileset_resolver()
                self.level_tab.load_data(buffers, self.level_model, self.tileset_resolver)
                self.blocks_tab.load_data(self.level_model, self.tileset_resolver, self._find_archive_entries(self._sprite_archive_key()))
            elif low == "2":
                self.string_tab.load_font_archives(buffers)
        elif low in ("5", "6", "7", "8"):
            self.images_tab.load_data(self.jar_session, buffers)
        elif len(low) == 2 and low.isalpha():
            self.string_tab.load_model(discover_string_banks(buffers))

    def action_open_jar(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Open Block Breaker 3 Unlimited JAR", "", "JAR Archives (*.jar);;All Files (*)"
        )
        if path:
            self.load_jar_path(path)

    def load_jar_path(self, path: str) -> None:
        if not path or not os.path.isfile(path):
            return
        stage = "Opening JAR"
        try:
            session = JarSession(path)
            if session.is_bbd2_engine_jar():
                msg = (
                    "This JAR uses the legacy Block Breaker Deluxe 2 (BBD2) engine format "
                    "(/l, /si, /s flat archives).\n\n"
                    "Please open this file in bbd2tools instead."
                )
                self.statusBar().showMessage("Legacy BBD2-engine JAR detected. Open it in bbd2tools.")
                QtWidgets.QMessageBox.information(self, "Open in bbd2tools", msg)
                return
            self.jar_session = session
            self.archive_meta.clear()

            buffers: Dict[str, List[bytes]] = {}
            for logical in discover_jar_archives(path):
                stage = "Reading archive %s" % logical
                actual, payloads, part_starts, prefixes = session.read_multipart_archive(logical)
                buffers[actual] = payloads
                self.archive_meta[actual] = {"part_starts": part_starts, "prefixes": prefixes}

            stage = "Loading Archives / Sprites / Images / Strings"
            self.archive_tab.load_archives(buffers, self.archive_meta)
            self.sprite_tab.load_archives(buffers)
            self.images_tab.load_data(session, buffers)
            self.string_tab.load_font_archives(buffers)
            self.string_tab.load_model(discover_string_banks(buffers))

            lvl_key = self._level_archive_key()
            if lvl_key is not None:
                is_full = len(buffers[lvl_key]) >= 83
                stage = "Decoding levels archive /%s" % lvl_key.lstrip("/")
                meta = self.archive_meta[lvl_key]
                detected_px = self._detect_tile_px_for_buffers(buffers, is_full)
                self.level_model = decode_levels_entries(
                    buffers[lvl_key],
                    tile_px=detected_px,
                    part_starts=meta["part_starts"],
                    prefixes=meta["prefixes"],
                )
                self._rebuild_tileset_resolver()
            else:
                self.level_model = None
                self.tileset_resolver = None

            self.level_tab.load_data(buffers, self.level_model, self.tileset_resolver, jar_session=session)
            self.subgrid_tab.load_data(self.level_model, self.tileset_resolver)
            self.blocks_tab.load_data(self.level_model, self.tileset_resolver, self._find_archive_entries(self._sprite_archive_key()))
            self.rules_tab.load_model(self.level_model)
            self.dirty = False
            self.setWindowTitle("bb3utools - %s" % os.path.basename(path))
            self.statusBar().showMessage("Loaded '%s' (%d archives)." % (path, len(buffers)))
        except Exception as exc:
            tb = traceback.format_exc()
            print(tb)
            box = QtWidgets.QMessageBox(self)
            box.setIcon(QtWidgets.QMessageBox.Critical)
            box.setWindowTitle("Open JAR Error")
            box.setText("Failed during: %s\n\n%s" % (stage, exc))
            box.setDetailedText(tb)
            box.exec_() if hasattr(box, "exec_") else box.exec()

    def action_save_jar(self) -> None:
        if self.jar_session is None:
            QtWidgets.QMessageBox.information(self, "No JAR Loaded", "Please open a .jar file first.")
            return
        out_path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save Modified JAR", self.jar_session.jar_path, "JAR Archives (*.jar)"
        )
        if not out_path:
            return
        try:
            # Flush edited string banks back into archive_buffers
            if self.string_tab.string_model is not None:
                for bank in self.string_tab.string_model.banks:
                    if bank.archive_name in self.archive_tab.archive_buffers:
                        self.archive_tab.archive_buffers[bank.archive_name][bank.entry_index] = encode_string_bank(bank)

            # Flush edited /14 model back into archive_buffers
            lvl_key = self._level_archive_key()
            if self.level_model is not None and lvl_key is not None:
                self.archive_tab.archive_buffers[lvl_key] = self.level_model.to_entry_payloads()

            # Write all multipart archives back into JAR session
            for arch_name, payloads in self.archive_tab.archive_buffers.items():
                meta = self.archive_meta.get(arch_name, {})
                self.jar_session.write_multipart_archive(
                    arch_name,
                    payloads,
                    part_starts=meta.get("part_starts"),
                    prefixes=meta.get("prefixes"),
                )

            stripped = self.jar_session.save_jar(out_path, strip_signatures=True)
            self.dirty = False
            msg = "Saved JAR to '%s'." % out_path
            if stripped:
                msg += " Stripped signatures: %s." % ", ".join(stripped)
            self.statusBar().showMessage(msg)
            QtWidgets.QMessageBox.information(self, "JAR Saved", msg)
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Save JAR Error", str(exc))
