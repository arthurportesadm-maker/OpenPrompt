"""Abre o OpenProsa sem janela de terminal."""
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from openprosa.__main__ import main
    code = main([sys.argv[0]] + sys.argv[1:])
except Exception:  # sem terminal, um erro na abertura passaria em silêncio
    if sys.platform != "win32":
        raise
    import ctypes
    ctypes.windll.user32.MessageBoxW(
        None, "O OpenProsa não abriu. Rode instalar.bat de novo.\n\n" + traceback.format_exc()[-900:],
        "OpenProsa", 0x10)
    code = 1
sys.exit(code)
