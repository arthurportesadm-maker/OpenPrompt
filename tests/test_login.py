"""Login completo contra um ChatGPT falso: navegador, volta, troca do código, validação do token."""
import base64, hashlib, http.server, json, socket, sys, threading, time, urllib.parse, urllib.request
import httpx, jwt, pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from openprompt import auth
from openprompt.storage import load_json

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class FakeOpenAI(http.server.BaseHTTPRequestHandler):
    def _json(self, obj, status=200):
        b = json.dumps(obj).encode()
        self.send_response(status); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        base = self.server.base
        if self.path == "/jwks":
            k = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key())) | {"kid": "k1", "use": "sig", "alg": "RS256"}
            return self._json({"keys": [k]})
        self._json({"issuer": base, "jwks_uri": base + "/jwks", "revocation_endpoint": base + "/revoke"})
    def do_POST(self):
        q = dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode()))
        s = self.server
        s.posts.append((self.path, q))
        if self.path == "/revoke":
            return self._json({})
        if q["grant_type"] == "refresh_token":
            return self._json(*s.refresh)
        ch = base64.urlsafe_b64encode(hashlib.sha256(q["code_verifier"].encode()).digest()).rstrip(b"=").decode()
        assert ch == s.auth["code_challenge"] and q["redirect_uri"] == s.auth["redirect_uri"]
        now = int(time.time())
        idt = jwt.encode({"iss": s.base, "aud": q["client_id"], "sub": s.sub, "email": "a@b.c", "nonce": s.auth["nonce"],
                          "iat": now + 60, "exp": now + 3600}, KEY, algorithm="RS256", headers={"kid": "k1"})  # relógio torto
        self._json({"access_token": "AT", "refresh_token": "RT", "id_token": idt, "expires_in": 3600, "scope": s.scope})
    def log_message(self, *a): pass


@pytest.fixture
def openai(monkeypatch):
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeOpenAI)
    s.base = f"http://127.0.0.1:{s.server_address[1]}"
    s.sub, s.posts, s.scope, s.answer = "u1", [], auth.SCOPES, {}
    s.refresh = ({"access_token": "AT2", "refresh_token": "RT2", "expires_in": 3600}, 200)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setattr(auth, "TOKEN_URL", s.base + "/token")
    monkeypatch.setattr(auth, "DISCOVERY_URL", s.base + "/conf")
    def browser(url):
        s.auth = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
        def go():
            u = urllib.parse.urlparse(s.auth["redirect_uri"])
            idle = socket.create_connection((u.hostname, u.port))   # conexão vazia, como o Chrome faz
            for q in ({"code": "MAU", "state": "errado"}, s.answer or
                      {"code": "C", "state": s.auth["state"]} | ({"client_id": "oaiapp_1"} if "agent_name_hint" in s.auth else {})):
                try: urllib.request.urlopen(s.auth["redirect_uri"] + "?" + urllib.parse.urlencode(q | ({"state": s.auth["state"]} if q is s.answer else {}))).read()
                except urllib.error.HTTPError as e: assert e.code == 404
            idle.close()
        threading.Thread(target=go, daemon=True).start()
        return True
    monkeypatch.setattr(auth.webbrowser, "open", browser)
    yield s
    s.shutdown()


def test_login_refresh_logout(openai):
    c = auth.login(wait=8)
    assert c.access_token == "AT" and auth.account_email() == "a@b.c"
    assert openai.auth["client_id"] == "dynamic_agent_client" and openai.posts[0][1]["client_id"] == "oaiapp_1"
    assert auth.get_credentials().access_token == "AT"
    assert auth.get_credentials(force_refresh=True).access_token == "AT2"
    assert auth.logout() is True and auth.account_email() is None and auth.has_registration()
    auth.login(wait=8)  # volta com o mesmo registro
    assert openai.auth["client_id"] == "oaiapp_1" and "agent_name_hint" not in openai.auth

def test_login_when_port_is_taken(openai):
    with socket.socket() as s:
        if sys.platform != "win32": s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", auth.DEFAULT_PORT)); s.listen()
        assert auth.login(wait=8).access_token == "AT"
    assert ":1455/" not in openai.auth["redirect_uri"]

def test_declined_plan_keeps_registration(openai):
    openai.scope = "openid email"
    with pytest.raises(auth.AuthError, match="não autorizou o uso do plano"):
        auth.login(wait=8)
    assert auth.account_email() is None and auth.has_registration()
    openai.scope = auth.SCOPES
    auth.login(wait=8)
    assert openai.auth["prompt"] == "consent" and openai.auth["client_id"] == "oaiapp_1"

def test_access_denied(openai):
    openai.answer = {"error": "access_denied"}
    with pytest.raises(auth.AuthError, match="não autorizou"):
        auth.login(wait=8)

def test_other_account_is_refused(openai):
    auth.login(wait=8)
    openai.sub = "u2"
    with pytest.raises(auth.AuthError, match="outra conta"):
        auth.login(wait=8)
    assert auth.login(new_account=True, wait=8).data["subject"] == "u2"

def test_refresh_errors(openai):
    auth.login(wait=8)
    openai.refresh = ({"error": "server_error"}, 503)
    with pytest.raises(auth.AuthError) as e:
        auth.get_credentials(force_refresh=True)
    assert not e.value.needs_login and auth.account_email()          # falha passageira não desconecta
    openai.refresh = ({"error": "invalid_grant"}, 400)
    with pytest.raises(auth.AuthError) as e:
        auth.get_credentials(force_refresh=True)
    assert e.value.needs_login and auth.account_email() is None

def test_cancel(monkeypatch):
    monkeypatch.setattr(auth.webbrowser, "open", lambda u: True)
    ev = threading.Event(); ev.set()
    with pytest.raises(auth.AuthError, match="cancelado"):
        auth.login(ev)
