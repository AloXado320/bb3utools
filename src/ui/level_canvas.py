import copy
from typing import Any, Dict, List, Optional, Set, Tuple

from Qt import QtCore, QtGui, QtWidgets

from src.level_codec import decode_full_opcode_fields
from src.sprite_loader import BrickTilesetResolver


MATERIAL_COLORS: Dict[int, QtGui.QColor] = {
    0: QtGui.QColor("#4A90E2"),
    1: QtGui.QColor("#50E3C2"),
    2: QtGui.QColor("#F5A623"),
    3: QtGui.QColor("#9B9B9B"),
    4: QtGui.QColor("#7ED321"),
    5: QtGui.QColor("#B8E986"),
    6: QtGui.QColor("#BD10E0"),
    7: QtGui.QColor("#9013FE"),
    8: QtGui.QColor("#D0021B"),
    9: QtGui.QColor("#FF6F61"),
    10: QtGui.QColor("#F8E71C"),
    11: QtGui.QColor("#8B572A"),
    12: QtGui.QColor("#417505"),
    13: QtGui.QColor("#FF9F1C"),
    14: QtGui.QColor("#2EC4B6"),
    15: QtGui.QColor("#E71D36"),
}

# OP48 enemy_type (p1) -> (/9 entry_idx, idle_anim_idx) from k_gts8000.java
_FULL_ENEMY_SPRITES: Dict[int, Tuple[int, int]] = {
    0: (60, 1),   # Regular green enemy
    1: (67, 6),   # Serpent boss
    2: (61, 1),   # Blue catcher enemy
    4: (62, 3),   # Multi-part boss
    5: (63, 3),   # Boss 5
    6: (70, 0),   # Boss 6
    7: (70, 6),   # Boss 6 clone L
    8: (70, 6),   # Boss 6 clone R
    9: (66, 0),   # Boss 9
    11: (64, 0),  # Boss 11
    13: (73, 0),  # Boss 13
}


class SnapshotHistory:
    def __init__(self, max_steps: int = 50) -> None:
        self._max_steps = max(1, max_steps)
        self._undo: List[Dict[str, Any]] = []
        self._redo: List[Dict[str, Any]] = []

    def clear(self) -> None:
        self._undo.clear()
        self._redo.clear()

    def push(self, state: Dict[str, Any]) -> None:
        self._undo.append(copy.deepcopy(state))
        if len(self._undo) > self._max_steps:
            del self._undo[0]
        self._redo.clear()

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self, current_state: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if not self._undo:
            return None
        self._redo.append(copy.deepcopy(current_state))
        return copy.deepcopy(self._undo.pop())

    def redo(self, current_state: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if not self._redo:
            return None
        self._undo.append(copy.deepcopy(current_state))
        return copy.deepcopy(self._redo.pop())


def fallback_color_for_tile(tile_id: int, attrs_map: Dict[int, Dict[str, int]]) -> QtGui.QColor:
    if tile_id <= 0:
        return QtGui.QColor("#1E222A")
    info = attrs_map.get(tile_id)
    if not info:
        return QtGui.QColor.fromHsv((tile_id * 37) % 360, 180, 210)
    mat = info.get("material_type", 0)
    var = info.get("shape_variant", 0)
    base = QtGui.QColor(MATERIAL_COLORS.get(mat, QtGui.QColor("#6C7A89")))
    hue = (base.hue() + var * 11) % 360 if base.hue() >= 0 else 0
    val = max(115, min(245, base.value() - (var % 4) * 14))
    return QtGui.QColor.fromHsv(hue, base.saturation(), val)


def _event_xy(event) -> Tuple[int, int]:
    if hasattr(event, "position"):
        pt = event.position()
        return int(pt.x()), int(pt.y())
    return int(event.x()), int(event.y())


def _event_global_xy(event) -> Tuple[int, int]:
    if hasattr(event, "globalPosition"):
        pt = event.globalPosition()
        return int(pt.x()), int(pt.y())
    pt = event.globalPos()
    return int(pt.x()), int(pt.y())


class LevelCanvasWidget(QtWidgets.QWidget):
    cell_selected = QtCore.Signal(int, int)
    brick_picked = QtCore.Signal(int, int, int)
    about_to_modify = QtCore.Signal()
    grid_modified = QtCore.Signal()

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.grid: List[List[int]] = []
        self.events: List[Dict[str, Any]] = []
        self.moving_overlays: List[Tuple[float, float, int, int, int]] = []
        self.attrs_map: Dict[int, Dict[str, int]] = {}
        self.tileset_resolver: Optional[BrickTilesetResolver] = None
        self.active_palette = 0
        self.world_idx = 0
        self.bg_pixmap = QtGui.QPixmap()
        self.bg_preserve_aspect = False
        self.show_background = True
        self.show_moving_groups = True
        self.show_event_guides = True
        self.show_event_entities = True
        self.show_tile_ids = False
        self.selected_event_idx = -1
        self.active_tile_id = 0
        self.stamp_w = 1
        self.stamp_h = 1
        self.tile_px = 10
        self.scale_factor = 1
        self.cell_size = self.tile_px * self.scale_factor
        self.selected_cell: Optional[Tuple[int, int]] = None
        self.hover_cell: Optional[Tuple[int, int]] = None
        self._painting = False
        self._erase_mode = False
        self._stroke_recorded = False
        self._last_stamp_rect: Optional[Tuple[int, int, int, int]] = None
        self.pan_mode = False
        self._panning = False
        self._pan_last_global: Optional[Tuple[int, int]] = None
        self.setMouseTracking(True)

    def set_scale(self, factor: int) -> None:
        self.scale_factor = max(1, min(8, factor))
        self.cell_size = self.tile_px * self.scale_factor
        self._update_canvas_size()
        self.update()

    def set_pan_mode(self, enabled: bool) -> None:
        self.pan_mode = bool(enabled)
        self._panning = False
        self._pan_last_global = None
        if self.pan_mode:
            self.hover_cell = None
            self.setCursor(QtCore.Qt.OpenHandCursor)
        else:
            self.unsetCursor()
        self.update()

    def _find_scroll_area(self) -> Optional[QtWidgets.QScrollArea]:
        p = self.parentWidget()
        while p is not None:
            if isinstance(p, QtWidgets.QScrollArea):
                return p
            p = p.parentWidget()
        return None

    def set_brush(self, tile_id: int, stamp_w: int, stamp_h: int) -> None:
        self.active_tile_id = tile_id
        self.stamp_w = max(1, stamp_w)
        self.stamp_h = max(1, stamp_h)
        self.update()

    def set_selected_event(self, event_idx: int) -> None:
        self.selected_event_idx = event_idx
        self.update()

    def _update_canvas_size(self) -> None:
        h = len(self.grid)
        w = len(self.grid[0]) if h > 0 else 0
        if w > 0 and h > 0:
            self.setMinimumSize(w * self.cell_size + 2, h * self.cell_size + 2)
        else:
            self.setMinimumSize(230, 200)
        self.resize(self.minimumSize())

    def set_level_view(
        self,
        grid: List[List[int]],
        events: List[Dict[str, Any]],
        attrs_map: Dict[int, Dict[str, int]],
        resolver: Optional[BrickTilesetResolver] = None,
        bg_pixmap: Optional[QtGui.QPixmap] = None,
        palette_idx: int = 0,
        moving_overlays: Optional[List[Tuple[float, float, int, int, int]]] = None,
        world_idx: int = 0,
    ) -> None:
        self.grid = grid
        self.events = events
        self.attrs_map = attrs_map
        self.tileset_resolver = resolver
        self.tile_px = resolver.tile_px if resolver is not None else 10
        self.cell_size = self.tile_px * self.scale_factor
        self.bg_pixmap = bg_pixmap if bg_pixmap is not None else QtGui.QPixmap()
        self.active_palette = palette_idx
        self.world_idx = int(world_idx)
        if moving_overlays is not None:
            self.moving_overlays = moving_overlays
        self._last_stamp_rect = None
        if self.selected_cell is not None:
            sc, sr = self.selected_cell
            if not (self.grid and 0 <= sr < len(self.grid) and 0 <= sc < len(self.grid[0])):
                self.selected_cell = None
        self._update_canvas_size()
        self.update()

    def find_brick_covering(self, col: int, row: int) -> Optional[Tuple[int, int, int, int, int]]:
        if self.tileset_resolver is None or not self.grid:
            return None
        for b_col, b_row, b_tid, b_w, b_h in self.tileset_resolver.extract_bricks_from_grid(self.grid):
            if b_col <= col < b_col + b_w and b_row <= row < b_row + b_h:
                return (b_col, b_row, b_tid, b_w, b_h)
        return None

    def _cell_at_pos(self, x: int, y: int) -> Optional[Tuple[int, int]]:
        if not self.grid or not self.grid[0]:
            return None
        col, row = x // self.cell_size, y // self.cell_size
        if 0 <= row < len(self.grid) and 0 <= col < len(self.grid[0]):
            return col, row
        return None

    def _clamped_stamp_origin(self, col: int, row: int) -> Tuple[int, int]:
        h, w = len(self.grid), len(self.grid[0])
        return max(0, min(col, max(0, w - self.stamp_w))), max(0, min(row, max(0, h - self.stamp_h)))

    def _notify_before_mutate(self) -> None:
        if not self._stroke_recorded:
            self._stroke_recorded = True
            self.about_to_modify.emit()

    def _collect_overlap_clear_cells(self, x0: int, y0: int, w: int, h: int) -> Set[Tuple[int, int]]:
        cells: Set[Tuple[int, int]] = set()
        gh, gw = len(self.grid), len(self.grid[0])
        if self.tileset_resolver is not None:
            for bc, br, _, bw, bh in self.tileset_resolver.extract_bricks_from_grid(self.grid):
                if not (bc + bw <= x0 or x0 + w <= bc or br + bh <= y0 or y0 + h <= br):
                    for ry in range(br, min(gh, br + bh)):
                        for cx in range(bc, min(gw, bc + bw)):
                            if self.grid[ry][cx] != 0:
                                cells.add((cx, ry))
        for ry in range(max(0, y0), min(gh, y0 + h)):
            for cx in range(max(0, x0), min(gw, x0 + w)):
                if self.grid[ry][cx] != 0:
                    cells.add((cx, ry))
        return cells

    def _apply_erase(self, col: int, row: int) -> None:
        to_clear = self._collect_overlap_clear_cells(col, row, 1, 1)
        if not to_clear:
            return
        self._notify_before_mutate()
        for cx, ry in to_clear:
            self.grid[ry][cx] = 0
        self.grid_modified.emit()
        self.update()

    def _apply_stamp(self, col: int, row: int) -> None:
        if self.active_tile_id <= 0:
            self._apply_erase(col, row)
            self._last_stamp_rect = (col, row, 1, 1)
            return
        gh, gw = len(self.grid), len(self.grid[0])
        ox, oy = self._clamped_stamp_origin(col, row)
        mat = (
            self.tileset_resolver.build_brick_stamp(self.active_tile_id, self.stamp_w, self.stamp_h)
            if self.tileset_resolver is not None
            else [[self.active_tile_id]]
        )
        sh = len(mat)
        sw = len(mat[0]) if sh > 0 else 1
        if ox + sw > gw or oy + sh > gh:
            return
        desired: Dict[Tuple[int, int], int] = {
            (cx, ry): 0 for (cx, ry) in self._collect_overlap_clear_cells(ox, oy, sw, sh)
        }
        for dy in range(sh):
            for dx in range(sw):
                desired[(ox + dx, oy + dy)] = mat[dy][dx]
        changes = [(cx, ry, val) for (cx, ry), val in desired.items() if self.grid[ry][cx] != val]
        self._last_stamp_rect = (ox, oy, sw, sh)
        if not changes:
            return
        self._notify_before_mutate()
        for cx, ry, val in changes:
            self.grid[ry][cx] = val
        self.grid_modified.emit()
        self.update()

    def mousePressEvent(self, event) -> None:
        if self.pan_mode:
            if event.button() == QtCore.Qt.LeftButton:
                self._panning = True
                self._pan_last_global = _event_global_xy(event)
                self.setCursor(QtCore.Qt.ClosedHandCursor)
            return
        cell = self._cell_at_pos(*_event_xy(event))
        if cell is None:
            return
        col, row = cell
        self.selected_cell = cell
        self.hover_cell = cell
        self.cell_selected.emit(col, row)

        if event.button() == QtCore.Qt.LeftButton:
            self._painting = True
            self._erase_mode = False
            self._stroke_recorded = False
            self._last_stamp_rect = None
            self._apply_stamp(col, row)
        elif event.button() == QtCore.Qt.RightButton:
            self._painting = True
            self._erase_mode = True
            self._stroke_recorded = False
            self._last_stamp_rect = None
            self._apply_erase(col, row)
        elif event.button() == QtCore.Qt.MiddleButton:
            hit = self.find_brick_covering(col, row)
            if hit is not None:
                self.brick_picked.emit(hit[2], hit[3], hit[4])
            else:
                self.brick_picked.emit(0, 1, 1)

    def mouseMoveEvent(self, event) -> None:
        if self.pan_mode:
            if self._panning and self._pan_last_global is not None:
                gx, gy = _event_global_xy(event)
                dx = gx - self._pan_last_global[0]
                dy = gy - self._pan_last_global[1]
                self._pan_last_global = (gx, gy)
                sa = self._find_scroll_area()
                if sa is not None:
                    hbar = sa.horizontalScrollBar()
                    vbar = sa.verticalScrollBar()
                    hbar.setValue(hbar.value() - dx)
                    vbar.setValue(vbar.value() - dy)
            return
        cell = self._cell_at_pos(*_event_xy(event))
        if cell != self.hover_cell:
            self.hover_cell = cell
            self.update()
        if not self._painting or cell is None:
            return
        col, row = cell
        self.selected_cell = cell
        self.cell_selected.emit(col, row)
        if self._erase_mode or self.active_tile_id <= 0:
            self._apply_erase(col, row)
            return
        if self._last_stamp_rect is not None and (self.stamp_w > 1 or self.stamp_h > 1):
            lx, ly, lw, lh = self._last_stamp_rect
            if lx <= col < lx + lw and ly <= row < ly + lh:
                return
        self._apply_stamp(col, row)

    def mouseReleaseEvent(self, event) -> None:
        if self._panning:
            self._panning = False
            self._pan_last_global = None
            self.setCursor(QtCore.Qt.OpenHandCursor if self.pan_mode else QtCore.Qt.ArrowCursor)
            return
        self._painting = False
        self._stroke_recorded = False
        self._last_stamp_rect = None

    def leaveEvent(self, event) -> None:
        self.hover_cell = None
        self.update()

    def _draw_brick_at(self, painter: QtGui.QPainter, rx: int, ry: int, tile_id: int, span_w: int, span_h: int) -> None:
        rw, rh = span_w * self.cell_size, span_h * self.cell_size
        render = (
            self.tileset_resolver.get_brick_render(tile_id, span_w, span_h, self.active_palette)
            if self.tileset_resolver is not None
            else None
        )
        if render is not None and not render.pixmap.isNull():
            painter.drawPixmap(
                rx + render.offset_x * self.scale_factor,
                ry + render.offset_y * self.scale_factor,
                render.native_w * self.scale_factor,
                render.native_h * self.scale_factor,
                render.pixmap,
            )
        else:
            painter.fillRect(rx, ry, rw, rh, fallback_color_for_tile(tile_id, self.attrs_map))
            painter.setPen(QtGui.QPen(QtGui.QColor("#22262E"), 1))
            painter.drawRect(rx, ry, rw, rh)
        if self.show_tile_ids or render is None or render.pixmap.isNull():
            painter.setPen(QtGui.QColor("#FFFFFF"))
            painter.drawText(rx + 1, ry, rw - 2, rh, QtCore.Qt.AlignCenter, str(tile_id))

    def _draw_event_guides(self, painter: QtGui.QPainter) -> None:
        sf = self.scale_factor
        r = max(3, 3 * sf)
        for idx, ev in enumerate(self.events):
            ev_type = ev.get("type")
            is_sel = idx == self.selected_event_idx
            if ev_type == "waypoint_path":
                vals = ev.get("values", [])
                if len(vals) >= 11:
                    pts = [(int(vals[3 + i * 2]) * sf, int(vals[4 + i * 2]) * sf) for i in range(4)]
                    color = QtGui.QColor("#FFFFFF") if is_sel else QtGui.QColor("#66FF66")
                    painter.setPen(QtGui.QPen(color, 2 if is_sel else 1, QtCore.Qt.DashLine))
                    for i in range(3):
                        painter.drawLine(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1])
                    if len(vals) > 11 and vals[11] == 1:
                        painter.drawLine(pts[3][0], pts[3][1], pts[0][0], pts[0][1])
                    painter.setPen(QtGui.QPen(color, 1))
                    for i, (px, py) in enumerate(pts):
                        painter.drawEllipse(px - r, py - r, r * 2, r * 2)
                        painter.drawText(px + r + 2, py + 4, "P%d" % i)
            elif ev_type in ("marker_30", "special_31"):
                px, py = int(ev.get("x", 0)) * sf, int(ev.get("y", 0)) * sf
                color = QtGui.QColor("#FFFFFF") if is_sel else QtGui.QColor("#FF5252")
                painter.setPen(QtGui.QPen(color, 2 if is_sel else 1))
                painter.drawLine(px - r * 2, py, px + r * 2, py)
                painter.drawLine(px, py - r * 2, px, py + r * 2)
                painter.drawEllipse(px - r, py - r, r * 2, r * 2)
                painter.drawText(px + r + 2, py - 2, "M30" if ev_type == "marker_30" else "SP31")
            elif ev_type == "moving_group":
                px, py = int(ev.get("x", 0)) * sf, int(ev.get("y", 0)) * sf
                color = QtGui.QColor("#FFFFFF") if is_sel else QtGui.QColor("#FFB74D")
                painter.setPen(QtGui.QPen(color, 2 if is_sel else 1))
                painter.drawLine(px - r, py - r, px + r, py + r)
                painter.drawLine(px - r, py + r, px + r, py - r)

    def _full_event_fields(self, ev: Dict[str, Any]) -> Dict[str, Any]:
        op = ev.get("opcode")
        if op is None:
            return {}
        try:
            data = bytes.fromhex(str(ev.get("hex", "")))
        except ValueError:
            data = b""
        return decode_full_opcode_fields(int(op), data)

    def _draw_event_entities(self, painter: QtGui.QPainter, sf: int) -> None:
        resolver = self.tileset_resolver
        if not self.show_event_entities or resolver is None:
            return
        # Event/entity sprites use their own default palette in the game code;
        # only the brick tileset sprite is retinted with the world palette.
        pal = 0

        def draw_sprite(entry: int, x: float, y: float, frame: int = 0) -> bool:
            im = resolver.get_arc11_frame_image(entry, frame, pal)
            if im.isNull():
                return False
            w = int(round(im.width() * sf))
            h = int(round(im.height() * sf))
            painter.drawImage(QtCore.QRectF(x, y, w, h), im)
            return True

        def draw_rect(x: float, y: float, w: float, h: float, color: QtGui.QColor) -> None:
            painter.save()
            fill = QtGui.QColor(color)
            fill.setAlpha(38)
            painter.fillRect(QtCore.QRectF(x, y, w, h), fill)
            painter.setPen(QtGui.QPen(color, 1, QtCore.Qt.DashLine))
            painter.drawRect(QtCore.QRectF(x, y, w, h))
            painter.restore()

        painter.save()
        for idx, ev in enumerate(self.events):
            ev_type = str(ev.get("type", ""))
            if ev_type in ("powerup", "star"):
                continue
            if not (ev_type.startswith("full_op_") or ev_type == "script_op" or "opcode" in ev):
                continue
            op = ev.get("opcode")
            if op is None:
                continue
            op = int(op)
            f = self._full_event_fields(ev)
            x = f.get("x")
            y = f.get("y")
            w = f.get("w")
            h = f.get("h")
            if x is None or y is None:
                continue
            px = float(x) * sf
            py = float(y) * sf
            pw = float(w if w is not None else 0) * sf
            ph = float(h if h is not None else 0) * sf
            selected = idx == self.selected_event_idx

            if op == 40:
                # Goal / Exit Portal region (i.l -> m[] type 3)
                if pw <= 0 or ph <= 0:
                    pw, ph = 100.0 * sf, 90.0 * sf
                draw_rect(px, py, pw, ph, QtGui.QColor("#00E5FF"))
                sp_goal = resolver.get_arc11_sprite(53)
                if sp_goal is not None:
                    im = sp_goal.render_frame(0, 0)
                    if not im.isNull():
                        gw, gh = im.width() * sf, im.height() * sf
                        painter.drawImage(
                            QtCore.QRectF(px + (pw - gw) / 2.0, py + (ph - gh) / 2.0, gw, gh), im
                        )
                painter.setPen(QtGui.QColor("#B2EBF2"))
                painter.drawText(int(px) + 2, int(py) + 11, "GOAL #%d" % int(f.get("id", 0)))
            elif op == 48:
                # Enemy / boss spawner (k_gts8000.java): enemy_type selects /9 sprite and idle anim.
                etype = int(f.get("enemy_type", f.get("p1", 0)))
                sp_entry, anim_id = _FULL_ENEMY_SPRITES.get(etype, (60, 1))
                sp = resolver.get_arc11_sprite(sp_entry)
                drew_enemy = False
                if sp is not None:
                    if 0 <= anim_id < len(sp.anim_aframe_count):
                        im, ox, oy = sp.render_anim_frame_with_origin(anim_id, 0, pal)
                    else:
                        im, ox, oy = sp.render_frame_with_origin(0, pal)
                    if not im.isNull():
                        painter.drawImage(
                            QtCore.QRectF(px - ox * sf, py - oy * sf, im.width() * sf, im.height() * sf), im
                        )
                        drew_enemy = True
                if not drew_enemy:
                    draw_rect(px - 20.0 * sf, py - 20.0 * sf, 40.0 * sf, 40.0 * sf, QtGui.QColor("#64B5F6"))
                if selected:
                    pat_dx = int(f.get("patrol_dx", f.get("p2", 0)))
                    pat_dy = int(f.get("patrol_dy", f.get("p3", 0)))
                    pat_w = int(f.get("patrol_w", f.get("p4", 0)))
                    pat_h = int(f.get("patrol_h", f.get("p5", 0)))
                    if pat_w > 0 and pat_h > 0:
                        draw_rect((x + pat_dx) * sf, (y + pat_dy) * sf, pat_w * sf, pat_h * sf, QtGui.QColor("#64B5F6"))
            elif op == 52:
                draw_rect(px, py, pw, ph, QtGui.QColor("#FFD54F"))
                painter.setPen(QtGui.QColor("#FFE082"))
                painter.drawText(int(px) + 2, int(py) + 11, "FX #%d" % int(f.get("id", 0)))
            elif op == 39:
                # Death / Laser Barrier (i.k -> at[], sprites /9[46] + /9[47])
                is_active = int(f.get("active", f.get("p1", 1))) == 1 and int(f.get("delay", f.get("p0", 0))) == 0
                lcol = QtGui.QColor("#FF5252") if is_active else QtGui.QColor("#B0BEC5")
                draw_rect(px, py, pw, ph, lcol)
                lpal = resolver.get_world_laser_palette(self.world_idx) if hasattr(resolver, "get_world_laser_palette") else 0
                sp_beam = resolver.get_arc11_sprite(46)
                if sp_beam is not None and pw > 0 and ph > 0:
                    bim = sp_beam.render_frame(0, lpal)
                    if not bim.isNull():
                        sw_b = max(2.0, bim.width() * sf)
                        painter.save()
                        if not is_active:
                            painter.setOpacity(0.45)
                        painter.setClipRect(QtCore.QRectF(px, py, pw, ph))
                        if pw >= ph:
                            # Mirror vertically when this horizontal laser belongs to a top paddle (orient == 1)
                            cx_mid, cy_mid = px + pw * 0.5, py + ph * 0.5
                            best_d = 1e18
                            pad_orient = -1
                            for pev in self.events:
                                if int(pev.get("opcode", -1)) in (34, 35):
                                    pf = self._full_event_fields(pev)
                                    if pf.get("x") is not None and pf.get("y") is not None:
                                        d = abs(float(pf["x"]) * sf - cx_mid) + abs(float(pf["y"]) * sf - cy_mid)
                                        if d < best_d:
                                            best_d = d
                                            pad_orient = int(pf.get("orient", pf.get("p3", 0)))
                            if pad_orient == -1:
                                board_mid_y = (len(self.grid) * self.cell_size * 0.5) if self.grid else 0.0
                                flip_top = cy_mid < board_mid_y
                            else:
                                flip_top = pad_orient == 1
                            hbim = bim.mirrored(True, True) if flip_top else bim
                            cx = px
                            while cx < px + pw:
                                painter.drawImage(QtCore.QRectF(cx, py, sw_b, ph), hbim)
                                cx += sw_b
                        else:
                            board_mid_x = (len(self.grid[0]) * self.cell_size * 0.5) if (self.grid and self.grid[0]) else 0.0
                            rot = 270 if (px + pw * 0.5) > board_mid_x else 90
                            rbim = bim.transformed(QtGui.QTransform().rotate(rot))
                            cy = py
                            while cy < py + ph:
                                painter.drawImage(QtCore.QRectF(px, cy, pw, sw_b), rbim)
                                cy += sw_b
                        painter.restore()
                painter.setPen(QtGui.QColor("#FFCDD2") if is_active else QtGui.QColor("#CFD8DC"))
                painter.drawText(int(px) + 2, int(py) + 11, "LASER #%d%s" % (int(f.get("id", 0)), "" if is_active else " (OFF)"))
            elif op == 54 or op == 83:
                draw_rect(px, py, pw, ph, QtGui.QColor("#BA68C8"))
            elif op == 80 and pw > 0 and ph > 0:
                draw_rect(px, py, pw, ph, QtGui.QColor("#80CBC4"))
                painter.setPen(QtGui.QColor("#B2DFDB"))
                painter.drawText(int(px) + 2, int(py) + 11, "TRIG #%d -> S%d" % (int(f.get("id", 0)), int(f.get("script_id", 0))))
            elif op == 45:
                # Boost Arrow (/9[43], anim p0 = 0..11, palette c[X][16])
                sp = resolver.get_arc11_sprite(43)
                drew_arrow = False
                if sp is not None:
                    anim_id = int(f.get("p0", 0))
                    bpal = resolver.get_world_boost_palette(self.world_idx) if hasattr(resolver, "get_world_boost_palette") else 0
                    im, ox, oy = sp.render_anim_frame_with_origin(anim_id, 0, bpal)
                    if not im.isNull():
                        painter.drawImage(QtCore.QRectF(px - ox * sf, py - oy * sf, im.width() * sf, im.height() * sf), im)
                        drew_arrow = True
                if not drew_arrow or selected:
                    r = max(3, int(3 * sf))
                    col = QtGui.QColor("#FFFFFF") if selected else QtGui.QColor("#FFD54F")
                    painter.setPen(QtGui.QPen(col, 1))
                    painter.drawEllipse(QtCore.QPointF(px, py), r, r)
            elif op == 47:
                # Gravity / Magnet Orb (i.p -> c[] type 3, sprite /9[45])
                sp = resolver.get_arc11_sprite(45)
                drew_orb = False
                if sp is not None:
                    im, ox, oy = sp.render_frame_with_origin(0, pal)
                    if not im.isNull():
                        painter.drawImage(QtCore.QRectF(px - ox * sf, py - oy * sf, im.width() * sf, im.height() * sf), im)
                        drew_orb = True
                if not drew_orb or selected:
                    r = max(4, int(10 * sf))
                    col = QtGui.QColor("#FFFFFF") if selected else QtGui.QColor("#40C4FF")
                    painter.setPen(QtGui.QPen(col, 1.5))
                    painter.drawEllipse(QtCore.QPointF(px, py), r, r)
            elif op in (34, 35):
                # Paddle Spawner (i.b -> g, orient: 0=Bottom, 1=Top, 2=Left, 3=Right)
                orient = int(f.get("orient", f.get("p3", 0)))
                is_active = int(f.get("active", f.get("p5", 1))) == 1
                is_main = int(f.get("is_main", f.get("p1", 0))) == 1
                pad_size = int(f.get("size", f.get("p2", 2)))
                base_len = float(pad_size) if pad_size > 10 else (72.0 + max(0, min(6, pad_size)) * 22.0)
                tile_scale = self.tile_px / 20.0
                pad_len = base_len * tile_scale * sf
                pad_thk = 24.0 * tile_scale * sf
                pad_rad = max(2.0, 4.0 * tile_scale)
                if orient in (2, 3):
                    rx, ry, rw, rh = px - pad_thk * 0.5, py - pad_len * 0.5, pad_thk, pad_len
                else:
                    rx, ry, rw, rh = px - pad_len * 0.5, py - pad_thk * 0.5, pad_len, pad_thk
                pcol = QtGui.QColor("#00E5FF") if is_main else (QtGui.QColor("#69F0AE") if is_active else QtGui.QColor("#90A4AE"))
                painter.save()
                if not is_active:
                    painter.setOpacity(0.55)
                fill = QtGui.QColor(pcol)
                fill.setAlpha(95)
                painter.fillRect(QtCore.QRectF(rx, ry, rw, rh), fill)
                painter.setPen(QtGui.QPen(QtGui.QColor("#FFFFFF") if selected else pcol, 2 if selected else 1.5))
                painter.drawRoundedRect(QtCore.QRectF(rx, ry, rw, rh), pad_rad, pad_rad)
                if selected:
                    travel = float(f.get("travel", f.get("p0", 0))) * sf
                    if travel > 0:
                        painter.setPen(QtGui.QPen(pcol, 1, QtCore.Qt.DashLine))
                        if orient in (2, 3):
                            painter.drawLine(QtCore.QPointF(px, py - travel * 0.5), QtCore.QPointF(px, py + travel * 0.5))
                        else:
                            painter.drawLine(QtCore.QPointF(px - travel * 0.5, py), QtCore.QPointF(px + travel * 0.5, py))
                painter.setPen(QtGui.QColor("#FFFFFF"))
                painter.drawText(int(rx) + 2, int(ry) - 3, "PAD #%d" % int(f.get("id", 0)))
                painter.restore()
            elif op == 85:
                # Ball-catcher / launcher hole (i.z -> m[] type 6, sprite /9[51])
                sp = resolver.get_arc11_sprite(51)
                drew_hole = False
                if sp is not None:
                    if len(sp.anim_aframe_count) > 0:
                        im, ox, oy = sp.render_anim_frame_with_origin(0, 0, pal)
                    else:
                        im, ox, oy = sp.render_frame_with_origin(0, pal)
                    if not im.isNull():
                        painter.drawImage(QtCore.QRectF(px - ox * sf, py - oy * sf, im.width() * sf, im.height() * sf), im)
                        drew_hole = True
                if not drew_hole or selected:
                    r = max(3, int(3 * sf))
                    col = QtGui.QColor("#FFFFFF") if selected else QtGui.QColor("#80CBC4")
                    painter.setPen(QtGui.QPen(col, 1))
                    painter.drawEllipse(QtCore.QPointF(px, py), r, r)
            elif op in (81, 82, 84, 3, 49, 50, 51, 53):
                r = max(2, int(2.0 * sf))
                col = QtGui.QColor("#FFFFFF") if selected else QtGui.QColor("#80CBC4")
                painter.setPen(QtGui.QPen(col, 1))
                painter.drawLine(QtCore.QPointF(px - r, py), QtCore.QPointF(px + r, py))
                painter.drawLine(QtCore.QPointF(px, py - r), QtCore.QPointF(px, py + r))
            elif op in (14, 15, 16) and pw > 0 and ph > 0:
                draw_rect(px, py, pw, ph, QtGui.QColor("#CFD8DC"))
            elif op == 36:
                if pw > 0 and ph > 0:
                    draw_rect(px, py, pw, ph, QtGui.QColor("#90CAF9"))
            # script_op (100): triggers are intentionally not drawn by default.
        painter.restore()

    def paintEvent(self, event) -> None:
        painter = QtGui.QPainter(self)
        painter.fillRect(self.rect(), QtGui.QColor("#14171D"))
        if not self.grid or not self.grid[0]:
            painter.setPen(QtGui.QColor("#8892A0"))
            painter.drawText(self.rect(), QtCore.Qt.AlignCenter, "Open a BB3U .jar file to load levels.")
            return

        h, w, cs = len(self.grid), len(self.grid[0]), self.cell_size
        if self.show_background and not self.bg_pixmap.isNull():
            if self.bg_preserve_aspect:
                scaled_bg = self.bg_pixmap.scaledToWidth(
                    max(1, w * cs), QtCore.Qt.SmoothTransformation
                )
                ty = 0
                target_h = max(1, h * cs)
                while ty < target_h:
                    painter.drawPixmap(0, ty, scaled_bg)
                    ty += scaled_bg.height()
            else:
                painter.drawPixmap(0, 0, w * cs, h * cs, self.bg_pixmap)

        painter.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 32), 1))
        for r in range(h + 1):
            painter.drawLine(0, r * cs, w * cs, r * cs)
        for c in range(w + 1):
            painter.drawLine(c * cs, 0, c * cs, h * cs)

        font = QtGui.QFont("Consolas", max(5, 5 + self.scale_factor))
        font.setBold(True)
        painter.setFont(font)

        if self.tileset_resolver is not None:
            for col, row, tid, sw, sh in self.tileset_resolver.extract_bricks_from_grid(self.grid):
                self._draw_brick_at(painter, col * cs, row * cs, tid, sw, sh)
        else:
            for row in range(h):
                for col in range(w):
                    if self.grid[row][col] > 0:
                        self._draw_brick_at(painter, col * cs, row * cs, self.grid[row][col], 1, 1)

        if self.show_moving_groups and self.moving_overlays:
            for gx, gy, tid, sw, sh in self.moving_overlays:
                rx = int(round(gx * cs))
                ry = int(round(gy * cs))
                self._draw_brick_at(painter, rx, ry, tid, sw, sh)
                painter.setPen(QtGui.QPen(QtGui.QColor(255, 220, 120, 140), 1, QtCore.Qt.DashLine))
                painter.drawRect(rx, ry, sw * cs, sh * cs)

        pen_w = 1 if self.scale_factor == 1 else 2
        for idx, ev in enumerate(self.events):
            if ev.get("type") not in ("powerup", "star"):
                continue
            ec, er = int(ev.get("x", -1)), int(ev.get("y", -1))
            if 0 <= ec < w and 0 <= er < h:
                col_c = QtGui.QColor("#FFFFFF") if idx == self.selected_event_idx else (
                    QtGui.QColor("#FFD700") if ev["type"] == "star" else QtGui.QColor("#00E5FF")
                )
                painter.setPen(QtGui.QPen(col_c, pen_w))
                painter.drawRect(ec * cs + 1, er * cs + 1, cs - 2, cs - 2)

        self._draw_event_entities(painter, self.scale_factor)

        if self.show_event_guides:
            self._draw_event_guides(painter)

        if not self.pan_mode and self.hover_cell is not None and not self._painting:
            hc, hr = self.hover_cell
            if self.active_tile_id > 0:
                ox, oy = self._clamped_stamp_origin(hc, hr)
                painter.save()
                painter.setOpacity(0.55)
                self._draw_brick_at(painter, ox * cs, oy * cs, self.active_tile_id, self.stamp_w, self.stamp_h)
                painter.restore()
                painter.setPen(QtGui.QPen(QtGui.QColor("#00FF99"), pen_w))
                painter.drawRect(ox * cs, oy * cs, self.stamp_w * cs, self.stamp_h * cs)
            else:
                painter.setPen(QtGui.QPen(QtGui.QColor("#FF5252"), pen_w, QtCore.Qt.DashLine))
                painter.drawRect(hc * cs, hr * cs, cs, cs)

        if self.selected_cell is not None:
            sc, sr = self.selected_cell
            painter.setPen(QtGui.QPen(QtGui.QColor("#FFFFFF"), pen_w))
            painter.drawRect(sc * cs, sr * cs, cs, cs)
