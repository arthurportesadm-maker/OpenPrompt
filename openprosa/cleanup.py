"""Limpeza local, sem IA. Conservadora: só tira o que é vício de fala com certeza.

"é", "um" e "tipo" também são palavras normais ("isso é um tipo de contrato"), então só saem
quando a pontuação ou a repetição da vogal mostra que são hesitação.
"""
from __future__ import annotations

import re

_I = re.IGNORECASE
_FILLERS = [
    re.compile(r"(?<!\w)(?:éé+|ãã+|h[ãu]m+|ah?n+h?|eh+|uh+|u[mh]mm+|hein|tipo assim)(?!\w)(?:\.\.\.|…|,)?", _I),
    re.compile(r"(?<!\w)(?:é|ã|hã|um|tipo|então)\s?(?:\.\.\.|…)", _I),      # "é...", "tipo..."
    re.compile(r"(?:^|(?<=[,.!?…]))\s*(?:é|ã|hã|tipo|né)\s*,", _I),        # ", tipo," / "É, ..."
    re.compile(r",?\s*(?<!\w)né(?!\w)", _I),
]
_COMMANDS = [
    (re.compile(r"[ \t]*\bnova linha\b[,.]?\s*", _I), "\n"),
    (re.compile(r"[ \t]*\bnovo parágrafo\b[,.]?\s*", _I), "\n\n"),
    (re.compile(r",?\s+\bvírgula\b,?", _I), ","),
    (re.compile(r"\s+\bponto de interrogação\b[.?]?", _I), "?"),
    (re.compile(r"\s+\bponto final\b\.?(?=\s*(?:$|[\nA-ZÀ-Ú]))"), "."),
]


def local_cleanup(text: str) -> str:
    t = text.strip()
    for rx, rep in _COMMANDS:
        t = rx.sub(rep, t)
    for rx in _FILLERS:
        t = rx.sub("", t)
    t = re.sub(r"[ \t]{2,}", " ", t)
    t = re.sub(r"[ \t]+([,.;:!?])", r"\1", t)
    t = re.sub(r",(?:\s*,)+", ",", t)
    t = re.sub(r"(?m)^[ ,]+|[ ,]+$", "", t)
    # maiúscula no começo do texto e de cada linha
    t = re.sub(r"(?m)^(\W*)(\w)", lambda m: m.group(1) + m.group(2).upper(), t)
    if t and t[-1] not in ".!?:…":
        t += "."
    return t
