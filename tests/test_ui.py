import time
import pytest
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QFontDatabase, QKeyEvent
from PySide6.QtWidgets import QApplication
from openprompt import engine
from openprompt.config import Settings
from openprompt.context import Context
from openprompt.history import Entry
from openprompt.ui import app as A, theme
from openprompt.ui.widgets import HotkeyField


@pytest.fixture
def ui(monkeypatch):
    qt = QApplication.instance() or QApplication([])
    monkeypatch.setattr(engine.Engine, "load_voice", lambda self: setattr(self, "voice", "ready"))
    a = A.App(qt)
    a.s.beep = False
    a.s.check_updates = False
    a.pump = lambda t=0.1: [(_e := time.time() + t), [qt.processEvents() or time.sleep(0.005) for _ in range(int(t / 0.005))]]
    yield a
    a._poll.stop(); a.tray.hide(); a.window.hide(); a.bar.hide()

def test_settings_are_saved_and_mirrored(ui):
    ui.set("target", "claude-haiku")
    assert Settings.load().target == "claude-haiku" and ui.window.target.currentData() == "claude-haiku"
    ui._bar_action.setChecked(False)
    assert ui.window.bar_toggle.isChecked() is False and Settings.load().show_bar is False
    assert not ui.bar.isVisible()

def test_result_error_and_theme(ui):
    e = Entry("dictate", "Gmail", raw="oi", text="Oi.")
    ui.engine.history.put(e)
    ui._deliver(e, Context(own=True), True)
    assert ui.bar.view == "message" and ui.window.last_text.text() == "Oi."
    ui._failed(e, "Sem conexão.", "")
    assert [b.text() for b in ui.bar._actions] == ["Tentar de novo", "Colar sem IA"]
    ui.window.go(1)
    ui._theme_changed()
    ui.pump()
    assert ui.window.stack.currentIndex() == 1

def test_message_is_not_erased_by_state(ui):
    ui.bar.message("Colado")
    ui.bar.set_state("idle")
    assert ui.bar.view == "message"
    ui.engine._mode = "dictate"
    ui.bar.set_state("recording")
    assert ui.bar.view == "recording"
    ui.engine._mode = ""

def test_close_keeps_running(ui):
    ui.window.close()
    assert not ui.window.isVisible()

def test_hotkey_field(ui):
    f = HotkeyField("ctrl+f8"); got = []
    f.chosen.connect(got.append)
    key = lambda k, m=Qt.KeyboardModifier.NoModifier: f.event(QKeyEvent(QEvent.Type.KeyPress, k, m))
    f._start(); key(Qt.Key.Key_D); assert got == []
    key(Qt.Key.Key_D, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)
    assert got == ["ctrl+alt+d"] and f.text() == "Ctrl + Alt + D"
    f._start(); key(Qt.Key.Key_Escape); assert f.value == "ctrl+alt+d"

def _luz(cor):
    v = [int(cor[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b

def test_text_contrast():
    pares = [("ink", "bg"), ("ink", "card"), ("soft", "bg"), ("soft", "card"), ("accent", "bg"), ("bad", "card"),
             ("accent_ink", "accent"), ("ink", "accent_soft"), ("soft", "hover")]
    pares += [(m + a, m + "_bg") for m in ("dictate", "improve") for a in ("_ink", "_soft")]
    casos = [(t, a, b) for t in (theme.LIGHT, theme.DARK) for a, b in pares]
    casos += [(theme.BAR, a, "bg") for a in ("ink", "soft", "bad", "ok", "dictate", "improve")]
    for t, a, b in casos:
        x, y = sorted((_luz(t[a]), _luz(t[b])))
        assert (y + 0.05) / (x + 0.05) >= 4.5, (a, b)

def test_fonts_ship_with_the_app(ui):
    assert {"Gabarito", "Figtree"} <= set(QFontDatabase.families())

def test_only_the_recording_mode_moves_and_stops(ui):
    art = ui.window.mode_art
    for mode, other in (("dictate", "improve"), ("improve", "dictate")):
        ui.engine._mode = mode
        ui.bar.set_state("recording"); ui.window.refresh()
        assert art[mode].state == "recording" and art[other].state == "idle"
        assert art[mode]._t.isActive() and not art[other]._t.isActive()
    ui.engine._mode, ui.engine._busy = "", "writing"
    ui.window.refresh()
    assert art["improve"].state == "busy"
    ui.window.hide(); ui.pump()
    assert not art["improve"]._t.isActive()  # escondida, a janela não gasta processador
    ui.window.show(); ui.engine._busy = ""; ui.bar.set_state("idle"); ui.window.refresh()
    assert not art["improve"]._t.isActive() and not ui.bar._tick.isActive()

def test_round_buttons_and_full_messages(ui):
    ui.pump()
    assert ui.window.mode_btn["dictate"].height() >= 40 and ui.window.set_login.sizeHint().height() >= 36
    ui.engine._mode = "dictate"; ui.bar.set_state("recording"); ui.pump()
    assert ui.bar.finish.height() >= 28
    ui.engine._mode = ""
    ui.bar.message("Você mudou de janela. O texto está copiado: aperte Ctrl + V onde quiser.")
    ui.pump()
    assert ui.bar.text.width() >= ui.bar.text.sizeHint().width()

def test_bar_is_small_until_the_mouse_comes(ui, monkeypatch):
    over = [False]
    monkeypatch.setattr(ui.bar, "_hovered", lambda: over[0])
    ui.bar.show_idle()
    small = ui.bar.geometry()
    assert ui.bar.small and small.width() <= 32 and small.height() <= 32
    over[0] = True; ui.bar.expand()
    assert ui.bar.width() > 120 and ui.bar.dictate.isVisible() and ui.bar.geometry().contains(small)  # cresce sem fugir do mouse
    ui.bar._maybe_shrink(); assert not ui.bar.small
    over[0] = False; ui.bar._maybe_shrink(); assert ui.bar.small
    ui.engine._mode = "dictate"; ui.bar.set_state("recording")
    assert ui.bar.finish.isVisible() and not ui.bar.small
    ui.engine._mode = ""

def test_update_button(ui, monkeypatch, tmp_path):
    from openprompt import update
    w, calls = ui.window, []
    assert w.up_card.isHidden() and w.ver_btn.text() == "Procurar atualização"
    ui._on_update("quiet", "sem internet"); assert ui.update_state == ""
    ui._on_update("checked", update.Release("9.0.0", "u", "s", "p"))
    assert not w.up_card.isHidden() and "9.0.0" in w.up_title.text() and w.ver_btn.text() == "Atualizar agora"
    monkeypatch.setattr(update, "download", lambda rel, cb: (_ for _ in ()).throw(update.UpdateError("Parou.")))
    ui.install_update(); ui.pump(0.3)
    assert w.up_text.text() == "Parou." and w.up_btn.isEnabled()
    monkeypatch.setattr(update, "install", calls.append); monkeypatch.setattr(ui, "quit", lambda: calls.append("quit"))
    ui.engine._busy = "writing"; ui._on_update("ready", tmp_path); assert calls == []  # espera a fala terminar
    ui.engine._busy = ""; ui._on_update("ready", tmp_path); assert calls == [tmp_path, "quit"]

def test_voice_download_is_visible_in_both_places(ui):
    p = ui.engine.stt.progress
    p.enter("downloading"); p.done, p.total = 120_000_000, 486_000_000
    ui.engine.voice = "loading"; ui.engine._mode = "dictate"; ui.engine._busy = "transcribing"
    ui.bar.set_state("transcribing"); ui.window.refresh(); ui._poll_download()
    assert ui.bar.text.text() == "Baixando a voz: 24%" and "120 de 486 MB" in ui.window.voice_text.text()
    p.done = 243_000_000; ui._poll_download()
    assert ui.bar.text.text() == "Baixando a voz: 50%" and ui.window.voice_bar.value() == 500
    p.last -= 20; ui._poll_download()
    assert "parado há 20 s" in ui.bar.text.text() and "parou" in ui.window.voice_text.text()
    ui.engine.voice = "ready"; ui.bar.refresh_voice(); assert ui.bar.text.text() == "Transcrevendo…"
    ui.engine._mode = ui.engine._busy = ""

def test_live_text_follows_the_bar_and_leaves_with_it(ui):
    cap = ui.bar.caption
    ui._on_event(("live", "atrasado", "")); assert not cap.isVisible()
    ui.engine._mode = "dictate"; ui.bar.set_state("recording")
    ui._on_event(("live", "Bom dia,", "tudo bem"))
    assert cap.isVisible() and cap.text == "Bom dia, tudo bem" and cap.geometry().bottom() < ui.bar.y()
    one = cap.height()
    ui._on_event(("live", "palavra " * 200, "fim")); ui.pump()
    assert one < cap.height() < one * 3.5       # só as últimas linhas
    ui.bar.move(300, 0); assert cap.y() > ui.bar.geometry().bottom()  # sem espaço em cima, vai para baixo
    ui.engine._mode = ""; ui.engine._busy = "writing"; ui.bar.set_state("writing"); assert cap.isVisible()
    ui.bar.message("Colado"); assert not cap.isVisible() and cap.text == ""
    ui.engine._busy = ""

def test_live_text_can_be_turned_off(ui):
    ui.set("live_text", False)
    assert Settings.load().live_text is False

def test_opening_the_window_looks_for_updates_but_not_every_time(ui, monkeypatch):
    calls = []
    monkeypatch.setattr(ui, "_auto_check", lambda: calls.append(1))
    ui._checked_at = time.monotonic(); ui.show_window(); assert calls == []
    ui._checked_at -= A.CHECK_ON_OPEN_S + 1; ui.show_window(); assert calls == [1]
    assert ui._hourly.isActive() and ui._hourly.interval() == 3600 * 1000
