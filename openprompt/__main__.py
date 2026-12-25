"""Uso:  python -m openprompt [comando]

Sem comando, abre o aplicativo. Comandos para diagnóstico no terminal:
  login | logout | models | context | test-llm | settings | log
"""
from __future__ import annotations

import logging
import logging.handlers
import sys
import time

from .config import Settings, data_dir


def setup_logging() -> None:
    """Registro para diagnóstico. Nunca guarda o que você falou, títulos de janela nem tokens."""
    h = logging.handlers.RotatingFileHandler(data_dir() / "app.log", maxBytes=500_000, backupCount=1, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(h)
    root.setLevel(logging.INFO)
    for n in ("httpx", "httpcore", "huggingface_hub", "faster_whisper"):
        logging.getLogger(n).setLevel(logging.WARNING)
    import threading
    sys.excepthook = lambda t, v, tb: root.error("erro não tratado", exc_info=(t, v, tb))
    threading.excepthook = lambda a: root.error("erro não tratado em %s", a.thread and a.thread.name,
                                                exc_info=(a.exc_type, a.exc_value, a.exc_traceback))


def main(argv: list[str]) -> int:
    setup_logging()
    cmd = argv[1] if len(argv) > 1 else "run"
    if cmd in ("run", "--minimizado"):
        from .ui.app import run
        return run(minimized=cmd == "--minimizado")

    from .auth import AuthError
    from .llm import Client, LLMError
    s = Settings.load()
    try:
        if cmd == "login":
            from .auth import login
            print("Abrindo o navegador para entrar com o ChatGPT...")
            print(f"Conectado como {login().data.get('email') or '(sem e-mail)'}.")
        elif cmd == "logout":
            from .auth import logout
            print("Sessão encerrada." if logout() else "Saiu neste computador, mas o servidor não confirmou.")
        elif cmd == "models":
            for m in Client().list_models():
                print(f"{m['slug']:30s} {m.get('display_name', '')}")
        elif cmd == "context":
            from . import context
            print("Troque para a janela que quer testar... (5 s)")
            time.sleep(5)
            c = context.foreground()
            print(f"programa={c.process!r} título={c.title!r}\ncategoria={c.kind} app={c.app!r} alvo_ia={c.target!r}\n"
                  f"bloqueada={context.is_blocked(c, s.blocked_apps)}")
        elif cmd == "test-llm":
            t = time.perf_counter()
            print(Client(s.llm_model, s.llm_effort).complete("Reply with exactly one short sentence in Portuguese.", "Diga olá."))
            print(f"({time.perf_counter() - t:.1f} s)")
        elif cmd == "settings":
            print(Settings.path())
        elif cmd == "log":
            print(data_dir() / "app.log")
        else:
            print(__doc__)
            return 2
    except (AuthError, LLMError) as e:
        print(f"Erro: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
