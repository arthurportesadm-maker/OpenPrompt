"""Acabamento do texto que a IA devolve, conforme o que cada programa aceita. Tudo aqui é determinístico.

A IA marca listas com "- " ou "1. " e títulos com "## ". Em Gmail e Google Docs, isso vira lista e título de verdade
(HTML na área de transferência); nos outros, vira texto simples sem símbolos sobrando.
"""
from __future__ import annotations

import html
import re

_FENCE = re.compile(r"\A```[\w-]*\n(.*?)\n?```\Z", re.S)
_TAG = re.compile(r"\A<(output|transcript)>\s*(.*?)\s*</\1>\Z", re.S)
_BULLET = re.compile(r"^(\s*)[-*\u2022]\s+(.*)$")
_NUMBER = re.compile(r"^(\s*)(\d+)[.)]\s+(.*)$")
_HEAD = re.compile(r"^(#{1,4})\s+(.*)$")
_BOLD = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*")


def finish(text: str, fmt: str) -> tuple[str, str]:
    """(texto simples, HTML). O HTML só existe quando há lista ou título e o programa aceita."""
    t = text.strip()
    for rx, g in ((_FENCE, 1), (_TAG, 2)):  # invólucros que às vezes escapam
        if m := rx.match(t):
            t = m[g].strip()
    t = re.sub(r"\n{3,}", "\n\n", t.replace("\r\n", "\n"))
    if fmt == "line":
        return _one_line(t), ""
    if fmt in ("markdown", "latex"):
        return t, ""
    rich = _to_html(t) if fmt == "rich" else ""
    lines = [_HEAD.sub(r"\2", x) for x in _BOLD.sub(r"\1", t).split("\n")]
    return "\n".join(lines), rich


def _one_line(t: str) -> str:
    out = ""
    for x in (x.strip() for x in t.split("\n")):
        if not x:
            continue
        item = _BULLET.match(x)
        x = item[2] if item else x
        # itens de lista viram "a; b; c"
        sep = "; " if item and out and out[-1] not in ":;,.!?>" else " "
        out += (sep if out else "") + x
    return out


def _inline(s: str) -> str:
    return _BOLD.sub(r"<b>\1</b>", html.escape(s, quote=False))


def _to_html(t: str) -> str:
    """Só parágrafos, listas de um nível e títulos. Sem estilos, para o texto herdar a letra do documento."""
    out: list[str] = []
    open_list = ""
    para: list[str] = []
    structured = False

    def flush() -> None:
        nonlocal para
        if para:
            out.append(f"<p>{'<br>'.join(para)}</p>")
            para = []

    def close() -> None:
        nonlocal open_list
        if open_list:
            out.append(f"</{open_list}>")
            open_list = ""

    lines = t.split("\n")
    for i, x in enumerate(lines):
        b, n, h = _BULLET.match(x), _NUMBER.match(x), _HEAD.match(x)
        if b or n:
            structured = True
            flush()
            kind = "ul" if b else "ol"
            if open_list != kind:
                close()
                start = f' start="{n[2]}"' if n and n[2] != "1" else ""
                out.append(f"<{kind}{start}>")
                open_list = kind
            out.append(f"<li>{_inline(b[2] if b else n[3])}</li>")
        elif not x.strip():
            flush()
            # linha em branco entre itens da mesma lista não a interrompe
            nxt = next((y for y in lines[i + 1:] if y.strip()), "")
            if not (open_list == "ul" and _BULLET.match(nxt) or open_list == "ol" and _NUMBER.match(nxt)):
                close()
        else:
            close()
            if h:
                structured = True
                flush()
                level = min(len(h[1]), 3)
                out.append(f"<h{level}>{_inline(h[2])}</h{level}>")
            else:
                para.append(_inline(x))
    flush()
    close()
    return "".join(out) if structured else ""
