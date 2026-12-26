import math
from typing import Any, Dict, List, Optional, Tuple

from Qt import QtCore, QtGui, QtWidgets


def _extract_subgrid_bricks(
    subgrid_data: Optional[Dict[str, Any]],
    resolver: Any,
    pal_idx: int,
    tile_px: int,
) -> List[Dict[str, Any]]:
    if not subgrid_data or not subgrid_data.get("grid"):
        return []
    grid = subgrid_data["grid"]
    if resolver is None:
        return []
    bricks: List[Dict[str, Any]] = []
    attrs = getattr(resolver, "attrs_by_id", {})
    for _, _, tid, bw, bh in resolver.extract_bricks_from_grid(grid):
        attr = attrs.get(tid)
        is_spacer = bool(attr and int(attr.get("material_type", -1)) == 14)
        if is_spacer:
            continue
        pm = resolver.get_brick_pixmap(tid, bw, bh, pal_idx)
        bricks.append({
            "tile_id": tid,
            "w_cells": bw,
            "h_cells": bh,
            "w_px": bw * tile_px,
            "h_px": bh * tile_px,
            "pixmap": pm if (pm is not None and not pm.isNull()) else None,
        })
    return bricks


class _MovingPreviewCanvas(QtWidgets.QWidget):
    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(230, 220)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
        self.board_cols = 23
        self.board_rows = 20
        self.tile_px = 20
        self.anchor_x = 230
        self.anchor_y = 200
        self.mode = 2
        self.speed = 45
        self.damping = 10
        self.count = 6
        self.impulse = 40
        self.spacing = 80
        self.bricks: List[Dict[str, Any]] = []
        self.phase_deg = 0.0
        self.linear_pos = 0.0
        self.extra_vel = 0.0

    def _active_brick_specs(self) -> List[Dict[str, Any]]:
        total = max(0, min(self.count, 32))
        specs: List[Dict[str, Any]] = []
        for idx in range(total):
            if idx < len(self.bricks):
                item = dict(self.bricks[idx])
                item["ghost"] = False
                specs.append(item)
            else:
                specs.append({
                    "tile_id": 0,
                    "w_px": 2 * self.tile_px,
                    "h_px": self.tile_px,
                    "pixmap": None,
                    "ghost": len(self.bricks) > 0,
                })
        return specs

    def step_simulation(self, dt: float) -> None:
        if abs(self.extra_vel) > 0.05:
            decay = max(0.35, float(max(1, self.damping)) / 8.0)
            self.extra_vel *= max(0.0, 1.0 - decay * dt)
            if abs(self.extra_vel) <= 0.05:
                self.extra_vel = 0.0
        eff = float(self.speed) + self.extra_vel
        if self.mode in (2, 4):
            self.phase_deg = (self.phase_deg + eff * dt) % 360.0
        else:
            self.linear_pos += eff * dt
        self.update()

    def trigger_hit_impulse(self) -> None:
        kick = float(self.impulse) if self.impulse > 0 else 45.0
        self.extra_vel += (-1.0 if self.speed < 0 else 1.0) * kick
        self.update()

    def reset_motion(self) -> None:
        self.phase_deg = 0.0
        self.linear_pos = 0.0
        self.extra_vel = 0.0
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        painter.fillRect(self.rect(), QtGui.QColor("#16181d"))

        tp = max(1, self.tile_px)
        bw, bh = max(tp, self.board_cols * tp), max(tp, self.board_rows * tp)
        pad = 12.0
        specs = self._active_brick_specs()
        n = len(specs)

        # Auto-frame local area on large scrolling boards (e.g. GT-S8000 29x128)
        if bw > 600 or bh > 600:
            max_b = max((max(s["w_px"], s["h_px"]) for s in specs), default=tp * 2)
            if self.mode in (2, 4):
                half = max(abs(float(self.spacing)) + max_b + tp * 2.0, 6.0 * tp)
            else:
                half = max(abs(float(self.spacing)) * 2.5 + max_b * 3.0, 8.0 * tp)
            vw = min(float(bw), half * 2.2)
            vh = min(float(bh), half * 2.2)
            vx0 = max(0.0, min(float(self.anchor_x) - vw * 0.5, float(bw) - vw))
            vy0 = max(0.0, min(float(self.anchor_y) - vh * 0.5, float(bh) - vh))
        else:
            vx0, vy0, vw, vh = 0.0, 0.0, float(bw), float(bh)

        scale = min(max(20.0, self.width() - pad * 2.0) / max(1.0, vw), max(20.0, self.height() - pad * 2.0) / max(1.0, vh))
        ox = (self.width() - vw * scale) * 0.5 - vx0 * scale
        oy = (self.height() - vh * scale) * 0.5 - vy0 * scale

        view_rect = QtCore.QRectF(ox + vx0 * scale, oy + vy0 * scale, vw * scale, vh * scale)
        board_rect = QtCore.QRectF(ox, oy, bw * scale, bh * scale).intersected(view_rect)
        painter.fillRect(board_rect, QtGui.QColor("#20242c"))

        # Subtle local tile grid
        painter.save()
        painter.setClipRect(board_rect)
        painter.setPen(QtGui.QPen(QtGui.QColor("#2b313c"), 1.0))
        c0 = max(0, int(vx0 // tp))
        c1 = min(self.board_cols, int((vx0 + vw) // tp) + 1)
        r0 = max(0, int(vy0 // tp))
        r1 = min(self.board_rows, int((vy0 + vh) // tp) + 1)
        for cx in range(c0, c1 + 1):
            gx = ox + cx * tp * scale
            painter.drawLine(QtCore.QPointF(gx, board_rect.top()), QtCore.QPointF(gx, board_rect.bottom()))
        for cy in range(r0, r1 + 1):
            gy = oy + cy * tp * scale
            painter.drawLine(QtCore.QPointF(board_rect.left(), gy), QtCore.QPointF(board_rect.right(), gy))
        painter.restore()

        painter.setPen(QtGui.QPen(QtGui.QColor("#525c6e"), 1.2))
        painter.drawRect(board_rect)

        pivot = QtCore.QPointF(ox + self.anchor_x * scale, oy + self.anchor_y * scale)
        painter.save()
        painter.setClipRect(board_rect)
        painter.setPen(QtGui.QPen(QtGui.QColor("#4da3ff"), 1.2, QtCore.Qt.DashLine))
        if self.mode in (2, 4) and abs(self.spacing) > 0:
            r_v = abs(float(self.spacing)) * scale
            painter.drawEllipse(pivot, r_v, r_v)
        elif self.mode == 0:
            painter.drawLine(QtCore.QPointF(pivot.x(), board_rect.top()), QtCore.QPointF(pivot.x(), board_rect.bottom()))
        elif self.mode == 1:
            painter.drawLine(QtCore.QPointF(board_rect.left(), pivot.y()), QtCore.QPointF(board_rect.right(), pivot.y()))

        colors = ("#4ea8de", "#f4a261", "#2a9d8f", "#e76f51", "#e9c46a", "#a78bfa")
        cum = 0.0
        for idx, sp in enumerate(specs):
            if self.mode in (2, 4):
                ang = math.radians(self.phase_deg + (360.0 * idx / max(1, n)))
                bx = self.anchor_x + math.cos(ang) * self.spacing - sp["w_px"] * 0.5
                by = self.anchor_y - math.sin(ang) * self.spacing - sp["h_px"] * 0.5
            elif self.mode == 0:
                wrap = max(float(bh + tp * 2), float(n * (tp + abs(self.spacing)) + tp))
                by = ((self.anchor_y + (cum if self.spacing >= 0 else -cum) + idx * self.spacing + self.linear_pos + tp) % wrap) - tp
                bx = self.anchor_x - sp["w_px"] * 0.5
                cum += sp["h_px"]
            elif self.mode == 1:
                wrap = max(float(bw + tp * 2), float(n * (sp["w_px"] + tp) + tp))
                bx = ((self.anchor_x + cum + self.linear_pos + tp) % wrap) - tp
                by = self.anchor_y + idx * self.spacing - sp["h_px"] * 0.5
                cum += sp["w_px"]
            else:
                bx, by = self.anchor_x + cum, float(self.anchor_y)
                cum += sp["w_px"] + max(0, self.spacing)

            rect = QtCore.QRectF(ox + bx * scale, oy + by * scale, sp["w_px"] * scale, sp["h_px"] * scale)
            if sp.get("pixmap") is not None:
                painter.drawPixmap(rect.toRect(), sp["pixmap"])
            else:
                c = QtGui.QColor(colors[idx % len(colors)])
                if sp.get("ghost"):
                    c.setAlpha(95)
                painter.setBrush(c)
                painter.setPen(QtGui.QPen(QtGui.QColor("#0f1116"), 1.0))
                painter.drawRoundedRect(rect, 2.0, 2.0)
        painter.restore()

        painter.setPen(QtGui.QPen(QtGui.QColor("#ff5c5c"), 1.6))
        painter.drawLine(QtCore.QPointF(pivot.x() - 6.0, pivot.y()), QtCore.QPointF(pivot.x() + 6.0, pivot.y()))
        painter.drawLine(QtCore.QPointF(pivot.x(), pivot.y() - 6.0), QtCore.QPointF(pivot.x(), pivot.y() + 6.0))
        painter.end()


class MovingGroupPreviewWidget(QtWidgets.QWidget):
    def __init__(
        self,
        board_size: Tuple[int, int] = (23, 20),
        tile_px: int = 20,
        subgrids: Optional[Dict[int, Dict[str, Any]]] = None,
        resolver: Any = None,
        world_idx: int = 0,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._subgrids = subgrids or {}
        self._resolver = resolver
        self._world_idx = world_idx
        self._tile_px = max(1, int(tile_px))
        self._last_sub_id: Optional[int] = None
        self._playing = True

        self.canvas = _MovingPreviewCanvas(self)
        self.canvas.board_cols = max(1, int(board_size[0]))
        self.canvas.board_rows = max(1, int(board_size[1]))
        self.canvas.tile_px = self._tile_px

        self.lbl_info = QtWidgets.QLabel("Preview")
        self.btn_play = QtWidgets.QPushButton("Pause")
        self.btn_play.setFixedWidth(64)
        self.btn_play.clicked.connect(self._toggle_play)

        self.btn_reset = QtWidgets.QPushButton("Reset")
        self.btn_reset.setFixedWidth(56)
        self.btn_reset.clicked.connect(self.canvas.reset_motion)

        self.btn_hit = QtWidgets.QPushButton("Simulate Hit")
        self.btn_hit.clicked.connect(self.canvas.trigger_hit_impulse)

        row = QtWidgets.QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.btn_play)
        row.addWidget(self.btn_reset)
        row.addWidget(self.btn_hit)
        row.addStretch(1)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self.lbl_info)
        layout.addWidget(self.canvas, 1)
        layout.addLayout(row)

        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._on_tick)
        self._timer.start()

    def _toggle_play(self) -> None:
        self._playing = not self._playing
        self.btn_play.setText("Pause" if self._playing else "Play")

    def _on_tick(self) -> None:
        if self._playing and self.isVisible():
            self.canvas.step_simulation(0.033)

    def set_params(
        self,
        x: int,
        y: int,
        mode: int,
        speed: int,
        damping: int,
        subgrid_id: int,
        count: int,
        impulse: int,
        spacing: int,
    ) -> None:
        c = self.canvas
        c.anchor_x, c.anchor_y = int(x), int(y)
        c.mode, c.speed, c.damping = int(mode), int(speed), int(damping)
        c.count, c.impulse, c.spacing = int(count), int(impulse), int(spacing)
        if subgrid_id != self._last_sub_id:
            self._last_sub_id = subgrid_id
            pal = self._resolver.get_world_palette(self._world_idx) if self._resolver else 0
            c.bricks = _extract_subgrid_bricks(self._subgrids.get(subgrid_id), self._resolver, pal, self._tile_px)
        self.lbl_info.setText("Mode %d | (%d,%d) | v=%d | gap=%d" % (mode, x, y, speed, spacing))
        c.update()


_PREVIEW_ENEMY_SPRITES: Dict[int, Tuple[int, int, str]] = {
    0: (60, 1, "Green Enemy"),
    1: (67, 6, "Serpent Boss"),
    2: (61, 1, "Blue Catcher"),
    4: (62, 3, "Boss 4"),
    5: (63, 3, "Boss 5"),
    6: (70, 0, "Boss 6"),
    7: (70, 6, "Boss 6 Clone L"),
    8: (70, 6, "Boss 6 Clone R"),
    9: (66, 0, "Boss 9"),
    11: (64, 0, "Boss 11"),
    13: (73, 0, "Boss 13"),
}


class _FullEventPreviewCanvas(QtWidgets.QWidget):
    """Live 2D visual preview for GT-S8000 Full event opcodes (enemies, hazards, goals, triggers)."""

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(230, 220)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
        self.opcode = 0
        self.fields: Dict[str, Any] = {}
        self.resolver: Any = None
        self.door_subgrids: Dict[int, Dict[str, Any]] = {}
        self.world_idx = 0
        self.tile_px = 20

    def paintEvent(self, _event) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        painter.fillRect(self.rect(), QtGui.QColor("#16181d"))

        op = self.opcode
        f = self.fields
        res = self.resolver
        tp = max(1, self.tile_px)
        pad = 16.0
        avail_w = max(20.0, self.width() - pad * 2.0)
        avail_h = max(20.0, self.height() - pad * 2.0)

        def draw_sprite_centered(im: QtGui.QImage, box_w: float, box_h: float) -> None:
            if im.isNull():
                return
            sc = min(box_w / max(1.0, im.width()), box_h / max(1.0, im.height()), 3.0)
            dw, dh = im.width() * sc, im.height() * sc
            painter.drawImage(
                QtCore.QRectF((self.width() - dw) * 0.5, (self.height() - dh) * 0.5, dw, dh), im
            )

        if op == 48 and res is not None:
            etype = int(f.get("enemy_type", f.get("p1", 0)))
            sp_entry, anim_id, _ = _PREVIEW_ENEMY_SPRITES.get(etype, (60, 1, "Enemy"))
            pat_dx = int(f.get("patrol_dx", f.get("p2", 0)))
            pat_dy = int(f.get("patrol_dy", f.get("p3", 0)))
            pat_w = max(0, int(f.get("patrol_w", f.get("p4", 0))))
            pat_h = max(0, int(f.get("patrol_h", f.get("p5", 0))))

            im = QtGui.QImage()
            ox, oy = 0, 0
            sp = res.get_arc11_sprite(sp_entry)
            if sp is not None:
                if 0 <= anim_id < len(sp.anim_aframe_count):
                    im, ox, oy = sp.render_anim_frame_with_origin(anim_id, 0, 0)
                else:
                    im, ox, oy = sp.render_frame_with_origin(0, 0)

            min_x = min(-ox, pat_dx if pat_w > 0 else -ox, -40)
            min_y = min(-oy, pat_dy if pat_h > 0 else -oy, -40)
            max_x = max(im.width() - ox, (pat_dx + pat_w) if pat_w > 0 else (im.width() - ox), 40)
            max_y = max(im.height() - oy, (pat_dy + pat_h) if pat_h > 0 else (im.height() - oy), 40)
            sc = min(avail_w / max(1.0, max_x - min_x), avail_h / max(1.0, max_y - min_y), 2.0)
            cx = (self.width() - (max_x - min_x) * sc) * 0.5 - min_x * sc
            cy = (self.height() - (max_y - min_y) * sc) * 0.5 - min_y * sc

            if pat_w > 0 and pat_h > 0:
                pr = QtCore.QRectF(cx + pat_dx * sc, cy + pat_dy * sc, pat_w * sc, pat_h * sc)
                painter.fillRect(pr, QtGui.QColor(100, 181, 246, 38))
                painter.setPen(QtGui.QPen(QtGui.QColor("#64B5F6"), 1.2, QtCore.Qt.DashLine))
                painter.drawRect(pr)
            if not im.isNull():
                painter.drawImage(QtCore.QRectF(cx - ox * sc, cy - oy * sc, im.width() * sc, im.height() * sc), im)
            painter.setPen(QtGui.QPen(QtGui.QColor("#ff5c5c"), 1.2))
            painter.drawLine(QtCore.QPointF(cx - 5, cy), QtCore.QPointF(cx + 5, cy))
            painter.drawLine(QtCore.QPointF(cx, cy - 5), QtCore.QPointF(cx, cy + 5))
            painter.end()
            return

        if op == 45 and res is not None:
            sp = res.get_arc11_sprite(43)
            if sp is not None:
                anim_id = int(f.get("p0", 0))
                bpal = res.get_world_boost_palette(self.world_idx) if hasattr(res, "get_world_boost_palette") else 0
                im, _, _ = sp.render_anim_frame_with_origin(anim_id, 0, bpal)
                draw_sprite_centered(im, avail_w, avail_h)
            painter.end()
            return

        if op == 39:
            w = max(20.0, float(f.get("w", 100)))
            h = max(20.0, float(f.get("h", 40)))
            active = int(f.get("active", f.get("p1", 1))) == 1 and int(f.get("delay", f.get("p0", 0))) == 0
            sc = min(avail_w / w, avail_h / h, 2.0)
            rw, rh = w * sc, h * sc
            rx, ry = (self.width() - rw) * 0.5, (self.height() - rh) * 0.5
            rect = QtCore.QRectF(rx, ry, rw, rh)
            col = QtGui.QColor("#FF5252") if active else QtGui.QColor("#B0BEC5")
            fill = QtGui.QColor(col)
            fill.setAlpha(60 if active else 30)
            painter.fillRect(rect, fill)
            painter.setPen(QtGui.QPen(col, 1.5, QtCore.Qt.DashLine))
            painter.drawRect(rect)
            if res is not None:
                lpal = res.get_world_laser_palette(self.world_idx) if hasattr(res, "get_world_laser_palette") else 0
                sp_beam = res.get_arc11_sprite(46)
                if sp_beam is not None:
                    im = sp_beam.render_frame(0, lpal)
                    if not im.isNull():
                        seg_w = max(4.0, im.width() * sc)
                        seg_h = max(4.0, im.height() * sc)
                        if rw >= rh:
                            cx = rx
                            while cx < rx + rw:
                                draw_w = min(seg_w, rx + rw - cx)
                                painter.drawImage(QtCore.QRectF(cx, ry, draw_w, seg_h), im)
                                cx += seg_w
                        else:
                            rot_im = im.transformed(QtGui.QTransform().rotate(90))
                            cy = ry
                            while cy < ry + rh:
                                draw_h = min(seg_w, ry + rh - cy)
                                painter.drawImage(QtCore.QRectF(rx, cy, seg_h, draw_h), rot_im)
                                cy += seg_w
            painter.setPen(QtGui.QColor("#FFFFFF"))
            painter.drawText(rect, QtCore.Qt.AlignCenter, "HAZARD / LASER\n%dx%d px%s" % (int(w), int(h), "" if active else " (OFF)"))
            painter.end()
            return

        if op == 40:
            w = max(40.0, float(f.get("w", 100)))
            h = max(40.0, float(f.get("h", 90)))
            sc = min(avail_w / w, avail_h / h, 2.0)
            rw, rh = w * sc, h * sc
            rect = QtCore.QRectF((self.width() - rw) * 0.5, (self.height() - rh) * 0.5, rw, rh)
            painter.fillRect(rect, QtGui.QColor(0, 229, 255, 40))
            painter.setPen(QtGui.QPen(QtGui.QColor("#00E5FF"), 1.5, QtCore.Qt.DashLine))
            painter.drawRect(rect)
            if res is not None:
                im = res.get_arc11_frame_image(53, 0, 0)
                draw_sprite_centered(im, rw, rh)
            painter.end()
            return

        if op == 3 and res is not None:
            sub_id = int(f.get("p0", 0))
            sub = self.door_subgrids.get(sub_id)
            if sub and sub.get("grid"):
                sw = max(1, int(sub.get("width", 1))) * tp
                sh = max(1, int(sub.get("height", 1))) * tp
                sc = min(avail_w / sw, avail_h / sh, 2.0)
                ox = (self.width() - sw * sc) * 0.5
                oy = (self.height() - sh * sc) * 0.5
                pal = res.get_world_palette(self.world_idx)
                for bc, br, tid, bw_c, bh_c in res.extract_bricks_from_grid(sub["grid"]):
                    pm = res.get_brick_pixmap(tid, bw_c, bh_c, pal)
                    r = QtCore.QRectF(ox + bc * tp * sc, oy + br * tp * sc, bw_c * tp * sc, bh_c * tp * sc)
                    if not pm.isNull():
                        painter.drawPixmap(r.toRect(), pm)
                    else:
                        painter.fillRect(r, QtGui.QColor("#4ea8de"))
                painter.end()
                return

        w = float(f.get("w", 0))
        h = float(f.get("h", 0))
        if w > 0 and h > 0:
            sc = min(avail_w / w, avail_h / h, 2.0)
            rw, rh = max(12.0, w * sc), max(12.0, h * sc)
            rect = QtCore.QRectF((self.width() - rw) * 0.5, (self.height() - rh) * 0.5, rw, rh)
            col = {80: "#80CBC4", 52: "#FFD54F", 36: "#90CAF9", 54: "#BA68C8", 83: "#BA68C8"}.get(op, "#B0BEC5")
            qc = QtGui.QColor(col)
            fill = QtGui.QColor(qc)
            fill.setAlpha(42)
            painter.fillRect(rect, fill)
            painter.setPen(QtGui.QPen(qc, 1.5, QtCore.Qt.DashLine))
            painter.drawRect(rect)
            painter.setPen(QtGui.QColor("#FFFFFF"))
            painter.drawText(rect, QtCore.Qt.AlignCenter, "OP%02d\n%dx%d px" % (op, int(w), int(h)))
        else:
            painter.setPen(QtGui.QColor("#8E99A8"))
            painter.drawText(self.rect(), QtCore.Qt.AlignCenter, "OP%02d\n@(%s, %s)" % (op, f.get("x", "-"), f.get("y", "-")))
        painter.end()


class FullEventPreviewWidget(QtWidgets.QWidget):
    """Container widget with info header + _FullEventPreviewCanvas for EventEditorDialog."""

    def __init__(
        self,
        resolver: Any = None,
        door_subgrids: Optional[Dict[int, Dict[str, Any]]] = None,
        world_idx: int = 0,
        tile_px: int = 20,
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.lbl_info = QtWidgets.QLabel("Preview")
        self.lbl_info.setStyleSheet("color: #9aa4b2; font-size: 11px;")
        self.canvas = _FullEventPreviewCanvas(self)
        self.canvas.resolver = resolver
        self.canvas.door_subgrids = door_subgrids or {}
        self.canvas.world_idx = int(world_idx)
        self.canvas.tile_px = max(1, int(tile_px))

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(6, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(self.lbl_info)
        layout.addWidget(self.canvas, 1)

    def set_event(self, opcode: int, fields: Dict[str, Any]) -> None:
        self.canvas.opcode = int(opcode)
        self.canvas.fields = dict(fields)
        if opcode == 48:
            et = int(fields.get("enemy_type", fields.get("p1", 0)))
            name = _PREVIEW_ENEMY_SPRITES.get(et, (60, 1, "Type %d" % et))[2]
            self.lbl_info.setText("OP48 %s | Patrol %sx%s" % (name, fields.get("patrol_w", 0), fields.get("patrol_h", 0)))
        elif opcode == 39:
            self.lbl_info.setText("OP39 Hazard Laser | %sx%s px" % (fields.get("w", 0), fields.get("h", 0)))
        elif opcode == 80:
            self.lbl_info.setText("OP80 Trigger -> Script #%s" % fields.get("script_id", 0))
        elif opcode == 45:
            self.lbl_info.setText("OP45 Boost Arrow | Angle #%s" % fields.get("p0", 0))
        else:
            self.lbl_info.setText("OP%02d Preview" % opcode)
        self.canvas.update()
