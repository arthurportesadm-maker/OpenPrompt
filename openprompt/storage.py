"""Guarda credenciais e histórico protegidos.

No Windows usa DPAPI (só o seu usuário do Windows consegue abrir o arquivo).
Em outros sistemas grava com permissão 0600. Nunca registra tokens em log.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path


def _dpapi(data: bytes, protect: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    if not data:
        raise OSError("arquivo vazio")

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    inp = BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out = BLOB()
    crypt = ctypes.windll.crypt32
    fn = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    ok = fn(ctypes.byref(inp), None, None, None, None, 0, ctypes.byref(out))
    if not ok:
        raise OSError("DPAPI falhou")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


def save_json(path: Path, obj: dict) -> None:
    raw = json.dumps(obj).encode("utf-8")
    if sys.platform == "win32":
        raw = _dpapi(raw, True)
    # Escrita atômica: grava num temporário e troca, para nunca deixar arquivo pela metade.
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".cred-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
        if sys.platform != "win32":
            os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    raw = path.read_bytes()
    if sys.platform == "win32":
        raw = _dpapi(raw, False)
    return json.loads(raw.decode("utf-8"))
