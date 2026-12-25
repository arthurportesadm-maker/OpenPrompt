"""Atualização pelo GitHub: procura a versão mais nova, baixa, confere e chama o instalador dela.

O instalador (instalar.py) espera este app fechar, troca os arquivos e abre a versão nova. Se algo falhar, ele
devolve a versão anterior. Conta, preferências e histórico ficam em outra pasta e não são tocados.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import subprocess
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import httpx

from . import __version__
from .config import data_dir

REPO = "arthurportesadm-maker/openprompt"
RELEASES_URL = f"https://github.com/{REPO}/releases"
ASSET = "openprompt.zip"
MAX_BYTES = 50_000_000

log = logging.getLogger(__name__)


class UpdateError(Exception):
    """A mensagem é escrita para a pessoa ler."""


@dataclass(frozen=True)
class Release:
    version: str
    url: str       # zip da versão
    sha256: str
    page: str      # o que mudou


def parse(version: str) -> tuple[int, ...]:
    m = re.fullmatch(r"v?(\d+(?:\.\d+)*)", version.strip())
    if not m:
        raise ValueError(f"versão inválida: {version!r}")
    return tuple(int(x) for x in m[1].split("."))


def _client() -> httpx.Client:
    return httpx.Client(timeout=20, follow_redirects=True, headers={"User-Agent": "OpenPrompt"})


def check() -> Release | None:
    """Versão publicada mais nova que esta, ou None. Só pergunta ao GitHub; não envia nada sobre você."""
    try:
        with _client() as c:
            r = c.get(f"https://api.github.com/repos/{REPO}/releases/latest")
        if r.status_code == 404:  # ainda não há versão publicada
            return None
        r.raise_for_status()
        d = r.json()
        if parse(d["tag_name"]) <= parse(__version__):
            return None
        a = next(a for a in d["assets"] if a["name"] == ASSET)
        kind, _, sha = (a.get("digest") or "").partition(":")
        if kind != "sha256" or not a["browser_download_url"].startswith("https://github.com/"):
            raise ValueError("arquivo sem conferência")
        return Release(d["tag_name"].lstrip("v"), a["browser_download_url"], sha, d["html_url"])
    except httpx.HTTPError as e:
        log.warning("procurar versão: %s", e)
        raise UpdateError("Não consegui falar com o GitHub. Confira a internet e tente de novo.") from e
    except (KeyError, StopIteration, TypeError, ValueError) as e:
        log.warning("procurar versão: %r", e)
        raise UpdateError("A versão publicada no GitHub está incompleta. Tente mais tarde.") from e


def download(rel: Release, progress: Callable[[int], None] = lambda pct: None) -> Path:
    """Baixa e confere o zip. Devolve a pasta que tem o instalar.py da versão nova."""
    work = data_dir() / "atualizacao"
    try:
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True, exist_ok=True)
        dest, h, got, shown = work / ASSET, hashlib.sha256(), 0, -1
        with _client() as c, c.stream("GET", rel.url) as r, dest.open("wb") as f:
            r.raise_for_status()
            total = int(r.headers.get("content-length") or 0)
            for chunk in r.iter_bytes(65536):
                got += len(chunk)
                if got > MAX_BYTES:
                    raise UpdateError("O arquivo da versão nova é grande demais. Nada foi trocado.")
                f.write(chunk)
                h.update(chunk)
                pct = min(100, got * 100 // total) if total else 0
                if pct != shown:
                    shown = pct
                    progress(pct)
        if h.hexdigest() != rel.sha256:
            raise UpdateError("O arquivo baixado não confere com o publicado. Nada foi trocado. Tente de novo.")
        with zipfile.ZipFile(dest) as z:
            z.extractall(work / "novo")
        found = [p.parent for p in (work / "novo").glob("**/instalar.py")]
        if len(found) != 1:
            raise UpdateError("O arquivo da versão nova está incompleto. Nada foi trocado.")
        return found[0]
    except httpx.HTTPError as e:
        log.warning("baixar versão: %s", e)
        raise UpdateError("O download parou. Confira a internet e tente de novo.") from e
    except (OSError, zipfile.BadZipFile) as e:
        log.warning("preparar versão: %s", e)
        raise UpdateError("Não consegui preparar a versão nova. Nada foi trocado.") from e


def install(folder: Path) -> None:
    """Abre o instalador da versão nova em uma janela própria. Quem chama deve fechar o app em seguida."""
    exe = Path(sys.executable)
    console = exe.with_name("python.exe")
    cmd = [str(console if console.exists() else exe), "-X", "utf8", str(folder / "instalar.py"),
           "--atualizar", str(os.getpid())]
    try:
        subprocess.Popen(cmd, cwd=folder, creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
    except OSError as e:
        log.warning("abrir instalador: %s", e)
        raise UpdateError("Não consegui abrir o instalador. Nada foi trocado.") from e
