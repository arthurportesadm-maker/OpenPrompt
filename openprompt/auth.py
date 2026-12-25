"""Login com o ChatGPT ("Sign in with ChatGPT") para usar o plano Plus nas requisições de texto.

Segue a documentação da OpenAI para apps abertos/locais:
https://developers.openai.com/siwc/token-sharing-open-source/sign-in
https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions

Resumo do fluxo: OAuth com PKCE, navegador do sistema, retorno em http://127.0.0.1:<porta>/auth/callback,
registro dinâmico na primeira vez (client_id=dynamic_agent_client) e depois reuso do client_id emitido.
Não existe chave de API nem segredo de cliente.
"""
from __future__ import annotations

import base64
import hashlib
import http.server
import logging
import secrets
import socket
import sys
import threading
import time
import urllib.parse
import uuid
import webbrowser
from dataclasses import dataclass

import httpx

from .config import APP_NAME, data_dir
from .storage import load_json, save_json

ISSUER = "https://auth.openai.com"
AUTHORIZE_URL = f"{ISSUER}/api/accounts/authorize"
TOKEN_URL = f"{ISSUER}/api/accounts/oauth/token"
DISCOVERY_URL = f"{ISSUER}/.well-known/openid-configuration"
RESOURCE = "https://api.openai.com/v1"
SCOPES = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
DEFAULT_PORT = 1455  # a documentação usa 1455 no registro inicial
REFRESH_MARGIN = 120  # renova 2 min antes de expirar
USAGE_URL = "https://chatgpt.com/settings/usage"
# Erros de renovação em que o token não serve mais (doc: errors-and-recovery#refresh-errors).
DEAD_REFRESH = {"invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired",
                "refresh_token_invalidated", "refresh_token_reused"}

log = logging.getLogger(__name__)


class AuthError(RuntimeError):
    """`needs_login`: só entrar de novo resolve. Sem isso, é falha passageira (rede, servidor)."""

    def __init__(self, msg: str, needs_login: bool = False):
        super().__init__(msg)
        self.needs_login = needs_login


def _b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def make_pkce() -> tuple[str, str]:
    verifier = _b64url(secrets.token_bytes(48))
    return verifier, _b64url(hashlib.sha256(verifier.encode()).digest())


def build_authorize_url(*, client_id: str, redirect_uri: str, state: str, nonce: str,
                        challenge: str, host_id: str, first_time: bool,
                        id_token_hint: str = "", login_hint: str = "", force_consent: bool = False) -> str:
    q = {
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "scope": SCOPES,
        "resource": RESOURCE,
        "state": state,
        "nonce": nonce,
        "code_challenge_method": "S256",
        "code_challenge": challenge,
        "ext_agent_host_id": host_id,
    }
    if first_time:
        q["agent_name_hint"] = APP_NAME  # só no registro inicial
    else:
        if id_token_hint:
            q["id_token_hint"] = id_token_hint
        if login_hint:
            q["login_hint"] = login_hint
    if force_consent:  # só depois de uma recusa anterior do uso do plano
        q["prompt"] = "consent"
    return AUTHORIZE_URL + "?" + urllib.parse.urlencode(q, quote_via=urllib.parse.quote)


def _creds_path():
    return data_dir() / "chatgpt-credentials.bin"


def _host_id() -> str:
    """Identificador estável e opaco deste computador (urn:uuid:...). Criado uma vez."""
    p = data_dir() / "host-id.txt"
    if p.exists():
        return p.read_text().strip()
    hid = f"urn:uuid:{uuid.uuid4()}"
    p.write_text(hid)
    return hid


class _Server(http.server.ThreadingHTTPServer):
    """Recebe a volta do navegador.

    Uma linha de execução por conexão: o Chrome abre conexões extras vazias, que travariam um servidor simples.
    """
    daemon_threads = True
    # No Windows, "reutilizar endereço" deixaria dois programas na mesma porta, e a volta do login se perderia.
    allow_reuse_address = sys.platform != "win32"

    def server_bind(self):
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def __init__(self, port: int, state: str):
        self.expected_state = state
        self.result: dict = {}
        self.done = threading.Event()
        super().__init__(("127.0.0.1", port), _Callback)


_PAGE = """<!doctype html><meta charset="utf-8"><title>OpenPrompt</title>
<body style="font:16px system-ui;display:grid;place-items:center;height:90vh;margin:0">
<div style="text-align:center"><h2>{title}</h2><p>{text}</p></div>"""


class _Callback(http.server.BaseHTTPRequestHandler):
    timeout = 10

    def do_GET(self):  # noqa: N802
        u = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        srv: _Server = self.server  # type: ignore[assignment]
        if u.path != "/auth/callback" or not secrets.compare_digest(
                q.get("state", "").encode(), srv.expected_state.encode()):
            # favicon, sondagens ou uma volta que não é desta tentativa: ignora e continua esperando
            self.send_error(404)
            return
        ok = "code" in q
        body = _PAGE.format(title="Login recebido" if ok else "Login não concluído",
                            text="Pode fechar esta aba e voltar ao OpenPrompt.").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        srv.result = q
        srv.done.set()

    def log_message(self, *a):  # não registra a URL (tem código/estado)
        pass


def _listen(state: str) -> _Server:
    try:
        return _Server(DEFAULT_PORT, state)
    except OSError:  # ocupada (o Codex, por exemplo, usa a mesma): a OpenAI aceita variar só a porta
        log.info("porta %s ocupada; usando outra", DEFAULT_PORT)
        return _Server(0, state)


def _validate_id_token(id_token: str, client_id: str, nonce: str) -> dict:
    """Valida assinatura (JWKS da OpenAI), emissor, audiência, expiração e nonce."""
    import jwt  # PyJWT

    with httpx.Client(timeout=15) as c:
        disc = c.get(DISCOVERY_URL).raise_for_status().json()
    jwks_client = jwt.PyJWKClient(disc["jwks_uri"])
    key = jwks_client.get_signing_key_from_jwt(id_token).key
    claims = jwt.decode(id_token, key, algorithms=["RS256", "ES256"], audience=client_id,
                        issuer=disc.get("issuer", ISSUER), leeway=120)  # tolera relógio do PC um pouco errado
    if claims.get("nonce") != nonce:
        raise AuthError("nonce do ID token não confere")
    return claims


@dataclass
class Credentials:
    data: dict

    @property
    def access_token(self) -> str:
        return self.data["access_token"]

    @property
    def expires_at(self) -> float:
        return self.data["saved_at"] + self.data.get("expires_in", 3600)


def _load() -> dict:
    try:
        return load_json(_creds_path()) or {}
    except (OSError, ValueError) as e:
        log.warning("credenciais ilegíveis: %s", type(e).__name__)
        return {}


def _oauth_error(r: httpx.Response) -> tuple[str, str]:
    """(código, descrição) de uma resposta de erro, sem supor o formato."""
    try:
        d = r.json()
    except ValueError:
        return "", r.text[:200]
    err = d.get("error") if isinstance(d, dict) else None
    if isinstance(err, dict):
        return str(err.get("code") or err.get("type") or ""), str(err.get("message") or "")
    detail = d.get("error_description") or d.get("detail") or "" if isinstance(d, dict) else ""
    return str(err or ""), str(detail)[:200]


def login(cancel: threading.Event | None = None, new_account: bool = False, wait: float = 300) -> Credentials:
    """Abre o navegador, deixa você entrar no ChatGPT e autorizar o uso do plano."""
    existing = {} if new_account else _load()
    first_time = not existing.get("client_id")
    client_id = "dynamic_agent_client" if first_time else existing["client_id"]
    host_id = _host_id()

    verifier, challenge = make_pkce()
    state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    srv = _listen(state)
    redirect = f"http://127.0.0.1:{srv.server_address[1]}/auth/callback"
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True).start()
    log.info("login: início (registro novo=%s, porta=%s)", first_time, srv.server_address[1])
    try:
        url = build_authorize_url(
            client_id=client_id, redirect_uri=redirect, state=state, nonce=nonce, challenge=challenge,
            host_id=host_id, first_time=first_time, id_token_hint=existing.get("id_token", ""),
            login_hint=existing.get("email", ""), force_consent=bool(existing.get("plan_declined")))
        if not webbrowser.open(url):
            raise AuthError("Não consegui abrir o navegador.")
        deadline = time.monotonic() + wait
        while not srv.done.wait(0.2):
            if cancel is not None and cancel.is_set():
                raise AuthError("Login cancelado.")
            if time.monotonic() > deadline:
                raise AuthError("O navegador não voltou para o app em 5 minutos. Tente entrar de novo.")
        res = srv.result
    finally:
        srv.shutdown()
        srv.server_close()

    if "error" in res:
        log.warning("login: recusado (%s: %s)", res["error"], res.get("error_description", "")[:200])
        if res["error"] == "access_denied":
            raise AuthError("Você não autorizou o acesso. Entre de novo e aceite o uso do plano do ChatGPT.")
        raise AuthError(f"O ChatGPT recusou o login ({res['error']}). {res.get('error_description', '')[:200]}".strip())
    issued = res.get("client_id") or (None if first_time else client_id)
    if not issued or issued == "dynamic_agent_client" or not res.get("code"):
        raise AuthError("O ChatGPT não concluiu o registro do app. Tente entrar de novo.")
    if not first_time and issued != client_id:
        raise AuthError("O ChatGPT devolveu outro registro. Use \"Entrar com outra conta\".")

    try:
        with httpx.Client(timeout=30) as c:
            r = c.post(TOKEN_URL, data={
                "grant_type": "authorization_code", "client_id": issued, "code": res["code"],
                "code_verifier": verifier, "redirect_uri": redirect, "resource": RESOURCE,
            })
        if r.status_code != 200:
            code, detail = _oauth_error(r)
            log.warning("login: troca do código falhou (HTTP %s, %s, pedido %s)", r.status_code, code,
                        r.headers.get("x-request-id", "-"))
            raise AuthError(f"O ChatGPT não liberou o acesso (erro {r.status_code} {code}). {detail}".strip())
        tok = r.json()
        claims = _validate_id_token(tok["id_token"], issued, nonce)
    except httpx.HTTPError as e:
        raise AuthError("A conexão com o ChatGPT falhou no fim do login. Confira a internet e tente de novo.") from e
    except AuthError:
        raise
    except Exception as e:  # PyJWT, campo ausente...
        log.exception("login: resposta inválida")
        raise AuthError(f"Não consegui validar a resposta do ChatGPT ({type(e).__name__}).") from e
    if existing.get("subject") and existing["subject"] != claims["sub"]:
        raise AuthError("Você entrou com outra conta. Para trocar de conta, use \"Entrar com outra conta\".")

    scopes = (tok.get("scope") or res.get("scope") or "").split()
    cred = {
        "email": claims.get("email", ""), "issuer": ISSUER, "subject": claims["sub"],
        "client_id": issued, "ext_agent_host_id": host_id, "id_token": tok["id_token"],
    }
    if PLAN_SCOPE not in scopes:
        # Guarda o registro: sem isso, cada tentativa criaria um app novo na conta.
        save_json(_creds_path(), cred | {"plan_declined": True})
        log.warning("login: sem permissão de uso do plano (escopos: %s)", " ".join(scopes))
        raise AuthError("Você entrou, mas não autorizou o uso do plano do ChatGPT. Entre de novo e aceite.")
    cred |= {
        "access_token": tok["access_token"], "refresh_token": tok.get("refresh_token", ""),
        "token_type": tok.get("token_type", "Bearer"), "expires_in": tok.get("expires_in") or 3600,
        "scopes": scopes, "saved_at": time.time(),
    }
    save_json(_creds_path(), cred)
    log.info("login: concluído")
    return Credentials(cred)


def account_email() -> str | None:
    """E-mail da conta conectada, ou None se não há sessão."""
    c = _load()
    return (c.get("email") or "conta conectada") if c.get("access_token") else None


_refresh_lock = threading.Lock()


def _clear_tokens(cred: dict) -> None:
    """Apaga os tokens, mas mantém o registro do app para o próximo login."""
    save_json(_creds_path(), {k: cred[k] for k in ("client_id", "ext_agent_host_id", "email", "subject") if k in cred})


def get_credentials(force_refresh: bool = False) -> Credentials:
    """Devolve credenciais válidas, renovando o token quando está perto de vencer."""
    with _refresh_lock:  # evita duas renovações simultâneas (o refresh token gira)
        cred = _load()
        if not cred.get("access_token"):
            raise AuthError("Conecte sua conta do ChatGPT para usar a IA.", needs_login=True)
        c = Credentials(cred)
        if not force_refresh and time.time() < c.expires_at - REFRESH_MARGIN:
            return c
        if not cred.get("refresh_token"):
            raise AuthError("Sua sessão do ChatGPT expirou. Entre de novo.", needs_login=True)
        try:
            with httpx.Client(timeout=20) as h:
                r = h.post(TOKEN_URL, data={
                    "grant_type": "refresh_token", "client_id": cred["client_id"],
                    "refresh_token": cred["refresh_token"], "resource": RESOURCE,
                })
        except httpx.HTTPError as e:
            raise AuthError("Sem conexão com o ChatGPT. Confira a internet.") from e
        if r.status_code != 200:
            code, _ = _oauth_error(r)
            log.warning("renovação da sessão falhou (HTTP %s, %s)", r.status_code, code)
            if code in DEAD_REFRESH:
                _clear_tokens(cred)
                raise AuthError("Sua sessão do ChatGPT terminou. Entre de novo.", needs_login=True)
            raise AuthError(f"O ChatGPT não renovou a sessão agora (erro {r.status_code}). Tente em instantes.")
        tok = r.json()
        # Troca token de acesso, validade, escopos e refresh token juntos (o refresh token gira).
        cred.update({
            "access_token": tok["access_token"],
            "refresh_token": tok.get("refresh_token", cred["refresh_token"]),
            "expires_in": tok.get("expires_in") or 3600,
            "scopes": (tok.get("scope", "").split() or cred.get("scopes", [])),
            "saved_at": time.time(),
        })
        if tok.get("id_token"):
            cred["id_token"] = tok["id_token"]
        save_json(_creds_path(), cred)
        return Credentials(cred)


def logout() -> bool:
    """Revoga a sessão no servidor e apaga os tokens locais. False = revogação não confirmada."""
    with _refresh_lock:
        cred = _load()
        if not cred:
            return True
        confirmed = not cred.get("refresh_token")
        for attempt in range(2):
            if confirmed:
                break
            try:
                with httpx.Client(timeout=10) as c:
                    ep = c.get(DISCOVERY_URL).raise_for_status().json()["revocation_endpoint"]
                    r = c.post(ep, data={"token": cred["refresh_token"], "token_type_hint": "refresh_token",
                                         "client_id": cred["client_id"]})
                    confirmed = r.status_code == 200
            except (httpx.HTTPError, KeyError, ValueError):
                pass
            if not confirmed and attempt == 0:
                time.sleep(1)
        _clear_tokens(cred)
        return confirmed


def has_registration() -> bool:
    return bool(_load().get("client_id"))
