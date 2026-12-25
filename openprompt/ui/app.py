"""Junta motor, janela, barra flutuante, atalhos e ícone perto do relógio."""
from __future__ import annotations

import logging
import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QActionGroup
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from .. import __version__, auth, context, update, win
from ..config import APP_TITLE, Settings
from ..engine import Engine
from ..llm import LLMError
from ..prompts import TARGETS
from . import theme
from .bar import Bar
from .paste import Paster
from .window import USAGE_URL, Window, open_url

log = logging.getLogger(__name__)
_SERVER = "OpenPrompt-instancia"
CHECK_EVERY_S = 3600      # procura versão nova sozinho
CHECK_ON_OPEN_S = 600     # ao abrir a janela, se a última procura tiver mais que isso


class App(QObject):
    # Sinais: trazem os avisos das outras linhas de execução para a da interface.
    engine_event = Signal(object)
    hotkey = Signal(str, object)
    login_done = Signal(object)
    models_done = Signal(object)
    logout_done = Signal(bool)
    update_event = Signal(str, object)

    def __init__(self, qt: QApplication, minimized: bool = False):
        super().__init__()
        self.qt = qt
        self.s = Settings.load()
        self.account = auth.account_email()
        self.had_account = bool(self.account) or auth.has_registration()
        self.logging_in = False
        self.login_note = ""
        self.models: list[dict] = []
        self.hotkey_problem = ""
        self._cancel_login = threading.Event()
        self._models_busy = False
        # Atualização: "" | checking | latest | available | downloading | error
        self.update_state, self.update_note = "", ""
        self.release: update.Release | None = None
        self._announced = ""
        self._checked_at: float | None = None

        self.engine_event.connect(self._on_event)
        self.hotkey.connect(self.toggle)
        self.login_done.connect(self._on_login)
        self.models_done.connect(self._on_models)
        self.logout_done.connect(self._on_logout)
        self.update_event.connect(self._on_update)

        self.engine = Engine(self.s, lambda *a: self.engine_event.emit(a))
        self.paster = Paster(self.s)
        self.hotkeys = win.Hotkeys()
        theme.load_fonts()
        self._style()
        self.register_hotkeys()
        self.window = Window(self)
        self.window.toggle.connect(self._toggle_here)
        self.window.hidden_to_tray.connect(self._explain_tray)
        self.bar = Bar(self.s, self.engine)
        self.bar.toggled.connect(self._toggle_here)
        self.bar.canceled.connect(self.engine.cancel)
        self.bar.open_app.connect(self.show_window)
        self.bar.moved.connect(lambda x, y: self.set("bar_pos", [x, y]))
        self._tray()
        qt.styleHints().colorSchemeChanged.connect(self._theme_changed)
        self._poll = QTimer(self, interval=700, timeout=self._poll_download)
        self._poll.start()
        self._hourly = QTimer(self, interval=CHECK_EVERY_S * 1000, timeout=self._auto_check)
        self._hourly.start()
        QTimer.singleShot(5000, self, self._auto_check)  # depois da abertura, para não atrasá-la
        self.engine.load_voice()
        if not minimized:
            self.show_window()

    # ---------------------------------------------------------------- aparência
    def _style(self) -> None:
        self.qt.setWindowIcon(theme.app_icon())
        self.qt.setStyleSheet(theme.stylesheet())

    def _theme_changed(self) -> None:
        self.qt.setStyleSheet(theme.stylesheet())
        self.window.build()
        self.window.paint_titlebar()

    def _tray(self) -> None:
        self.tray = QSystemTrayIcon(theme.app_icon(), self)
        self.tray.setToolTip(APP_TITLE)
        m = self._menu = QMenu()
        m.addAction("Abrir", self.show_window)
        sub = m.addMenu("IA de destino do prompt")
        self._target_group = QActionGroup(self)
        for k, (name, _t, _m) in TARGETS.items():
            a = sub.addAction(name, lambda k=k: self.set("target", k))
            a.setCheckable(True)
            a.setChecked(k == self.s.target)
            a.setData(k)
            self._target_group.addAction(a)
        self._bar_action = m.addAction("Mostrar a barra flutuante")
        self._bar_action.setCheckable(True)
        self._bar_action.setChecked(self.s.show_bar)
        self._bar_action.toggled.connect(lambda v: self.set("show_bar", v))
        m.addSeparator()
        m.addAction("Procurar atualização", lambda: (self.show_window(), self.window.go(3), self.check_update()))
        m.addAction("Sair", self.quit)
        self.tray.setContextMenu(m)
        self.tray.activated.connect(
            lambda r: self.show_window() if r != QSystemTrayIcon.ActivationReason.Context else None)
        self.tray.show()

    def _explain_tray(self) -> None:
        if not getattr(self, "_explained", False):
            self._explained = True
            self.tray.showMessage(APP_TITLE, "O app continua ligado aqui, perto do relógio. Para fechar, "
                                             "clique com o botão direito e escolha Sair.", theme.app_icon(), 6000)

    def show_window(self) -> None:
        w = self.window
        w.showNormal() if w.isMinimized() else w.show()
        w.raise_()
        w.activateWindow()
        if self._checked_at is not None and time.monotonic() - self._checked_at > CHECK_ON_OPEN_S:
            self._auto_check()

    def quit(self) -> None:
        self.engine.cancel()
        self.hotkeys.close()
        self.tray.hide()
        self.qt.quit()

    # ---------------------------------------------------------------- preferências
    def set(self, key: str, value) -> None:
        if getattr(self.s, key) == value:
            return
        setattr(self.s, key, value)
        try:
            self.s.save()
        except OSError as e:
            log.error("não consegui salvar as preferências: %s", e)
        self.engine.apply_settings()
        if key.startswith("hotkey_"):
            self.register_hotkeys()
            self.window.show_hotkey_problem(self.hotkey_problem)
            self.bar.refresh_tips()
            self.window.refresh()
        elif key == "target":
            self.window.target.choose(value)
            for a in self._target_group.actions():
                a.setChecked(a.data() == value)
        elif key == "show_bar":
            self._bar_action.setChecked(value)
            self.window.bar_toggle.setChecked(value)
            if self.engine.state == "idle":
                self.bar.show_idle()

    # ---------------------------------------------------------------- atalhos
    def register_hotkeys(self) -> None:
        bad = []
        for name, mode in (("hotkey_dictate", "dictate"), ("hotkey_improve", "improve")):
            combo = getattr(self.s, name)
            # A janela em foco é lida já aqui, no instante do toque.
            if not self.hotkeys.set(name, combo, lambda mode=mode: self.hotkey.emit(mode, context.foreground())):
                bad.append(win.pretty_hotkey(combo))
        self.hotkey_problem = (f"{' e '.join(bad)} já é usado por outro programa. Escolha outra combinação."
                               if bad else "")

    def pause_hotkeys(self, on: bool) -> None:
        if on:
            for n in ("hotkey_dictate", "hotkey_improve"):
                self.hotkeys.unset(n)
        else:
            self.register_hotkeys()

    def _toggle_here(self, mode: str) -> None:
        self.toggle(mode, context.foreground())

    def toggle(self, mode: str, ctx: context.Context) -> None:
        self.engine.toggle(mode, ctx)

    # ---------------------------------------------------------------- avisos do motor
    def _on_event(self, ev: tuple) -> None:
        kind = ev[0]
        if kind == "state":
            state = ev[1]
            if state == "recording":  # Esc só é "nosso" durante a gravação
                self.hotkeys.set("cancel", self.s.hotkey_cancel, self.engine.cancel)
            else:
                self.hotkeys.unset("cancel")
            self.tray.setIcon(theme.app_icon(recording=state == "recording"))
            self.bar.set_state(state)
            self.window.refresh()
        elif kind == "notice":
            self.bar.message(ev[1], "warn", ms=6000)
        elif kind == "voice":
            self.window.refresh()
            self.bar.refresh_voice()
            if ev[1] == "error":
                self.bar.message(ev[2], "warn", [("Tentar de novo", self.engine.load_voice), ("Abrir o app", self.show_window)], 20000)
        elif kind == "live":
            self.bar.live(ev[1], ev[2])
        elif kind == "result":
            self._deliver(ev[1], ev[2], ev[3])
        elif kind == "failed":
            self._failed(ev[1], ev[2], ev[3])

    def _deliver(self, entry, ctx, deliver: bool) -> None:
        self._refresh_lists()
        if not deliver or ctx.own:
            self.bar.message("Pronto", actions=[("Copiar", lambda: self.copy(entry.text))], ms=6000)
            return

        def done(how: str) -> None:
            if self.s.beep:
                win.beep("done")
            if how == "pasted":
                self.bar.message(f"Colado em {ctx.label}" if ctx.app else "Colado")
            else:
                self.bar.message("Você mudou de janela. O texto está copiado: aperte Ctrl + V onde quiser.", ms=9000)
        self.paster.paste(entry.text, ctx, done, entry.html)

    def _failed(self, entry, msg: str, kind: str) -> None:
        self._refresh_lists()
        acts = []
        if kind == "login":
            self.account = auth.account_email()
            self.window.refresh()
            acts.append(("Entrar", lambda: (self.show_window(), self.login())))
        elif kind == "limit":
            acts.append(("Gerenciar uso", lambda: open_url(USAGE_URL)))
        else:
            acts.append(("Tentar de novo", lambda: self.engine.retry(entry.id, ctx=context.foreground())))
        if entry.raw:
            acts.append(("Colar sem IA", lambda: self.engine.retry(entry.id, plain=True, ctx=context.foreground())))
        self.bar.message(f"{msg} Sua fala está guardada.", "warn", acts, 20000)

    def _refresh_lists(self) -> None:
        self.window._refresh_last()
        if self.window.stack.currentIndex() == 1:
            self.window.refresh_history()

    def _poll_download(self) -> None:
        if self.engine.voice == "loading":
            if self.window.isVisible():
                self.window.refresh_download()
            self.bar.refresh_voice()

    # ---------------------------------------------------------------- ações
    def copy(self, text: str) -> None:
        self.paster.copy(text)
        self.bar.message("Copiado", ms=1800)

    def retry(self, entry_id: str) -> None:
        self.engine.retry(entry_id)

    # ---------------------------------------------------------------- atualização
    def _auto_check(self) -> None:
        if self.s.check_updates:
            self.check_update(quiet=True)

    def check_update(self, quiet: bool = False) -> None:
        if self.update_state in ("checking", "downloading"):
            return
        self._checked_at = time.monotonic()
        if not quiet:
            self.update_state = "checking"
            self.window.refresh_update()

        def run():
            try:
                self.update_event.emit("checked", update.check())
            except update.UpdateError as e:
                self.update_event.emit("quiet" if quiet else "error", str(e))
            except Exception:
                log.exception("procurar versão")
                self.update_event.emit("quiet" if quiet else "error", "Não consegui procurar a versão nova.")
        threading.Thread(target=run, name="atualizacao", daemon=True).start()

    def install_update(self) -> None:
        rel = self.release
        if not rel or self.update_state == "downloading":
            return
        self.update_state, self.update_note = "downloading", "Baixando…"
        self.window.refresh_update()

        def run():
            try:
                folder = update.download(rel, lambda pct: self.update_event.emit("progress", pct))
                self.update_event.emit("ready", folder)
            except update.UpdateError as e:
                self.update_event.emit("error", str(e))
            except Exception:
                log.exception("baixar versão")
                self.update_event.emit("error", "Não consegui baixar a versão nova. Nada foi trocado.")
        threading.Thread(target=run, name="atualizacao", daemon=True).start()

    def _on_update(self, kind: str, value) -> None:
        if kind == "quiet":  # a procura automática falhou: tenta de novo na próxima, sem incomodar
            return
        if self.update_state == "downloading" and kind == "checked":
            return
        if kind == "checked":
            self.release, self.update_note = value, ""
            self.update_state = "available" if value else "latest"
            if value and value.version != self._announced:
                self._announced = value.version
                if not self.window.isVisible():
                    self.tray.showMessage(APP_TITLE, f"A versão {value.version} está disponível. Abra o app para "
                                                     "atualizar.", theme.app_icon(), 8000)
        elif kind == "progress":
            self.update_note = f"Baixando… {value}%"
        elif kind == "error":
            self.update_state, self.update_note = "error", value
        elif kind == "ready":
            if self.engine.state != "idle":  # não corta uma fala no meio
                self.update_note = "Assim que você terminar a fala, o app reinicia."
                QTimer.singleShot(1000, self, lambda: self._on_update("ready", value))
            else:
                try:
                    update.install(value)
                except update.UpdateError as e:
                    self.update_state, self.update_note = "error", str(e)
                else:
                    log.info("atualizando da %s para a %s", __version__, self.release and self.release.version)
                    self.quit()
                    return
        self.window.refresh_update()

    # ---------------------------------------------------------------- conta do ChatGPT
    def login(self, new_account: bool = False) -> None:
        if self.logging_in:
            self._cancel_login.set()
            return
        self.logging_in, self.login_note = True, ""
        cancel = self._cancel_login = threading.Event()
        self.window.refresh()

        def run():
            try:
                r = auth.login(cancel, new_account)
            except auth.AuthError as e:
                r = str(e)
            except Exception as e:
                log.exception("login")
                r = f"O login falhou ({type(e).__name__}). Veja o arquivo app.log na pasta de dados."
            self.login_done.emit(r)
        threading.Thread(target=run, name="login", daemon=True).start()

    def _on_login(self, r) -> None:
        self.logging_in = False
        self.account = auth.account_email()
        self.had_account = self.had_account or auth.has_registration()
        self.login_note = r if isinstance(r, str) else ""
        self.engine.llm.reset()
        self.models = []
        self.window.refresh()
        self.show_window()
        if not self.login_note:
            self.load_models()
            if not self.s.welcomed_plan:
                self.set("welcomed_plan", True)
                box = QMessageBox(QMessageBox.Icon.Information, APP_TITLE, "Você está usando seu plano do ChatGPT",
                                  parent=self.window)
                box.setInformativeText("O texto que o app escreve conta no uso do seu plano. Você acompanha e define "
                                       "limites nas configurações do ChatGPT.")
                box.addButton("Entendi", QMessageBox.ButtonRole.AcceptRole)
                manage = box.addButton("Gerenciar uso", QMessageBox.ButtonRole.HelpRole)
                box.exec()
                if box.clickedButton() is manage:
                    open_url(USAGE_URL)

    def logout(self) -> None:
        def run():
            try:
                ok = auth.logout()
            except Exception:
                log.exception("sair")
                ok = False
            self.logout_done.emit(ok)
        threading.Thread(target=run, daemon=True).start()

    def _on_logout(self, confirmed: bool) -> None:
        self.account = auth.account_email()
        self.models = []
        self.engine.llm.reset()
        self.login_note = "" if confirmed else ("Você saiu neste computador, mas o ChatGPT não confirmou. "
                                                "Se quiser, desconecte o app em Gerenciar uso, no ChatGPT.")
        self.window.refresh()

    def load_models(self) -> None:
        if self.models or self._models_busy or not self.account:
            return
        self._models_busy = True

        def run():
            try:
                r = self.engine.llm.list_models()
            except LLMError as e:
                log.warning("lista de modelos: %s", e)
                r = []
            except Exception:
                log.exception("lista de modelos")
                r = []
            self.models_done.emit(r)
        threading.Thread(target=run, daemon=True).start()

    def _on_models(self, models: list) -> None:
        self._models_busy = False
        self.models = models
        self.window.fill_models(models)


def _already_running() -> bool:
    """Se o app já está aberto, pede para ele aparecer."""
    s = QLocalSocket()
    s.connectToServer(_SERVER)
    if not s.waitForConnected(300):
        return False
    s.write(b"mostrar")
    s.waitForBytesWritten(300)
    s.disconnectFromServer()
    return True


def run(minimized: bool = False) -> int:
    win.set_app_id()
    qt = QApplication.instance() or QApplication([APP_TITLE])
    qt.setApplicationName(APP_TITLE)
    qt.setStyle("Fusion")
    qt.setQuitOnLastWindowClosed(False)
    if _already_running():
        return 0
    QLocalServer.removeServer(_SERVER)
    server = QLocalServer()
    server.listen(_SERVER)
    app = App(qt, minimized)

    def show():
        c = server.nextPendingConnection()
        if c:
            c.disconnected.connect(c.deleteLater)
        app.show_window()
    server.newConnection.connect(show)
    return qt.exec()
