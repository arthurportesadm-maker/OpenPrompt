"""Roteamento (lugar, IA de destino) e acabamento do texto por programa."""
import importlib.util
from pathlib import Path
import pytest
from openprompt import config, context, output, prompts, stt

at = lambda title, proc="chrome.exe": context.classify(proc, title + (" - Google Chrome" if proc == "chrome.exe" else ""))

@pytest.mark.parametrize("ctx,fmt,agent", [
    (at("A - Gmail"), "rich", False), (at("A - Google Docs"), "rich", False), (at("A - Word", "WINWORD.EXE"), "plain", False),
    (at("WhatsApp"), "plain", False), (at("Claude"), "markdown", False), (at("A - Planilhas Google"), "line", False),
    (at("PowerShell", "WindowsTerminal.exe"), "line", True), (at("x - Visual Studio Code", "Code.exe"), "markdown", True),
    (at("Canal", "OpenBot.exe"), "markdown", True), (at("Tese - Overleaf"), "latex", False), (at("Fórum"), "plain", False),
])
def test_format_and_agent(ctx, fmt, agent):
    assert (ctx.fmt, ctx.agent) == (fmt, agent)

@pytest.mark.parametrize("raw,want", [
    ("faz um prompt pro Haiku que classifique comentários", "claude-haiku"),
    ("manda pro ChatGPT uma receita de bolo", "gpt"),
    ("quero um prompt para o Claude Sonnet revisar meu código", "claude-sonnet"),
    ("prompt pro Gemini me explicar isso", "generic"),
    ("compara o Haiku com o Opus", ""), ("manda pro João o relatório", ""), ("é no ChatGPT que eu estudo", ""),
    ("bla " * 40 + "manda pro opus " + "bla " * 40, ""),
])
def test_spoken_target(raw, want):
    assert prompts.spoken_target(raw) == want

def test_target_priority():
    gpt = at("ChatGPT")
    r = lambda **k: prompts.resolve_target(gpt, "claude", "opus", **{"choice": "auto", **k})
    assert r()[0] == "gpt"
    assert r(choice="claude-sonnet") == ("claude", "sonnet")
    assert r(choice="claude-sonnet", raw="faz um prompt pro haiku de resumo") == ("claude", "haiku")
    assert r(choice="claude-fable", raw="manda pro Claude esse pedido") == ("claude", "fable")
    assert prompts.resolve_target(at("Fórum"), "openbot", "opus", "auto")[0] == "openbot"

def test_every_choice_and_place_builds():
    for c in [*prompts.TARGETS]:
        for kind in prompts._KIND_RULES:
            for fmt in prompts._FORMAT_RULES:
                x = context.Context(kind=kind, fmt=fmt)
                p, d = prompts.improve_instructions(x, choice=c), prompts.dictate_instructions(x)
                assert "{destination}" not in d and "{target}" not in p and "{{NOME}}" in p and "{{{" not in p

LIST = "Precisa:\n- Pão & leite\n- **Ovo**\n\nMe avisa."
def test_finish_per_program():
    plain, rich = output.finish(LIST, "rich")
    assert plain == "Precisa:\n- Pão & leite\n- Ovo\n\nMe avisa."
    assert rich == "<p>Precisa:</p><ul><li>Pão &amp; leite</li><li><b>Ovo</b></li></ul><p>Me avisa.</p>"
    assert output.finish(LIST, "plain") == (plain, "")
    assert output.finish(LIST, "markdown") == (LIST, "")
    assert output.finish(LIST, "line") == ("Precisa: Pão & leite; **Ovo** Me avisa.", "")
    assert output.finish("Só um parágrafo.", "rich") == ("Só um parágrafo.", "")

def test_finish_edges():
    assert output.finish("```markdown\n# Oi\n```", "markdown")[0] == "# Oi"
    assert output.finish("## Título\n\nTexto", "plain")[0] == "Título\n\nTexto"
    assert output.finish("1. a\n\n2. b", "rich")[1] == "<ol><li>a</li><li>b</li></ol>"
    assert output.finish("<b>x</b>\n- <script>", "rich")[1] == "<p>&lt;b&gt;x&lt;/b&gt;</p><ul><li>&lt;script&gt;</li></ul>"
    code = "Rode:\n```\nls\n```"
    assert output.finish(code, "markdown")[0] == code
    assert "\n" not in output.finish("git add .\ngit commit", "line")[0]

def test_whisper_ghosts():
    for t in ("Legendas pela comunidade Amara.org", "Transcrição e Legendas Pedro Negri"):
        assert stt._GHOST.search(t)
    for t in ("Coloca legendas no vídeo", "Obrigado por assistir", "legendas por favor"):
        assert not stt._GHOST.search(t)

def test_data_folder_follows_new_name(tmp_path, monkeypatch):
    old = tmp_path / "WhisperArthur"; old.mkdir(); (old / "settings.json").write_text("{}")
    assert config.inherit(tmp_path) == tmp_path / config.APP_NAME
    assert (tmp_path / config.APP_NAME / "settings.json").exists() and not old.exists()
    old.mkdir()                                   # as duas existem: fica a nova, sem tocar na antiga
    assert config.inherit(tmp_path).name == config.APP_NAME and old.exists()

def test_data_folder_in_use_keeps_the_old_one(tmp_path, monkeypatch):
    (tmp_path / "WhisperArthur").mkdir()
    monkeypatch.setattr(Path, "rename", lambda *a: (_ for _ in ()).throw(PermissionError()))
    assert config.inherit(tmp_path).name == "WhisperArthur"

@pytest.mark.parametrize("name,package", [("OpenProsa", "openprosa"), ("WhisperArthur", "whisper_arthur")])
def test_installer_adopts_old_folder_and_can_go_back(tmp_path, name, package):
    spec = importlib.util.spec_from_file_location("instalar", Path(__file__).parents[1] / "instalar.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    old, dest, src = tmp_path / name, tmp_path / m.NAME, Path(__file__).parents[1]
    (old / "ambiente").mkdir(parents=True); (old / package).mkdir(); (old / f"{name}.pyw").write_text("x")
    before = sorted(x.name for x in old.iterdir())
    home = m.adopt_old(tmp_path, dest)
    m.put_new(src, dest)
    assert home == old and not old.exists() and not (dest / package).exists() and (dest / "openprompt/ui").is_dir()
    assert m.put_back(dest, home) == old / f"{name}.pyw" and (old / f"{name}.pyw").read_text() == "x"
    assert not dest.exists() and set(before) <= {x.name for x in old.iterdir()} and not (old / "openprompt").exists()


def test_tagged_prompt_survives_every_format():
    t = "<contexto>\nUse a < b.\n</contexto>\n\n<requisitos>\n- Um\n- Dois\n- Três\n</requisitos>"
    for fmt in ("plain", "markdown", "rich"):
        assert output.finish(t, fmt)[0] == t
    assert "&lt;contexto&gt;" in output.finish(t, "rich")[1]
    assert output.finish(t, "line")[0] == ("<contexto> Use a < b. </contexto> <requisitos> Um; Dois; Três </requisitos>")
