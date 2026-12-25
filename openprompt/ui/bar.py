"""Barra flutuante: um clique começa, outro termina. Fica por cima de tudo e nunca rouba o foco,
para o cursor continuar no campo onde o texto vai entrar. Parada, é só um botão pequeno; cresce com o mouse."""
from __future__ import annotations

import math
from collections import deque

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from .. import win
from ..win import pretty_hotkey
from . import theme
from .caption import Caption

C = theme.BAR
STYLE = """
QLabel {{ color: {ink}; font-size: 14px; background: transparent; }}
QLabel#soft {{ color: {soft}; }}
QPushButton {{ color: {ink}; background: transparent; border: none; border-radius: 14px; padding: 4px 12px; min-height: 20px; font-size: 14px; }}
QPushButton:hover {{ background: {hover}; }}
QPushButton#main {{ background: {ink}; color: {bg}; font-weight: 700; }}
QPushButton#main:hover {{ background: #FFFFFF; }}
QToolTip {{ background: {ink}; color: {bg}; border: none; padding: 5px 8px; }}
""".format(**C)


class Wave(QWidget):
    """Gravando, mostra o volume da voz ao vivo. Depois, uma onda corre enquanto o texto é preparado."""
    N = 13

    def __init__(self):
        super().__init__()
        self.setFixedSize(self.N * 6 - 2, 28)
        self.values: deque[float] = deque([0.0] * self.N, maxlen=self.N)
        self.color, self.step = C["dictate"], 0

    def push(self, v: float) -> None:
        self.values.append(min(1.0, v) ** 0.6)
        self.update()

    def roll(self) -> None:
        self.step += 1
        self.values.extend(max(0.0, math.sin(self.step * 0.32 - i * 0.55)) ** 2 * 0.6 for i in range(self.N))
        self.update()

    def clear(self) -> None:
        self.values.extend([0.0] * self.N)

    def paintEvent(self, _):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self.color))
        for i, v in enumerate(self.values):
            h = 4 + v * 23
            p.drawRoundedRect(QRectF(i * 6, 14 - h / 2, 4, h), 2, 2)


class Bar(QWidget):
    toggled = Signal(str)    # "dictate" | "improve"
    canceled = Signal()
    moved = Signal(int, int)
    open_app = Signal()

    def __init__(self, settings, engine):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle("OpenPrompt, barra")
        self.setStyleSheet(STYLE)
        self.s, self.engine = settings, engine
        self._drag: QPoint | None = None
        self._dragged = False
        self._actions: list[QPushButton] = []
        self.view = "idle"
        self._busy_state = ""

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 6, 8, 6)
        lay.setSpacing(6)
        self.mark = QLabel()
        self.dictate = self._btn("Ditar", "text", lambda: self.toggled.emit("dictate"), color=C["dictate"])
        self.improve = self._btn("Prompt", "wand", lambda: self.toggled.emit("improve"), color=C["improve"])
        self.wave = Wave()
        self.icon = QLabel()
        self.text = QLabel()
        self.soft = QLabel(objectName="soft")
        self.finish = self._btn("Terminar", None, lambda: self.toggled.emit(engine.mode), main=True)
        self.cancel = self._btn("", "x", self.canceled.emit)
        self.cancel.setAccessibleName("Descartar gravação")
        for w in (self.mark, self.dictate, self.improve, self.wave, self.icon, self.text, self.soft):
            lay.addWidget(w)
        self._act_lay = QHBoxLayout()
        self._act_lay.setSpacing(2)
        lay.addLayout(self._act_lay)
        lay.addWidget(self.finish)
        lay.addWidget(self.cancel)

        self.caption = Caption()
        self._tick = QTimer(self, interval=60, timeout=self._on_tick)
        self._hide = QTimer(self, singleShot=True, timeout=self.back)
        self._shrink = QTimer(self, interval=400, timeout=self._maybe_shrink)
        self.small = False
        self.refresh_tips()
        self.show_idle()

    def _btn(self, text, icon, slot, main=False, color=C["ink"]) -> QPushButton:
        b = QPushButton(text, objectName="main" if main else "")
        if icon:
            b.setIcon(theme.icon(icon, color, 16))
            b.setIconSize(QSize(16, 16))
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(lambda _=False: slot())
        return b

    def refresh_tips(self) -> None:
        s = self.s
        self.dictate.setToolTip(f"Ditar texto ({pretty_hotkey(s.hotkey_dictate)})")
        self.improve.setToolTip(f"Falar e receber um prompt melhorado ({pretty_hotkey(s.hotkey_improve)})")
        self.cancel.setToolTip(f"Descartar ({pretty_hotkey(s.hotkey_cancel)})")

    # ---- estados
    def _show(self, view: str, *widgets) -> None:
        self.view = view
        self._hide.stop()
        self._shrink.stop()
        self.small = view == "idle" and self.dictate not in widgets
        self.layout().setContentsMargins(*((6, 6, 6, 6) if self.small else (10, 6, 8, 6)))
        for w in (self.mark, self.dictate, self.improve, self.wave, self.icon, self.text, self.soft,
                  self.finish, self.cancel):
            w.setVisible(w in widgets)
        for b in self._actions:
            b.hide()
            b.deleteLater()
        self._actions = []
        if view != "recording":
            self._tick.stop()
        if view not in ("recording", "busy"):
            self.caption.clear()
        self._place()

    def _place(self) -> None:
        self.layout().activate()
        self.resize(self.sizeHint())  # adjustSize() cortaria mensagens longas em telas pequenas
        scr = QGuiApplication.primaryScreen()
        if self.s.bar_pos and len(self.s.bar_pos) == 2:
            cx, y = self.s.bar_pos
            at = QGuiApplication.screenAt(QPoint(cx, y + 10))
            scr = at or scr
            if not at:  # o monitor daquela posição não está mais ligado
                cx = y = None
        else:
            cx = y = None
        g = scr.availableGeometry()
        if cx is None:
            cx, y = g.center().x(), g.bottom() - self.height() - 14
        x = max(g.left() + 4, min(cx - self.width() // 2, g.right() - self.width() - 4))
        self.move(x, max(g.top() + 4, min(y, g.bottom() - self.height() - 4)))

    def show_idle(self) -> None:
        self.expand() if self.isVisible() and self._hovered() else self.shrink()
        self.setVisible(self.s.show_bar)

    def shrink(self) -> None:
        self.mark.setPixmap(theme.pixmap("mic", C["ink"], 14))
        self._show("idle", self.mark)

    def expand(self) -> None:
        self.mark.setPixmap(theme.pixmap("mic", C["soft"], 16))
        self._show("idle", self.mark, self.dictate, self.improve)
        self._shrink.start()

    def _hovered(self) -> bool:
        return self.geometry().contains(QCursor.pos())

    def _maybe_shrink(self) -> None:
        if self.view == "idle" and self._drag is None and not self._hovered():
            self.shrink()

    def enterEvent(self, e):  # noqa: N802
        super().enterEvent(e)
        if self.small:
            self.expand()

    def back(self) -> None:
        """Volta ao estado atual do motor depois de uma mensagem."""
        self.set_state(self.engine.state)

    def set_state(self, state: str) -> None:
        if state == "recording":
            self.wave.clear()
            self.caption.clear()
            self.wave.color = C[self.engine.mode or "dictate"]
            self.soft.setText(self.engine.place)
            self.text.setText("0:00")
            self.text.setMinimumWidth(34)
            self._show("recording", self.wave, self.text, self.soft, self.finish, self.cancel)
            self._tick.start()
            self.show()
        elif state in ("transcribing", "writing"):
            self._busy_state = state
            self.text.setText(self._busy_text())
            self._show("busy", self.wave, self.text)
            self._tick.start()
            self.show()
        elif self.view != "message" or not self._hide.isActive():
            self.show_idle()

    def live(self, firm: str, tentative: str) -> None:
        """Texto ao vivo. Um aviso atrasado, de uma fala que já acabou, é ignorado."""
        if self.view in ("recording", "busy"):
            self.caption.say(firm, tentative, self.geometry())

    def moveEvent(self, e):  # noqa: N802
        super().moveEvent(e)
        self.caption.follow(self.geometry())

    def resizeEvent(self, e):  # noqa: N802
        super().resizeEvent(e)
        self.caption.follow(self.geometry())

    def _busy_text(self) -> str:
        if self._busy_state == "writing":
            return "Escrevendo…"
        # Na primeira vez, a fala espera o modelo de voz: mostra em que ponto ele está.
        return self.engine.stt.progress.describe()[1] if self.engine.voice == "loading" else "Transcrevendo…"

    def refresh_voice(self) -> None:
        """Andamento do modelo de voz: texto durante a espera, anel e dica no botão pequeno."""
        if self.view == "busy" and self.text.text() != self._busy_text():
            self.text.setText(self._busy_text())
            self._place()
        self.mark.setToolTip(self.engine.stt.progress.describe()[0] if self.engine.voice == "loading" else "")
        self.update()

    def message(self, text: str, kind: str = "ok", actions: list | None = None, ms: int = 3500) -> None:
        self.icon.setPixmap(theme.pixmap("check" if kind == "ok" else "alert", C["ok"] if kind == "ok" else C["bad"], 16))
        self.text.setText(text)
        self._show("message", self.icon, self.text)
        for label, fn in actions or []:
            b = self._btn(label, None, lambda fn=fn: (self._hide.stop(), self._end_message(), fn()))
            self._act_lay.addWidget(b)
            b.show()
            self._actions.append(b)
        self._place()
        self.show()
        self._hide.start(ms)

    def _end_message(self) -> None:
        self.view = ""
        self.back()

    def _on_tick(self) -> None:
        if self.view == "busy":
            return self.wave.roll()
        self.wave.push(self.engine.rec.level)
        t = int(self.engine.rec.elapsed)
        left = self.s.max_record_seconds - t
        self.text.setText(f"{t // 60}:{t % 60:02d}" if left > 30 else f"faltam {left}s")

    def showEvent(self, e):  # noqa: N802
        super().showEvent(e)
        win.never_activate(int(self.winId()))

    # ---- aparência e arrastar
    def paintEvent(self, _):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(C["line"]), 1))
        p.setBrush(QColor(C["bg"]))
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        part = self.engine.stt.progress.fraction if self.small and self.engine.voice == "loading" else None
        if part is not None:  # anel que se completa conforme o modelo de voz baixa
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(C["improve"]), 2))
            p.drawArc(r.adjusted(1, 1, -1, -1), 90 * 16, -int(part * 360 * 16))

    def mousePressEvent(self, e):  # noqa: N802
        if self.small:  # toque na tela: não existe "passar o mouse"
            self.expand()
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag, self._dragged = e.globalPosition().toPoint() - self.pos(), False

    def mouseMoveEvent(self, e):  # noqa: N802
        if self._drag is not None:
            self._dragged = True
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, _):  # noqa: N802
        if self._drag is not None and self._dragged:
            c = self.geometry()
            self.moved.emit(c.center().x(), c.top())
        self._drag = None

    def mouseDoubleClickEvent(self, _):  # noqa: N802
        self.open_app.emit()
