"""Tudo que fala com o Windows: janela em foco, atalhos globais, colar e abrir com o Windows.

Os atalhos usam RegisterHotKey: o Windows avisa só quando a combinação registrada é apertada. O app não
escuta o resto do teclado, e o programa em foco não recebe a tecla do atalho.
Em outros sistemas as funções existem, mas não fazem nada (para testes e desenvolvimento).
"""
from __future__ import annotations

import logging
import os
import sys
import threading
from typing import Callable

IS_WIN = sys.platform == "win32"
log = logging.getLogger(__name__)

# ---------------------------------------------------------------- nomes de teclas (puro, testável)
MODS = {"alt": 0x1, "ctrl": 0x2, "shift": 0x4, "win": 0x8}
_ALIASES = {"control": "ctrl", "cmd": "win", "super": "win", "escape": "esc", "espaço": "space", "return": "enter"}
_VK = {
    "esc": 0x1B, "space": 0x20, "enter": 0x0D, "tab": 0x09, "backspace": 0x08, "insert": 0x2D, "delete": 0x2E,
    "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22, "up": 0x26, "down": 0x28, "left": 0x25,
    "right": 0x27, "pause": 0x13, "scrolllock": 0x91,
}
_VK.update({f"f{i}": 0x6F + i for i in range(1, 25)})
_VK.update({c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"})
_NAMES = {"ctrl": "Ctrl", "alt": "Alt", "shift": "Shift", "win": "Win", "esc": "Esc", "space": "Espaço",
          "enter": "Enter", "pageup": "Page Up", "pagedown": "Page Down"}


def parse_hotkey(text: str) -> tuple[int, int]:
    """"ctrl+alt+space" -> (modificadores, código da tecla). Levanta ValueError se for inválido."""
    parts = [_ALIASES.get(p.strip().lower(), p.strip().lower()) for p in text.split("+") if p.strip()]
    mods, keys = 0, []
    for p in parts:
        if p in MODS:
            mods |= MODS[p]
        else:
            keys.append(p)
    if len(keys) != 1 or keys[0] not in _VK:
        raise ValueError(f"atalho inválido: {text!r}")
    return mods, _VK[keys[0]]


def pretty_hotkey(text: str) -> str:
    return " + ".join(_NAMES.get(p, p.upper() if len(p) <= 3 else p.capitalize())
                      for p in (_ALIASES.get(x.strip().lower(), x.strip().lower()) for x in text.split("+")) if p)


def hotkey_ok_for_global(text: str) -> bool:
    """Tecla de digitação sozinha (ou só com Shift) deixaria o teclado inutilizável como atalho global."""
    try:
        mods, vk = parse_hotkey(text)
    except ValueError:
        return False
    is_f = 0x70 <= vk <= 0x87
    return is_f or vk in (0x13, 0x91) or bool(mods & (MODS["ctrl"] | MODS["alt"] | MODS["win"]))


if IS_WIN:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    user32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT,
                                    wintypes.UINT]
    user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                    ctypes.POINTER(wintypes.DWORD)]

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class _MOUSEINPUT(ctypes.Structure):  # só para a união ter o tamanho certo
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]

    class _INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT


# ---------------------------------------------------------------- janela em foco
def foreground_window() -> tuple[int, str, str, bool]:
    """(identificador, programa, título, é nossa?)"""
    if not IS_WIN:
        return 0, "", "", False
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return 0, "", "", False
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    process = ""
    h = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if h:
        try:
            size = wintypes.DWORD(1024)
            path = ctypes.create_unicode_buffer(size.value)
            if kernel32.QueryFullProcessImageNameW(h, 0, path, ctypes.byref(size)):
                process = path.value.rsplit("\\", 1)[-1]
        finally:
            kernel32.CloseHandle(h)
    return int(hwnd), process, buf.value, pid.value == os.getpid()


def never_activate(hwnd: int) -> None:
    """Clicar nesta janela não tira o foco do programa em uso (WS_EX_NOACTIVATE)."""
    if IS_WIN:
        style = user32.GetWindowLongW(wintypes.HWND(hwnd), -20)
        user32.SetWindowLongW(wintypes.HWND(hwnd), -20, style | 0x08000000)


def titlebar_color(hwnd: int, bg: str, ink: str) -> None:
    """Pinta a barra de título com a cor da janela. Só o Windows 11 aceita; nos outros, nada muda."""
    if IS_WIN:
        for attr, color in ((35, bg), (36, ink)):  # DWMWA_CAPTION_COLOR e DWMWA_TEXT_COLOR, em 0x00BBGGRR
            v = wintypes.DWORD(int(color[5:7] + color[3:5] + color[1:3], 16))
            try:
                ctypes.windll.dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), wintypes.DWORD(attr), ctypes.byref(v), 4)
            except (OSError, AttributeError):
                return


# ---------------------------------------------------------------- colar
def modifiers_down() -> bool:
    """Ctrl/Alt/Shift/Win ainda apertados? (colar agora viraria outro atalho)"""
    return IS_WIN and any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in (0x10, 0x11, 0x12, 0x5B, 0x5C))


def send_ctrl_v() -> bool:
    if not IS_WIN:
        return False
    UP = 0x2
    seq = [(0x11, 0), (0x56, 0), (0x56, UP), (0x11, UP)]
    arr = (_INPUT * len(seq))()
    for i, (vk, flags) in enumerate(seq):
        arr[i].type = 1  # INPUT_KEYBOARD
        arr[i].u.ki = _KEYBDINPUT(vk, 0, flags, 0, 0)
    return user32.SendInput(len(seq), arr, ctypes.sizeof(_INPUT)) == len(seq)


def clipboard_sequence() -> int:
    """Número que muda a cada cópia: diz se alguém copiou algo depois de nós."""
    return user32.GetClipboardSequenceNumber() if IS_WIN else 0


# ---------------------------------------------------------------- atalhos globais
_WM_HOTKEY, _WM_QUIT, _WM_APP = 0x0312, 0x0012, 0x8000


class Hotkeys:
    """Registra atalhos em uma linha de execução própria (o Windows exige registrar e ouvir na mesma)."""

    def __init__(self):
        self._jobs: list[Callable[[], None]] = []
        self._cbs: dict[int, Callable[[], None]] = {}
        self._ids: dict[str, int] = {}
        self._lock = threading.Lock()
        self._tid = 0
        self._ready = threading.Event()
        if IS_WIN:
            threading.Thread(target=self._loop, name="atalhos", daemon=True).start()
            self._ready.wait(5)

    def _loop(self) -> None:
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # cria a fila de mensagens
        self._tid = kernel32.GetCurrentThreadId()
        self._ready.set()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == _WM_HOTKEY:
                cb = self._cbs.get(msg.wParam)
                if cb:
                    try:
                        cb()
                    except Exception:
                        log.exception("falha no atalho")
            elif msg.message == _WM_APP:
                with self._lock:
                    jobs, self._jobs = self._jobs, []
                for j in jobs:
                    j()

    def _call(self, fn: Callable[[], bool]) -> bool:
        if not IS_WIN:
            return True
        if threading.get_ident() == self._tid or kernel32.GetCurrentThreadId() == self._tid:
            return fn()
        box: list[bool] = []
        done = threading.Event()

        def run():
            try:
                box.append(fn())
            finally:
                done.set()
        with self._lock:
            self._jobs.append(run)
        user32.PostThreadMessageW(self._tid, _WM_APP, 0, 0)
        done.wait(3)
        return bool(box and box[0])

    def set(self, name: str, combo: str, callback: Callable[[], None]) -> bool:
        """Registra (ou troca) o atalho `name`. False = inválido ou já usado por outro programa."""
        try:
            mods, vk = parse_hotkey(combo)
        except ValueError:
            return False

        def do() -> bool:
            self._unregister(name)
            hid = max(self._cbs, default=0) + 1
            if not user32.RegisterHotKey(None, hid, mods | 0x4000, vk):  # 0x4000: sem repetição ao segurar
                log.warning("atalho %s ocupado por outro programa (erro %s)", combo, ctypes.get_last_error())
                return False
            self._ids[name], self._cbs[hid] = hid, callback
            return True
        return self._call(do)

    def _unregister(self, name: str) -> bool:
        hid = self._ids.pop(name, None)
        if hid is not None:
            user32.UnregisterHotKey(None, hid)
            self._cbs.pop(hid, None)
        return True

    def unset(self, name: str) -> None:
        self._call(lambda: self._unregister(name))

    def close(self) -> None:
        for n in list(self._ids):
            self.unset(n)
        if IS_WIN and self._tid:
            user32.PostThreadMessageW(self._tid, _WM_QUIT, 0, 0)


# ---------------------------------------------------------------- integração com o Windows
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _launch_command() -> str:
    exe = sys.executable
    w = os.path.join(os.path.dirname(exe), "pythonw.exe")
    launcher = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "OpenPrompt.pyw")
    return f'"{w if os.path.exists(w) else exe}" "{launcher}" --minimizado'


def autostart_enabled() -> bool:
    if not IS_WIN:
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
            winreg.QueryValueEx(k, "OpenPrompt")
            return True
    except OSError:
        return False


def set_autostart(on: bool) -> None:
    if not IS_WIN:
        return
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
        if on:
            winreg.SetValueEx(k, "OpenPrompt", 0, winreg.REG_SZ, _launch_command())
        else:
            try:
                winreg.DeleteValue(k, "OpenPrompt")
            except OSError:
                pass


def set_app_id() -> None:
    """Faz a barra de tarefas mostrar o ícone do app, e não o do Python."""
    if IS_WIN:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("OpenPrompt.App")


def beep(kind: str) -> None:
    if not IS_WIN:
        return
    import winsound
    freq = {"start": 880, "stop": 660, "error": 220, "done": 1100}[kind]
    threading.Thread(target=winsound.Beep, args=(freq, 90), daemon=True).start()
