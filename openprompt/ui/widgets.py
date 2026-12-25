"""Peças reutilizadas nas telas."""
from __future__ import annotations

from collections import deque

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from .. import win
from . import theme


MODE_ICONS = {"dictate": "text", "improve": "wand"}


def label(text: str = "", role: str = "", wrap: bool = True) -> QLabel:
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setWordWrap(wrap)
    if role:
        w.setProperty("role", role)
    return w


def set_role(w: QWidget, role: str) -> None:
    w.setProperty("role", role)
    w.style().unpolish(w)
    w.style().polish(w)


def button(text: str, slot=None, role: str = "", icon: str = "", tip: str = "") -> QPushButton:
    b = QPushButton(text)
    if role:
        b.setProperty("role", role)
    if icon:
        c = theme.palette()
        if role in MODE_ICONS:
            ic = theme.icon(icon, c[role + "_bg"], off=c[role + "_soft"])
        elif role == "nav":
            ic = theme.icon(icon, c["soft"], on=c["ink"])
        else:
            ic = theme.icon(icon, c["accent_ink"] if role == "primary" else None)
        b.setIcon(ic)
        b.setIconSize(QSize(18, 18))
    if tip:
        b.setToolTip(tip)
        b.setAccessibleName(tip)
    if slot:
        b.clicked.connect(lambda _=False: slot())
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def card(spacing: int = 12) -> tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setProperty("role", "card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(20, 18, 20, 18)
    lay.setSpacing(spacing)
    return f, lay


def line() -> QFrame:
    f = QFrame()
    f.setProperty("role", "line")
    return f


def row(*items, spacing: int = 10) -> QHBoxLayout:
    """Linha horizontal; um número vira espaço elástico."""
    lay = QHBoxLayout()
    lay.setSpacing(spacing)
    for i in items:
        if isinstance(i, int):
            lay.addStretch(i)
        elif isinstance(i, QWidget):
            lay.addWidget(i)
        else:
            lay.addLayout(i)
    return lay


def setting(title: str, help_: str, control: QWidget) -> QHBoxLayout:
    """Nome e explicação à esquerda, controle à direita."""
    left = QVBoxLayout()
    left.setSpacing(2)
    t = label(title)
    t.setBuddy(control)
    if isinstance(control, Toggle):  # clicar no nome também liga e desliga
        t.setCursor(Qt.CursorShape.PointingHandCursor)
        t.mousePressEvent = lambda _: control.toggle()
    left.addWidget(t)
    if help_:
        left.addWidget(label(help_, "soft"))
    lay = QHBoxLayout()
    lay.setSpacing(24)
    lay.addLayout(left, 1)
    lay.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
    control.setAccessibleName(title)
    return lay


def section(lay: QVBoxLayout, title: str, help_: str = "", spacing: int = 14) -> QVBoxLayout:
    """Título solto na página e, embaixo dele, um cartão com os controles."""
    lay.addSpacing(8)
    head = QVBoxLayout()
    head.setSpacing(2)
    head.addWidget(label(title, "h2"))
    if help_:
        head.addWidget(label(help_, "soft"))
    lay.addLayout(head)
    c, cl = card(spacing)
    lay.addWidget(c)
    return cl


def badge(mode: str) -> QLabel:
    """Selo redondo com a cor do modo."""
    c, w = theme.palette(), QLabel()
    pm = QPixmap(68, 68)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(c[mode + "_bg"]))
    p.drawEllipse(0, 0, 68, 68)
    p.drawPixmap(QRectF(16, 16, 36, 36), theme.pixmap(MODE_ICONS[mode], c[mode + "_ink"], 18), QRectF(0, 0, 36, 36))
    p.end()
    pm.setDevicePixelRatio(2)
    w.setPixmap(pm)
    w.setFixedSize(34, 34)
    return w


def page(title: str) -> tuple[QScrollArea, QVBoxLayout]:
    area = QScrollArea()
    area.setAlignment(Qt.AlignmentFlag.AlignHCenter)
    area.viewport().setObjectName("view")
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    w = QWidget(objectName="page")
    w.setMaximumWidth(860)  # em janela maximizada, as linhas não ficam compridas demais
    lay = QVBoxLayout(w)
    lay.setContentsMargins(28, 24, 32, 28)
    lay.setSpacing(12)
    lay.addWidget(label(title, "h1"))
    area.setWidget(w)
    return area, lay


class Combo(QComboBox):
    """Lista de opções que não muda sem querer quando se rola a página por cima dela."""
    picked = Signal(object)

    def __init__(self, options: list[tuple[str, object]] = (), current=None, width: int = 230):
        super().__init__()
        self.setFixedWidth(width)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.fill(options, current)
        self.activated.connect(lambda _: self.picked.emit(self.currentData()))

    def fill(self, options, current) -> None:
        self.clear()
        for text, value in options:
            self.addItem(text, value)
        self.choose(current)

    def choose(self, value) -> None:
        for i in range(self.count()):
            if self.itemData(i) == value:
                self.setCurrentIndex(i)
                return

    def wheelEvent(self, e):  # noqa: N802
        e.ignore()

    def paintEvent(self, e):  # noqa: N802
        super().paintEvent(e)
        p = QPainter(self)  # a folha de estilo tira a seta nativa
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(theme.palette()["soft"]), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        x, y = self.width() - 18, self.height() / 2
        p.drawPolyline([QPointF(x - 4, y - 2), QPointF(x, y + 2), QPointF(x + 4, y - 2)])


class Toggle(QCheckBox):
    """Chave liga/desliga. O nome fica ao lado, em setting()."""

    def __init__(self, on: bool):
        super().__init__()
        self.setChecked(on)
        self.setFixedSize(46, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def hitButton(self, pos):  # noqa: N802
        return self.rect().contains(pos)

    def paintEvent(self, _):  # noqa: N802
        c, p, on = theme.palette(), QPainter(self), self.isChecked()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.hasFocus():
            p.setPen(QPen(QColor(c["ink"]), 1.6))
            p.drawRoundedRect(QRectF(1, 1, 44, 26), 13, 13)
        p.setPen(QPen(QColor(c["accent"] if on else c["edge"]), 1.5))
        p.setBrush(QColor(c["accent"] if on else c["card"]))
        p.drawRoundedRect(QRectF(4, 4, 38, 20), 10, 10)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["accent_ink"] if on else c["edge"]))
        p.drawEllipse(QPointF(32 if on else 14, 14), 6.5, 6.5)


class VoiceToText(QWidget):
    """A ideia do app em um desenho: a voz entra à esquerda e vira texto à direita.
    Durante a gravação, a onda é a sua voz de verdade; depois, o texto se escreve enquanto a IA trabalha."""
    # (recuo, largura, forte) de cada linha: um parágrafo no ditado, um prompt com seções no outro modo
    LINES = {"dictate": ((0, .94, 0), (0, 1, 0), (0, .88, 0), (0, .5, 0)),
             "improve": ((0, .42, 1), (.12, .88, 0), (0, .56, 1), (.12, .7, 0))}
    REST = (.12, .3, .55, .34, .78, 1, .62, .84, .46, .66, .3, .42, .18, .1)

    def __init__(self, mode: str, level):
        super().__init__()
        self.mode, self.level, self.state = mode, level, "idle"
        self.setFixedHeight(84)
        self.values: deque[float] = deque(self.REST, maxlen=len(self.REST))
        self.step = 0
        self._t = QTimer(self, interval=60, timeout=self._tick)

    def set_state(self, state: str) -> None:
        if state == self.state:
            return
        self.state, self.step = state, 0
        self.values.extend([0.0] * len(self.REST) if state == "recording" else self.REST)
        self._run()
        self.update()

    def _run(self) -> None:  # parado ou fora da tela, não gasta nada
        if self.state != "idle" and self.isVisible():
            self._t.start()
        else:
            self._t.stop()

    def showEvent(self, e):  # noqa: N802
        super().showEvent(e)
        self._run()

    def hideEvent(self, e):  # noqa: N802
        super().hideEvent(e)
        self._run()

    def _tick(self) -> None:
        self.step += 1
        if self.state == "recording":
            self.values.append(min(1.0, self.level()) ** 0.6)
        self.update()

    def paintEvent(self, _):  # noqa: N802
        c, p, m = theme.palette(), QPainter(self), self.mode
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c[m + "_mark"]))
        mid, n = self.height() / 2, len(self.values)
        for i, v in enumerate(self.values):
            h = 5 + v * 72
            p.drawRoundedRect(QRectF(i * 8, mid - h / 2, 5, h), 2.5, 2.5)
        x0 = n * 8 + 14
        full = min(self.width() - x0 - 8, 230)
        rows = self.LINES[m]
        done = len(rows) if self.state != "busy" else (self.step / 7) % (len(rows) + 1.5)
        ink, faint = QColor(c[m + "_ink"]), QColor(c[m + "_ink"])
        faint.setAlphaF(0.32)
        for i, (indent, width, strong) in enumerate(rows):
            part = 0.0 if self.state == "recording" else max(0.0, min(1.0, done - i))
            y, x, w = mid - 33 + i * 18, x0 + indent * full, (width - indent) * full * part
            if w >= 1:
                p.setBrush(ink if strong else faint)
                p.drawRoundedRect(QRectF(x, y, w, 8), 4, 4)
            last = i == len(rows) - 1
            here = (self.state == "recording" and i == 0) or (self.state != "recording" and (0 < part < 1 or (last and part == 1)))
            if here:
                p.setBrush(ink)
                p.drawRoundedRect(QRectF(x + w + (5 if w else 0), y - 5, 3, 18), 1.5, 1.5)


class Meter(QWidget):
    """Volume do microfone no teste dos Ajustes."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(230, 8)
        self.value = 0.0

    def set(self, v: float) -> None:
        self.value = max(v, self.value * 0.8)
        self.update()

    def paintEvent(self, _):  # noqa: N802
        c, p = theme.palette(), QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["line"]))
        p.drawRoundedRect(self.rect(), 4, 4)
        p.setBrush(QColor(c["ok"]))
        r = self.rect()
        r.setWidth(int(r.width() * min(1.0, self.value ** 0.6)))
        if r.width() > 4:
            p.drawRoundedRect(r, 4, 4)


_QT_KEYS = {
    Qt.Key.Key_Space: "space", Qt.Key.Key_Return: "enter", Qt.Key.Key_Enter: "enter", Qt.Key.Key_Tab: "tab",
    Qt.Key.Key_Backspace: "backspace", Qt.Key.Key_Insert: "insert", Qt.Key.Key_Delete: "delete",
    Qt.Key.Key_Home: "home", Qt.Key.Key_End: "end", Qt.Key.Key_PageUp: "pageup", Qt.Key.Key_PageDown: "pagedown",
    Qt.Key.Key_Up: "up", Qt.Key.Key_Down: "down", Qt.Key.Key_Left: "left", Qt.Key.Key_Right: "right",
    Qt.Key.Key_Pause: "pause", Qt.Key.Key_ScrollLock: "scrolllock", Qt.Key.Key_Escape: "esc",
}


def combo_from_event(e) -> str:
    """Evento de teclado do Qt -> "ctrl+alt+d". Vazio enquanto só há modificadores."""
    k, m = e.key(), e.modifiers()
    name = _QT_KEYS.get(Qt.Key(k)) if k in _QT_KEYS else None
    if not name and Qt.Key.Key_F1 <= k <= Qt.Key.Key_F24:
        name = f"f{k - Qt.Key.Key_F1 + 1}"
    if not name:
        vk = e.nativeVirtualKey() if win.IS_WIN else 0  # Ctrl+Shift+1 chega como "!"; o código da tecla não muda
        ch = chr(vk) if 0x30 <= vk <= 0x5A else (chr(k) if 0x30 <= k <= 0x5A else "")
        name = ch.lower() if ch.isalnum() else None
    if not name:
        return ""
    M = Qt.KeyboardModifier
    mods = [n for n, f in (("ctrl", M.ControlModifier), ("alt", M.AltModifier), ("shift", M.ShiftModifier),
                           ("win", M.MetaModifier)) if m & f]
    return "+".join(mods + [name])


class HotkeyField(QPushButton):
    """Clique e aperte a combinação nova."""
    capturing = Signal(bool)     # o app solta os atalhos atuais durante a captura
    chosen = Signal(str)

    def __init__(self, value: str):
        super().__init__()
        self.setFixedWidth(230)
        self.value, self._on = value, False
        self.clicked.connect(self._start)
        self.show_value()

    def show_value(self) -> None:
        self.setText(win.pretty_hotkey(self.value))

    def _start(self) -> None:
        self._on = True
        self.setText("Aperte a combinação…")
        self.capturing.emit(True)

    def _stop(self) -> None:
        if self._on:
            self._on = False
            self.capturing.emit(False)
        self.show_value()

    def event(self, e):  # Tab também pode fazer parte de um atalho
        if self._on and e.type() == QEvent.Type.KeyPress:
            self._key(e)
            return True
        if self._on and e.type() == QEvent.Type.ShortcutOverride:
            e.accept()
            return True
        return super().event(e)

    def _key(self, e) -> None:
        combo = combo_from_event(e)
        if not combo:
            return
        if combo == "esc":
            return self._stop()
        if not win.hotkey_ok_for_global(combo):
            self.setText("Junte Ctrl, Alt ou Win")
            return
        self.value = combo
        self._stop()
        self.chosen.emit(combo)

    def focusOutEvent(self, e):  # noqa: N802
        self._stop()
        super().focusOutEvent(e)
