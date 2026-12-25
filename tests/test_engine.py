"""Do toque no atalho ao resultado, com microfone, Whisper e ChatGPT falsos."""
import http.server, json, threading, time
import numpy as np, pytest
from openprompt import engine as em, llm, context
from openprompt.auth import AuthError
from openprompt.config import Settings

GMAIL = context.classify("chrome.exe", "Assunto secreto - Gmail - Google Chrome", 7)


class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def _send(self, body, status=200):
        self.send_response(status); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        self._send(json.dumps({"models": [{"slug": "m-oculto", "visibility": "hide"}, {"slug": "m-test", "visibility": "list"}]}).encode())
    def do_POST(self):
        s = self.server
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        s.bodies.append(body); s.peers.add(self.client_address)
        if s.script:
            r = s.script.pop(0)
            if r: return self._send(json.dumps(r[1]).encode(), r[0])
        evs = [{"type": "response.output_text.delta", "delta": "Texto limpo."}, {"type": "response.completed"}]
        self._send("".join(f"data: {json.dumps(e)}\n\n" for e in evs).encode())
    def log_message(self, *a): pass


@pytest.fixture
def rig(monkeypatch):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    srv.bodies, srv.script, srv.peers = [], [], set()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(llm, "API", f"http://127.0.0.1:{srv.server_address[1]}")
    monkeypatch.setattr(llm, "get_credentials", lambda force_refresh=False: type("C", (), {"access_token": "TOK"})())
    evs = []
    e = em.Engine(Settings(beep=False), lambda *a: evs.append(a))
    e.voice = "ready"
    e.stt = type("S", (), {"transcribe": lambda self, a, p="": "é... tipo, texto sujo né",
                           "preview": lambda self, a, p="": "é tipo"})()
    secs = [2]
    class Rec:
        level = 0; elapsed = 0
        def start(self): pass
        def stop(self): return np.zeros(16000 * secs[0], "float32")
        discard = stop
        def snapshot(self): return np.zeros(100, "float32")
    e.rec = Rec()
    def wait(kind, n=1, t=6):
        end = time.time() + t
        while time.time() < end:
            got = [x for x in evs if x[0] == kind]
            if len(got) >= n: return got[n - 1]
            time.sleep(0.01)
        raise AssertionError(f"sem {kind}: {evs}")
    yield type("R", (), dict(e=e, srv=srv, evs=evs, wait=staticmethod(wait), secs=secs))
    srv.shutdown()


def test_two_taps(rig):
    rig.e.toggle("dictate", GMAIL)
    rig.wait("state")
    assert rig.e.state == "recording"
    rig.e.toggle("improve", GMAIL)          # qualquer atalho termina; vale o modo do começo
    _, entry, ctx, deliver = rig.wait("result")
    assert entry.text == "Texto limpo." and entry.mode == "dictate" and deliver and ctx is GMAIL
    b = rig.srv.bodies[0]
    assert b["model"] == "m-test" and b["store"] is False and b["stream"] is True
    assert b["reasoning"] == {"effort": "low"} and "temperature" not in b
    assert "secreto" not in json.dumps(b) and "Gmail" in b["instructions"]

def test_history_survives_restart_and_keeps_no_title(rig, casa):
    rig.e.toggle("dictate", GMAIL); rig.e.toggle("dictate", GMAIL); rig.wait("result")
    from openprompt.history import History
    h = History(casa / "history.bin")
    assert h.items[0].text == "Texto limpo." and h.items[0].raw
    assert "secreto" not in repr(h.items[0])
    h.set_persist(False)
    assert not (casa / "history.bin").exists()

def test_ai_failure_keeps_speech_and_retry_works(rig):
    rig.srv.script = [(429, {"error": {"code": "subscription_sharing_usage_limit_exceeded"}})]
    rig.e.toggle("improve", GMAIL); rig.e.toggle("improve", GMAIL)
    _, entry, msg, kind = rig.wait("failed")
    assert kind == "limit" and rig.e.history.items[0].raw == "é... tipo, texto sujo né"
    rig.e.retry(entry.id, plain=True, ctx=GMAIL)
    assert rig.wait("result")[1].text == "Texto sujo."
    rig.e.retry(entry.id)
    _, e2, _, deliver = rig.wait("result", 2)
    assert e2.text == "Texto limpo." and not deliver and not e2.error

def test_voice_failure_keeps_audio(rig):
    ok = rig.e.stt
    rig.e.stt = type("S", (), {"transcribe": lambda self, a, p="": 1 / 0, "preview": lambda self, a, p="": None})()
    rig.e.toggle("dictate", GMAIL); rig.e.toggle("dictate", GMAIL)
    entry = rig.wait("failed")[1]
    rig.e.stt = ok
    rig.e.retry(entry.id, ctx=GMAIL)
    assert rig.wait("result")[1].text == "Texto limpo."

def test_cancel_short_and_blocked(rig):
    rig.e.toggle("dictate", GMAIL); rig.e.cancel(); time.sleep(0.2)
    assert rig.e.state == "idle" and not rig.srv.bodies
    rig.secs[0] = 0
    rig.e.toggle("dictate", GMAIL); rig.e.toggle("dictate", GMAIL)
    assert "curta" in rig.wait("notice")[1]
    rig.e.toggle("dictate", context.classify("chrome.exe", "Nubank - Google Chrome"))
    assert "segurança" in rig.wait("notice", 2)[1]
    assert rig.e.state == "idle"

def test_mic_error(rig):
    rig.e.rec.start = lambda: 1 / 0
    rig.e.toggle("dictate", GMAIL)
    assert "microfone" in rig.wait("notice")[1] and rig.e.state == "idle"

def test_model_without_effort(rig):
    rig.srv.script = [(400, {"error": {"code": "x", "param": "reasoning.effort", "message": "no"}})]
    c = llm.Client(effort="low")
    assert c.complete("i", "t") == "Texto limpo." and "reasoning" not in rig.srv.bodies[1]
    c.complete("i", "t")
    assert "reasoning" not in rig.srv.bodies[2] and len(rig.srv.peers) == 1   # lembra e reaproveita a conexão

def test_expired_token_is_renewed_once(rig, monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "get_credentials", lambda force_refresh=False: (calls.append(force_refresh), type("C", (), {"access_token": "T"})())[1])
    rig.srv.script = [(401, {"detail": "x"})]
    assert llm.Client("m").complete("i", "t") == "Texto limpo." and calls.count(True) == 1
    rig.srv.script = [(401, {"detail": "x"})] * 2
    with pytest.raises(llm.LLMError) as e:
        llm.Client("m").complete("i", "t")
    assert e.value.kind == "login"

def test_not_logged_in(monkeypatch):
    def no(force_refresh=False): raise AuthError("Conecte", needs_login=True)
    monkeypatch.setattr(llm, "get_credentials", no)
    with pytest.raises(llm.LLMError) as e:
        llm.Client("m").complete("i", "t")
    assert e.value.kind == "login"

def test_list_reaches_gmail_as_a_real_list(rig, monkeypatch):
    monkeypatch.setattr(rig.e.llm, "complete", lambda i, t: "Falta:\n- pão\n- leite\n- ovo")
    rig.e.toggle("dictate", GMAIL); rig.e.toggle("dictate", GMAIL)
    e = rig.wait("result")[1]
    assert "<li>leite</li>" in e.html and e.text.count("\n- ") == 3
    assert em.History(em.data_dir() / "history.bin").items[0].html == e.html

def test_speech_is_marked_as_data(rig):
    rig.e.toggle("improve", GMAIL); rig.e.toggle("improve", GMAIL); rig.wait("result")
    assert rig.srv.bodies[0]["input"][0]["content"].startswith("<transcript>\n")

def test_live_text_reaches_the_screen_unless_turned_off(rig):
    voz = np.random.default_rng(0).standard_normal(32000).astype("float32") * 0.1
    rig.e.rec.snapshot = lambda: voz
    rig.e.toggle("dictate", GMAIL)
    assert rig.wait("live")[1:] == ("", "é tipo")
    rig.e.toggle("dictate", GMAIL); rig.wait("result")
    assert [x for x in rig.evs if x[0] == "live"][-1][1:] == ("é... tipo, texto sujo né", "")
    rig.evs.clear(); rig.e.s.live_text = False
    rig.e.toggle("dictate", GMAIL); time.sleep(0.5); rig.e.toggle("dictate", GMAIL); rig.wait("result")
    assert not [x for x in rig.evs if x[0] == "live"]
