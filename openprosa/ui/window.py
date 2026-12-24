"""Janela principal: Início, Histórico, Personalizar e Ajustes."""
from __future__ import annotations

import time

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit,
                               QProgressBar, QStackedWidget, QVBoxLayout, QWidget)

from .. import __version__, audio, update, win
from ..config import APP_TITLE, DEFAULT_BLOCKED, data_dir
from ..prompts import TARGETS
from ..stt import MODELS
from ..voice_model import STALLED
from . import theme
from .widgets import (Combo, HotkeyField, Meter, Toggle, VoiceToText, badge, button, card, label, line, page, row, section,
                      set_role, setting)

USAGE_URL = "https://chatgpt.com/settings/usage"
MODE_NAMES = {"dictate": "Ditado", "improve": "Prompt"}


def open_url(url: str) -> None:
    QDesktopServices.openUrl(QUrl(url))


def _when(ts: float) -> str:
    t, now = time.localtime(ts), time.localtime()
    if t[:3] == now[:3]:
        return time.strftime("%H:%M", t)
    return time.strftime("%d/%m %H:%M", t)


def _empty(lay) -> None:
    while lay.count():
        w = lay.takeAt(0).widget()
        if w:
            w.hide()
            w.deleteLater()


class Window(QWidget):
    toggle = Signal(str)
    hidden_to_tray = Signal()

    def __init__(self, app):
        super().__init__(objectName="root")
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.app, self.s, self.engine = app, app.s, app.engine
        self._mode = ""  # último modo usado: é o desenho dele que se mexe
        self.setWindowTitle(APP_TITLE)
        self.setMinimumSize(780, 560)
        self.resize(940, 700)
        self.build()

    def build(self) -> None:
        """Monta tudo. Refeito quando o Windows troca entre claro e escuro."""
        at = self.stack.currentIndex() if hasattr(self, "stack") else 0
        if self.layout():
            QWidget().setLayout(self.layout())  # descarta o layout antigo e seus filhos
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        side = QWidget(objectName="side")
        side.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        side.setFixedWidth(200)
        nav = QVBoxLayout(side)
        nav.setContentsMargins(16, 24, 8, 16)
        nav.setSpacing(4)
        logo = QLabel()
        pm = theme.app_pixmap(60)
        pm.setDevicePixelRatio(2)
        logo.setPixmap(pm)
        name = label(APP_TITLE, "name", wrap=False)
        nav.addLayout(row(logo, name, 1, spacing=9))
        nav.addSpacing(18)
        self.stack = QStackedWidget()
        group = QButtonGroup(self)
        self.nav = []
        for i, (text, ic, build) in enumerate((("Início", "home", self._home), ("Histórico", "clock", self._history),
                                               ("Personalizar", "user", self._personal), ("Ajustes", "gear", self._settings))):
            b = button(text, lambda i=i: self.go(i), "nav", ic)
            b.setCheckable(True)
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)  # o contorno de foco aparece só pelo teclado
            group.addButton(b)
            nav.addWidget(b)
            self.nav.append(b)
            self.stack.addWidget(build())
        nav.addStretch(1)
        nav.addWidget(label(f"Versão {__version__}", "soft"))
        root.addWidget(side)
        root.addWidget(self.stack, 1)
        self.setFocus()
        self.go(at)
        self.refresh()

    def go(self, i: int) -> None:
        self.nav[i].setChecked(True)
        self.stack.setCurrentIndex(i)
        if i == 1:
            self.refresh_history()
        if i == 3:
            self.app.load_models()

    def showEvent(self, e):  # noqa: N802
        super().showEvent(e)
        self.paint_titlebar()

    def paint_titlebar(self) -> None:
        c = theme.palette()
        win.titlebar_color(int(self.winId()), c["bg"], c["ink"])

    def closeEvent(self, e):  # noqa: N802
        e.ignore()
        self.hide()
        self.hidden_to_tray.emit()

    # ================================================================ Início
    def _home(self) -> QWidget:
        area, lay = page("Fale. O texto sai pronto.")
        self.up_card, u = card(4)  # só aparece quando há versão nova
        self.up_title = label("", "strong")
        self.up_text = label("", "soft")
        self.up_btn = button("Atualizar agora", self.app.install_update, "primary")
        self.up_news = button("O que mudou", lambda: open_url(self.app.release.page), "link")
        r = row(self.up_title, self.up_news, self.up_btn)
        r.setStretch(0, 1)
        u.addLayout(r)
        u.addWidget(self.up_text)
        lay.addWidget(self.up_card)
        # Só aparece enquanto falta algo para funcionar.
        self.setup, s = card(10)
        s.addWidget(label("Para começar", "h2"))
        self.acc_text = label("")
        self.acc_btn = button("Entrar com o ChatGPT", self.app.login, "primary")
        s.addLayout(row(self.acc_text, self.acc_btn))
        s.itemAt(s.count() - 1).layout().setStretch(0, 1)
        self.acc_note = label("", "soft")
        s.addWidget(self.acc_note)
        self.voice_line = line()
        s.addWidget(self.voice_line)
        self.voice_text = label("")
        self.voice_btn = button("Tentar de novo", self.engine.load_voice)
        s.addLayout(row(self.voice_text, self.voice_btn))
        s.itemAt(s.count() - 1).layout().setStretch(0, 1)
        self.voice_bar = QProgressBar()
        self.voice_bar.setTextVisible(False)
        s.addWidget(self.voice_bar)
        lay.addWidget(self.setup)

        modes = QHBoxLayout()
        modes.setSpacing(14)
        self.mode_btn, self.mode_key, self.mode_art = {}, {}, {}
        for mode, title, text in (
                ("dictate", "Ditar texto", "Escreve o que você falou no formato do lugar: e-mail, documento, conversa, notas."),
                ("improve", "Melhorar prompt", "Transforma sua fala em um prompt bem estruturado para a IA de destino.")):
            c = QFrame()
            c.setProperty("role", mode)
            cl = QVBoxLayout(c)
            cl.setContentsMargins(22, 22, 22, 20)
            cl.setSpacing(6)
            art = VoiceToText(mode, lambda: self.engine.rec.level)
            cl.addWidget(art)
            cl.addSpacing(10)
            cl.addWidget(label(title, mode + "-title", wrap=False))
            d = label(text, mode + "-soft")
            d.setAlignment(Qt.AlignmentFlag.AlignTop)
            cl.addWidget(d, 1)
            cl.addSpacing(8)
            b = button("Falar agora", lambda m=mode: self.toggle.emit(m), mode, "mic")
            key = label("", mode + "-key", wrap=False)
            cl.addLayout(row(b, key, 1, spacing=12))
            self.mode_btn[mode], self.mode_key[mode], self.mode_art[mode] = b, key, art
            modes.addWidget(c, 1)
        lay.addLayout(modes)

        self.target = Combo([(n, k) for k, (n, _t, _m) in TARGETS.items()], self.s.target)
        self.target.picked.connect(lambda v: self.app.set("target", v))
        r = setting("IA de destino do prompt",
                    "No automático, o app reconhece a janela da IA. Você também pode dizer: \"faz um prompt pro Haiku\".", self.target)
        r.setContentsMargins(22, 8, 22, 8)
        lay.addLayout(r)

        self.last, ll = card(8)
        self.last_title = label("", "soft")
        self.last_text = label("", "speech")
        self.last_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.last_btns = QHBoxLayout()
        self.last_btns.setSpacing(4)
        self.last_badge = QHBoxLayout()
        self.last_badge.setAlignment(Qt.AlignmentFlag.AlignTop)
        body = QVBoxLayout()
        body.setSpacing(5)
        body.addWidget(self.last_title)
        body.addWidget(self.last_text)
        body.addLayout(self.last_btns)
        r = row(self.last_badge, body, spacing=14)
        r.setStretch(1, 1)
        ll.addLayout(r)
        lay.addWidget(self.last)
        lay.addStretch(1)
        self.plan = QWidget()
        pl = row(label("Usando o plano do ChatGPT", "soft", wrap=False),
                 button("Gerenciar uso", lambda: open_url(USAGE_URL), "link"), 1)
        pl.setContentsMargins(0, 0, 0, 0)
        self.plan.setLayout(pl)
        lay.addWidget(self.plan)
        return area

    def refresh(self) -> None:
        """Atualiza conta, modelo de voz, atalhos e o último resultado."""
        a, e = self.app, self.engine
        self._mode = e.mode or self._mode
        for mode, hk in (("dictate", self.s.hotkey_dictate), ("improve", self.s.hotkey_improve)):
            self.mode_key[mode].setText(win.pretty_hotkey(hk))
            on = e.state == "recording"
            busy = "recording" if on else "busy" if e.state in ("transcribing", "writing") else "idle"
            self.mode_art[mode].set_state(busy if mode == self._mode else "idle")
            self.mode_btn[mode].setText("Terminar" if on and e.mode == mode else "Falar agora")
            self.mode_btn[mode].setEnabled(not on or e.mode == mode)
        self.target.choose(self.s.target)
        connected = bool(a.account)
        self.plan.setVisible(connected)
        for w in (self.acc_text, self.acc_btn):
            w.setVisible(not connected)
        self.acc_note.setVisible(not connected and bool(a.login_note or a.logging_in))
        if a.logging_in:
            self.acc_text.setText("Termine o login no navegador que abriu e aceite o uso do plano.")
            self.acc_btn.setText("Cancelar")
            self.acc_note.setText("O app espera até 5 minutos.")
            set_role(self.acc_note, "soft")
        else:
            self.acc_text.setText("Conecte sua conta do ChatGPT. O app usa o seu plano para escrever o texto.")
            self.acc_btn.setText("Entrar com o ChatGPT")
            self.acc_note.setText(a.login_note)
            set_role(self.acc_note, "bad")
        loading, err = e.voice == "loading", e.voice == "error"
        self.voice_line.setVisible(not connected and (loading or err))
        self.voice_text.setVisible(loading or err)
        self.voice_bar.setVisible(loading)
        self.voice_btn.setVisible(err)
        if err:
            self.voice_text.setText(e.voice_error)
            set_role(self.voice_text, "bad")
        elif loading:
            self.refresh_download()
        self.setup.setVisible(not connected or loading or err)
        self._refresh_last()
        if hasattr(self, "set_acc"):
            self._refresh_account_setting()
            self.refresh_update()

    def refresh_update(self) -> None:
        """Aviso de versão nova no Início e linha da versão em Ajustes."""
        a = self.app
        state, rel = a.update_state, a.release
        busy = state == "downloading"
        self.up_card.setVisible(bool(rel))
        if rel:
            self.up_title.setText(f"Versão {rel.version} disponível")
            self.up_text.setText(a.update_note or "O app fecha, atualiza e abre de novo. Sua conta, seus ajustes e "
                                                  "seu histórico continuam.")
            set_role(self.up_text, "bad" if state == "error" else "soft")
            self.up_btn.setEnabled(not busy)
        self.ver_text.setText({"checking": "Procurando…", "latest": "Você já tem a mais nova."}.get(state, "")
                              or a.update_note or (f"A versão {rel.version} está disponível." if rel else ""))
        self.ver_text.setVisible(bool(self.ver_text.text()))
        set_role(self.ver_text, "bad" if state == "error" else "soft")
        self.ver_btn.setText("Atualizar agora" if rel else "Procurar atualização")
        self.ver_btn.setEnabled(state not in ("checking", "downloading"))

    def refresh_download(self) -> None:
        p = self.engine.stt.progress
        self.voice_text.setText(p.describe()[0])
        set_role(self.voice_text, "bad" if p.quiet >= STALLED else "")
        if p.fraction is None:
            self.voice_bar.setRange(0, 0)  # em movimento, sem medida
        else:
            self.voice_bar.setRange(0, 1000)
            self.voice_bar.setValue(int(p.fraction * 1000))

    def _refresh_last(self) -> None:
        items = self.engine.history.items
        self.last.setVisible(bool(items))
        if not items:
            return
        e = items[0]
        _empty(self.last_badge)
        self.last_badge.addWidget(badge(e.mode))
        self.last_title.setText(f"Última fala: {MODE_NAMES[e.mode]} em {e.place}, {_when(e.at)}"
                                + (f". {e.error}" if e.error else ""))
        set_role(self.last_title, "bad" if e.error else "soft")
        t = e.best or "O áudio ainda não foi transcrito."
        self.last_text.setText(t if len(t) < 900 else t[:900].rstrip() + "…")
        self._entry_buttons(self.last_btns, e)

    def _entry_buttons(self, lay: QHBoxLayout, e) -> None:
        _empty(lay)
        if e.best:
            lay.addWidget(button("Copiar", lambda: self.app.copy(e.best), "act", "copy"))
        if e.text and e.raw and e.text != e.raw:
            lay.addWidget(button("Copiar a fala original", lambda: self.app.copy(e.raw), "act"))
        if e.raw or e.id in self.engine._unsent:
            lay.addWidget(button("Refazer" if e.text else "Tentar de novo", lambda: self.app.retry(e.id), "act", "retry"))
        lay.addStretch(1)

    # ================================================================ Histórico
    def _history(self) -> QWidget:
        area, lay = page("Histórico")
        self.hist_note = label("", "soft")
        self.hist_clear = button("Apagar tudo", self._clear_history)
        r = row(self.hist_note, self.hist_clear)
        r.setStretch(0, 1)
        lay.addLayout(r)
        self.hist_list = QVBoxLayout()
        self.hist_list.setSpacing(10)
        lay.addLayout(self.hist_list)
        lay.addStretch(1)
        return area

    def refresh_history(self) -> None:
        _empty(self.hist_list)
        items = self.engine.history.items
        self.hist_clear.setVisible(bool(items))
        if not items:
            self.hist_note.setText("Suas falas aparecem aqui. Se a IA falhar ou você trocar de janela, nada se perde.")
            c, cl = card(4)
            art = VoiceToText("dictate", lambda: 0.0)
            art.setFixedWidth(270)
            cl.addWidget(art)
            cl.addSpacing(10)
            cl.addWidget(label("Faça a primeira", "h2"))
            cl.addWidget(label(f"Clique em um campo de texto, aperte {win.pretty_hotkey(self.s.hotkey_dictate)} e fale. "
                               "Aperte de novo para terminar.", "soft"))
            self.hist_list.addWidget(c)
        elif self.s.save_history:
            self.hist_note.setText("As 50 últimas falas, guardadas só neste computador e criptografadas pelo Windows.")
        else:
            self.hist_note.setText("As falas somem quando você fecha o app.")
        for e in items:
            c, outer = card()
            cl = QVBoxLayout()
            cl.setSpacing(5)
            r = row(badge(e.mode), cl, spacing=14)
            r.setAlignment(r.itemAt(0).widget(), Qt.AlignmentFlag.AlignTop)
            r.setStretch(1, 1)
            outer.addLayout(r)
            cl.addLayout(row(label(f"{MODE_NAMES[e.mode]} em {e.place}", "strong", wrap=False), 1,
                             label(_when(e.at), "soft", wrap=False)))
            if e.error:
                cl.addWidget(label(e.error, "bad"))
            t = e.best or "O áudio ainda não foi transcrito."
            body = label(t if len(t) < 600 else t[:600].rstrip() + "…")
            body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            cl.addWidget(body)
            btns = QHBoxLayout()
            btns.setSpacing(4)
            self._entry_buttons(btns, e)
            btns.addWidget(button("", lambda e=e: self._remove(e.id), "ghost", "trash", "Apagar esta fala"))
            cl.addLayout(btns)
            self.hist_list.addWidget(c)

    def _remove(self, entry_id: str) -> None:
        self.engine.history.remove(entry_id)
        self.refresh_history()
        self._refresh_last()

    def _clear_history(self) -> None:
        box = QMessageBox(QMessageBox.Icon.Question, APP_TITLE, "Apagar todas as falas guardadas? Não dá para desfazer.",
                          parent=self)
        yes = box.addButton("Apagar tudo", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("Cancelar", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is yes:
            self.engine.history.clear()
            self.refresh_history()
            self._refresh_last()

    # ================================================================ Personalizar
    def _text(self, value: str, height: int, hint: str, save) -> QPlainTextEdit:
        t = QPlainTextEdit(value)
        t.setPlaceholderText(hint)
        t.setFixedHeight(height)
        t.setTabChangesFocus(True)
        timer = QTimer(t, singleShot=True, interval=500, timeout=lambda: save(t.toPlainText()))
        t.textChanged.connect(timer.start)
        return t

    def _personal(self) -> QWidget:
        area, lay = page("Personalizar")
        cl = section(lay, "Nomes e siglas", "Um por linha. O app usa esta grafia quando ouvir algo parecido. A lista vai para o ChatGPT "
                     "junto com a sua fala.")
        w = self._text("\n".join(self.s.vocabulary), 120, "Exemplo:\nAnthropic\nIBGE", lambda t: self.app.set(
            "vocabulary", [x.strip() for x in t.splitlines() if x.strip()]))
        w.setAccessibleName("Nomes e siglas")
        cl.addWidget(w)
        cl = section(lay, "Seu jeito de escrever", "Descreva seu tom ou cole um trecho que você escreveu. Vale para o ditado e também vai para o "
                     "ChatGPT.")
        w = self._text(self.s.style_notes, 140, "Exemplo: frases curtas, tom direto, sem \"prezados\". Assino como Ana.",
                       lambda t: self.app.set("style_notes", t))
        w.setAccessibleName("Seu jeito de escrever")
        cl.addWidget(w)
        cl = section(lay, "Prompts no automático")
        tier = Combo([("Opus", "opus"), ("Sonnet", "sonnet"), ("Haiku", "haiku"), ("Fable", "fable")], self.s.claude_tier)
        tier.picked.connect(lambda v: self.app.set("claude_tier", v))
        cl.addLayout(setting("Modelo que você usa no Claude", "O título da janela não diz qual é o modelo.", tier))
        cl.addWidget(line())
        dft = Combo([("Claude", "claude"), ("ChatGPT", "gpt"), ("OpenBot", "openbot"), ("Outra IA", "generic")],
                    self.s.default_target)
        dft.picked.connect(lambda v: self.app.set("default_target", v))
        cl.addLayout(setting("Quando a janela não for reconhecida, preparar para", "", dft))
        lay.addStretch(1)
        return area

    # ================================================================ Ajustes
    def _check(self, lay: QVBoxLayout, key: str, title: str, help_: str = "") -> Toggle:
        b = Toggle(getattr(self.s, key))
        b.toggled.connect(lambda v: self.app.set(key, v))
        lay.addLayout(setting(title, help_, b))
        return b

    def _settings(self) -> QWidget:
        area, lay = page("Ajustes")
        s = self.s

        cl = section(lay, "Atalhos", "Um toque começa a gravar. Outro toque termina e cola o texto.")
        self.hk_note = label("", "bad")
        for key, title in (("hotkey_dictate", "Ditar texto"), ("hotkey_improve", "Melhorar prompt")):
            f = HotkeyField(getattr(s, key))
            f.capturing.connect(self.app.pause_hotkeys)
            f.chosen.connect(lambda v, key=key, f=f: self._hotkey(key, v, f))
            cl.addLayout(setting(title, "", f))
        cl.addLayout(setting("Descartar a gravação", "Só funciona enquanto você grava.", label("Esc", "key", wrap=False)))
        cl.addWidget(self.hk_note)
        self.show_hotkey_problem(self.app.hotkey_problem)

        cl = section(lay, "Voz", "A transcrição acontece neste computador. O áudio não sai daqui.")
        self.mic = Combo([], None, 230)
        self._fill_mics()
        self.mic.picked.connect(lambda v: self.app.set("microphone", v))
        cl.addLayout(setting("Microfone", "", self.mic))
        self.meter = Meter()
        self.meter_btn = button("Testar microfone", self._test_mic)
        cl.addLayout(row(self.meter_btn, 1, self.meter))
        cl.addWidget(line())
        m = Combo([(f"{n} ({mb} MB)", k) for k, (n, mb) in MODELS.items()], s.whisper_model)
        m.picked.connect(lambda v: self.app.set("whisper_model", v))
        cl.addLayout(setting("Modelo de voz", "Os mais precisos demoram mais para transcrever.", m))
        self._check(cl, "live_text", "Mostrar o texto enquanto você fala",
                    "As palavras aparecem junto da barra e podem mudar. O que é colado é o texto final, já revisado.")

        cl = section(lay, "ChatGPT")
        self.set_acc = label("")
        self.set_login = button("Entrar com o ChatGPT", self.app.login, "primary")
        self.set_out = button("Sair", self.app.logout)
        self.set_other = button("Entrar com outra conta", lambda: self.app.login(new_account=True), "link")
        r = row(self.set_acc, self.set_other, self.set_out, self.set_login)
        r.setStretch(0, 1)
        cl.addLayout(r)
        cl.addWidget(line())
        self.llm = Combo([("Padrão da conta", "")], "")
        self.fill_models(self.app.models)
        self.llm.picked.connect(lambda v: self.app.set("llm_model", v))
        cl.addLayout(setting("Modelo do ChatGPT", "Um modelo mais leve responde mais rápido.", self.llm))
        eff = Combo([("Mais rápida", "low"), ("Padrão do modelo", "")], s.llm_effort)
        eff.picked.connect(lambda v: self.app.set("llm_effort", v))
        cl.addLayout(setting("Resposta", "", eff))
        self._check(cl, "dictate_without_ai", "Ditar sem IA", "O texto sai na hora, mas sem se adaptar ao lugar.")

        cl = section(lay, "Privacidade", "O app não captura a tela. Para saber onde você está, lê só o nome do programa e o título da "
                     "janela. Para o ChatGPT vão a sua fala transcrita, o tipo de lugar (como \"e-mail, Gmail\") e o "
                     "que você escreveu em Personalizar.")
        self._check(cl, "send_window_title", "Enviar também o título da janela")
        self._check(cl, "save_history", "Guardar o histórico neste computador")
        self._check(cl, "restore_clipboard", "Devolver o que eu tinha copiado depois de colar")
        cl.addWidget(line())
        head = QVBoxLayout()
        head.setSpacing(2)
        head.addWidget(label("Não gravar em janelas com estas palavras"))
        head.addWidget(label("Uma por linha. Páginas de login já ficam bloqueadas.", "soft"))
        cl.addLayout(head)
        w = self._text("\n".join(s.blocked_apps), 120, "", lambda t: self.app.set(
            "blocked_apps", [x.strip() for x in t.splitlines() if x.strip()]))
        w.setAccessibleName("Palavras bloqueadas")
        cl.addWidget(w)
        cl.addLayout(row(button("Restaurar a lista padrão", lambda: w.setPlainText("\n".join(DEFAULT_BLOCKED)), "link"), 1))

        cl = section(lay, "Aplicativo")
        self.ver_text = label("", "soft")
        self.ver_btn = button("Procurar atualização", lambda: self.app.install_update() if self.app.release
                              else self.app.check_update())
        words = QVBoxLayout()
        words.setSpacing(2)
        words.addWidget(label(f"Versão {__version__}"))
        words.addWidget(self.ver_text)
        r = row(words, button("Ver versões", lambda: open_url(update.RELEASES_URL), "link"), self.ver_btn)
        r.setStretch(0, 1)
        cl.addLayout(r)
        self._check(cl, "check_updates", "Avisar quando houver versão nova", "O app pergunta ao GitHub ao abrir e de hora "
                    "em hora. Nada seu é enviado.")
        cl.addWidget(line())
        self.bar_toggle = self._check(cl, "show_bar", "Mostrar a barra flutuante",
                                      "Ela fica pequena e cresce com o mouse. Desligada, fica só o ícone perto do "
                                      "relógio, e a barra aparece ao gravar.")
        self._check(cl, "beep", "Tocar um som ao começar e terminar")
        auto = Toggle(win.autostart_enabled())
        auto.toggled.connect(win.set_autostart)
        cl.addLayout(setting("Abrir junto com o Windows", "", auto))
        cl.addLayout(row(button("Abrir a pasta de dados e registros",
                                lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(data_dir()))), "link"), 1))
        lay.addStretch(1)
        return area

    def _hotkey(self, key: str, value: str, field: HotkeyField) -> None:
        other = "hotkey_improve" if key == "hotkey_dictate" else "hotkey_dictate"
        if value == getattr(self.s, other):
            field.value = getattr(self.s, key)
            field.show_value()
            self.show_hotkey_problem("Os dois atalhos precisam ser diferentes.")
            return
        self.app.set(key, value)

    def show_hotkey_problem(self, text: str) -> None:
        self.hk_note.setText(text)
        self.hk_note.setVisible(bool(text))

    def _fill_mics(self) -> None:
        names = audio.list_microphones()
        self.mic.fill([("Padrão do Windows", "")] + [(n, n) for n in names], self.s.microphone)

    def _test_mic(self) -> None:
        if self.engine.state == "recording" or getattr(self, "_mic_rec", None):
            return
        rec = audio.Recorder(10, self.s.microphone)
        try:
            rec.start()
        except Exception:
            self.meter_btn.setText("Não consegui abrir o microfone")
            QTimer.singleShot(4000, lambda: self.meter_btn.setText("Testar microfone"))
            return
        self._mic_rec = rec
        self.meter_btn.setText("Fale algo…")
        t = QTimer(self, interval=50)
        t.timeout.connect(lambda: self.meter.set(rec.level))
        t.start()

        def end():
            t.stop()
            rec.discard()
            self._mic_rec = None
            self.meter.value = 0
            self.meter.update()
            self.meter_btn.setText("Testar microfone")
        QTimer.singleShot(5000, end)

    def fill_models(self, models: list[dict]) -> None:
        opts = [("Padrão da conta", "")] + [(m.get("display_name") or m["slug"], m["slug"]) for m in models]
        if self.s.llm_model and self.s.llm_model not in [o[1] for o in opts]:
            opts.append((self.s.llm_model, self.s.llm_model))
        self.llm.fill(opts, self.s.llm_model)

    def _refresh_account_setting(self) -> None:
        a = self.app
        self.set_acc.setText(f"Conectado como {a.account}" if a.account else
                             ("Termine o login no navegador." if a.logging_in else a.login_note or "Nenhuma conta conectada."))
        self.set_login.setText("Cancelar" if a.logging_in else "Entrar com o ChatGPT")
        self.set_login.setVisible(not a.account)
        self.set_out.setVisible(bool(a.account))
        self.set_other.setVisible(bool(a.had_account) and not a.logging_in and not a.account)
