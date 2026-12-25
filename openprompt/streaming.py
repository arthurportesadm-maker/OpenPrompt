"""Transcrição enquanto você fala: corta a fala em pausas e transcreve cada pedaço em segundo plano.

Ao terminar, só falta transcrever o último pedaço, então a espera não cresce com a duração da fala.
Entre um pedaço e outro, uma prévia rápida do trecho em aberto alimenta o texto ao vivo. A prévia só aparece na
tela: o texto final sai sempre da transcrição completa.
"""
from __future__ import annotations

import logging
import threading
import time

import numpy as np

from .audio import SAMPLE_RATE

MIN_CHUNK_S = 5.0     # só tenta cortar depois de acumular isso
MAX_CHUNK_S = 20.0    # se não achar pausa, corta à força aqui
PAUSE_S = 0.35        # silêncio mínimo para contar como pausa
FRAME = int(0.05 * SAMPLE_RATE)
QUIET = 0.004         # abaixo disso é silêncio, mesmo para quem fala baixo
MIN_PREVIEW_S = 1.0   # com menos fala que isso, o modelo mais inventa do que ouve
SLOW_PREVIEW_S = 2.0  # prévia mais lenta que isso atrasaria o resultado final
log = logging.getLogger(__name__)


def find_cut(audio: np.ndarray, start: int) -> int | None:
    """Índice onde cortar (perto do fim da pausa mais recente) ou None se ainda não vale cortar. Função pura."""
    n = len(audio) - start
    if n < MIN_CHUNK_S * SAMPLE_RATE:
        return None
    seg = audio[start:]
    frames = len(seg) // FRAME
    if frames == 0:
        return None
    rms = np.sqrt((seg[: frames * FRAME].reshape(frames, FRAME) ** 2).mean(axis=1))
    thr = max(QUIET, float(np.percentile(rms, 90)) * 0.15)  # pausa = bem mais baixo que a sua voz
    quiet = rms < thr
    need = int(PAUSE_S / 0.05)
    first = int(MIN_CHUNK_S / 0.05) - need
    run = 0
    best = None
    for i in range(frames):
        run = run + 1 if quiet[i] else 0
        if run >= need and i >= first:
            best = start + (i + 1) * FRAME - int(0.1 * SAMPLE_RATE)  # folga: não come a próxima sílaba
    if best is not None:
        # só aceita se sobrar pelo menos ~0,5 s depois do corte (a pessoa ainda está falando)
        if len(audio) - best >= 0.5 * SAMPLE_RATE or n >= MAX_CHUNK_S * SAMPLE_RATE:
            return best
    if n >= MAX_CHUNK_S * SAMPLE_RATE:
        return len(audio)
    return None


def has_voice(audio: np.ndarray) -> bool:
    n = len(audio) // FRAME
    return n > 0 and bool(((audio[: n * FRAME].reshape(n, FRAME) ** 2).mean(axis=1) > QUIET ** 2).any())


class StreamingSession:
    """Acompanha uma gravação em andamento e transcreve os pedaços completos.

    `preview(áudio, texto anterior)` devolve a prévia do trecho em aberto, ou None se não deu para fazer agora.
    `on_text(firme, prévia)` recebe o texto ao vivo, na linha de execução desta classe.
    """

    def __init__(self, snapshot, transcribe, poll: float = 0.3, preview=None, on_text=None):
        self._snapshot, self._transcribe, self._poll = snapshot, transcribe, poll
        self._preview, self._on_text = preview, on_text
        self._seen = 0   # até onde a última prévia ouviu
        self._slow = 0   # prévias lentas seguidas
        self._texts: list[str] = []
        self._cut = 0
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._lock = threading.Lock()

    def start(self) -> None:
        self._t.start()

    def _loop(self) -> None:
        pause = self._poll
        while not self._stop.wait(pause):
            pause = self._poll
            audio = self._snapshot()
            cut = find_cut(audio, self._cut)
            if cut:
                try:
                    with self._lock:
                        txt = self._transcribe(audio[self._cut:cut], " ".join(self._texts)[-200:])
                        if txt:
                            self._texts.append(txt)
                        self._cut = cut
                except Exception:  # finish() transcreve tudo a partir do último corte que deu certo
                    log.exception("falha ao transcrever durante a gravação")
                    return
                self._show("")
            elif self._preview:
                # Descansa tanto quanto trabalhou: a prévia usa no máximo metade do tempo do processador.
                pause = max(self._poll, self._run_preview(audio))

    def _run_preview(self, audio: np.ndarray) -> float:
        """Atualiza a prévia, se houver fala nova. Devolve quanto tempo levou."""
        if len(audio) - self._cut < MIN_PREVIEW_S * SAMPLE_RATE or not has_voice(audio[max(self._cut, self._seen):]):
            return 0.0
        t = time.perf_counter()
        try:
            text = self._preview(audio[self._cut:], " ".join(self._texts)[-200:])
        except Exception:
            log.exception("a prévia falhou; esta fala segue sem ela")
            self._preview = None
            return 0.0
        took = time.perf_counter() - t
        if text is None:
            return 0.0
        self._seen = len(audio)
        self._show(text)
        self._slow = self._slow + 1 if took > SLOW_PREVIEW_S else 0
        if self._slow >= 2:
            log.info("prévia lenta (%.1fs): o texto ao vivo desta fala só avança nas pausas", took)
            self._preview = None
        return took

    def _show(self, tentative: str) -> None:
        if self._on_text and not self._stop.is_set():
            self._on_text(" ".join(self._texts), tentative)

    def cancel(self) -> None:
        self._stop.set()

    def finish(self, final_audio: np.ndarray) -> str:
        """Para o acompanhamento e transcreve o que sobrou. Devolve o texto completo."""
        self._stop.set()
        self._t.join()
        with self._lock:
            rest = final_audio[self._cut:]
            if len(rest) >= 0.3 * SAMPLE_RATE:
                txt = self._transcribe(rest, " ".join(self._texts)[-200:])
                if txt:
                    self._texts.append(txt)
            return " ".join(self._texts).strip()
