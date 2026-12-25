"""Cliente da Responses API usando o plano do ChatGPT (sem chave de API).

Regras da OpenAI para esse fluxo (https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations):
- POST https://api.openai.com/v1/responses com `store: false` e `stream: true`.
- `instructions` para o prompt de sistema; `input` como lista; sem `max_output_tokens`, `temperature` etc.
- Só vale como sucesso se chegar `response.completed`.
- Não há API de transcrição nesse fluxo: a voz é transcrita localmente (stt.py).
"""
from __future__ import annotations

import json
import logging
import threading
from typing import Iterable, Iterator

import httpx

from .auth import AuthError, get_credentials

API = "https://api.openai.com/v1"
log = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """`kind`: "login" (precisa entrar), "limit" (limite do plano) ou "" (outros)."""

    def __init__(self, msg: str, kind: str = ""):
        super().__init__(msg)
        self.kind = kind


_MESSAGES = {
    "subscription_sharing_usage_limit_exceeded": (
        "Você chegou ao limite de uso do ChatGPT. Veja em Gerenciar uso.", "limit"),
    "subscription_sharing_usage_unavailable": ("O ChatGPT não conseguiu checar seu limite agora. Tente em instantes.", ""),
    "subscription_sharing_user_unavailable": ("O ChatGPT está instável agora. Tente em instantes.", ""),
    "subscription_sharing_user_not_eligible": ("Sua conta do ChatGPT não pode usar o plano em outros apps.", ""),
    "subscription_sharing_invalid_user": ("O ChatGPT não aceitou sua sessão. Entre de novo.", "login"),
}


def _error(code: str, detail: str = "", status: int = 0) -> LLMError:
    if code in _MESSAGES:
        return LLMError(*_MESSAGES[code])
    if status == 401:
        return LLMError("O ChatGPT não aceitou sua sessão. Entre de novo.", "login")
    if status >= 500:
        return LLMError(f"O ChatGPT está fora do ar ou instável (erro {status}). Tente em instantes.")
    what = " ".join(x for x in (str(status or ""), code) if x) or "sem código"
    return LLMError(f"O ChatGPT devolveu um erro ({what}). {detail}".strip())


def _parse_error(r: httpx.Response) -> tuple[str, str, str]:
    """(código, mensagem, parâmetro). O corpo pode vir como {"error": {...}} ou {"detail": "..."}."""
    try:
        d = r.json()
    except ValueError:
        return "", "", ""
    e = d.get("error") if isinstance(d, dict) else None
    if isinstance(e, dict):
        return str(e.get("code") or ""), str(e.get("message") or "")[:200], str(e.get("param") or "")
    return "", str(d.get("detail") or "")[:200] if isinstance(d, dict) else "", ""


def parse_sse(lines: Iterable[str]) -> Iterator[dict]:
    """Converte linhas de Server-Sent Events em dicionários JSON (um por evento `data:`)."""
    for line in lines:
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload or payload == "[DONE]":
            continue
        try:
            yield json.loads(payload)
        except json.JSONDecodeError:
            continue


def collect_text(events: Iterable[dict]) -> str:
    """Junta o texto do stream. Levanta erro se falhar ou terminar sem `response.completed`."""
    out: list[str] = []
    done = False
    for ev in events:  # lê até o fim: só assim a conexão pode ser reaproveitada no próximo uso
        t = ev.get("type", "")
        if t == "response.output_text.delta":
            out.append(ev.get("delta", ""))
        elif t == "response.completed":
            done = True
        elif t in ("response.failed", "response.incomplete", "error"):
            resp = ev.get("response") or {}
            err = resp.get("error") or ev.get("error") or ev
            code = str(err.get("code") or "") if isinstance(err, dict) else str(err)
            raise _error(code or (resp.get("incomplete_details") or {}).get("reason", "") or t)
    if done:
        return "".join(out).strip()
    raise LLMError("A resposta do ChatGPT foi interrompida no meio. Tente de novo.")


class Client:
    def __init__(self, model: str = "", effort: str = ""):
        self.model, self.effort = model, effort
        self._auto_model = ""
        self._no_effort: set[str] = set()  # modelos que não aceitam `reasoning.effort`
        self._lock = threading.Lock()
        self._http = httpx.Client(timeout=httpx.Timeout(60, connect=10))  # reaproveita a conexão entre usos

    def _token(self, force: bool = False) -> str:
        try:
            return get_credentials(force_refresh=True).access_token if force else get_credentials().access_token
        except AuthError as e:
            raise LLMError(str(e), "login" if e.needs_login else "") from e

    def list_models(self) -> list[dict]:
        try:
            for attempt in range(2):
                r = self._http.get(f"{API}/models", timeout=20,
                                   headers={"Authorization": f"Bearer {self._token(force=attempt > 0)}"})
                if r.status_code != 401:
                    break
        except httpx.HTTPError as e:
            raise LLMError("Sem conexão com o ChatGPT. Confira a internet.") from e
        if r.status_code != 200:
            code, detail, _ = _parse_error(r)
            raise _error(code, detail, r.status_code)
        return [m for m in r.json().get("models", []) if m.get("visibility") == "list"]

    def _pick_model(self) -> str:
        if self.model:
            return self.model
        with self._lock:
            if not self._auto_model:
                models = self.list_models()
                if not models:
                    raise LLMError("Sua conta não listou nenhum modelo disponível.")
                self._auto_model = models[0]["slug"]
            return self._auto_model

    def reset(self) -> None:
        """Depois de trocar de conta."""
        self._auto_model = ""

    def warm_up(self) -> None:
        """Renova o token, escolhe o modelo e abre a conexão enquanto você ainda está falando."""
        try:
            self._token()
            if self._pick_model() == self.model:
                self._http.get(f"{API}/models", timeout=10, headers={"Authorization": f"Bearer {self._token()}"})
        except (LLMError, httpx.HTTPError):
            pass  # se for um problema real, aparece na hora de usar

    def complete(self, instructions: str, user_text: str) -> str:
        model = self._pick_model()
        token = self._token()
        refreshed = False
        while True:
            body = {
                "model": model, "instructions": instructions,
                "input": [{"role": "user", "content": user_text}],
                "store": False, "stream": True,
            }
            use_effort = bool(self.effort) and model not in self._no_effort
            if use_effort:
                body["reasoning"] = {"effort": self.effort}
            try:
                with self._http.stream("POST", f"{API}/responses", json=body,
                                       headers={"Authorization": f"Bearer {token}"}) as r:
                    if r.status_code == 200:
                        return collect_text(parse_sse(r.iter_lines()))
                    r.read()
            except httpx.TimeoutException as e:
                raise LLMError("O ChatGPT demorou demais para responder. Tente de novo.") from e
            except httpx.HTTPError as e:
                raise LLMError("Sem conexão com o ChatGPT. Confira a internet.") from e
            code, detail, param = _parse_error(r)
            log.warning("IA: HTTP %s código=%s param=%s pedido=%s", r.status_code, code or "-", param or "-",
                        r.headers.get("x-request-id", "-"))
            if r.status_code == 400 and use_effort and "reasoning" in (param + detail).lower():
                self._no_effort.add(model)
                continue
            if r.status_code == 401 and not refreshed:
                refreshed, token = True, self._token(force=True)
                continue
            raise _error(code, detail, r.status_code)
