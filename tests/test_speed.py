import numpy as np
import pytest
from openprompt import audio, streaming, cleanup
from openprompt.audio import SAMPLE_RATE as SR

def speech(sec, amp=0.1):
    return (np.random.default_rng(0).standard_normal(int(sec * SR)) * amp).astype("float32")
def silence(sec):
    return np.zeros(int(sec * SR), dtype="float32") + 1e-4

def test_no_cut_when_short():
    assert streaming.find_cut(speech(3), 0) is None

def test_cut_at_pause():
    a = np.concatenate([speech(6), silence(0.6), speech(2)])
    cut = streaming.find_cut(a, 0)
    assert cut is not None and 6.0 * SR <= cut <= 6.7 * SR

def test_no_cut_without_pause_until_max():
    assert streaming.find_cut(speech(12), 0) is None
    assert streaming.find_cut(speech(21), 0) == int(21 * SR)

def test_session_joins_chunks():
    full = np.concatenate([speech(6), silence(0.6), speech(2)])
    calls = []
    def tr(chunk, prev):
        calls.append((len(chunk), prev)); return f"parte{len(calls)}"
    s = streaming.StreamingSession(lambda: full, tr, poll=0.05)
    s.start()
    import time; time.sleep(0.3)
    assert s.finish(full) == "parte1 parte2"
    assert calls[1][1] == "parte1"          # contexto do pedaço anterior é passado adiante

def test_cleanup():
    assert cleanup.local_cleanup("é... tipo, oi pessoal vírgula tudo bem né") == "Oi pessoal, tudo bem."
    assert cleanup.local_cleanup("primeira linha nova linha segunda") == "Primeira linha\nSegunda."

@pytest.mark.parametrize("raw,clean", [
    ("isso é um contrato importante", "Isso é um contrato importante."),
    ("um tipo de contrato que é bom", "Um tipo de contrato que é bom."),
    ("eu acho, tipo, que dá certo, né?", "Eu acho, que dá certo?"),
    ("hum, vamos lá", "Vamos lá."),
])
def test_cleanup_keeps_real_words(raw, clean):
    assert cleanup.local_cleanup(raw) == clean

def test_stream_failure_loses_nothing():
    full = np.concatenate([speech(6), silence(0.6), speech(2)])
    got = []
    def tr(chunk, prev):
        got.append(len(chunk))
        if len(got) == 1:
            raise RuntimeError("falhou")
        return "tudo"
    s = streaming.StreamingSession(lambda: full, tr, poll=0.02)
    s.start()
    import time; time.sleep(0.15)
    assert s.finish(full) == "tudo" and got[-1] == len(full)

def test_recorder_limit_and_resample():
    hits = []
    r = audio.Recorder(1, on_limit=lambda: hits.append(1))
    for _ in range(30):
        r._callback(np.full((1000, 1), 0.1, "float32"), 1000, None, None)
    assert hits == [1] and 1.0 <= r.elapsed < 1.1
    assert len(audio.resample(np.zeros(48000, "float32"), 48000)) == 16000
    assert len(audio.resample(np.zeros(44100, "float32"), 44100)) == 16000

def _live(full, tr, preview, wait=0.4):
    import time
    seen = []
    s = streaming.StreamingSession(lambda: full, tr, poll=0.02, preview=preview, on_text=lambda *t: seen.append(t))
    s.start(); time.sleep(wait)
    return s, seen

def test_live_text_is_firm_then_tentative_and_never_final():
    full = np.concatenate([speech(6), silence(0.6), speech(2)])
    s, seen = _live(full, lambda a, p: "firme", lambda a, p: f"prévia de {len(a) // SR}s depois de {p}")
    assert seen[0] == ("firme", "") and seen[1] == ("firme", "prévia de 2s depois de firme")
    assert len(seen) == 2                       # sem fala nova, não gasta processador
    assert s.finish(full) == "firme firme"      # a prévia não entra no resultado
    assert len(seen) == 2                       # depois do fim, nada mais aparece

def test_preview_waits_for_voice():
    for audio_ in (speech(0.5), silence(3)):
        s, seen = _live(audio_, lambda a, p: "x", lambda a, p: "inventado", 0.15)
        s.cancel(); assert seen == []

def test_preview_failure_or_slowness_keeps_the_result(monkeypatch):
    calls = []
    def broken(a, p): calls.append(1); raise RuntimeError("quebrou")
    s, seen = _live(speech(3), lambda a, p: "tudo", broken, 0.2)
    assert s.finish(speech(3)) == "tudo" and len(calls) == 1 and seen == []
    monkeypatch.setattr(streaming, "SLOW_PREVIEW_S", -1)
    grow = [2]
    def mic(): grow[0] += 0.5; return speech(min(grow[0], 4.9))
    n = []
    s = streaming.StreamingSession(mic, lambda a, p: "tudo", poll=0.01, preview=lambda a, p: n.append(1) or "oi")
    s.start(); import time; time.sleep(0.3)
    assert len(n) == 2 and s.finish(speech(4)) == "tudo"

def test_preview_never_queues_behind_a_real_transcription():
    from openprompt.stt import Transcriber
    t = Transcriber()
    assert t.preview(speech(2)) is None         # modelo ainda abrindo
    t._model = object()
    with t._using:
        assert t.preview(speech(2)) is None
