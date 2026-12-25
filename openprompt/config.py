"""Configuração do app: pastas, atalhos e preferências."""
from __future__ import annotations

import json
import logging
import os
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

APP_NAME = "OpenPrompt"  # usado como agent_name_hint no login com o ChatGPT
APP_TITLE = "OpenPrompt"
OLD_NAMES = ("OpenProsa", "WhisperArthur")  # nomes anteriores: conta, preferências, histórico e modelos vêm junto
SCHEMA = 2

log = logging.getLogger(__name__)


def inherit(base: Path) -> Path:
    """Pasta com o nome atual. Na primeira vez depois de uma troca de nome, renomeia a pasta antiga."""
    new = base / APP_NAME
    if not new.exists():
        for name in OLD_NAMES:
            old = base / name
            if old.is_dir():
                try:
                    old.rename(new)
                except OSError:  # a versão antiga ainda está aberta: usa a pasta dela e tenta de novo depois
                    return old
                break
    return new


def data_dir() -> Path:
    """Pasta de dados do app (credenciais, configurações, histórico)."""
    if os.environ.get("OPENPROMPT_HOME"):  # usado nos testes
        d = Path(os.environ["OPENPROMPT_HOME"])
    elif sys.platform == "win32":
        d = inherit(Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")))
    else:
        d = inherit(Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")))
    d.mkdir(parents=True, exist_ok=True)
    return d


DEFAULT_BLOCKED = [
    # gerenciadores de senha
    "keepass", "keepassxc", "bitwarden", "1password", "lastpass", "dashlane",
    # bancos
    "bradesco", "itaú", "nubank", "santander", "banco do brasil", "banco inter", "caixa econômica",
    "internet banking", "c6 bank", "btg pactual", "sicoob", "sicredi",
]
_OLD_BLOCKED = [
    "keepass", "bitwarden", "1password", "lastpass", "dashlane",
    "banco", "bradesco", "itau", "itaú", "nubank", "santander", "caixa econ", "inter.co",
    "sign in", "entrar", "login", "senha", "password",
]


@dataclass
class Settings:
    schema: int = SCHEMA

    # Atalhos: um toque começa, outro toque termina. Formato: "ctrl+f8", "ctrl+alt+space"...
    hotkey_dictate: str = "ctrl+f8"   # fala vira texto no formato do lugar
    hotkey_improve: str = "ctrl+f9"   # fala vira prompt melhorado
    hotkey_cancel: str = "esc"        # só existe enquanto está gravando

    # Voz para texto (local: nenhum áudio sai do computador).
    microphone: str = ""              # vazio = microfone padrão do Windows
    whisper_model: str = "small"      # base | small | medium | large-v3-turbo
    whisper_device: str = "auto"      # auto | cpu | cuda
    whisper_compute_type: str = "auto"
    language: str = "pt"              # vazio = detectar
    stream_transcription: bool = True  # transcreve enquanto você fala
    live_text: bool = True            # mostra as palavras acima da barra durante a fala
    max_record_seconds: int = 300     # ao chegar aqui, a gravação termina sozinha e é processada

    # Personalização.
    vocabulary: list[str] = field(default_factory=lambda: ["Claude", "ChatGPT", "Anthropic", "OpenBot"])
    style_notes: str = ""             # como você escreve (tom, manias, exemplos)

    # IA (conta do ChatGPT).
    llm_model: str = ""               # vazio = primeiro da lista da sua conta
    llm_effort: str = "low"           # low = mais rápido | "" = padrão do modelo
    dictate_without_ai: bool = False  # ditado só com limpeza local

    # Destino do prompt: auto | claude-opus | claude-sonnet | claude-haiku | gpt | openbot | generic
    target: str = "auto"
    # No automático: qual Claude supor, e para onde vai quando a janela não revela a IA.
    claude_tier: str = "opus"
    default_target: str = "claude"

    # Segurança e privacidade.
    blocked_apps: list[str] = field(default_factory=lambda: list(DEFAULT_BLOCKED))
    send_window_title: bool = False
    restore_clipboard: bool = True
    save_history: bool = True         # guarda no PC, criptografado pelo Windows

    # Atualização: pergunta ao GitHub, ao abrir e de hora em hora, se há versão nova.
    check_updates: bool = True

    # Interface.
    beep: bool = True
    show_bar: bool = True             # barra flutuante sempre visível (senão, só ao gravar)
    bar_pos: list[int] = field(default_factory=list)
    welcomed_plan: bool = False       # aviso "você está usando seu plano" já mostrado

    @classmethod
    def path(cls) -> Path:
        return data_dir() / "settings.json"

    @classmethod
    def load(cls) -> "Settings":
        p, s = cls.path(), cls()
        try:  # a 0.5.0 podia guardar uma chave da OpenAI para transcrever; a opção saiu, a chave sai junto
            (p.parent / "openai_key.bin").unlink(missing_ok=True)
        except OSError as e:
            log.warning("não consegui apagar a chave da OpenAI: %s", e)
        if not p.exists():
            return s
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("não é um objeto")
        except (OSError, ValueError) as e:
            log.warning("settings.json inválido, usando o padrão: %s", e)
            try:  # preserva o arquivo com problema em vez de sobrescrever
                p.replace(p.with_suffix(".invalido.json"))
            except OSError:
                pass
            return s
        if raw.get("schema", 1) < 2:
            raw = _migrate_v1(raw)
        for f in fields(cls):
            if f.name in raw and isinstance(raw[f.name], type(getattr(s, f.name))):
                setattr(s, f.name, raw[f.name])
        s.schema = SCHEMA
        return s

    def save(self) -> None:
        p = self.path()
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, p)


def _migrate_v1(raw: dict) -> dict:
    """A versão 0.1 gravava os padrões no arquivo; só mantém o que o usuário mudou de fato."""
    old = {"hotkey_dictate": "f8", "hotkey_improve": "f9", "max_record_seconds": 180, "blocked_apps": _OLD_BLOCKED}
    return {k: v for k, v in raw.items() if not (k in old and v == old[k])}
