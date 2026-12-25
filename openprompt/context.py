"""Descobre onde você está digitando, SEM capturar a tela.

Só usa o título da janela em foco e o nome do programa. Nenhum pixel e nenhum conteúdo da página é lido.
Para a IA vai só a categoria (e-mail, documento, chat de IA...), a menos que `send_window_title` seja ligado.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


@dataclass
class Context:
    process: str = ""       # ex.: "chrome.exe"
    title: str = ""         # ex.: "Caixa de entrada - Gmail - Google Chrome"
    kind: str = "generic"   # email | document | slides | notes | task | chat | social | chat_ai | code | spreadsheet |
                            # search | generic
    app: str = ""           # nome legível: "Gmail", "Google Docs", "Claude"...
    target: str = ""        # só para chat_ai: claude | gpt | openbot | generic
    hwnd: int = 0           # identificador da janela, para colar só no lugar certo
    own: bool = False       # é uma janela do próprio app
    fmt: str = "plain"      # como o texto pode ser marcado: rich | markdown | plain | line | latex (ver output.py)
    agent: bool = False     # a IA de destino mexe em arquivos e roda comandos (Claude Code, Codex, OpenBot, editores)

    @property
    def label(self) -> str:
        if self.own:
            return "OpenPrompt"
        return self.app or re.sub(r"\.exe$", "", self.process, flags=re.I) or "janela desconhecida"


# (tipo, nome, alvo, programas, nomes de site como aparecem no fim do título)
# Os nomes são comparados por inteiro: um artigo chamado "Como usar o Claude" não é o chat do Claude.
_APPS: list[tuple[str, str, str, tuple[str, ...], tuple[str, ...]]] = [
    ("chat_ai", "Claude", "claude", ("claude",), ("claude", "claude.ai")),
    ("chat_ai", "Claude Code", "claude", (), ("claude code",)),
    ("chat_ai", "Codex", "gpt", ("codex",), ("codex", "openai codex")),
    ("chat_ai", "ChatGPT", "gpt", ("chatgpt",), ("chatgpt", "chatgpt.com", "chat.openai.com")),
    ("chat_ai", "OpenBot", "openbot", ("openbot",), ("openbot", "openbot.run")),
    ("chat_ai", "Gemini", "generic", ("gemini",), ("gemini", "google gemini", "google ai studio")),
    ("chat_ai", "Grok", "generic", ("grok",), ("grok",)),
    ("chat_ai", "Perplexity", "generic", ("perplexity",), ("perplexity",)),
    ("chat_ai", "DeepSeek", "generic", ("deepseek",), ("deepseek",)),
    ("chat_ai", "Le Chat", "generic", (), ("le chat", "le chat mistral")),
    ("chat_ai", "Meta AI", "generic", (), ("meta ai",)),
    ("chat_ai", "NotebookLM", "generic", (), ("notebooklm",)),
    ("chat_ai", "Manus", "generic", ("manus",), ("manus",)),
    ("chat_ai", "Lovable", "generic", (), ("lovable",)),
    ("chat_ai", "Copilot", "generic", ("copilot",), ("copilot", "microsoft copilot")),

    ("email", "Gmail", "", (), ("gmail",)),
    ("email", "Outlook", "", ("outlook", "olk"), ("outlook", "outlook.com")),
    ("email", "Thunderbird", "", ("thunderbird",), ()),
    ("email", "Proton Mail", "", ("proton mail",), ("proton mail",)),
    ("email", "Yahoo Mail", "", (), ("yahoo mail",)),

    ("document", "Google Docs", "", (), ("google docs", "documentos google")),
    ("document", "Word", "", ("winword",), ("word", "microsoft word", "microsoft word online")),
    ("slides", "Google Apresentações", "", (), ("google slides", "apresentações google")),
    ("slides", "PowerPoint", "", ("powerpnt",), ("powerpoint", "microsoft powerpoint online")),
    ("document", "Overleaf", "", (), ("overleaf", "online latex editor overleaf")),
    ("document", "LibreOffice Writer", "", (), ("libreoffice writer",)),

    ("spreadsheet", "Planilhas Google", "", (), ("google sheets", "planilhas google")),
    ("spreadsheet", "Excel", "", ("excel",), ("excel", "microsoft excel online")),

    ("notes", "Notion", "", ("notion",), ("notion",)),
    ("notes", "Obsidian", "", ("obsidian",), ()),
    ("notes", "OneNote", "", ("onenote",), ("onenote",)),
    ("notes", "Bloco de Notas", "", ("notepad", "notepad++"), ()),
    ("notes", "Google Keep", "", (), ("google keep",)),

    ("chat", "WhatsApp", "", ("whatsapp", "whatsapp.root"), ("whatsapp", "whatsapp business", "whatsapp web")),
    ("chat", "Telegram", "", ("telegram",), ("telegram", "telegram web")),
    ("chat", "Slack", "", ("slack",), ("slack",)),
    ("chat", "Discord", "", ("discord",), ("discord",)),
    ("chat", "Teams", "", ("teams", "ms-teams"), ("microsoft teams",)),
    ("social", "LinkedIn", "", ("linkedin",), ("linkedin",)),
    ("social", "Instagram", "", ("instagram",), ("instagram",)),
    ("social", "Facebook", "", (), ("facebook",)),
    ("social", "Reddit", "", (), ("reddit",)),

    ("task", "Trello", "", ("trello",), ("trello",)),
    ("task", "Jira", "", (), ("jira",)),
    ("task", "Asana", "", ("asana",), ("asana",)),
    ("task", "ClickUp", "", ("clickup",), ("clickup",)),
    ("task", "Linear", "", ("linear",), ("linear",)),
    ("task", "Todoist", "", ("todoist",), ("todoist",)),
    ("task", "GitHub", "", (), ("github",)),
    ("task", "GitLab", "", (), ("gitlab",)),

    ("search", "Google", "", (), ("pesquisa google", "google search", "nova guia", "new tab", "nova aba")),

    ("code", "VS Code", "", ("code", "code - insiders"), ("visual studio code",)),
    ("code", "Cursor", "", ("cursor",), ()),
    ("code", "Antigravity", "", ("antigravity",), ()),
    ("code", "PyCharm", "", ("pycharm64", "pycharm"), ()),
    ("code", "IntelliJ", "", ("idea64",), ()),
    ("code", "Terminal", "", ("windowsterminal", "powershell", "pwsh", "cmd", "conhost"), ()),
]
_RICH = {"Gmail", "Google Docs"}                      # no navegador, aceitam lista e título de verdade ao colar
_MARKDOWN = {"Notion", "Obsidian", "Discord", "GitHub", "GitLab", "Linear", "VS Code", "Cursor", "Antigravity"}
# O Claude Code põe "✳" (ou pontos que giram) antes do título da aba. Uma pasta chamada "claude" não conta.
_TERMINAL_AGENT = re.compile(r"^(?:[\u2733\u2800-\u28ff]\s.*|claude(?: code)?|(codex))$")
_DIRECT = re.compile(r"mensage(?:m|ns)|messag(?:e|es|ing)|direct|chats?")
_BY_PROCESS = {p: a for a in _APPS for p in a[3]}
_BY_SITE = {s: a for a in _APPS for s in a[4]}

_BROWSER_PROCS = {"chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "arc", "chromium", "zen", "comet", "dia"}
_BROWSER_NAMES = {"google chrome", "microsoft edge", "mozilla firefox", "firefox", "brave", "opera", "vivaldi", "arc",
                  "chromium"}
_SEP = re.compile(r"\s+[-\u2013\u2014|·]\s+")
_MORE_TABS = re.compile(r"\s+(?:e mais \d+ páginas?|and \d+ more pages?)$")
_COUNTER = re.compile(r"^\(\d+\+?\)\s*")
_EMAIL = re.compile(r"^[\w.+-]+@[\w-]+(?:\.[\w-]+)+$")
_LOGIN = re.compile(
    r"(?:entrar|login|log ?in|sign ?in|iniciar sess[aã]o|fa[cç]a (?:o )?(?:seu )?login|fazer login|acesse sua conta|"
    r"(?:re)?definir senha|(?:digite|alterar|trocar|esqueci)(?: a| minha| sua)? senha|enter password|reset password)"
    r"(?: (?:n[oa]s?|to|in|into|with|com)\b.*| da sua conta.*)?")


def _clean(s: str) -> str:
    """Minúsculas, sem caracteres invisíveis (o Edge põe um no próprio nome) e com espaços normais."""
    s = "".join(c for c in s if unicodedata.category(c) != "Cf")
    return re.sub(r"\s+", " ", s).strip().lower()


def _stem(process: str) -> str:
    return re.sub(r"\.exe$", "", process.lower())


def _segments(title: str) -> tuple[list[str], bool]:
    """Pedaços do título sem o nome do navegador. O segundo valor diz se havia um navegador no título."""
    parts = [p for p in _SEP.split(_clean(title)) if p]
    for i in range(len(parts) - 1, max(-1, len(parts) - 3), -1):  # "... - Google Chrome - Perfil"
        if parts[i] in _BROWSER_NAMES:
            return [_COUNTER.sub("", _MORE_TABS.sub("", p)) for p in parts[:i]], True
    return [_COUNTER.sub("", p) for p in parts], False


def _format(ctx: Context) -> str:
    if ctx.app == "Terminal" or ctx.kind in ("spreadsheet", "search"):
        return "line"  # no terminal, uma quebra de linha colada pode executar o comando pela metade
    if ctx.app == "Overleaf":
        return "latex"
    if ctx.app in _RICH:
        return "rich"
    return "markdown" if ctx.kind == "chat_ai" or ctx.app in _MARKDOWN else "plain"


def classify(process: str, title: str, hwnd: int = 0) -> Context:
    """Classifica por programa + título. Função pura."""
    ctx = Context(process=process, title=title, hwnd=hwnd)
    stem = _stem(process)
    parts, named_browser = _segments(title)
    found = None
    if stem not in _BROWSER_PROCS and not named_browser:
        found = _BY_PROCESS.get(stem)
    if not found and parts:
        # último pedaço; o penúltimo cobre o Edge, que põe o nome do perfil no fim; o primeiro cobre "ChatGPT - Nome"
        for seg in [parts[-1]] + (parts[-2:-1] if stem == "msedge" else []):
            found = found or _BY_SITE.get(seg)
        if not found and _BY_SITE.get(parts[0], ("",))[0] == "chat_ai":
            found = _BY_SITE[parts[0]]
    if found:
        ctx.kind, ctx.app, ctx.target = found[0], found[1], found[2]
        if ctx.kind == "social" and any(_DIRECT.fullmatch(w) for p in parts[:-1] for w in p.split()):
            ctx.kind = "chat"  # "Mensagens | LinkedIn"
        if ctx.app == "Terminal" and (m := _TERMINAL_AGENT.search(_clean(title))):
            # O programa que roda no terminal escreve o próprio nome no título.
            ctx.kind = "chat_ai"
            ctx.app, ctx.target = ("Codex", "gpt") if m[1] else ("Claude Code", "claude")
    elif parts and parts[-1].endswith(" / x"):
        ctx.kind, ctx.app = "social", "X"
    elif parts == ["google"]:
        ctx.kind, ctx.app = "search", "Google"
    elif parts and (parts[-1].endswith(" mail") or any(_EMAIL.match(p) for p in parts[1:])):
        ctx.kind, ctx.app = "email", "e-mail"  # Gmail de empresa: "Assunto - ana@empresa.com - Empresa Mail"
    ctx.agent = ctx.kind == "code" or ctx.app in ("Claude Code", "Codex", "OpenBot")
    ctx.fmt = _format(ctx)
    return ctx


def is_blocked(ctx: Context, blocked: list[str]) -> bool:
    """Bloqueia por programa, por página de login e por palavra inteira no título.

    Em um site ou programa reconhecido (Gmail, Docs...), o assunto não conta: um e-mail sobre o
    Nubank não é a página do Nubank.
    """
    if ctx.own:
        return False
    parts, _ = _segments(ctx.title)
    stem = _stem(ctx.process)
    known = ctx.kind != "generic"
    if not known and any(_LOGIN.fullmatch(p) for p in parts):
        return True
    hay = stem if known else f"{stem} | " + " | ".join(parts)
    return any(re.search(rf"(?<!\w){re.escape(_clean(b))}(?!\w)", hay) for b in blocked if b.strip())


def same_place(a: Context, b: Context) -> bool:
    """A janela de agora ainda é aquela onde a gravação começou? (inclui trocar de aba no navegador)"""
    if (a.hwnd, a.kind, a.app) != (b.hwnd, b.kind, b.app):
        return False
    # Lugar não reconhecido: compara o nome no fim do título (o site ou o programa).
    return bool(a.app) or (_segments(a.title)[0][-1:] == _segments(b.title)[0][-1:])


def foreground() -> Context:
    from . import win

    hwnd, process, title, own = win.foreground_window()
    ctx = classify(process, title, hwnd)
    if own:
        return Context(process=process, title=title, hwnd=hwnd, own=True)
    return ctx
