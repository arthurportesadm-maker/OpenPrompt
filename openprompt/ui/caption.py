"""Texto ao vivo: as últimas linhas do que você está dizendo, junto da barra. Só mostra: o mouse passa por ela."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen, QTextCharFormat, QTextLayout, QTextOption
from PySide6.QtWidgets import QWidget

from .. import win
from . import theme

C = theme.BAR
WIDTH, LINES = 480, 3
PAD_X, PAD_Y, GAP = 18, 12, 8


class Caption(QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus
                         | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle("OpenPrompt, texto ao vivo")
        self.setStyleSheet("font-size: 16px;")
        self.firm = self.tentative = ""
        self._lines: QTextLayout | None = None
        self._first = 0

    @property
    def text(self) -> str:
        return " ".join(x for x in (self.firm, self.tentative) if x)

    def say(self, firm: str, tentative: str, bar: QRect) -> None:
        self.firm, self.tentative = firm, tentative
        if not self.text:
            self.hide()
            return
        self.follow(bar, force=True)
        self.show()
        self.update()

    def clear(self) -> None:
        self.firm = self.tentative = ""
        self.hide()

    def follow(self, bar: QRect, force: bool = False) -> None:
        """Fica acima da barra; se não couber na tela, abaixo."""
        if not (force or self.isVisible()):
            return
        scr = QGuiApplication.screenAt(bar.center()) or QGuiApplication.primaryScreen()
        g = scr.availableGeometry()
        width = min(WIDTH, g.width() - 8)
        self._arrange(width - 2 * PAD_X)
        n = self._lines.lineCount() - self._first
        height = round(n * self._lines.lineAt(0).height()) + 2 * PAD_Y
        x = max(g.left() + 4, min(bar.center().x() - width // 2, g.right() - width - 4))
        y = bar.top() - GAP - height
        self.setGeometry(x, y if y >= g.top() else bar.bottom() + GAP, width, height)

    def _arrange(self, width: int) -> None:
        # Quebra o texto inteiro desde o começo: assim as linhas prontas não mudam de lugar a cada palavra nova.
        self.ensurePolished()
        lay = QTextLayout(self.text, self.font())
        opt = QTextOption()
        opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        lay.setTextOption(opt)
        part = QTextLayout.FormatRange()
        part.start, part.length = len(self.text) - len(self.tentative), len(self.tentative)
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(C["soft"]))
        part.format = fmt
        lay.setFormats([part])
        lay.beginLayout()
        y = 0.0
        while (ln := lay.createLine()).isValid():
            ln.setLineWidth(width)
            ln.setPosition(QPointF(0, y))
            y += ln.height()
        lay.endLayout()
        self._lines, self._first = lay, max(0, lay.lineCount() - LINES)

    def showEvent(self, e):  # noqa: N802
        super().showEvent(e)
        win.never_activate(int(self.winId()))

    def paintEvent(self, _):  # noqa: N802
        if not self._lines:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(C["line"]), 1))
        p.setBrush(QColor(C["bg"]))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 16, 16)
        # QTextLayout.draw() desenharia todas as linhas; o recorte esconde as que já passaram.
        p.setClipRect(self.rect().adjusted(PAD_X, PAD_Y, -PAD_X, -PAD_Y))
        p.setPen(QColor(C["ink"]))
        self._lines.draw(p, QPointF(PAD_X, PAD_Y - self._lines.lineAt(self._first).y()))
