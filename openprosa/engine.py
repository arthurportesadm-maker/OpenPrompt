"""O motor: atalho -> gravar -> transcrever no PC -> IA do ChatGPT -> resultado. Não conhece a interface.

Um toque começa, outro termina. Avisa a interface por `on_event(tipo, dados)`, chamado de linhas de
execução internas; quem recebe deve repassar para a linha da interface.

Eventos: state(nome), result(Entry, Context, tempos), failed(Entry, mensagem, tipo), notice(texto),
         voice(estado, mensagem), live(texto firme, prévia)
Estados: idle | recording | transcribing | writing
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass, field

from . import audio, output, prompts, win
from .cleanup import local_cleanup
from .config import Settings, data_dir
from .context import Context, is_blocked
from .history import Entry, History
from .llm import Client, LLMError
from .streaming import StreamingSession
from .stt import STTError, Transcriber

MIN_SECONDS = 0.5  # gravações menores são tratadas como toque acidental
log = logging.getLogger(__name__)


@dataclass
class Job:
    mode: str
    ctx: Context
    entry: Entry
    samples: object = None
    stream: StreamingSession | None = None
    plain: bool = False          # sem IA, só limpeza local
    deliver: bool = True         # False = só atualiza o histórico, sem colar
    times: dict = field(default_factory=dict)


class Engine:
    def __init__(self, settings: Settings, on_event):
        self.s = settings
        self._emit = on_event
        self.history = History(data_dir() / "history.bin", settings.save_history)
        self.rec = audio.Recorder(settings.max_record_seconds, settings.microphone, on_limit=self._limit)
        self.llm = Client(settings.llm_model, settings.llm_effort)
        self.stt = self._new_stt()
        self.voice = "loading"        # loading | ready | error
        self.voice_error = ""
        self._mode = ""
        self._ctx = Context()
        self._stream: StreamingSession | None = None
        self._unsent: dict[str, Job] = {}  # falas cujo áudio ainda não virou texto
        self._busy = ""               # etapa do processamento em andamento
        self._cmds: queue.Queue = queue.Queue()
        self._jobs: queue.Queue = queue.Queue()
        threading.Thread(target=self._run_cmds, name="controle", daemon=True).start()
        threading.Thread(target=self._run_jobs, name="processamento", daemon=True).start()

    # ---------------------------------------------------------------- estado
    @property
    def state(self) -> str:
        return "recording" if self._mode else (self._busy or "idle")

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def place(self) -> str:
        return self._ctx.label

    def _changed(self) -> None:
        self._emit("state", self.state)

    # ---------------------------------------------------------------- voz
    def _new_stt(self) -> Transcriber:
        s = self.s
        return Transcriber(s.whisper_model, s.whisper_device, s.whisper_compute_type, s.language, s.vocabulary)

    def load_voice(self) -> None:
        """Abre (e, na primeira vez, baixa) o modelo de voz em segundo plano."""
        stt = self.stt
        self.voice, self.voice_error = "loading", ""
        self._emit("voice", "loading", "")

        def run():
            state, msg = "ready", ""
            try:
                t = time.perf_counter()
                stt.load()
                log.info("modelo de voz %s pronto em %.1fs (%s)", stt.model_name, time.perf_counter() - t,
                         stt.used_device)
            except Exception as e:
                log.exception("modelo de voz")
                state, msg = "error", str(e) if isinstance(e, STTError) else f"O modelo de voz não abriu: {e}"
            if stt is self.stt:  # o usuário pode ter trocado de modelo no meio
                self.voice, self.voice_error = state, msg
                self._emit("voice", state, msg)
        threading.Thread(target=run, name="modelo-de-voz", daemon=True).start()

    def apply_settings(self) -> None:
        """Chamado depois de mudar preferências."""
        s = self.s
        self.rec.device, self.rec.max_seconds = s.microphone, s.max_record_seconds
        self.llm.model, self.llm.effort = s.llm_model, s.llm_effort
        self.stt.language, self.stt.vocabulary = s.language or None, s.vocabulary
        if self.history.persist != s.save_history:
            self.history.set_persist(s.save_history)
        if s.whisper_model != self.stt.model_name:
            self.stt.progress.canceled = True
            self.stt = self._new_stt()
            self.load_voice()

    # ---------------------------------------------------------------- comandos (qualquer linha de execução)
    def toggle(self, mode: str, ctx: Context) -> None:
        """Começa a gravar; se já estiver gravando, termina (qualquer um dos dois atalhos termina)."""
        self._cmds.put(("toggle", mode, ctx))

    def cancel(self) -> None:
        self._cmds.put(("cancel",))

    def _limit(self) -> None:
        self._cmds.put(("limit",))

    def retry(self, entry_id: str, plain: bool = False, ctx: Context | None = None) -> None:
        """Refaz uma fala guardada. Com `ctx`, cola no lugar; sem ele, só atualiza o histórico."""
        e = self.history.get(entry_id)
        job = self._unsent.get(entry_id)
        if job:
            job.plain, job.deliver, job.ctx = plain, ctx is not None, ctx or job.ctx
        elif e and e.raw:
            job = Job(e.mode, ctx or Context(**e.context), e, plain=plain, deliver=ctx is not None)
        else:
            return
        self._jobs.put(job)

    def _run_cmds(self) -> None:
        while True:
            cmd = self._cmds.get()
            try:
                if cmd[0] == "toggle":
                    self._finish() if self._mode else self._begin(cmd[1], cmd[2])
                elif cmd[0] == "cancel":
                    self._discard()
                elif cmd[0] == "limit" and self._mode:
                    self._emit("notice", "A gravação chegou ao tempo máximo e foi encerrada.")
                    self._finish()
            except Exception:
                log.exception("comando %s", cmd[0])
                self._mode = ""
                self._changed()

    def _sound(self, kind: str) -> None:
        if self.s.beep:
            win.beep(kind)

    def _begin(self, mode: str, ctx: Context) -> None:
        if is_blocked(ctx, self.s.blocked_apps):
            self._sound("error")
            self._emit("notice", "O ditado fica desligado nesta janela, por segurança.")
            return
        if self.voice == "error":
            self._sound("error")
            self._emit("notice", self.voice_error)
            return
        try:
            self.rec.start()
        except Exception as e:
            log.warning("microfone: %s", e)
            self._sound("error")
            self._emit("notice", "Não consegui abrir o microfone. Confira se ele está ligado e se o Windows "
                                 "permite o uso em Privacidade > Microfone.")
            return
        self._mode, self._ctx = mode, ctx
        if self.s.stream_transcription:
            live = self.s.live_text
            self._stream = StreamingSession(self.rec.snapshot, self.stt.transcribe,
                                            preview=self.stt.preview if live else None,
                                            on_text=(lambda *t: self._emit("live", *t)) if live else None)
            self._stream.start()
        if not (mode == "dictate" and self.s.dictate_without_ai):
            threading.Thread(target=self.llm.warm_up, daemon=True).start()
        self._sound("start")
        self._changed()

    def _finish(self) -> None:
        mode, ctx, stream = self._mode, self._ctx, self._stream
        self._stream = None
        try:
            samples = self.rec.stop()
        finally:
            self._mode = ""
        self._sound("stop")
        if audio.seconds(samples) < MIN_SECONDS:
            if stream:
                stream.cancel()
            self._emit("notice", "Gravação curta demais. Toque no atalho, fale e toque de novo para terminar.")
            self._changed()
            return
        self._busy = "transcribing"
        entry = Entry(mode, ctx.label, context={"kind": ctx.kind, "app": ctx.app, "target": ctx.target, "own": ctx.own,
                                                  "fmt": ctx.fmt, "agent": ctx.agent})
        self._jobs.put(Job(mode, ctx, entry, samples, stream, plain=mode == "dictate" and self.s.dictate_without_ai))
        self._changed()

    def _discard(self) -> None:
        if not self._mode:
            return
        if self._stream:
            self._stream.cancel()
            self._stream = None
        self.rec.discard()
        self._mode = ""
        self._changed()

    # ---------------------------------------------------------------- processamento
    def _run_jobs(self) -> None:
        while True:
            job = self._jobs.get()
            try:
                self._process(job)
            except LLMError as e:
                self._failed(job, str(e), e.kind)
            except STTError as e:
                self._failed(job, str(e), "voice")
            except Exception as e:  # uma fala com problema nunca derruba o app
                log.exception("processamento")
                self._failed(job, f"Algo deu errado ({type(e).__name__}).", "")
            finally:
                self._busy = "transcribing" if self._jobs.qsize() else ""
                self._changed()

    def _failed(self, job: Job, msg: str, kind: str) -> None:
        job.entry.error = msg
        if not job.entry.raw:
            self._unsent[job.entry.id] = job  # o áudio fica na memória para tentar de novo
            while len(self._unsent) > 3:
                self._unsent.pop(next(iter(self._unsent)))
        self.history.put(job.entry)
        self._sound("error")
        self._emit("failed", job.entry, msg, kind)

    def _instructions(self, job: Job) -> str:
        s = self.s
        if job.mode == "improve":
            return prompts.improve_instructions(job.ctx, s.default_target, s.claude_tier, s.send_window_title,
                                                s.target, s.vocabulary, job.entry.raw)
        return prompts.dictate_instructions(job.ctx, s.send_window_title, s.vocabulary, s.style_notes)

    def _process(self, job: Job) -> None:
        e, t0 = job.entry, time.perf_counter()
        if not e.raw:
            self._busy = "transcribing"
            self._changed()
            stream, job.stream = job.stream, None  # em nova tentativa, transcreve o áudio inteiro
            e.raw = stream.finish(job.samples) if stream else self.stt.transcribe(job.samples)
            job.times["voz"] = time.perf_counter() - t0
            job.times["áudio"] = audio.seconds(job.samples)
            self._unsent.pop(e.id, None)
            job.samples = None
            if not e.raw:
                self._emit("notice", "Não ouvi nenhuma fala. Confira o microfone em Ajustes.")
                return
            if self.s.live_text and stream:
                self._emit("live", e.raw, "")
            self.history.put(e)  # antes da IA: se ela falhar, a fala já está guardada
        if job.plain:
            e.text, e.html = output.finish(local_cleanup(e.raw), job.ctx.fmt)
        else:
            self._busy = "writing"
            self._changed()
            t1 = time.perf_counter()
            text = self.llm.complete(self._instructions(job), prompts.wrap(e.raw))
            job.times["IA"] = time.perf_counter() - t1
            if not text:
                raise LLMError("O ChatGPT devolveu um texto vazio.")
            e.text, e.html = output.finish(text, job.ctx.fmt)
        e.error = ""
        self.history.put(e)
        log.info("pronto: modo=%s destino=%s %s", job.mode, e.context.get("kind", ""),
                 " ".join(f"{k}={v:.1f}s" for k, v in job.times.items()))
        self._emit("result", e, job.ctx, job.deliver)
