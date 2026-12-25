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
    for _, _, tid, bw, bh in resolver.extract_bricks_from_grid(grid):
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
        scale = min(max(20.0, self.width() - pad * 2.0) / bw, max(20.0, self.height() - pad * 2.0) / bh)
        ox = (self.width() - bw * scale) * 0.5
        oy = (self.height() - bh * scale) * 0.5

        board_rect = QtCore.QRectF(ox, oy, bw * scale, bh * scale)
        painter.fillRect(board_rect, QtGui.QColor("#20242c"))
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
            painter.drawLine(QtCore.QPointF(pivot.x(), oy), QtCore.QPointF(pivot.x(), oy + bh * scale))
        elif self.mode == 1:
            painter.drawLine(QtCore.QPointF(ox, pivot.y()), QtCore.QPointF(ox + bw * scale, pivot.y()))

        specs = self._active_brick_specs()
        n = len(specs)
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
