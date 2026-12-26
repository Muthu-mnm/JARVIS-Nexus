"""Skydive-style dedicated Agent Mouse Pointer & Click Ripple overlay (no animated border)."""

from __future__ import annotations

import time

from PyQt6.QtCore import QPointF, QRect, QRectF, Qt, QTimer
from PyQt6.QtGui import (
    QColor,
    QFontMetricsF,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PyQt6.QtWidgets import QApplication, QWidget

from gui.style import px_font
from gui.theme import C


def _fullscreen_rect() -> QRect | None:
    """Return the full primary screen geometry in Qt logical coordinates."""
    screen = QApplication.primaryScreen()
    if screen is not None:
        return screen.geometry()
    return None


class AgentBorderOverlay(QWidget):
    """Click-through overlay drawing the dedicated Skydive AI mouse pointer & click ripples.

    Never draws an animated border around the screen; shows a distinct glowing
    agent cursor + pill tag + target ripples wherever the agent acts.
    """

    _SPOT_DURATION = 0.90
    _POINTER_LINGER = 1.05

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

        self._active = False
        self._has_pointer = False
        self._cur_x = 0.0
        self._cur_y = 0.0
        self._target_x = 0.0
        self._target_y = 0.0
        self._label = ""
        self._last_pointer_ts = 0.0
        self._spots: list[tuple[float, float, str, float]] = []
        self._timer = QTimer(self)
        self._timer.setInterval(25)  # ~40 fps
        self._timer.timeout.connect(self._tick)

    def _pointer_visible(self, now: float) -> bool:
        if not self._has_pointer:
            return False
        if self._active:
            return True
        return (now - self._last_pointer_ts) < self._POINTER_LINGER

    def _ensure_running(self) -> None:
        now = time.monotonic()
        if self._pointer_visible(now) or self._spots:
            self._sync_geometry()
            self.show()
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()
            self.hide()

    def set_active(self, active: bool) -> None:
        self._active = bool(active)
        if not self._active and self._has_pointer:
            self._last_pointer_ts = time.monotonic()
        self._ensure_running()

    def move_pointer(self, x: int, y: int, label: str = "") -> None:
        """Move the dedicated Skydive agent cursor toward (x, y) with optional badge."""
        now = time.monotonic()
        fx, fy = float(x), float(y)
        if not self._has_pointer:
            self._cur_x, self._cur_y = fx, fy
        self._target_x, self._target_y = fx, fy
        self._has_pointer = True
        self._label = (label or "JARVIS")[:32]
        self._last_pointer_ts = now
        self._ensure_running()

    def show_spot(self, x: int, y: int, label: str = "") -> None:
        """Move agent pointer to (x, y) and flash an expanding click ripple."""
        now = time.monotonic()
        self.move_pointer(x, y, label=label or "Click")
        self._spots = [s for s in self._spots if (now - s[3]) < self._SPOT_DURATION]
        self._spots.append((float(x), float(y), (label or "")[:36], now))
        self._ensure_running()

    def _sync_geometry(self) -> None:
        r = _fullscreen_rect()
        if r is not None and r != self.geometry():
            self.setGeometry(r)

    def _tick(self) -> None:
        now = time.monotonic()
        if self._spots:
            self._spots = [s for s in self._spots if (now - s[3]) < self._SPOT_DURATION]
        if self._has_pointer:
            self._cur_x += (self._target_x - self._cur_x) * 0.44
            self._cur_y += (self._target_y - self._cur_y) * 0.44
        if not self._pointer_visible(now) and not self._spots:
            self._has_pointer = False
            self._ensure_running()
            return
        self._sync_geometry()
        self.update()

    def paintEvent(self, _) -> None:
        now = time.monotonic()
        show_ptr = self._pointer_visible(now)
        if not show_ptr and not self._spots:
            return
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w, h = self.width(), self.height()
        if w < 20 or h < 20:
            return

        pri = QColor(C.PRI)
        acc = QColor(C.ACC)
        origin_x, origin_y = self.x(), self.y()

        # Expanding monochrome click ripples (compact)
        for sx, sy, lbl, t0 in self._spots:
            age = (now - t0) / self._SPOT_DURATION
            if age < 0.0 or age >= 1.0:
                continue
            ease = 1.0 - (1.0 - age) ** 3
            fade = max(0.0, 1.0 - age)
            lx, ly = sx - origin_x, sy - origin_y

            r_outer = 4.0 + 16.0 * ease
            ring_dark = QColor(12, 12, 15, int(210 * fade))
            ring_light = QColor(255, 255, 255, int(185 * fade))

            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(ring_light, 2.2))
            p.drawEllipse(QPointF(lx, ly), r_outer, r_outer)
            p.setPen(QPen(ring_dark, 1.2))
            p.drawEllipse(QPointF(lx, ly), r_outer, r_outer)

            p.setBrush(QColor(8, 8, 10, int(225 * fade)))
            p.setPen(QPen(ring_light, 0.9))
            p.drawEllipse(QPointF(lx, ly), 2.3, 2.3)

        # Compact OpenAI Skydive-style Black Agent Mouse Pointer
        if show_ptr:
            ptr_fade = 1.0 if self._active else max(
                0.0, 1.0 - max(0.0, now - self._last_pointer_ts) / self._POINTER_LINGER
            )
            px = self._cur_x - origin_x
            py = self._cur_y - origin_y

            # Tight subtle shadow
            shadow = QRadialGradient(QPointF(px + 4.5, py + 7.5), 11.0)
            shadow.setColorAt(0.0, QColor(0, 0, 0, int(85 * ptr_fade)))
            shadow.setColorAt(0.7, QColor(0, 0, 0, int(22 * ptr_fade)))
            shadow.setColorAt(1.0, QColor(0, 0, 0, 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(shadow)
            p.drawEllipse(QPointF(px + 4.5, py + 7.5), 11.0, 11.0)

            # Crisp 16px tall black Skydive pointer silhouette
            poly = QPolygonF([
                QPointF(px, py),
                QPointF(px + 1.0, py + 14.5),
                QPointF(px + 4.6, py + 11.0),
                QPointF(px + 7.4, py + 16.0),
                QPointF(px + 9.4, py + 15.0),
                QPointF(px + 6.6, py + 10.0),
                QPointF(px + 11.4, py + 9.4),
            ])
            cursor_path = QPainterPath()
            cursor_path.addPolygon(poly)
            cursor_path.closeSubpath()

            p.setBrush(QColor(6, 6, 8, int(248 * ptr_fade)))
            p.setPen(QPen(QColor(255, 255, 255, int(225 * ptr_fade)), 1.15,
                          Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPath(cursor_path)

            if self._label:
                font = px_font(8.5, spacing=0.3)
                p.setFont(font)
                fm = QFontMetricsF(font)
                tw = fm.horizontalAdvance(self._label) + 10.0
                th = fm.height() + 5.0
                bx = min(max(6.0, px + 13.0), max(6.0, w - tw - 6.0))
                by = min(max(6.0, py + 12.0), max(6.0, h - th - 6.0))
                pill = QRectF(bx, by, tw, th)
                p.setBrush(QColor(10, 10, 12, int(228 * ptr_fade)))
                p.setPen(QPen(QColor(255, 255, 255, int(95 * ptr_fade)), 0.9))
                p.drawRoundedRect(pill, 5.5, 5.5)
                p.setPen(QColor(246, 248, 250, int(242 * ptr_fade)))
                p.drawText(pill, Qt.AlignmentFlag.AlignCenter, self._label)
