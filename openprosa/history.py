"""Histórico das falas: garante que nada se perca quando a IA falha ou a janela muda.

Fica no computador, criptografado pelo Windows (DPAPI, ver storage.py). Com `persist=False`, só na memória.
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .storage import load_json, save_json

log = logging.getLogger(__name__)
LIMIT = 50


@dataclass
class Entry:
    mode: str                     # dictate | improve
    place: str = ""               # "Gmail", "Claude"... (nunca o título da janela)
    raw: str = ""                 # o que você falou, como foi transcrito
    text: str = ""                # resultado final
    html: str = ""                # o mesmo resultado com listas de verdade, para Gmail e Google Docs
    error: str = ""
    context: dict = field(default_factory=dict)  # tipo/app/alvo, para "tentar de novo"
    at: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: uuid.uuid4().hex)

    @property
    def best(self) -> str:
        return self.text or self.raw


class History:
    def __init__(self, path: Path, persist: bool = True):
        self._path, self.persist = path, persist
        self._lock = threading.RLock()
        self.items: list[Entry] = []
        if persist:
            try:
                for d in (load_json(path) or {}).get("items", []):
                    self.items.append(Entry(**d))
            except Exception as e:  # arquivo de outro usuário/corrompido: começa vazio
                log.warning("histórico ilegível: %s", type(e).__name__)
                self.items = []

    def put(self, e: Entry) -> None:
        """Inclui ou atualiza."""
        with self._lock:
            self.items = [e if x.id == e.id else x for x in self.items]
            if not any(x.id == e.id for x in self.items):
                self.items.insert(0, e)
            del self.items[LIMIT:]
            self._save()

    def get(self, entry_id: str) -> Entry | None:
        with self._lock:
            return next((x for x in self.items if x.id == entry_id), None)

    def remove(self, entry_id: str) -> None:
        with self._lock:
            self.items = [x for x in self.items if x.id != entry_id]
            self._save()

    def clear(self) -> None:
        with self._lock:
            self.items = []
            self._save()

    def set_persist(self, on: bool) -> None:
        with self._lock:
            self.persist = on
            if on:
                self._save()
            else:
                self._path.unlink(missing_ok=True)

    def _save(self) -> None:
        if not self.persist:
            return
        try:
            save_json(self._path, {"items": [asdict(x) for x in self.items]})
        except OSError as e:
            log.error("não consegui salvar o histórico: %s", e)
