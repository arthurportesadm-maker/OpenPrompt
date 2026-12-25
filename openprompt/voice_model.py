"""Baixa o modelo de voz (faster-whisper) com progresso de verdade.

A biblioteca do Hugging Face pode ficar parada sem erro nem aviso quando o servidor alternativo dela (Xet) não
responde. Aqui o download é direto: conta cada pedaço que chega, continua de onde parou, confere o arquivo e
desiste com uma mensagem se nada chegar.
"""
from __future__ import annotations

import errno
import hashlib
import logging
import os
import shutil
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from .config import APP_NAME, data_dir, inherit

log = logging.getLogger(__name__)

HOST = "https://huggingface.co"
REPOS = {
    "base": "Systran/faster-whisper-base",
    "small": "Systran/faster-whisper-small",
    "medium": "Systran/faster-whisper-medium",
    "large-v3-turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
}
FILES = ("config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.txt", "vocabulary.json")
STALLED = 6         # segundos sem receber nada para avisar na tela
READ_TIMEOUT = 12   # segundos sem receber nada para refazer a conexão
GIVE_UP = 75        # segundos sem receber nada para desistir
_ONE = threading.Lock()  # dois downloads ao mesmo tempo estragariam o arquivo parcial


class DownloadError(RuntimeError):
    """A mensagem é escrita para a pessoa ler."""


@dataclass
class Progress:
    """Em que ponto está a preparação da voz. Uma linha de execução escreve, a interface só lê."""
    stage: str = "checking"      # checking | downloading | verifying | opening
    done: int = 0                # bytes
    total: int = 0
    since: float = field(default_factory=time.monotonic)      # começo da etapa
    last: float = field(default_factory=time.monotonic)       # último pedaço recebido
    rate: float = 0.0            # bytes por segundo, média recente
    canceled: bool = False       # a pessoa escolheu outro modelo

    def enter(self, stage: str) -> None:
        self.stage, self.since, self.last = stage, time.monotonic(), time.monotonic()

    def got(self, n: int) -> None:
        now = time.monotonic()
        self.done += n
        inst = n / max(now - self.last, 0.001)
        w = min(1.0, (now - self.last) / 3)  # suaviza em cerca de 3 s
        self.rate = inst if not self.rate else self.rate * (1 - w) + inst * w
        self.last = now

    @property
    def fraction(self) -> float | None:
        """Parte baixada, de 0 a 1; None quando não dá para medir."""
        return min(1.0, self.done / self.total) if self.stage == "downloading" and self.total else None

    @property
    def quiet(self) -> int:
        """Há quantos segundos o download não recebe nada."""
        return int(time.monotonic() - self.last) if self.stage == "downloading" else 0

    def describe(self) -> tuple[str, str]:
        """(frase para a janela, frase curta para a barra)."""
        secs = int(time.monotonic() - self.since)
        mb, total = self.done // 1_000_000, self.total // 1_000_000
        if self.stage == "downloading":
            if self.quiet >= STALLED:
                where = f"em {mb} de {total} MB" if total else "antes de começar"
                return (f"O download parou {where}, há {self.quiet} s. O app está tentando de novo e continua de onde "
                        "parou.", f"Download da voz parado há {self.quiet} s")
            if not total:
                return "Conectando para baixar o modelo de voz…", "Conectando para baixar a voz…"
            pct = int(100 * self.done / total / 1_000_000)
            text = f"Baixando o modelo de voz, só desta vez: {mb} de {total} MB ({pct}%)"
            if self.rate > 1000 and secs >= 3:
                left = (self.total - self.done) / self.rate
                eta = f"{max(1, round(left))} s" if left < 90 else f"{round(left / 60)} min"
                text += f", {self.rate / 1e6:.1f} MB/s, faltam cerca de {eta}".replace(".", ",", 1)
            return text + ".", f"Baixando a voz: {pct}%"
        if self.stage == "verifying":
            return "Download completo. Conferindo o arquivo…", "Conferindo a voz…"
        if self.stage == "opening":
            slow = ("" if secs < 60 else " Está demorando mais que o normal." if secs < 150 else
                    " Parece travado: feche o app pelo ícone perto do relógio (Sair) e abra de novo.")
            return f"Abrindo o modelo de voz… {secs} s.{slow}", f"Abrindo a voz… {secs} s"
        return "Procurando o modelo de voz neste computador…", "Procurando a voz…"


def models_dir() -> Path:
    """Fora da pasta de dados: no Windows, %APPDATA% pode ser copiado entre computadores, e o modelo é grande."""
    if sys.platform == "win32" and not os.environ.get("OPENPROMPT_HOME"):
        return inherit(Path(os.environ.get("LOCALAPPDATA", data_dir()))) / "modelos"
    return data_dir() / "modelos"


def find(model: str) -> str | None:
    """Pasta do modelo, se já estiver inteiro neste computador (inclusive baixado por versões anteriores)."""
    mine = models_dir() / model
    if (mine / "model.bin").exists():
        return str(mine)
    try:
        from faster_whisper import download_model
        path = Path(download_model(model, local_files_only=True))
        # Um download interrompido deixa a pasta sem o arquivo principal.
        return str(path) if (path / "model.bin").exists() and (path / "config.json").exists() else None
    except Exception:
        return None


def _client() -> httpx.Client:
    return httpx.Client(follow_redirects=True, headers={"User-Agent": APP_NAME},
                        timeout=httpx.Timeout(READ_TIMEOUT, connect=READ_TIMEOUT))


def _retrying(p: Progress, step):
    """Repete `step` até dar certo. Desiste quando passa tempo demais sem chegar nada."""
    while True:
        try:
            return step()
        except httpx.HTTPStatusError as e:
            code = e.response.status_code
            if code < 500 and code not in (408, 429):
                raise DownloadError(f"O servidor do modelo de voz recusou o download (erro {code}). "
                                    "Tente de novo mais tarde.") from e
            why = f"erro {code}"
        except httpx.HTTPError as e:
            why = type(e).__name__
        log.warning("download da voz: %s com %d de %d bytes", why, p.done, p.total)
        if time.monotonic() - p.last > GIVE_UP:
            where = f"parou em {p.done // 1_000_000} de {p.total // 1_000_000} MB" if p.total else "não começou"
            raise DownloadError(f"O download do modelo de voz {where} ({why}). Confira a internet e clique em Tentar "
                                "de novo: ele continua de onde parou.")
        if p.canceled:
            raise DownloadError("O download foi trocado pelo de outro modelo de voz.")
        time.sleep(2)


def _get_file(c: httpx.Client, url: str, part: Path, size: int, p: Progress) -> None:
    have = part.stat().st_size if part.exists() else 0
    if have > size:
        part.unlink()
        p.done -= have
        have = 0
    if have == size and part.exists():
        return
    with c.stream("GET", url, headers={"Range": f"bytes={have}-", "Accept-Encoding": "identity"}) as r:
        r.raise_for_status()
        if have and r.status_code != 206:  # o servidor não sabe continuar: recomeça este arquivo
            p.done -= have
            have = 0
        with part.open("ab" if have else "wb") as f:
            for chunk in r.iter_raw():
                f.write(chunk)
                p.got(len(chunk))
                if p.canceled:
                    raise DownloadError("O download foi trocado pelo de outro modelo de voz.")
    if part.stat().st_size < size:
        raise httpx.ReadError("conexão encerrada no meio")


def _sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def download(model: str, p: Progress) -> str:
    """Baixa o modelo e devolve a pasta dele."""
    with _ONE:
        return find(model) or _download(model, p)


def _download(model: str, p: Progress) -> str:
    repo = REPOS[model]
    work, final = models_dir() / f"{model}.parte", models_dir() / model
    p.enter("downloading")
    p.done = p.total = 0
    try:
        work.mkdir(parents=True, exist_ok=True)
        with _client() as c:
            def listing():
                r = c.get(f"{HOST}/api/models/{repo}/tree/main")
                r.raise_for_status()
                return {f["path"]: f for f in r.json() if f["path"] in FILES}
            files = _retrying(p, listing)
            if "model.bin" not in files or "config.json" not in files:
                raise DownloadError("O servidor do modelo de voz respondeu algo inesperado. Tente de novo mais tarde.")
            p.done = sum((work / n).stat().st_size for n in files if (work / n).exists())
            p.total = sum(f["size"] for f in files.values())
            p.last = time.monotonic()
            free = shutil.disk_usage(work).free
            if free < p.total - p.done + 200_000_000:
                raise DownloadError(f"Falta espaço no disco: o modelo de voz ocupa {p.total // 1_000_000} MB e há "
                                    f"{free // 1_000_000} MB livres.")
            log.info("baixando a voz %s: %d de %d bytes já aqui", model, p.done, p.total)
            for name, f in files.items():
                url = f"{HOST}/{repo}/resolve/main/{name}"
                _retrying(p, lambda: _get_file(c, url, work / name, f["size"], p))
        p.enter("verifying")
        for name, f in files.items():
            sha = (f.get("lfs") or {}).get("oid")
            if (work / name).stat().st_size != f["size"] or (sha and _sha256(work / name) != sha):
                (work / name).unlink()
                raise DownloadError("O modelo de voz chegou com defeito e foi apagado. Clique em Tentar de novo.")
        shutil.rmtree(final, ignore_errors=True)
        work.rename(final)
        return str(final)
    except OSError as e:
        log.exception("gravar o modelo de voz")
        raise DownloadError("O disco ficou sem espaço para o modelo de voz." if e.errno == errno.ENOSPC else
                            f"Não consegui gravar o modelo de voz no disco ({e.strerror or e}).") from e
