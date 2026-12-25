"""Cores, letras, ícones e folha de estilo. Claro e escuro seguem o Windows."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QFontDatabase, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

# Verde para o app; coral para ditar; amarelo para prompt. A cor do modo é a mesma na janela, na barra e no histórico.
LIGHT = dict(bg="#EFF4F0", card="#FFFFFF", line="#D5E0D8", edge="#84978B", ink="#12302A", soft="#50665D",
             accent="#0B6B52", accent_ink="#FFFFFF", accent_soft="#D6EBE0", hover="#E1EBE4", bad="#A8231C",
             ok="#0B6B52", field="#FFFFFF",
             dictate_bg="#FFCFC2", dictate_mark="#E5472D", dictate_ink="#43130A", dictate_soft="#6E3326",
             improve_bg="#FFE08A", improve_mark="#B06F00", improve_ink="#3B2A00", improve_soft="#604A10")
DARK = dict(bg="#0F1B18", card="#182723", line="#2A3D37", edge="#6B8279", ink="#E8F2EC", soft="#A0B5AB",
            accent="#6FD6AE", accent_ink="#0A211A", accent_soft="#1F4437", hover="#21342E", bad="#FF9C8F",
            ok="#6FD6AE", field="#12201C",
            dictate_bg="#4B2219", dictate_mark="#FF8D73", dictate_ink="#FFE3DB", dictate_soft="#EBB7A9",
            improve_bg="#463710", improve_mark="#FFCF4A", improve_ink="#FFEFC2", improve_soft="#DEC98C")
# A barra flutuante é sempre escura, para aparecer sobre qualquer programa.
BAR = dict(bg="#12302A", line="#3B5A51", ink="#F2F8F4", soft="#B3C8BE", hover="#234940", bad="#FFA698",
           ok="#6FD6AE", dictate="#FF8D73", improve="#FFCF4A")

_PATHS = {  # traços de 24x24
    "mic": '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>',
    "text": '<path d="M4 6h16M4 11h16M4 16h9"/>',
    "wand": '<path d="M5 19 15 9M13 7l4 4"/><path d="M18 3v4M16 5h4M7 4v3M5.500 5.500h3M19 14v3M17.500 15.500h3"/>',
    "home": '<path d="M4 11 12 4l8 7M6 10v10h12V10"/>',
    "clock": '<circle cx="12" cy="12" r="8.500"/><path d="M12 7v5l3 2"/>',
    "user": '<circle cx="12" cy="8" r="4"/><path d="M4.500 20a7.500 7.500 0 0 1 15 0"/>',
    "gear": '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
    "check": '<path d="m5 12.500 4.500 4.500L19 7.500"/>',
    "x": '<path d="M6 6l12 12M18 6 6 18"/>',
    "copy": '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
    "retry": '<path d="M20 11a8 8 0 1 0-2.300 6.300M20 5v6h-6"/>',
    "trash": '<path d="M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13"/>',
    "alert": '<path d="M12 4 3 20h18L12 4ZM12 10v4M12 17v.01"/>',
}


def load_fonts() -> None:
    """Gabarito nos títulos e Figtree no resto. Vão junto com o app: nada é baixado nem instalado no Windows."""
    for f in sorted((Path(__file__).parent / "fonts").glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(f))


def is_dark() -> bool:
    return QApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark


def palette() -> dict:
    return DARK if is_dark() else LIGHT


def pixmap(name: str, color: str, size: int = 18, ratio: float = 2.0) -> QPixmap:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
           f'stroke-width="1.900" stroke-linecap="round" stroke-linejoin="round">{_PATHS[name]}</svg>')
    pm = QPixmap(int(size * ratio), int(size * ratio))
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    QSvgRenderer(QByteArray(svg.encode())).render(p)
    p.end()
    pm.setDevicePixelRatio(ratio)
    return pm


def icon(name: str, color: str | None = None, size: int = 18, on: str = "", off: str = "") -> QIcon:
    """`on`: cor quando o botão está marcado. `off`: cor quando está desligado."""
    ic = QIcon(pixmap(name, color or palette()["ink"], size))
    if on:
        ic.addPixmap(pixmap(name, on, size), QIcon.Mode.Normal, QIcon.State.On)
    if off:
        ic.addPixmap(pixmap(name, off, size), QIcon.Mode.Disabled)
    return ic


def app_pixmap(size: int, recording: bool = False) -> QPixmap:
    """Marca do app: a onda da voz que termina no cursor de texto."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(LIGHT["dictate_mark"] if recording else LIGHT["accent"]))
    u = size / 32
    p.drawRoundedRect(QRectF(0, 0, size, size), 9.5 * u, 9.5 * u)
    p.setBrush(QColor("#FFFFFF"))
    for x, h in ((6, 6), (11, 13), (16, 8)):
        p.drawRoundedRect(QRectF(x * u, (16 - h / 2) * u, 3 * u, h * u), 1.5 * u, 1.5 * u)
    p.setBrush(QColor(LIGHT["improve_bg"]))
    p.drawRoundedRect(QRectF(22 * u, 7 * u, 3 * u, 18 * u), 1.5 * u, 1.5 * u)
    p.end()
    return pm


def app_icon(recording: bool = False) -> QIcon:
    ic = QIcon()
    for s in (16, 20, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(app_pixmap(s, recording))
    return ic


def stylesheet() -> str:
    return """
* {{ font-family: "Figtree", "Segoe UI", "Noto Sans", sans-serif; font-size: 14px; color: {ink}; }}
QWidget#root, QWidget#side, QScrollArea, QWidget#view, QWidget#page {{ background: {bg}; border: none; }}
QLabel {{ background: transparent; }}
QLabel[role="h1"] {{ font-family: "Gabarito"; font-size: 30px; font-weight: 700; }}
QLabel[role="h2"] {{ font-family: "Gabarito"; font-size: 18px; font-weight: 700; }}
QLabel[role="name"] {{ font-family: "Gabarito"; font-size: 17px; font-weight: 700; }}
QLabel[role="strong"] {{ font-weight: 700; }}
QLabel[role="soft"] {{ color: {soft}; }}
QLabel[role="bad"] {{ color: {bad}; }}
QLabel[role="speech"] {{ font-size: 15px; }}
QLabel[role="key"] {{ background: {hover}; border: none; border-radius: 6px; padding: 4px 9px; font-weight: 700; }}
QFrame[role="card"] {{ background: {card}; border: none; border-radius: 14px; }}
QFrame[role="line"] {{ background: {line}; max-height: 1px; min-height: 1px; border: none; }}
QFrame[role="dictate"] {{ background: {dictate_bg}; border: none; border-radius: 22px; }}
QFrame[role="improve"] {{ background: {improve_bg}; border: none; border-radius: 22px; }}
QLabel[role="dictate-title"], QLabel[role="improve-title"] {{ font-family: "Gabarito"; font-size: 22px; font-weight: 700; }}
QLabel[role="dictate-title"], QLabel[role="dictate-key"] {{ color: {dictate_ink}; }}
QLabel[role="improve-title"], QLabel[role="improve-key"] {{ color: {improve_ink}; }}
QLabel[role="dictate-key"], QLabel[role="improve-key"] {{ font-weight: 700; }}
QLabel[role="dictate-soft"] {{ color: {dictate_soft}; }}
QLabel[role="improve-soft"] {{ color: {improve_soft}; }}
QPushButton {{ background: {hover}; border: 2px solid transparent; border-radius: 9px; padding: 6px 13px; }}
QPushButton:hover {{ background: {accent_soft}; }}
QPushButton:focus {{ border-color: {accent}; }}
QPushButton:disabled {{ color: {soft}; }}
QPushButton[role="primary"] {{ background: {accent}; color: {accent_ink}; font-weight: 700; border-radius: 18px; padding: 6px 18px; min-height: 22px; }}
QPushButton[role="primary"]:hover {{ background: {ink}; color: {card}; }}
QPushButton[role="primary"]:focus {{ border-color: {ink}; }}
QPushButton[role="dictate"], QPushButton[role="improve"] {{ font-weight: 700; border-radius: 20px; padding: 8px 20px 8px 16px; min-height: 22px; }}
QPushButton[role="dictate"] {{ background: {dictate_ink}; color: {dictate_bg}; }}
QPushButton[role="improve"] {{ background: {improve_ink}; color: {improve_bg}; }}
QPushButton[role="dictate"]:hover {{ background: {dictate_soft}; }}
QPushButton[role="improve"]:hover {{ background: {improve_soft}; }}
QPushButton[role="dictate"]:focus {{ border-color: {dictate_mark}; }}
QPushButton[role="improve"]:focus {{ border-color: {improve_mark}; }}
QPushButton[role="dictate"]:disabled {{ background: transparent; color: {dictate_soft}; }}
QPushButton[role="improve"]:disabled {{ background: transparent; color: {improve_soft}; }}
QPushButton[role="ghost"] {{ background: transparent; padding: 4px 8px; }}
QPushButton[role="act"] {{ background: transparent; padding: 4px 8px 4px 2px; }}
QPushButton[role="ghost"]:hover, QPushButton[role="act"]:hover {{ background: {hover}; }}
QPushButton[role="ghost"]:focus, QPushButton[role="act"]:focus {{ border-color: {accent}; }}
QPushButton[role="link"] {{ background: transparent; border: none; color: {accent}; padding: 2px; text-align: left; }}
QPushButton[role="link"]:hover, QPushButton[role="link"]:focus {{ text-decoration: underline; }}
QPushButton[role="nav"] {{ background: transparent; color: {soft}; text-align: left; border-radius: 12px; padding: 8px 12px; }}
QPushButton[role="nav"]:hover {{ background: {hover}; color: {ink}; }}
QPushButton[role="nav"]:checked {{ background: {accent_soft}; color: {ink}; font-weight: 700; }}
QPushButton[role="nav"]:focus {{ border-color: {accent}; }}
QComboBox, QLineEdit, QPlainTextEdit {{ background: {field}; border: 1px solid {edge}; border-radius: 9px; padding: 7px 11px;
  selection-background-color: {accent}; selection-color: {accent_ink}; }}
QComboBox:hover, QPlainTextEdit:hover {{ border-color: {accent}; }}
QComboBox:focus, QLineEdit:focus, QPlainTextEdit:focus {{ border: 2px solid {accent}; padding: 6px 10px; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox QAbstractItemView {{ background: {card}; border: 1px solid {line}; selection-background-color: {accent_soft};
  selection-color: {ink}; outline: none; padding: 4px; }}
QProgressBar {{ background: {hover}; border: none; border-radius: 4px; max-height: 8px; min-height: 8px; }}
QProgressBar::chunk {{ background: {accent}; border-radius: 4px; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 3px; }}
QScrollBar::handle:vertical {{ background: {line}; border-radius: 3px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {edge}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; height: 0; }}
QMenu {{ background: {card}; border: 1px solid {line}; padding: 5px; }}
QMenu::item {{ padding: 6px 22px; border-radius: 5px; }}
QMenu::item:selected {{ background: {accent_soft}; }}
QToolTip {{ background: {ink}; color: {card}; border: none; padding: 5px 8px; }}
QMessageBox {{ background: {card}; }}
""".format(**palette())
