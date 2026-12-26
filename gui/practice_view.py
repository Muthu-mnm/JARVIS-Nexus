"""gui/practice_view.py — Full-Screen Focus English Speaking & Fluency Studio."""
from __future__ import annotations

import math
import threading
from typing import Callable, Optional

from PyQt6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from core import gemini, practice
from gui.style import px_font, scroll_css, with_alpha
from gui.theme import C, qcol
from gui.widgets import CommandFrame, HoloPanel, IconButton


class _StudioVoiceOrb(QWidget):
    """Compact reactive voice indicator inside the Practice Studio sidebar."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(64, 64)
        self._state = "LISTENING"
        self._muted = False
        self._phase = 0.0
        self._tmr = QTimer(self)
        self._tmr.setInterval(33)
        self._tmr.timeout.connect(self._step)
        self._tmr.start()

    def set_state(self, state: str, muted: bool = False) -> None:
        self._state = (state or "LISTENING").upper()
        self._muted = bool(muted)
        self.update()

    def _step(self) -> None:
        speed = 0.07
        if self._state == "SPEAKING":
            speed = 0.16
        elif self._state in ("THINKING", "PROCESSING"):
            speed = 0.18
        elif self._state == "LISTENING":
            speed = 0.10
        self._phase = (self._phase + speed) % (math.tau * 100.0)
        if self.isVisible():
            self.update()

    def _col(self) -> QColor:
        if self._muted:
            return qcol(C.MUTED_C)
        if self._state == "SPEAKING":
            return qcol(C.AMB)
        if self._state in ("THINKING", "PROCESSING"):
            return qcol(C.ACC2)
        if self._state == "LISTENING":
            return qcol(C.GREEN)
        return qcol(C.PRI)

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        r = min(cx, cy) - 5.0
        col = self._col()
        pulse = 0.5 + 0.5 * math.sin(self._phase * 2.0)

        g = QRadialGradient(cx, cy, r + 4.0)
        g.setColorAt(0.0, with_alpha(col, 0.25 + 0.18 * pulse))
        g.setColorAt(1.0, with_alpha(col, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawEllipse(QPointF(cx, cy), r + 4.0, r + 4.0)

        p.setBrush(Qt.BrushStyle.NoBrush)
        pen1 = QPen(with_alpha(col, 0.85), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(pen1)
        deg1 = int((self._phase * 57.3) % 360)
        p.drawArc(QRectF(cx - r, cy - r, r * 2, r * 2), deg1 * 16, 220 * 16)

        r2 = r * 0.65
        pen2 = QPen(with_alpha(col, 0.55), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(pen2)
        deg2 = int((-self._phase * 85.0) % 360)
        p.drawArc(QRectF(cx - r2, cy - r2, r2 * 2, r2 * 2), deg2 * 16, 170 * 16)

        cr = r * (0.26 + 0.08 * pulse)
        cg = QRadialGradient(cx, cy, cr)
        cg.setColorAt(0.0, qcol(C.WHITE))
        cg.setColorAt(0.65, col)
        cg.setColorAt(1.0, with_alpha(col, 0.2))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(cg))
        p.drawEllipse(QPointF(cx, cy), cr, cr)
        p.end()


class _PracticeCard(QWidget):
    """Stream card inside the Practice conversation (JARVIS, YOU, POLISH, REVIEW)."""

    def __init__(self, kind: str, title: str, body: str, sub: str = "", parent=None):
        super().__init__(parent)
        self._kind = kind
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        outer = QHBoxLayout(self)
        if kind == "you":
            outer.setContentsMargins(64, 3, 2, 3)
        elif kind == "jarvis":
            outer.setContentsMargins(2, 3, 48, 3)
        else:
            outer.setContentsMargins(12, 3, 12, 3)

        card = QWidget(self)
        self._card = card
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(4)

        hdr = QLabel(title)
        hdr.setFont(px_font(9.5, QFont.Weight.DemiBold, spacing=1.4))
        hdr_col = {
            "you": C.WHITE,
            "jarvis": C.PRI,
            "polish": C.AMB,
            "review": C.GREEN,
        }.get(kind, C.PRI)
        hdr.setStyleSheet(f"color: {hdr_col}; background: transparent;")
        lay.addWidget(hdr)

        lbl = QLabel(body)
        lbl.setWordWrap(True)
        lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lbl.setFont(px_font(13))
        body_col = C.WHITE if kind in ("you", "polish", "review") else C.TEXT
        lbl.setStyleSheet(f"color: {body_col}; background: transparent;")
        lay.addWidget(lbl)

        if sub:
            sub_lbl = QLabel(sub)
            sub_lbl.setWordWrap(True)
            sub_lbl.setFont(px_font(11.5))
            sub_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
            lay.addWidget(sub_lbl)

        outer.addWidget(card)
        card.installEventFilter(self)

    def eventFilter(self, obj, event):
        if obj is self._card and event.type() == QEvent.Type.Paint:
            p = QPainter(self._card)
            if p.isActive():
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                r = QRectF(0.5, 0.5, self._card.width() - 1, self._card.height() - 1)
                if self._kind == "you":
                    p.setBrush(QBrush(with_alpha(C.PRI, 0.14)))
                    p.setPen(QPen(with_alpha(C.PRI, 0.36), 1.0))
                elif self._kind == "polish":
                    p.setBrush(QBrush(with_alpha(C.AMB, 0.10)))
                    p.setPen(QPen(with_alpha(C.AMB, 0.42), 1.0))
                elif self._kind == "review":
                    p.setBrush(QBrush(with_alpha(C.GREEN, 0.10)))
                    p.setPen(QPen(with_alpha(C.GREEN, 0.44), 1.0))
                else:
                    p.setBrush(QBrush(with_alpha(C.BG, 0.58)))
                    p.setPen(QPen(with_alpha(C.PRI, 0.22), 1.0))
                p.drawRoundedRect(r, 12.0, 12.0)
                p.end()
            return True
        return False


class _PhraseChip(QPushButton):
    """Clickable Key Phrase / Idiom card in the right sidebar."""

    def __init__(self, phrase: str, meaning: str, parent=None):
        super().__init__(parent)
        self.phrase = phrase
        self.meaning = meaning
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMinimumHeight(46)
        self.setToolTip("Click to practice this phrase with JARVIS")
        self.setStyleSheet(
            f"QPushButton {{ background: {C.PANEL2}; border: 1px solid {C.BORDER};"
            f" border-radius: 10px; text-align: left; padding: 6px 10px; }}"
            f"QPushButton:hover {{ border-color: {C.PRI}; background: {C.PRI_GHO}; }}"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 5, 8, 5)
        lay.setSpacing(1)
        t = QLabel(f"“{phrase}”")
        t.setFont(px_font(11.5, QFont.Weight.DemiBold))
        t.setStyleSheet(f"color: {C.WHITE}; background: transparent;")
        t.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lay.addWidget(t)
        if meaning:
            m = QLabel(f"→ {meaning}")
            m.setWordWrap(True)
            m.setFont(px_font(10))
            m.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
            m.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            lay.addWidget(m)


class PracticeStudioView(QWidget):
    """Full-Screen Focus English Speaking & Fluency Practice Studio."""

    exit_requested = pyqtSignal()
    _prompt_sig = pyqtSignal(dict)
    _analysis_sig = pyqtSignal(object)
    _review_sig = pyqtSignal(dict)

    def __init__(
        self,
        on_send_command: Callable[[str], None],
        on_toggle_mute: Callable[[], None],
        parent=None,
    ):
        super().__init__(parent)
        self._on_send_command = on_send_command
        self._on_toggle_mute = on_toggle_mute

        self._drill = "conversation"
        self._level = "intermediate"
        self._coach = "gentle"
        self._active = False
        self._muted = False

        self._session_turns: list[tuple[str, str]] = []
        self._session_mistakes: list[dict] = []
        self._seen_phrases: set[str] = set()
        self._current_prompt_data: dict[str, str] = {}
        self._stream_items: list[QWidget] = []

        self._prompt_sig.connect(self._apply_prompt_data)
        self._analysis_sig.connect(self._apply_analysis)
        self._review_sig.connect(self._apply_review)

        self._build_ui()
        self._load_initial_state()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 12)
        root.setSpacing(10)

        # ── Top Studio Control Bar ────────────────────────────────────────────
        top = HoloPanel("", "")
        top.setFixedHeight(82)
        top_lay = QVBoxLayout()
        top_lay.setContentsMargins(4, 0, 4, 0)
        top_lay.setSpacing(6)

        row1 = QHBoxLayout()
        row1.setSpacing(10)
        title = QLabel("◎  ENGLISH PRACTICE STUDIO")
        title.setFont(px_font(13, QFont.Weight.DemiBold, spacing=2.2))
        title.setStyleSheet(f"color: {C.WHITE}; background: transparent;")
        row1.addWidget(title)

        self._dist_badge = QLabel("DIST API · READY")
        self._dist_badge.setFont(px_font(9.5, QFont.Weight.DemiBold, mono=True))
        self._dist_badge.setStyleSheet(
            f"color: {C.PRI}; background: {C.PRI_GHO}; border: 1px solid {C.BORDER_B};"
            f" border-radius: 9px; padding: 2px 10px;"
        )
        row1.addWidget(self._dist_badge)
        row1.addStretch()

        exit_btn = QPushButton("✕  EXIT PRACTICE")
        exit_btn.setFixedHeight(28)
        exit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        exit_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        exit_btn.setFont(px_font(10, QFont.Weight.DemiBold, spacing=1.2))
        exit_btn.setStyleSheet(
            f"QPushButton {{ color: {C.WHITE}; background: {C.PANEL2};"
            f" border: 1px solid {C.BORDER_B}; border-radius: 8px; padding: 0 12px; }}"
            f"QPushButton:hover {{ border-color: {C.MUTED_C}; color: {C.MUTED_C}; }}"
        )
        exit_btn.clicked.connect(self.exit_requested.emit)
        row1.addWidget(exit_btn)
        top_lay.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(14)

        self._drill_btns: dict[str, QPushButton] = {}
        self._level_btns: dict[str, QPushButton] = {}
        self._coach_btns: dict[str, QPushButton] = {}

        def _add_group(caption: str, items, store: dict, cb):
            lbl = QLabel(caption)
            lbl.setFont(px_font(9, QFont.Weight.DemiBold, spacing=1.2))
            lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
            row2.addWidget(lbl)
            for key, text in items:
                b = QPushButton(text)
                b.setFixedHeight(24)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                b.setFont(px_font(9.5, QFont.Weight.DemiBold))
                b.clicked.connect(lambda _=False, k=key: cb(k))
                row2.addWidget(b)
                store[key] = b

        _add_group("DRILL", practice.DRILLS, self._drill_btns, self._set_drill)
        row2.addSpacing(6)
        _add_group("LEVEL", practice.LEVELS, self._level_btns, self._set_level)
        row2.addSpacing(6)
        _add_group("COACH", practice.COACH_MODES, self._coach_btns, self._set_coach)
        row2.addStretch()

        top_lay.addLayout(row2)
        top.body.addLayout(top_lay)
        root.addWidget(top)

        # ── Main Body: Left Stage (70%) + Right Sidebar (30%) ─────────────────
        body = QHBoxLayout()
        body.setSpacing(10)

        stage = QVBoxLayout()
        stage.setSpacing(10)

        # Active Prompt / Scenario Card
        prompt_card = HoloPanel("ACTIVE PROMPT", "DRILL")
        self._prompt_card = prompt_card
        self._prompt_lbl = QLabel("")
        self._prompt_lbl.setWordWrap(True)
        self._prompt_lbl.setFont(px_font(14, QFont.Weight.Medium))
        self._prompt_lbl.setStyleSheet(f"color: {C.WHITE}; background: transparent;")
        prompt_card.body.addWidget(self._prompt_lbl)

        self._hint_lbl = QLabel("")
        self._hint_lbl.setWordWrap(True)
        self._hint_lbl.setFont(px_font(11.5))
        self._hint_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
        prompt_card.body.addWidget(self._hint_lbl)
        stage.addWidget(prompt_card)

        # Conversation & Corrections Stream
        stream_panel = HoloPanel("SPEAKING SESSION", "LIVE")
        self._stream_panel = stream_panel
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }" + scroll_css())
        self._scroll.viewport().setStyleSheet("background: transparent;")

        self._stream_box = QWidget()
        self._stream_box.setStyleSheet("background: transparent;")
        self._stream_lay = QVBoxLayout(self._stream_box)
        self._stream_lay.setContentsMargins(2, 4, 4, 4)
        self._stream_lay.setSpacing(6)
        self._stream_lay.addStretch(1)
        self._scroll.setWidget(self._stream_box)
        stream_panel.body.addWidget(self._scroll, stretch=1)

        # Quick-Action Pill Bar
        pills = QHBoxLayout()
        pills.setSpacing(6)

        def _pill(text: str, slot, accent: bool = False) -> QPushButton:
            b = QPushButton(text)
            b.setFixedHeight(28)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setFont(px_font(10, QFont.Weight.DemiBold))
            col = C.PRI if accent else C.TEXT_MED
            b.setStyleSheet(
                f"QPushButton {{ color: {col}; background: {C.PANEL2};"
                f" border: 1px solid {C.BORDER}; border-radius: 14px; padding: 0 11px; }}"
                f"QPushButton:hover {{ color: {C.WHITE}; border-color: {C.PRI}; background: {C.PRI_GHO}; }}"
            )
            b.clicked.connect(slot)
            pills.addWidget(b)
            return b

        _pill("Repeat Slower", lambda: self._quick_ask("Please repeat your last sentence more slowly and clearly."))
        _pill("Give Me a Hint", self._show_or_ask_hint)
        _pill("Rephrase Simpler", lambda: self._quick_ask("Please rephrase that in simpler everyday English."))
        _pill("Next Prompt", self.next_prompt, accent=True)
        self._mic_pill = _pill("Mic Active", self._on_toggle_mute)
        pills.addStretch()
        _pill("End & Review", self.end_and_review, accent=True)
        stream_panel.body.addLayout(pills)

        # Text Reply Composer
        comp = CommandFrame()
        comp.setFixedHeight(42)
        comp_lay = QHBoxLayout(comp)
        comp_lay.setContentsMargins(10, 0, 6, 0)
        comp_lay.setSpacing(6)
        self._input = QLineEdit()
        self._input.setPlaceholderText("Speak into the mic or type a practice response…")
        self._input.setFont(px_font(13))
        self._input.setStyleSheet(
            f"QLineEdit {{ background: transparent; color: {C.WHITE}; border: none; padding: 0; }}"
        )
        self._input.returnPressed.connect(self._send_text)
        comp_lay.addWidget(self._input, 1)
        send_btn = IconButton("send", 30)
        send_btn.setToolTip("Send practice response")
        send_btn.clicked.connect(self._send_text)
        comp_lay.addWidget(send_btn)
        stream_panel.body.addWidget(comp)

        stage.addWidget(stream_panel, stretch=1)
        body.addLayout(stage, stretch=7)

        # ── Right Sidebar (30%) ───────────────────────────────────────────────
        side = QVBoxLayout()
        side.setSpacing(10)

        voice_panel = HoloPanel("VOICE & PROGRESS", "STUDIO")
        v_row = QHBoxLayout()
        v_row.setSpacing(12)
        self._orb = _StudioVoiceOrb()
        v_row.addWidget(self._orb)

        v_info = QVBoxLayout()
        v_info.setSpacing(3)
        self._voice_state_lbl = QLabel("LISTENING")
        self._voice_state_lbl.setFont(px_font(12, QFont.Weight.DemiBold, spacing=1.6))
        self._voice_state_lbl.setStyleSheet(f"color: {C.GREEN}; background: transparent;")
        v_info.addWidget(self._voice_state_lbl)

        self._stats_lbl = QLabel("Streak: 0d  ·  Turns: 0")
        self._stats_lbl.setFont(px_font(11, mono=True))
        self._stats_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
        v_info.addWidget(self._stats_lbl)

        self._sessions_lbl = QLabel("Sessions: 0")
        self._sessions_lbl.setFont(px_font(10.5, mono=True))
        self._sessions_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        v_info.addWidget(self._sessions_lbl)
        v_row.addLayout(v_info, 1)
        voice_panel.body.addLayout(v_row)
        side.addWidget(voice_panel)

        vocab_panel = HoloPanel("KEY PHRASES & VOCAB", "DECK")
        self._vocab_panel = vocab_panel
        v_scroll = QScrollArea()
        v_scroll.setWidgetResizable(True)
        v_scroll.setFrameShape(QFrame.Shape.NoFrame)
        v_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        v_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }" + scroll_css())
        v_scroll.viewport().setStyleSheet("background: transparent;")

        self._vocab_box = QWidget()
        self._vocab_box.setStyleSheet("background: transparent;")
        self._vocab_lay = QVBoxLayout(self._vocab_box)
        self._vocab_lay.setContentsMargins(0, 2, 4, 2)
        self._vocab_lay.setSpacing(6)
        self._vocab_lay.addStretch(1)
        v_scroll.setWidget(self._vocab_box)
        vocab_panel.body.addWidget(v_scroll, stretch=1)
        side.addWidget(vocab_panel, stretch=1)

        mistakes_panel = HoloPanel("SAVED MISTAKES", "0")
        self._mistakes_panel = mistakes_panel
        self._mistakes_lbl = QLabel("Mistakes & refinements from your sessions appear here.")
        self._mistakes_lbl.setWordWrap(True)
        self._mistakes_lbl.setFont(px_font(10.5))
        self._mistakes_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        mistakes_panel.body.addWidget(self._mistakes_lbl)
        side.addWidget(mistakes_panel)

        body.addLayout(side, stretch=3)
        root.addLayout(body, stretch=1)

        self._refresh_group_styles()

    def _refresh_group_styles(self) -> None:
        for group, active in (
            (self._drill_btns, self._drill),
            (self._level_btns, self._level),
            (self._coach_btns, self._coach),
        ):
            for key, btn in group.items():
                on = key == active
                btn.setStyleSheet(
                    f"QPushButton {{ background: {C.PRI_GHO if on else 'transparent'};"
                    f" color: {C.WHITE if on else C.TEXT_DIM};"
                    f" border: 1px solid {C.PRI if on else C.BORDER}; border-radius: 7px; padding: 0 9px; }}"
                    f"QPushButton:hover {{ color: {C.WHITE}; border-color: {C.PRI}; }}"
                )

    def _load_initial_state(self) -> None:
        data = practice.load_practice_data()
        self._refresh_stats_ui(data)
        for item in (data.get("saved_phrases") or [])[:6]:
            if item.get("phrase"):
                self._add_phrase_chip(item["phrase"], item.get("meaning", ""), persist=False)
        self._refresh_mistakes_ui(data)
        self._apply_prompt_data(practice.builtin_prompt(self._drill, self._level))

    def start_session(self, drill: str = "", level: str = "") -> None:
        if drill in dict(practice.DRILLS):
            self._drill = drill
        if level in dict(practice.LEVELS):
            self._level = level
        self._active = True
        self._session_turns.clear()
        self._session_mistakes.clear()
        self._refresh_group_styles()

        # Instant zero-token starter prompt, then ask JARVIS to open naturally
        p = practice.builtin_prompt(self._drill, self._level)
        self._apply_prompt_data(p)
        self._append_card(
            "jarvis",
            "PRACTICE STUDIO",
            f"English {self._level.title()} {self._drill.title()} mode active. Speak naturally whenever you're ready.",
        )
        self._quick_ask(
            f"[PRACTICE_MODE] Start a concise {self._level} English {self._drill} drill using this prompt: {p['prompt']} "
            f"(Keep your turn to 1-2 encouraging sentences; do not call tools.)"
        )

    def stop_session(self) -> None:
        self._active = False

    def set_voice_state(self, state: str, muted: bool = False) -> None:
        self._muted = bool(muted)
        self._orb.set_state(state, muted=self._muted)
        st = "MUTED" if self._muted else (state or "LISTENING").upper()
        col = C.MUTED_C if self._muted else (C.AMB if st == "SPEAKING" else (C.GREEN if st == "LISTENING" else C.PRI))
        self._voice_state_lbl.setText(st)
        self._voice_state_lbl.setStyleSheet(f"color: {col}; background: transparent;")
        if hasattr(self, "_mic_pill"):
            self._mic_pill.setText("Mic Muted" if self._muted else "Mic Active")

    def on_log_line(self, text: str) -> None:
        if not self._active:
            return
        raw = (text or "").strip()
        if not raw:
            return
        low = raw.lower()
        if low.startswith("you:"):
            msg = raw.split(":", 1)[1].strip()
            if not msg or msg.startswith("[PRACTICE_"):
                return
            self._session_turns.append(("YOU", msg))
            self._append_card("you", "YOU", msg)
            data = practice.record_turn()
            self._refresh_stats_ui(data)
            self._run_turn_analysis(msg)
        elif ":" in raw and not low.startswith(("sys:", "err:", "file:", "folder:", "[")):
            speaker, msg = raw.split(":", 1)
            msg = msg.strip()
            if msg:
                self._session_turns.append(("JARVIS", msg))
                self._append_card("jarvis", speaker.strip().upper(), msg)

    def _run_turn_analysis(self, user_text: str) -> None:
        drill, level, coach = self._drill, self._level, self._coach

        def work():
            res = practice.analyze_turn(user_text, drill, level, coach)
            try:
                self._analysis_sig.emit(res)
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True, name="practice-coach").start()

    def _apply_analysis(self, res) -> None:
        self._refresh_dist_badge()
        if not isinstance(res, dict):
            return
        if res.get("needs_polish") and res.get("better"):
            mistake = {
                "you_said": res.get("you_said", ""),
                "better": res["better"],
                "tip": res.get("tip", ""),
            }
            self._session_mistakes.append(mistake)
            data = practice.save_mistake(mistake["you_said"], mistake["better"], mistake["tip"])
            self._refresh_mistakes_ui(data)
            self._append_card(
                "polish",
                "✦ POLISH",
                f"More natural: “{mistake['better']}”",
                sub=mistake["tip"],
            )
        for v in res.get("vocab") or []:
            self._add_phrase_chip(v.get("phrase", ""), v.get("meaning", ""), persist=True)

    def _set_drill(self, key: str) -> None:
        self._drill = key
        self._refresh_group_styles()
        self.next_prompt()

    def _set_level(self, key: str) -> None:
        self._level = key
        self._refresh_group_styles()
        self.next_prompt()

    def _set_coach(self, key: str) -> None:
        self._coach = key
        self._refresh_group_styles()

    def next_prompt(self) -> None:
        cur = self._current_prompt_data.get("prompt", "")
        drill, level = self._drill, self._level

        def work():
            data = practice.generate_prompt(drill, level, exclude=cur, use_ai=True)
            try:
                self._prompt_sig.emit(data)
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True, name="practice-prompt").start()

    def _apply_prompt_data(self, data: dict) -> None:
        self._current_prompt_data = dict(data)
        self._prompt_card.set_code(f"{self._level.upper()} · {self._drill.upper()}")
        self._prompt_lbl.setText(data.get("prompt") or "")
        hint = data.get("hint") or ""
        self._hint_lbl.setText(f"Hint: {hint}" if hint else "")
        self._hint_lbl.setVisible(bool(hint))
        if data.get("phrase"):
            self._add_phrase_chip(data["phrase"], data.get("meaning", ""), persist=True)
        self._refresh_dist_badge()

    def _show_or_ask_hint(self) -> None:
        hint = self._current_prompt_data.get("hint")
        if hint:
            self._append_card("polish", "✦ HINT", hint)
        else:
            self._quick_ask("Give me a short 1-sentence speaking hint or starter phrase.")

    def _quick_ask(self, msg: str) -> None:
        if self._on_send_command:
            threading.Thread(target=self._on_send_command, args=(msg,), daemon=True).start()

    def _send_text(self) -> None:
        txt = self._input.text().strip()
        if not txt:
            return
        self._input.clear()
        self._session_turns.append(("YOU", txt))
        self._append_card("you", "YOU", txt)
        data = practice.record_turn()
        self._refresh_stats_ui(data)
        self._run_turn_analysis(txt)
        if self._on_send_command:
            threading.Thread(
                target=self._on_send_command,
                args=(f"[PRACTICE_TURN {self._level}/{self._drill}] {txt}",),
                daemon=True,
            ).start()

    def end_and_review(self) -> None:
        turns = list(self._session_turns)
        mistakes = list(self._session_mistakes)
        drill, level = self._drill, self._level

        def work():
            rev = practice.generate_review(turns, mistakes, drill, level)
            practice.record_session(drill, level, len([t for t in turns if t[0] == "YOU"]), rev.get("summary", ""))
            try:
                self._review_sig.emit(rev)
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True, name="practice-review").start()

    def _apply_review(self, rev: dict) -> None:
        self._refresh_dist_badge()
        self._refresh_stats_ui(practice.load_practice_data())
        strengths = " · ".join(rev.get("strengths") or [])
        focus = " · ".join(rev.get("focus") or [])
        sub = ""
        if strengths:
            sub += f"Strengths: {strengths}"
        if focus:
            sub += ("\n" if sub else "") + f"Focus next: {focus}"
        self._append_card("review", "★ END-OF-SESSION REVIEW", rev.get("summary") or "Session complete.", sub=sub)

    def _append_card(self, kind: str, title: str, body: str, sub: str = "") -> None:
        card = _PracticeCard(kind, title, body, sub=sub, parent=self._stream_box)
        self._stream_lay.insertWidget(self._stream_lay.count() - 1, card)
        self._stream_items.append(card)
        while len(self._stream_items) > 120:
            old = self._stream_items.pop(0)
            self._stream_lay.removeWidget(old)
            old.deleteLater()
        QTimer.singleShot(0, lambda: self._scroll.verticalScrollBar().setValue(self._scroll.verticalScrollBar().maximum()))

    def _add_phrase_chip(self, phrase: str, meaning: str, persist: bool = True) -> None:
        p = str(phrase or "").strip()
        if not p or p.lower() in self._seen_phrases:
            return
        self._seen_phrases.add(p.lower())
        chip = _PhraseChip(p, meaning, parent=self._vocab_box)
        chip.clicked.connect(lambda _=False, ph=p: self._quick_ask(
            f"Give me one short natural example using '{ph}' and ask me to try making my own sentence with it."
        ))
        self._vocab_lay.insertWidget(0, chip)
        if persist:
            practice.save_phrase(p, meaning)

    def _refresh_stats_ui(self, data: dict) -> None:
        streak = int(data.get("streak_days") or 0)
        turns = int(data.get("total_turns") or 0)
        sessions = int(data.get("total_sessions") or 0)
        self._stats_lbl.setText(f"Streak: {streak}d  ·  Turns: {turns}")
        self._sessions_lbl.setText(f"Sessions completed: {sessions}")

    def _refresh_mistakes_ui(self, data: dict) -> None:
        mistakes = (data.get("saved_mistakes") or [])[:4]
        self._mistakes_panel.set_code(str(len(data.get("saved_mistakes") or [])))
        if not mistakes:
            self._mistakes_lbl.setText("Mistakes & refinements from your sessions appear here.")
            return
        lines = [f"• {m.get('you_said', '')[:32]} → {m.get('better', '')[:36]}" for m in mistakes]
        self._mistakes_lbl.setText("\n".join(lines))

    def _refresh_dist_badge(self) -> None:
        st = gemini.distribution_stats()
        calls = int(st.get("calls") or 0)
        model = str(st.get("last_model") or "").replace("models/", "")
        pools = int(st.get("key_pool_size") or 1)
        if calls and model:
            self._dist_badge.setText(f"DIST API · {model} · {calls} calls ({pools}k)")
        else:
            self._dist_badge.setText(f"DIST API · {pools} KEY POOL")
