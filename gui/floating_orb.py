"""Minimal always-on-top Skydive-style floating mascot orb + upward chat drawer."""

from __future__ import annotations

import math
import os
from typing import Callable, Optional

from PyQt6.QtCore import QEvent, QLineF, QPoint, QPointF, QRectF, QSize, Qt, QTimer
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from gui.style import px_font, scroll_css, with_alpha
from gui.theme import C


def _qcol(hex_str: str, alpha: int = 255) -> QColor:
    c = QColor(hex_str)
    c.setAlpha(alpha)
    return c


class _MiniOrb(QWidget):
    """Animated expressive wavy-blob AI mascot indicator (draggable)."""

    def __init__(self, on_restore: Optional[Callable[[], None]] = None, parent=None):
        super().__init__(parent)
        self.setFixedSize(42, 42)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("Drag to move • Double-click to toggle chat • Right-click for menu")
        self._on_restore = on_restore
        self._state = "ONLINE"
        self._muted = False
        self._phase = 0.0
        self._happy_until = 0.0
        self._drag_pos: Optional[QPoint] = None

        self._timer = QTimer(self)
        self._timer.setInterval(25)  # ~40 fps for smooth organic motion
        self._timer.timeout.connect(self._step)
        self._timer.start()

    def set_state(self, state: str, muted: bool = False) -> None:
        self._state = (state or "ONLINE").upper()
        self._muted = muted

    def trigger_happy(self, cycles: float = 4.5) -> None:
        self._happy_until = self._phase + cycles

    def _step(self) -> None:
        speed = 0.055
        if self._state == "SPEAKING":
            speed = 0.12
        elif self._state in ("THINKING", "PROCESSING"):
            speed = 0.14
        elif self._state == "LISTENING":
            speed = 0.075
        elif self._muted or self._state == "SLEEPING":
            speed = 0.03
        self._phase += speed
        if self._phase > 10000.0:
            rem = self._phase % math.tau
            self._happy_until = max(0.0, self._happy_until - (self._phase - rem))
            self._phase = rem
        if self.isVisible():
            self.update()

    def _palette(self) -> tuple[QColor, QColor, QColor]:
        """(highlight, mid, deep) colors matching the glossy 3D mascot look."""
        if self._muted or self._state == "SLEEPING":
            return QColor("#d98da6"), QColor("#9e3e60"), QColor("#571c31")
        if self._state == "SPEAKING":
            return QColor("#a5c8ff"), QColor("#4d6dff"), QColor("#2439b5")
        if self._state in ("THINKING", "PROCESSING"):
            return QColor("#bfa8ff"), QColor("#6c4ef2"), QColor("#39229e")
        if self._state == "LISTENING":
            return QColor("#8ff2d8"), QColor("#24b89b"), QColor("#0e6b62")
        return QColor("#9bb2ff"), QColor("#4865eb"), QColor("#2638ab")

    def _blob_path(self, cx: float, cy: float, r: float, sx: float, sy: float,
                   wave_amp: float, rot: float) -> QPainterPath:
        """Smooth wavy organic blob outline (8 lobes, cubic spline)."""
        n = 64
        pts: list[tuple[float, float]] = []
        for i in range(n):
            theta = (i / n) * math.tau
            ripple = (
                1.0
                + wave_amp * math.sin(8.0 * theta + self._phase * 1.4)
                + (wave_amp * 0.35) * math.cos(3.0 * theta - self._phase * 0.9)
            )
            lx = r * ripple * math.cos(theta) * sx
            ly = r * ripple * math.sin(theta) * sy
            rx = lx * math.cos(rot) - ly * math.sin(rot)
            ry = lx * math.sin(rot) + ly * math.cos(rot)
            pts.append((cx + rx, cy + ry))

        path = QPainterPath()
        m0x = (pts[-1][0] + pts[0][0]) * 0.5
        m0y = (pts[-1][1] + pts[0][1]) * 0.5
        path.moveTo(m0x, m0y)
        for i in range(n):
            p1 = pts[i]
            p2 = pts[(i + 1) % n]
            mx = (p1[0] + p2[0]) * 0.5
            my = (p1[1] + p2[1]) * 0.5
            path.quadTo(p1[0], p1[1], mx, my)
        path.closeSubpath()
        return path

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        t = self._phase
        cx = self.width() / 2.0
        cy = self.height() / 2.0 + 0.5 * math.sin(t * 1.2)
        base_r = min(self.width(), self.height()) * 0.40

        sx, sy, rot, wave_amp = 1.0, 1.0, 0.0, 0.085
        if self._muted or self._state == "SLEEPING":
            sx = 1.04 + 0.02 * math.sin(t)
            sy = 0.94 - 0.02 * math.sin(t)
            wave_amp = 0.055
        elif self._state == "SPEAKING":
            bounce = abs(math.sin(t * 2.0))
            sx = 0.95 - 0.05 * bounce
            sy = 1.03 + 0.12 * bounce
            wave_amp = 0.10
        elif self._state in ("THINKING", "PROCESSING"):
            rot = 0.14 * math.sin(t * 1.5)
            sx = 1.02 + 0.04 * math.sin(t * 1.8)
            sy = 0.98 - 0.04 * math.sin(t * 1.8)
            wave_amp = 0.105
        else:
            cycle = t % 12.0
            if 2.8 < cycle < 4.4:
                stretch = math.sin(((cycle - 2.8) / 1.6) * math.pi)
                sx = 1.0 - 0.10 * stretch
                sy = 1.0 + 0.14 * stretch
            else:
                sx = 1.0 + 0.03 * math.sin(t * 1.3)
                sy = 1.0 - 0.03 * math.sin(t * 1.3)
            rot = 0.09 * math.sin(t * 0.7)

        c_hi, c_mid, c_deep = self._palette()

        glow = QRadialGradient(cx, cy, base_r * 1.32)
        glow.setColorAt(0.0, QColor(c_mid.red(), c_mid.green(), c_mid.blue(), 80))
        glow.setColorAt(1.0, QColor(c_mid.red(), c_mid.green(), c_mid.blue(), 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(QPointF(cx, cy), base_r * 1.32, base_r * 1.32)

        blob = self._blob_path(cx, cy, base_r, sx, sy, wave_amp, rot)
        body_grad = QRadialGradient(cx - base_r * 0.35, cy - base_r * 0.38, base_r * 1.55)
        body_grad.setColorAt(0.0, c_hi)
        body_grad.setColorAt(0.45, c_mid)
        body_grad.setColorAt(1.0, c_deep)
        p.setBrush(body_grad)
        p.setPen(QPen(QColor(255, 255, 255, 40), 0.7))
        p.drawPath(blob)

        eye_sep = base_r * 0.31
        look_x = 0.0
        look_y = 0.0
        eye_w = base_r * 0.16
        eye_h_l = base_r * 0.34
        eye_h_r = base_r * 0.34
        mode = "oval"

        cycle = t % 12.0
        blink_phase = t % 5.2
        if self._muted or self._state == "SLEEPING" or blink_phase > 4.95:
            mode = "slit"
        elif t < self._happy_until or (4.6 < cycle < 6.1) or (8.6 < cycle < 9.9):
            mode = "happy"
        elif self._state == "SPEAKING":
            mode = "oval"
            eye_h_l = eye_h_r = base_r * (0.36 + 0.06 * abs(math.sin(t * 2.0)))
        elif self._state in ("THINKING", "PROCESSING"):
            look_x = base_r * 0.15 * math.sin(t * 1.3)
            look_y = -base_r * 0.06
            eye_h_l = base_r * 0.24
            eye_h_r = base_r * 0.34
        else:
            look_x = base_r * 0.10 * math.sin(t * 0.75)
            if 6.2 < cycle < 7.8:
                eye_h_l = base_r * 0.22
                eye_h_r = base_r * 0.33

        p.save()
        p.translate(cx + look_x, cy + look_y)
        p.rotate(math.degrees(rot) * 0.65)

        if mode == "happy":
            arc_pen = QPen(QColor(255, 255, 255, 245), max(1.8, base_r * 0.11))
            arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(arc_pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            aw = base_r * 0.26
            ah = base_r * 0.22
            for sx_eye in (-eye_sep, eye_sep):
                p.drawArc(QRectF(sx_eye - aw * 0.5, -ah * 0.35, aw, ah), 20 * 16, 140 * 16)
        elif mode == "slit":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 235))
            sw = base_r * 0.24
            sh = max(1.8, base_r * 0.09)
            for sx_eye in (-eye_sep, eye_sep):
                p.drawRoundedRect(QRectF(sx_eye - sw * 0.5, -sh * 0.5, sw, sh), sh * 0.5, sh * 0.5)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 248))
            p.drawRoundedRect(
                QRectF(-eye_sep - eye_w * 0.5, -eye_h_l * 0.5, eye_w, eye_h_l),
                eye_w * 0.5, eye_w * 0.5,
            )
            p.drawRoundedRect(
                QRectF(eye_sep - eye_w * 0.5, -eye_h_r * 0.5, eye_w, eye_h_r),
                eye_w * 0.5, eye_w * 0.5,
            )
        p.restore()
        p.end()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.window().frameGeometry().topLeft()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_pos is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.window().move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._drag_pos = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._on_restore:
            self._on_restore()
            event.accept()


class _MiniMicButton(QPushButton):
    """Crisp circular mic toggle button for the floating orb bar."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(30, 30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setToolTip("Toggle microphone  [F4]")
        self.setFlat(True)
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")
        self._muted = False

    def set_muted(self, muted: bool) -> None:
        if self._muted != muted:
            self._muted = muted
            self.update()

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        col = _qcol(C.MUTED_C if self._muted else C.GREEN, 235)
        cx, cy = self.width() / 2.0, self.height() / 2.0

        bg_alpha = 64 if self.underMouse() else 28
        p.setBrush(_qcol(C.MUTED_C if self._muted else C.GREEN, bg_alpha))
        p.setPen(QPen(_qcol(C.MUTED_C if self._muted else C.GREEN, 120 if self.underMouse() else 60), 1.0))
        p.drawEllipse(QRectF(1.5, 1.5, self.width() - 3.0, self.height() - 3.0))

        pen = QPen(col, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(cx - 2.8, cy - 6.0, 5.6, 8.2), 2.8, 2.8)
        p.drawArc(QRectF(cx - 5.2, cy - 3.0, 10.4, 8.2), 180 * 16, 180 * 16)
        p.drawLine(QLineF(cx, cy + 5.2, cx, cy + 7.6))
        p.drawLine(QLineF(cx - 2.8, cy + 7.6, cx + 2.8, cy + 7.6))

        if self._muted:
            slash_pen = QPen(_qcol(C.RED, 240), 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            p.setPen(slash_pen)
            p.drawLine(QLineF(cx - 5.8, cy + 5.8, cx + 5.8, cy - 5.8))
        p.end()


class _MiniActionBtn(QPushButton):
    """Crisp vector icon button for send / chevron / close in the orb bar."""

    def __init__(self, kind: str, size: int = 26, tooltip: str = "", parent=None):
        super().__init__(parent)
        self._kind = kind
        self._up = False
        self._active = False
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        if tooltip:
            self.setToolTip(tooltip)
        self.setFlat(True)
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")

    def set_kind(self, kind: str, up: bool = False) -> None:
        self._kind = kind
        self._up = up
        self.update()

    def set_active(self, active: bool) -> None:
        if self._active != active:
            self._active = active
            self.update()

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        cx, cy = W / 2.0, H / 2.0
        hot = self.underMouse()

        if self._kind == "close":
            col = _qcol(C.MUTED_C if hot else C.TEXT_DIM, 230 if hot else 180)
        elif self._kind == "send":
            col = _qcol(C.PRI if (self._active or hot) else C.TEXT_DIM, 240 if self._active else 140)
        else:
            col = _qcol(C.WHITE if hot else C.PRI, 235 if hot else 200)

        if hot or (self._kind == "send" and self._active):
            bg_c = C.MUTED_C if self._kind == "close" else C.PRI
            p.setBrush(with_alpha(bg_c, 0.22 if hot else 0.14))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QRectF(1.0, 1.0, W - 2.0, H - 2.0))

        pen = QPen(col, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)

        if self._kind == "chevron":
            dy = -2.2 if self._up else 2.2
            p.drawPolyline(QPolygonF([
                QPointF(cx - 4.5, cy - dy),
                QPointF(cx, cy + dy),
                QPointF(cx + 4.5, cy - dy),
            ]))
        elif self._kind == "close":
            p.drawLine(QLineF(cx - 3.8, cy - 3.8, cx + 3.8, cy + 3.8))
            p.drawLine(QLineF(cx + 3.8, cy - 3.8, cx - 3.8, cy + 3.8))
        elif self._kind == "send":
            p.setBrush(QBrush(col))
            p.drawPolygon(QPolygonF([
                QPointF(cx - 4.5, cy - 5.0),
                QPointF(cx + 5.5, cy),
                QPointF(cx - 4.5, cy + 5.0),
                QPointF(cx - 2.2, cy),
            ]))
        p.end()


class _OrbBubble(QWidget):
    """Compact glass chat bubble inside the Floating Orb drawer."""

    def __init__(self, who: str, text: str, parent=None):
        super().__init__(parent)
        self._is_user = who.lower() == "you"
        sp = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        sp.setHeightForWidth(True)
        self.setSizePolicy(sp)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(32 if self._is_user else 2, 1, 2 if self._is_user else 22, 1)
        self._outer = outer

        card = QWidget(self)
        self._card = card
        lay = QVBoxLayout(card)
        lay.setContentsMargins(10, 6, 10, 7)
        lay.setSpacing(2)
        self._card_lay = lay

        lbl_who = QLabel(who.upper())
        lbl_who.setFont(px_font(8.5, QFont.Weight.DemiBold, spacing=1.1))
        lbl_who.setStyleSheet(f"color: {C.PRI if self._is_user else C.GREEN}; background: transparent;")
        self._lbl_who = lbl_who
        lay.addWidget(lbl_who)

        lbl_body = QLabel(text)
        lbl_body.setWordWrap(True)
        lbl_body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lbl_body.setFont(px_font(11.5))
        lbl_body.setStyleSheet(f"color: {C.WHITE if self._is_user else C.TEXT}; background: transparent;")
        self._lbl_body = lbl_body
        lay.addWidget(lbl_body)

        outer.addWidget(card)
        card.installEventFilter(self)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        om = self._outer.contentsMargins()
        lm = self._card_lay.contentsMargins()
        body_w = max(80, width - om.left() - om.right() - lm.left() - lm.right())
        who_h = self._lbl_who.sizeHint().height()
        body_h = self._lbl_body.heightForWidth(body_w)
        if body_h <= 0:
            body_h = self._lbl_body.sizeHint().height()
        return max(
            24,
            om.top() + om.bottom() + lm.top() + lm.bottom()
            + self._card_lay.spacing() + who_h + body_h,
        )

    def sizeHint(self) -> QSize:
        w = self.width() if self.width() > 60 else 330
        return QSize(w, self.heightForWidth(w))

    def set_text(self, text: str) -> None:
        self._lbl_body.setText(text)
        self.updateGeometry()

    def eventFilter(self, obj, event):
        if obj is self._card and event.type() == QEvent.Type.Paint:
            p = QPainter(self._card)
            if p.isActive():
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                r = QRectF(0.5, 0.5, self._card.width() - 1, self._card.height() - 1)
                if self._is_user:
                    p.setBrush(QBrush(with_alpha(C.PRI, 0.16)))
                    p.setPen(QPen(with_alpha(C.PRI, 0.38), 1.0))
                else:
                    p.setBrush(QBrush(with_alpha(C.BG, 0.65)))
                    p.setPen(QPen(with_alpha(C.PRI, 0.22), 1.0))
                p.drawRoundedRect(r, 11.0, 11.0)
                p.end()
            return True
        return False


class FloatingOrbWindow(QWidget):
    """Sleek Skydive-style always-on-top frosted glass orb + upward chat drawer."""

    def __init__(
        self,
        on_submit: Callable[[str], None],
        on_restore: Optional[Callable[[], None]] = None,
        on_toggle_mute: Optional[Callable[[], None]] = None,
        on_menu_action: Optional[Callable[[str], None]] = None,
        parent=None,
    ):
        super().__init__(parent)
        self._on_submit = on_submit
        self._on_restore = on_restore
        self._on_menu_action = on_menu_action
        self._positioned = False
        self._state = "ONLINE"
        self._muted = False

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedWidth(368)
        self.setMinimumHeight(56)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Upward Chat Drawer (hidden when collapsed) ────────────────────────
        self._drawer = QWidget(self)
        self._drawer.setStyleSheet("background: transparent;")
        d_lay = QVBoxLayout(self._drawer)
        d_lay.setContentsMargins(12, 10, 12, 6)
        d_lay.setSpacing(6)

        d_hdr = QHBoxLayout()
        d_hdr.setContentsMargins(2, 0, 2, 0)
        d_hdr.setSpacing(6)
        self._status_lbl = QLabel("●  ONLINE")
        self._status_lbl.setFont(px_font(9, QFont.Weight.DemiBold, spacing=1.3))
        self._status_lbl.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        d_hdr.addWidget(self._status_lbl)

        self._screen_lbl = QLabel("SCREEN LIVE")
        self._screen_lbl.setFont(px_font(8.5, QFont.Weight.DemiBold, spacing=1.0))
        self._screen_lbl.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        d_hdr.addWidget(self._screen_lbl)
        d_hdr.addStretch()

        clear_btn = QPushButton("Clear")
        clear_btn.setFixedHeight(20)
        clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        clear_btn.setFont(px_font(9, QFont.Weight.DemiBold))
        clear_btn.setStyleSheet(
            f"QPushButton {{ color: {C.TEXT_DIM}; background: transparent; border: none; padding: 0 6px; }}"
            f"QPushButton:hover {{ color: {C.WHITE}; }}"
        )
        clear_btn.clicked.connect(self._clear_history)
        d_hdr.addWidget(clear_btn)
        d_lay.addLayout(d_hdr)

        self._scroll = QScrollArea(self._drawer)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }" + scroll_css())
        self._scroll.viewport().setStyleSheet("background: transparent;")

        self._chat_box = QWidget()
        self._chat_box.setStyleSheet("background: transparent;")
        self._chat_lay = QVBoxLayout(self._chat_box)
        self._chat_lay.setContentsMargins(0, 2, 2, 2)
        self._chat_lay.setSpacing(6)
        self._chat_lay.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._scroll.setWidget(self._chat_box)
        d_lay.addWidget(self._scroll)

        self._empty_lbl = QLabel("Ask a question or speak into the mic.")
        self._empty_lbl.setFont(px_font(10.5))
        self._empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent; padding: 8px 0;")
        self._chat_lay.addWidget(self._empty_lbl)

        self._drawer.hide()
        root.addWidget(self._drawer)

        # Compatibility alias for any caller inspecting _resp
        self._resp = self._drawer

        # ── Bottom Pill Bar ───────────────────────────────────────────────────
        bar = QWidget(self)
        bar.setFixedHeight(56)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(8, 6, 10, 6)
        layout.setSpacing(6)

        self._orb = _MiniOrb(on_restore=self._on_orb_double_click, parent=bar)
        layout.addWidget(self._orb)

        self._input = QLineEdit(bar)
        self._input.setPlaceholderText("Ask JARVIS…")
        self._input.setFont(px_font(12.5))
        self._input.setStyleSheet(
            f"""
            QLineEdit {{
                background: transparent;
                color: {C.WHITE};
                border: none;
                padding: 2px 4px;
                selection-background-color: {C.PRI_GHO};
            }}
            """
        )
        self._input.textChanged.connect(lambda t: self._send_btn.set_active(bool(t.strip())))
        self._input.returnPressed.connect(self._submit)
        layout.addWidget(self._input, stretch=1)

        self._send_btn = _MiniActionBtn("send", 26, "Send  [Enter]", bar)
        self._send_btn.clicked.connect(self._submit)
        layout.addWidget(self._send_btn)

        self._mic = _MiniMicButton(bar)
        self._on_toggle_mute = on_toggle_mute
        self._mic.clicked.connect(self._handle_mic_click)
        layout.addWidget(self._mic)

        self._expand_btn = _MiniActionBtn("chevron", 24, "Expand / collapse chat", bar)
        self._expand_btn.set_kind("chevron", up=True)
        self._expand_btn.clicked.connect(self._toggle_expand)
        layout.addWidget(self._expand_btn)

        self._hide_btn = _MiniActionBtn("close", 24, "Hide floating orb  [Ctrl+Alt+J]", bar)
        self._hide_btn.clicked.connect(self.dismiss)
        layout.addWidget(self._hide_btn)

        root.addWidget(bar)

        self._history: list[str] = []
        self._bubbles: list[QWidget] = []
        self._stream_bubbles: dict[str, _OrbBubble] = {}
        self._expanded = False
        self._user_hidden = False
        self._drag_pos: Optional[QPoint] = None

        self.adjustSize()

    def _handle_mic_click(self) -> None:
        if self._on_toggle_mute:
            self._on_toggle_mute()
        self._mic.update()

    def _on_orb_double_click(self) -> None:
        self._toggle_expand()
        self.focus_input()

    def focus_input(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()
        self._input.setFocus()

    def contextMenuEvent(self, event) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(
            f"QMenu {{ background: {C.BG}; color: {C.WHITE}; border: 1px solid {C.BORDER_B}; padding: 4px; }}"
            f"QMenu::item {{ padding: 6px 14px; border-radius: 6px; }}"
            f"QMenu::item:selected {{ background: {C.PRI_GHO}; color: {C.PRI}; }}"
        )
        act_chat = menu.addAction("Collapse Chat" if self._expanded else "Expand Chat")
        act_mute = menu.addAction("Unmute Mic" if self._mic._muted else "Mute Mic")
        act_prac = menu.addAction("English Practice Studio")
        menu.addSeparator()
        settings = menu.addMenu("Settings")
        act_audio = settings.addAction("Audio Devices")
        act_prov = settings.addAction("Engine & Providers")
        act_cust = settings.addAction("Customise Assistant")
        act_mem = settings.addAction("Memory")
        act_plug = settings.addAction("Plugins")
        act_dash = menu.addAction("Open Full Dashboard")
        menu.addSeparator()
        act_hide = menu.addAction("Hide Orb  [Ctrl+Alt+J]")
        act_reload = menu.addAction("Reload JARVIS")
        act_quit = menu.addAction("Quit JARVIS")

        chosen = menu.exec(event.globalPos())
        if chosen is None:
            return
        if chosen is act_chat:
            self._toggle_expand()
        elif chosen is act_mute:
            self._handle_mic_click()
        elif chosen is act_hide:
            self.dismiss()
        elif self._on_menu_action:
            mapping = {
                act_prac: "practice",
                act_audio: "audio",
                act_prov: "providers",
                act_cust: "customize",
                act_mem: "memory",
                act_plug: "plugins",
                act_dash: "dashboard",
                act_reload: "reload",
                act_quit: "quit",
            }
            cmd = mapping.get(chosen)
            if cmd:
                self._on_menu_action(cmd)

    def dismiss(self) -> None:
        self._user_hidden = True
        self.hide()

    def _resize_keep_on_screen(self) -> None:
        old_bottom = self.y() + self.height()
        self.adjustSize()
        screen = QApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            nx = max(geo.left() + 8, min(self.x(), geo.right() - self.width() - 8))
            ny = old_bottom - self.height() if self._positioned else self.y()
            ny = max(geo.top() + 8, min(ny, geo.bottom() - self.height() - 8))
            self.move(nx, ny)

    def _toggle_expand(self) -> None:
        self._expanded = not self._expanded
        self._expand_btn.set_kind("chevron", up=not self._expanded)
        if self._expanded:
            self._refresh_history_view()
        else:
            self._drawer.hide()
            self._resize_keep_on_screen()

    def _measure_chat_height(self, viewport_w: Optional[int] = None) -> int:
        if not self._bubbles:
            return 42
        m = self._chat_lay.contentsMargins()
        sp = self._chat_lay.spacing()
        if viewport_w is not None and viewport_w > 60:
            avail_w = max(160, viewport_w - m.left() - m.right())
            total = m.top() + m.bottom() + sp * max(0, len(self._bubbles) - 1)
            for b in self._bubbles:
                total += b.heightForWidth(avail_w)
            return max(42, total)

        w_full = self._scroll.viewport().width()
        if w_full <= 60:
            w_full = max(240, self.width() - 24)
        avail_full = max(160, w_full - m.left() - m.right())
        total = m.top() + m.bottom() + sp * max(0, len(self._bubbles) - 1)
        for b in self._bubbles:
            total += b.heightForWidth(avail_full)
        if total > 220:
            sb_w = max(8, self._scroll.verticalScrollBar().sizeHint().width())
            avail_sb = max(160, w_full - sb_w - m.left() - m.right())
            total = m.top() + m.bottom() + sp * max(0, len(self._bubbles) - 1)
            for b in self._bubbles:
                total += b.heightForWidth(avail_sb)
        return max(42, total)

    def _scroll_to_bottom(self) -> None:
        if self._bubbles:
            vw = self._scroll.viewport().width()
            real_h = self._measure_chat_height(vw if vw > 60 else None)
            if self._chat_box.height() != real_h:
                self._chat_box.setFixedHeight(real_h)
                content_h = min(220, real_h)
                if self._scroll.height() != content_h:
                    self._scroll.setFixedHeight(content_h)
                    self._resize_keep_on_screen()
            self._chat_lay.activate()
        sb = self._scroll.verticalScrollBar()
        if sb is not None:
            sb.setValue(sb.maximum())

    def _clear_history(self) -> None:
        self._history.clear()
        self._stream_bubbles.clear()
        for b in self._bubbles:
            self._chat_lay.removeWidget(b)
            b.hide()
            b.deleteLater()
        self._bubbles.clear()
        self._empty_lbl.show()
        if self._expanded:
            self._refresh_history_view()

    def _append_entry(self, entry: str) -> None:
        self._history.append(entry)
        self._history = self._history[-24:]
        self._empty_lbl.hide()

        head, sep, body = entry.partition(":")
        who = head.strip() if sep else "JARVIS"
        msg = body.strip() if sep else entry.strip()
        bubble = _OrbBubble(who, msg, parent=self._chat_box)
        self._chat_lay.addWidget(bubble)
        self._bubbles.append(bubble)
        while len(self._bubbles) > 24:
            old = self._bubbles.pop(0)
            self._chat_lay.removeWidget(old)
            old.hide()
            old.deleteLater()

    def _refresh_history_view(self) -> None:
        self._drawer.show()
        raw_h = self._measure_chat_height()
        content_h = 42 if not self._bubbles else min(220, raw_h)
        self._chat_box.setFixedHeight(raw_h)
        self._scroll.setFixedHeight(content_h)
        self._chat_lay.activate()
        self._resize_keep_on_screen()
        QTimer.singleShot(0, self._scroll_to_bottom)

    def _submit(self) -> None:
        txt = self._input.text().strip()
        if not txt:
            return
        self._input.clear()
        self._input.setFocus()
        self._append_entry(f"You: {txt}")
        if not self._expanded:
            self._expanded = True
            self._expand_btn.set_kind("chevron", up=False)
        self._refresh_history_view()
        self._on_submit(txt)

    def show_response(self, text: str) -> None:
        clean = (text or "").strip()
        if not clean or "page load unverified" in clean.lower():
            return
        self._append_entry(clean)
        if not self._expanded:
            self._expanded = True
            self._expand_btn.set_kind("chevron", up=False)
        self._refresh_history_view()
        self._orb.trigger_happy()

    def stream_entry(self, speaker: str, text: str, finalize: bool = False) -> None:
        """Create or update a live-streaming chat bubble inside the Floating Orb."""
        clean = (text or "").strip()
        key = "you" if (speaker or "").strip().lower() == "you" else "ai"
        if not clean or "page load unverified" in clean.lower():
            if finalize:
                self._stream_bubbles.pop(key, None)
            return
        self._empty_lbl.hide()
        bubble = self._stream_bubbles.get(key)
        if bubble is None:
            who = "You" if key == "you" else (speaker or "JARVIS").strip()
            bubble = _OrbBubble(who, clean, parent=self._chat_box)
            self._chat_lay.addWidget(bubble)
            self._bubbles.append(bubble)
            self._stream_bubbles[key] = bubble
            while len(self._bubbles) > 24:
                old = self._bubbles.pop(0)
                for k, v in list(self._stream_bubbles.items()):
                    if v is old:
                        self._stream_bubbles.pop(k, None)
                self._chat_lay.removeWidget(old)
                old.hide()
                old.deleteLater()
        else:
            bubble.set_text(clean)

        if not self._expanded:
            self._expanded = True
            self._expand_btn.set_kind("chevron", up=False)
        self._refresh_history_view()

        if finalize:
            self._stream_bubbles.pop(key, None)
            who_label = "You" if key == "you" else (speaker or "JARVIS").strip()
            self._history.append(f"{who_label}: {clean}")
            self._history = self._history[-24:]
            if key == "ai":
                self._orb.trigger_happy()

    def set_state(self, state: str, muted: bool = False) -> None:
        self._state = (state or "ONLINE").upper()
        self._muted = bool(muted)
        self._orb.set_state(self._state, muted=self._muted)
        self._mic.set_muted(self._muted)
        st = "MUTED" if self._muted else self._state
        col = C.MUTED_C if self._muted else (C.GREEN if st == "LISTENING" else (C.AMB if st == "SPEAKING" else C.PRI))
        self._status_lbl.setText(f"●  {st}")
        self._status_lbl.setStyleSheet(f"color: {col}; background: transparent;")
        try:
            from memory.config_manager import get_live_screen_enabled
            live_scr = get_live_screen_enabled() and self._state != "SLEEPING"
        except Exception:
            live_scr = self._state != "SLEEPING"
        if hasattr(self, "_screen_lbl"):
            if live_scr:
                self._screen_lbl.setText("●  SCREEN LIVE")
                self._screen_lbl.setStyleSheet(f"color: {C.ACC}; background: transparent;")
            else:
                self._screen_lbl.setText("SCREEN PAUSED")
                self._screen_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        self._orb.setToolTip(
            "JARVIS active · Live screen shared (double-click for chat)"
            if live_scr else
            "JARVIS (double-click for chat)"
        )
        self._input.setPlaceholderText("Muted — type a message…" if self._muted else "Ask JARVIS…")
        self.update()

    def showEvent(self, event) -> None:
        if not self._positioned:
            screen = QApplication.primaryScreen()
            if screen is not None:
                geo = screen.availableGeometry()
                x, y = geo.right() - self.width() - 20, geo.bottom() - self.height() - 20
                saved = os.environ.pop("JARVIS_ORB_POS", "")
                if saved and "," in saved:
                    try:
                        sx, sy = (int(v) for v in saved.split(",", 1))
                        x = max(geo.left(), min(sx, geo.right() - self.width() + 1))
                        y = max(geo.top(), min(sy, geo.bottom() - self.height() + 1))
                    except ValueError:
                        pass
                self.move(x, y)
            self._positioned = True
        super().showEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_pos is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._drag_pos = None
        super().mouseReleaseEvent(event)

    def _border_color(self) -> str:
        if self._muted:
            return C.MUTED_C
        if self._state == "SPEAKING":
            return C.AMB
        if self._state in ("THINKING", "PROCESSING"):
            return C.ACC2
        if self._state == "LISTENING":
            return C.GREEN
        return C.PRI

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)
        expanded = self._drawer.isVisible()
        radius = 22.0 if expanded else rect.height() / 2.0
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)

        # Rich frosted glass gradient
        bg = _qcol(C.BG, 225)
        grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
        grad.setColorAt(0.0, QColor(bg.red(), bg.green(), bg.blue(), 238))
        grad.setColorAt(1.0, QColor(bg.red(), bg.green(), bg.blue(), 205))
        p.fillPath(path, grad)

        # Subtle state-tinted sheen
        tint = self._border_color()
        sheen = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        sheen.setColorAt(0.0, with_alpha(tint, 0.12))
        sheen.setColorAt(1.0, with_alpha(tint, 0.03))
        p.fillPath(path, sheen)

        # Divider above the bottom pill bar when expanded
        if expanded:
            y_div = self.height() - 56.0
            div = QLinearGradient(16, 0, self.width() - 16, 0)
            div.setColorAt(0.0, with_alpha(tint, 0.02))
            div.setColorAt(0.5, with_alpha(tint, 0.32))
            div.setColorAt(1.0, with_alpha(tint, 0.02))
            p.setPen(QPen(QBrush(div), 1.0))
            p.drawLine(QLineF(16.0, y_div, self.width() - 16.0, y_div))

        # Outer hairline glow border
        p.setPen(QPen(with_alpha(tint, 0.55), 1.25))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.end()
