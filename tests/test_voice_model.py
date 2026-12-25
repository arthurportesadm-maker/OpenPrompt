"""Download do modelo de voz contra um servidor que cai, trava e recusa."""
import hashlib, http.server, json, threading, time
import pytest
from openprompt import stt, voice_model as vm

BIN = bytes(range(256)) * 8000  # cerca de 2 MB
FILES = {"config.json": b"{}", "model.bin": BIN, "tokenizer.json": b"{}"}


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        s = self.server
        if "/api/" in self.path:
            sha = s.sha or hashlib.sha256(BIN).hexdigest()
            body = json.dumps([{"path": k, "size": len(v)} | ({"lfs": {"oid": sha}} if k == "model.bin" else {})
                               for k, v in FILES.items()] + [{"path": "README.md", "size": 9}]).encode()
            start = 0
        else:
            body = FILES[self.path.rsplit("/", 1)[1]]
            start = int((self.headers["Range"] or "bytes=0-")[6:].rstrip("-"))
            s.starts.append(start)
        plan = s.plan.pop(0) if s.plan and len(body) > 1000 else ""
        self.send_response(plan if isinstance(plan, int) else 206 if start else 200)
        self.send_header("Content-Length", str(len(body) - start)); self.end_headers()
        if isinstance(plan, int): return
        if plan: self.wfile.write(body[start:start + 700_000]); self.wfile.flush()
        if plan == "cai": return
        if plan == "trava": s.gate.wait(5); return
        self.wfile.write(body[start:])
    def log_message(self, *a): pass


@pytest.fixture
def srv(monkeypatch):
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    s.plan, s.starts, s.sha, s.gate = [], [], "", threading.Event()
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setattr(vm, "HOST", f"http://127.0.0.1:{s.server_address[1]}")
    monkeypatch.setattr(vm, "READ_TIMEOUT", 0.5)
    real, sleep = vm.find, time.sleep
    monkeypatch.setattr(vm, "find", lambda m: str(vm.models_dir() / m) if (vm.models_dir() / m / "model.bin").exists() else None)
    monkeypatch.setattr(vm.time, "sleep", lambda t: sleep(min(t, 0.05)))
    yield s
    s.gate.set(); s.shutdown()

def test_resumes_after_drop_and_stall(srv):
    srv.plan = ["cai", "trava"]
    p = vm.Progress()
    path = vm.download("small", p)
    assert open(path + "/model.bin", "rb").read() == BIN
    assert srv.starts.count(700_000) == 1 and srv.starts.count(1_400_000) == 1  # continuou, não recomeçou
    assert p.done == p.total == sum(map(len, FILES.values()))

def test_gives_up_with_a_message_and_continues_later(srv, monkeypatch):
    monkeypatch.setattr(vm, "GIVE_UP", 0.2)
    srv.plan = ["trava"]
    with pytest.raises(vm.DownloadError, match="Tentar de novo"):
        vm.download("small", vm.Progress())
    vm.download("small", vm.Progress())
    assert 700_000 in srv.starts

def test_refusal_and_damage(srv):
    srv.plan = [403]
    with pytest.raises(vm.DownloadError, match="403"):
        vm.download("small", vm.Progress())
    srv.sha = "0" * 64
    with pytest.raises(vm.DownloadError, match="defeito"):
        vm.download("small", vm.Progress())
    srv.sha = ""
    vm.download("small", vm.Progress())  # o arquivo ruim não atrapalha a próxima tentativa

def test_messages(monkeypatch):
    p = vm.Progress(stage="downloading", done=120_000_000, total=486_000_000, rate=4_200_000)
    p.since -= 30
    assert p.describe() == ("Baixando o modelo de voz, só desta vez: 120 de 486 MB (24%), 4,2 MB/s, faltam cerca de 87 s.",
                            "Baixando a voz: 24%")
    p.last -= 15
    assert "parou em 120 de 486 MB, há 15 s" in p.describe()[0] and "parado há 15 s" in p.describe()[1]
    p.enter("opening"); p.since -= 70
    assert "70 s. Está demorando" in p.describe()[0]

def test_interrupted_old_download_is_not_taken_as_ready(tmp_path, monkeypatch):
    import faster_whisper
    (tmp_path / "config.json").write_text("{}")
    monkeypatch.setattr(faster_whisper, "download_model", lambda *a, **k: str(tmp_path))
    assert vm.find("small") is None
    (tmp_path / "model.bin").write_text("x")
    assert vm.find("small") == str(tmp_path)

def test_speech_waiting_for_voice_fails_with_it(monkeypatch):
    t, calls = stt.Transcriber(), []
    monkeypatch.setattr(stt, "find", lambda m: None)
    def fail(m, p):
        calls.append(1); time.sleep(0.3); raise vm.DownloadError("parou")
    monkeypatch.setattr(stt, "download", fail)
    errs = []
    def go():
        try: t.load()
        except stt.STTError as e: errs.append(str(e))
    ts = [threading.Thread(target=go) for _ in range(2)]
    [x.start() for x in ts]; [x.join() for x in ts]
    assert errs == ["parou", "parou"] and len(calls) == 1

def test_gpu_is_not_tried_again_after_failing(monkeypatch):
    """Trocar de modelo com o app aberto: a segunda tentativa na placa travaria para sempre."""
    monkeypatch.setattr(stt, "_gpu_failed", False)
    monkeypatch.setattr(stt, "find", lambda m: m)
    tried = []
    def build(self, device, compute, path):
        tried.append((path, device, compute))
        if device != "cpu": raise RuntimeError("Library cublas64_12.dll is not found or cannot be loaded")
        return object()
    monkeypatch.setattr(stt.Transcriber, "_build", build)
    for m in ("small", "medium", "small"):
        t = stt.Transcriber(m); t.load(); assert t.loaded
    assert tried == [("small", "auto", "auto"), ("small", "cpu", "int8"), ("medium", "cpu", "int8"), ("small", "cpu", "int8")]
