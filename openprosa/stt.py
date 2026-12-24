"""Voz para texto 100% local com faster-whisper. O áudio nunca sai do computador."""
from __future__ import annotations

import logging
import os
import re
import threading
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

# nome -> (rótulo, tamanho aproximado do download em MB)
MODELS = {
    "base": ("Rápido", 150),
    "small": ("Equilibrado", 490),
    "medium": ("Preciso", 1530),
    "large-v3-turbo": ("Mais preciso", 1620),
}


# Créditos de legenda que o Whisper inventa quando só ouve silêncio ou ruído. Ninguém dita isso.
_GHOST = re.compile(r"amara\.org|legendas? (?:e transcri[cç][aã]o )?(?:pel[ao]|por) .{0,30}(?:comunidade|amara)|"
                    r"transcri[cç][aã]o e legendas|subtitles by the amara", re.I)


class STTError(RuntimeError):
    pass


def _cache_dir() -> Path:
    from huggingface_hub.constants import HF_HUB_CACHE

    return Path(HF_HUB_CACHE)


def download_progress(model: str) -> int:
    """MB já baixados do modelo (para a barra de progresso)."""
    try:
        total = 0
        for d in _cache_dir().glob(f"models--*faster-whisper-{model}/blobs"):
            total += sum(f.stat().st_size for f in d.iterdir())
        return total // 1_000_000
    except (OSError, ImportError):
        return 0


class Transcriber:
    def __init__(self, model: str = "small", device: str = "auto", compute_type: str = "auto",
                 language: str | None = "pt", vocabulary: list[str] | None = None):
        self.model_name, self.device, self.compute_type = model, device, compute_type
        self.language = language or None
        self.vocabulary = vocabulary or []
        self.used_device = ""
        self._model = None
        self._lock = threading.Lock()

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def _build(self, device: str, compute: str, path: str):
        from faster_whisper import WhisperModel

        threads = min(8, max(4, (os.cpu_count() or 4) // 2))
        m = WhisperModel(path, device=device, compute_type=compute, cpu_threads=threads)
        # Aquecimento. Também revela placa NVIDIA sem as bibliotecas CUDA: o erro só aparece ao transcrever.
        noise = np.random.default_rng(0).standard_normal(16000).astype("float32") * 0.01
        list(m.transcribe(noise, language=self.language or "pt", beam_size=1, vad_filter=False,
                          max_new_tokens=4)[0])
        self.used_device = m.model.device
        return m

    def load(self) -> None:
        with self._lock:
            if self._model is not None:
                return
            from faster_whisper import download_model

            try:
                path = download_model(self.model_name, local_files_only=True)  # abre sem internet
            except Exception:
                try:
                    path = download_model(self.model_name)
                except Exception as e:
                    raise STTError("Não consegui baixar o modelo de voz. Confira a internet e tente de novo.") from e
            try:
                self._model = self._build(self.device, self.compute_type, path)
            except Exception as e:
                if self.device == "cpu":
                    raise STTError(f"O modelo de voz não abriu: {e}") from e
                log.warning("placa de vídeo indisponível (%s); usando o processador", e)
                try:
                    self._model = self._build("cpu", "int8", path)
                except Exception as e2:
                    raise STTError(f"O modelo de voz não abriu: {e2}") from e2

    def transcribe(self, audio: np.ndarray, previous: str = "") -> str:
        """`previous` = fim do texto já transcrito, para manter o contexto entre pedaços."""
        self.load()
        vocab = ", ".join(self.vocabulary)
        prompt = " ".join(x for x in (vocab, previous) if x) or None
        segments, _info = self._model.transcribe(
            audio, language=self.language, vad_filter=True, beam_size=5,
            initial_prompt=prompt, condition_on_previous_text=False,
        )
        return " ".join(s.text.strip() for s in segments if not _GHOST.search(s.text)).strip()
