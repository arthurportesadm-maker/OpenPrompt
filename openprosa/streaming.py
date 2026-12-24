"""Transcrição enquanto você fala: corta a fala em pausas e transcreve cada pedaço em segundo plano.

Ao terminar, só falta transcrever o último pedaço, então a espera não cresce com a duração da fala.
"""
from __future__ import annotations

import logging
import threading

import numpy as np

from .audio import SAMPLE_RATE

MIN_CHUNK_S = 5.0     # só tenta cortar depois de acumular isso
MAX_CHUNK_S = 20.0    # se não achar pausa, corta à força aqui
PAUSE_S = 0.35        # silêncio mínimo para contar como pausa
FRAME = int(0.05 * SAMPLE_RATE)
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
    thr = max(0.004, float(np.percentile(rms, 90)) * 0.15)  # pausa = bem mais baixo que a sua voz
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


class StreamingSession:
    """Acompanha uma gravação em andamento e transcreve os pedaços completos."""

    def __init__(self, snapshot, transcribe, poll: float = 0.5):
        self._snapshot, self._transcribe, self._poll = snapshot, transcribe, poll
        self._texts: list[str] = []
        self._cut = 0
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._lock = threading.Lock()

    def start(self) -> None:
        self._t.start()

    def _loop(self) -> None:
        while not self._stop.wait(self._poll):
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
