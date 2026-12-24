"""Cola o resultado no campo certo e devolve o que você tinha copiado (texto, imagem, arquivos...)."""
from __future__ import annotations

import logging
import time
from typing import Callable

from PySide6.QtCore import QMimeData, QObject, QTimer
from PySide6.QtGui import QGuiApplication

from .. import context, win

log = logging.getLogger(__name__)
# Pede ao Windows e a gerenciadores de área de transferência que não guardem o texto no histórico (Win+V).
_PRIVATE = 'application/x-qt-windows-mime;value="ExcludeClipboardContentFromMonitorProcessing"'
WAIT_KEYS_S = 3.0
RESTORE_MS = 900  # programas lentos (Electron) demoram a ler a área de transferência


def _copy_of(src: QMimeData) -> QMimeData | None:
    """Cópia independente: o objeto original some assim que a área de transferência muda."""
    out, any_ = QMimeData(), False
    try:
        if src.hasImage():
            out.setImageData(src.imageData())
            any_ = True
        for f in src.formats():
            if f == "application/x-qt-image":
                continue
            data = src.data(f)
            if data.size():
                out.setData(f, data)
                any_ = True
    except Exception:
        log.exception("cópia da área de transferência")
    return out if any_ else None


class Paster(QObject):
    def __init__(self, settings):
        super().__init__()
        self.s = settings
        self._saved: QMimeData | None = None   # o que você tinha copiado
        self._seq = 0                          # nossa última cópia
        self._restore = QTimer(self, singleShot=True, interval=RESTORE_MS, timeout=self._do_restore)

    def copy(self, text: str) -> None:
        """Copia para ficar (o usuário vai colar)."""
        self._restore.stop()
        self._saved = None
        QGuiApplication.clipboard().setText(text)

    def paste(self, text: str, ctx: context.Context, done: Callable[[str], None], html: str = "") -> None:
        """Chama `done` com "pasted" ou "copied" (a janela mudou: o texto ficou copiado, nada foi colado)."""
        self._try(text, ctx, done, time.monotonic() + WAIT_KEYS_S, html)

    def _try(self, text, ctx, done, deadline, html="") -> None:
        if not win.IS_WIN or not context.same_place(ctx, context.foreground()):
            self.copy(text)
            return done("copied")
        if win.modifiers_down():
            if time.monotonic() > deadline:
                self.copy(text)
                return done("copied")
            QTimer.singleShot(30, lambda: self._try(text, ctx, done, deadline, html))
            return
        cb = QGuiApplication.clipboard()
        if self.s.restore_clipboard and not self._restore.isActive():
            self._saved = _copy_of(cb.mimeData())
        self._restore.stop()
        m = QMimeData()
        m.setText(text)
        if html:
            m.setHtml(html)
        m.setData(_PRIVATE, b"\x00")
        cb.setMimeData(m)
        self._seq = win.clipboard_sequence()
        QTimer.singleShot(40, lambda: self._press(text, ctx, done))

    def _press(self, text, ctx, done) -> None:
        if not context.same_place(ctx, context.foreground()) or not win.send_ctrl_v():
            self.copy(text)
            return done("copied")
        if self.s.restore_clipboard:
            self._restore.start()
        done("pasted")

    def _do_restore(self) -> None:
        saved, self._saved = self._saved, None
        if win.clipboard_sequence() != self._seq:
            return  # você copiou outra coisa nesse meio-tempo: não mexe
        cb = QGuiApplication.clipboard()
        cb.setMimeData(saved) if saved else cb.clear()
