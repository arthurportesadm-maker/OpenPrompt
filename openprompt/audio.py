"""Gravação do microfone (16 kHz, mono) em memória. Nada é gravado em disco."""
from __future__ import annotations

import logging
import threading
from typing import Callable

import numpy as np

SAMPLE_RATE = 16000
log = logging.getLogger(__name__)


def resample(x: np.ndarray, src: int, dst: int = SAMPLE_RATE) -> np.ndarray:
    if src == dst or not len(x):
        return x
    if src % dst == 0:  # 48 kHz -> 16 kHz: média evita chiado (aliasing)
        k = src // dst
        n = len(x) // k * k
        return x[:n].reshape(-1, k).mean(axis=1).astype("float32")
    n = int(len(x) * dst / src)
    return np.interp(np.arange(n) * src / dst, np.arange(len(x)), x).astype("float32")


def list_microphones(refresh: bool = False) -> list[str]:
    """Nomes dos microfones do sistema de áudio padrão (sem repetir o mesmo aparelho por driver)."""
    try:
        import sounddevice as sd

        if refresh:  # o PortAudio só vê aparelhos novos depois de reiniciar
            sd._terminate()
            sd._initialize()
        api = sd.default.hostapi if sd.default.hostapi >= 0 else 0
        out: list[str] = []
        for d in sd.query_devices():
            if d["max_input_channels"] > 0 and d["hostapi"] == api and d["name"] not in out:
                out.append(d["name"])
        return out
    except Exception as e:
        log.warning("não consegui listar microfones: %s", e)
        return []


def _device_index(name: str):
    if not name:
        return None
    import sounddevice as sd

    api = sd.default.hostapi if sd.default.hostapi >= 0 else 0
    for i, d in enumerate(sd.query_devices()):
        if d["name"] == name and d["max_input_channels"] > 0 and d["hostapi"] == api:
            return i
    log.warning("microfone escolhido não encontrado, usando o padrão")
    return None


class Recorder:
    def __init__(self, max_seconds: int = 300, device: str = "", on_limit: Callable[[], None] | None = None):
        self.max_seconds, self.device, self.on_limit = max_seconds, device, on_limit
        self.level = 0.0  # volume do último bloco, 0..1 (para o medidor)
        self._chunks: list[np.ndarray] = []
        self._have = 0
        self._rate = SAMPLE_RATE
        self._stream = None
        self._lock = threading.Lock()

    @property
    def recording(self) -> bool:
        return self._stream is not None

    @property
    def elapsed(self) -> float:
        return self._have / self._rate

    def _callback(self, indata, frames, t, status) -> None:
        limit = self.max_seconds * self._rate
        if self._have >= limit:
            return
        x = indata[:, 0].copy()
        self._chunks.append(x)
        self._have += len(x)
        rms = float(np.sqrt(np.mean(x ** 2))) if len(x) else 0.0
        self.level = min(1.0, rms * 9)
        if self._have >= limit and self.on_limit:
            self.on_limit()

    def _open(self):
        import sounddevice as sd

        dev = _device_index(self.device)
        try:
            self._rate = SAMPLE_RATE
            s = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", device=dev, callback=self._callback)
        except sd.PortAudioError:  # alguns drivers não aceitam 16 kHz
            self._rate = int(sd.query_devices(dev, "input")["default_samplerate"])
            s = sd.InputStream(samplerate=self._rate, channels=1, dtype="float32", device=dev, callback=self._callback)
        s.start()
        return s

    def start(self) -> None:
        with self._lock:
            if self._stream is not None:
                return
            self._chunks, self._have, self.level = [], 0, 0.0
            try:
                self._stream = self._open()
            except Exception:
                # fone ligado/desligado com o app aberto deixa a lista velha: atualiza e tenta de novo
                list_microphones(refresh=True)
                self._chunks, self._have = [], 0
                self._stream = self._open()

    def snapshot(self) -> np.ndarray:
        """Cópia do que foi gravado até agora, em 16 kHz (a gravação continua)."""
        chunks = list(self._chunks)
        x = np.concatenate(chunks) if chunks else np.zeros(0, dtype="float32")
        return resample(x, self._rate)

    def stop(self) -> np.ndarray:
        with self._lock:
            s, self._stream = self._stream, None
            if s is not None:
                try:
                    s.stop()
                finally:
                    s.close()
            x = self.snapshot()
            self._chunks, self.level = [], 0.0
            return x

    def discard(self) -> None:
        self.stop()


def seconds(audio: np.ndarray) -> float:
    return len(audio) / SAMPLE_RATE
