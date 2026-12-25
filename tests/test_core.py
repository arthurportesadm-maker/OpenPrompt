import json, sys
import pytest

from openprompt import context, prompts, llm, auth, storage, win
from openprompt.config import DEFAULT_BLOCKED, Settings


# ---- contexto ----
@pytest.mark.parametrize("proc,title,kind,app,target", [
    ("chrome.exe", "Reunião Claude - cliente@x.com - Gmail - Google Chrome", "email", "Gmail", ""),
    ("chrome.exe", "Plano de estudo - Claude - Google Chrome", "chat_ai", "Claude", "claude"),
    ("chrome.exe", "ChatGPT - Google Chrome", "chat_ai", "ChatGPT", "gpt"),
    ("chrome.exe", "Relatório - Google Docs - Google Chrome", "document", "Google Docs", ""),
    ("OpenBot.exe", "Canal geral", "chat_ai", "OpenBot", "openbot"),
    ("Code.exe", "app.py - proj - Visual Studio Code", "code", "VS Code", ""),
    ("x.exe", "qualquer coisa", "generic", "", ""),
    ("chrome.exe", "Relatório - Documentos Google - Google Chrome", "document", "Google Docs", ""),
    ("chrome.exe", "Custos - Planilhas Google - Google Chrome", "spreadsheet", "Planilhas Google", ""),
    ("msedge.exe", "Relatório - Google Docs e mais 3 páginas - Pessoal - Microsoft\u200b Edge", "document", "Google Docs", ""),
    ("chrome.exe", "Plano - Claude - Google Chrome - Ana", "chat_ai", "Claude", "claude"),
    ("chrome.exe", "Como usar o Claude no trabalho - Blog do Zé - Google Chrome", "generic", "", ""),
    ("chrome.exe", "(3) WhatsApp - Google Chrome", "chat", "WhatsApp", ""),
    ("chrome.exe", "Proposta - ana@empresa.com - Empresa Mail - Google Chrome", "email", "e-mail", ""),
    ("WINWORD.EXE", "Contrato - Word", "document", "Word", ""),
    ("chrome.exe", "Feed | LinkedIn - Google Chrome", "social", "LinkedIn", ""),
    ("chrome.exe", "Mensagens | LinkedIn - Google Chrome", "chat", "LinkedIn", ""),
    ("chrome.exe", "Página Inicial / X - Google Chrome", "social", "X", ""),
    ("chrome.exe", "Nova guia - Google Chrome", "search", "Google", ""),
    ("chrome.exe", "Vagas - Google - Google Chrome", "generic", "", ""),
    ("POWERPNT.EXE", "Aula 3 - PowerPoint", "slides", "PowerPoint", ""),
    ("WindowsTerminal.exe", "\u2733 Corrigir login", "chat_ai", "Claude Code", "claude"),
    ("WindowsTerminal.exe", "C:\\projetos\\claude", "code", "Terminal", ""),
    ("chrome.exe", "ChatGPT - Data Analyst - Google Chrome", "chat_ai", "ChatGPT", "gpt"),
])
def test_classify(proc, title, kind, app, target):
    c = context.classify(proc, title)
    assert (c.kind, c.app, c.target) == (kind, app, target)

@pytest.mark.parametrize("proc,title,blocked", [
    ("chrome.exe", "Internet Banking | Itaú - Google Chrome", True),
    ("chrome.exe", "Entrar - Loja X - Google Chrome", True),
    ("chrome.exe", "Fazer login nas Contas do Google - Google Chrome", True),
    ("KeePassXC.exe", "senhas.kdbx", True),
    ("chrome.exe", "Fatura Nubank - Gmail - Google Chrome", False),
    ("chrome.exe", "Modelo de banco de dados - Google Chrome", False),
    ("chrome.exe", "Entrar em contato - Loja X - Google Chrome", False),
    ("chrome.exe", "Docs - Google Chrome", False),
])
def test_blocked(proc, title, blocked):
    assert context.is_blocked(context.classify(proc, title), DEFAULT_BLOCKED) is blocked

def test_same_place():
    f = lambda t, h=1: context.classify("chrome.exe", t + " - Google Chrome", h)
    assert context.same_place(f("Rascunho - Gmail"), f("Rascunho (1) - Gmail"))
    assert not context.same_place(f("A - Gmail"), f("A - Gmail", 2))
    assert not context.same_place(f("A - Gmail"), f("B - Claude"))
    assert not context.same_place(f("A - Site Um"), f("A - Site Dois"))


# ---- configurações ----
def test_migrates_v1_defaults_but_keeps_choices(casa):
    (casa / "settings.json").write_text(json.dumps({"hotkey_dictate": "f8", "hotkey_improve": "f10", "whisper_model": "base"}))
    s = Settings.load()
    assert (s.hotkey_dictate, s.hotkey_improve, s.whisper_model) == ("ctrl+f8", "f10", "base")

def test_drops_openai_voice_from_0_5(casa):
    (casa / "settings.json").write_text(json.dumps({"schema": 2, "stt_engine": "openai", "whisper_model": "base"}))
    (casa / "openai_key.bin").write_bytes(b"x")
    s = Settings.load()
    s.save()
    assert s.whisper_model == "base" and not (casa / "openai_key.bin").exists()
    assert "stt_engine" not in (casa / "settings.json").read_text()

def test_bad_settings_do_not_crash(casa):
    (casa / "settings.json").write_text("{quebrado")
    assert Settings.load().hotkey_dictate == "ctrl+f8"
    assert (casa / "settings.invalido.json").exists()
    Settings().save()
    (casa / "settings.json").write_text(json.dumps({"schema": 2, "vocabulary": "texto", "beep": False}))
    s = Settings.load()
    assert isinstance(s.vocabulary, list) and s.beep is False


# ---- prompts ----
def test_dictate_has_context_and_data_rule():
    p = prompts.dictate_instructions(context.Context(kind="email", app="Gmail", title="SEGREDO do assunto"))
    assert "email" in p.lower() and "Gmail" in p
    assert "SEGREDO" not in p           # título bruto não vai por padrão
    assert "never an answer" in p and "<transcript>" in p

def test_title_only_when_enabled():
    c = context.Context(kind="email", app="Gmail", title="SEGREDO")
    assert "SEGREDO" in prompts.dictate_instructions(c, send_title=True)

@pytest.mark.parametrize("tier,needle", [("opus", "Opus 5.6"), ("sonnet", "Sonnet 5.6"), ("haiku", "Haiku 5.5")])
def test_improve_tiers(tier, needle):
    p = prompts.improve_instructions(context.Context(), "claude", tier)
    assert needle in p and "XML" in p

@pytest.mark.parametrize("choice", ["claude-opus", "gpt", "openbot", "generic"])
def test_improve_asks_for_tags_everywhere(choice):
    p = prompts.improve_instructions(context.Context(), choice=choice)
    assert "<tarefa>" in p and "over XML" not in p and "{{NOME}}" in p

def test_improve_target_follows_app():
    c = context.Context(kind="chat_ai", app="OpenBot", target="openbot")
    assert "OpenBot" in prompts.improve_instructions(c, "claude", "opus")
    g = context.Context(kind="chat_ai", app="ChatGPT", target="gpt")
    assert "Opus 5.6" not in prompts.improve_instructions(g, "claude", "opus")


def test_choice_beats_window_and_personal_blocks():
    c = context.Context(kind="chat_ai", app="ChatGPT", target="gpt")
    p = prompts.improve_instructions(c, "claude", "opus", choice="claude-haiku", vocabulary=["FGV {EBAPE}"])
    assert "Haiku 5.5" in p and "FGV {EBAPE}" in p
    d = prompts.dictate_instructions(c, vocabulary=["X1"], style="frases curtas")
    assert "X1" in d and "frases curtas" in d
    assert "writing_style" not in prompts.dictate_instructions(c)


# ---- LLM / SSE ----
def _sse(*evs):
    return [f"data: {json.dumps(e)}" for e in evs] + [""]

def test_collect_ok():
    ev = llm.parse_sse(iter(_sse({"type": "response.output_text.delta", "delta": "Olá "},
                                  {"type": "response.output_text.delta", "delta": "mundo"},
                                  {"type": "response.completed"})))
    assert llm.collect_text(ev) == "Olá mundo"

def test_collect_requires_completed():
    ev = llm.parse_sse(iter(_sse({"type": "response.output_text.delta", "delta": "x"})))
    with pytest.raises(llm.LLMError):
        llm.collect_text(ev)

def test_collect_usage_limit():
    ev = llm.parse_sse(iter(_sse({"type": "response.failed",
                                  "response": {"error": {"code": "subscription_sharing_usage_limit_exceeded"}}})))
    with pytest.raises(llm.LLMError, match="limite"):
        llm.collect_text(ev)


# ---- auth ----
def test_pkce_and_url():
    v, ch = auth.make_pkce()
    import base64, hashlib
    assert ch == base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
    u = auth.build_authorize_url(client_id="dynamic_agent_client", redirect_uri="http://127.0.0.1:1455/auth/callback",
                                 state="s", nonce="n", challenge=ch, host_id="urn:uuid:1", first_time=True)
    assert "agent_name_hint=OpenPrompt" in u and "chatgpt.tokens.use.direct" in u
    assert "redirect_uri=http%3A%2F%2F127.0.0.1%3A1455%2Fauth%2Fcallback" in u
    u2 = auth.build_authorize_url(client_id="oaiapp_1", redirect_uri="x", state="s", nonce="n", challenge=ch,
                                  host_id="h", first_time=False, id_token_hint="T", login_hint="a@b.c")
    assert "agent_name_hint" not in u2 and "id_token_hint=T" in u2


def test_storage_roundtrip(tmp_path):
    p = tmp_path / "c.bin"
    storage.save_json(p, {"a": 1})
    assert storage.load_json(p) == {"a": 1}
    if sys.platform != "win32":
        assert oct(p.stat().st_mode & 0o777) == "0o600"


# ---- atalhos ----
def test_parse_hotkey():
    assert win.parse_hotkey("ctrl+f8") == (2, 0x77)
    assert win.parse_hotkey("ctrl+alt+space") == (3, 0x20)
    for bad in ("", "ctrl", "a+b", "ctrl+xyz"):
        with pytest.raises(ValueError):
            win.parse_hotkey(bad)

def test_global_hotkey_needs_modifier():
    assert win.hotkey_ok_for_global("f8") and win.hotkey_ok_for_global("ctrl+d")
    assert not win.hotkey_ok_for_global("d") and not win.hotkey_ok_for_global("shift+d")
