"""Hands-free voice: the microphone stays open, a voice-activity detector cuts
speech into utterances, and your model's provider turns them into text.

While you speak, a partial transcript is requested about once a second so the
words appear live in the top pill; when you pause, the final transcript is
requested. Windows speech (offline) is used for providers without a voice
model (Anthropic, local servers) and streams its guesses as you talk.

Callbacks run on background threads; the app posts them to the UI thread.
"""

from __future__ import annotations

import base64
import collections
import io
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import wave
from array import array
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlparse

from . import net
from .config import Settings, get_key, vendor_of

RATE = 16_000
FRAME_MS = 30
FRAME_BYTES = RATE * 2 * FRAME_MS // 1000  # 960 bytes of 16-bit mono
CREATE_NO_WINDOW = 0x08000000


class VoiceError(RuntimeError):
    pass


def wav_bytes(pcm: bytes, rate: int = RATE) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def rms(frame: bytes) -> float:
    a = array("h")
    a.frombytes(frame[: len(frame) // 2 * 2])
    if not a:
        return 0.0
    if sys.byteorder == "big":
        a.byteswap()
    return (sum(x * x for x in a) / len(a)) ** 0.5


# ---------------------------------------------------------------------------------------
class Segmenter:
    """Cuts a stream of 30 ms frames into utterances.

    A frame is speech when its energy is well above the adaptive noise floor (and,
    when webrtcvad is installed, it also says speech). An utterance starts after 4
    of the last 6 frames are speech, keeps 300 ms of audio from before the start,
    and ends after 700 ms without speech or at 25 s."""

    def __init__(self, end_ms: int = 850, max_s: float = 25.0, use_webrtc: bool = True) -> None:
        self.end_frames = end_ms // FRAME_MS
        self.max_frames = int(max_s * 1000 / FRAME_MS)
        self.floor = 300.0
        self.pre: collections.deque[bytes] = collections.deque(maxlen=10)
        self.recent: collections.deque[bool] = collections.deque(maxlen=6)
        self.active = False
        self.buf: list[bytes] = []
        self.silent = 0
        self.level = 0.0
        self.vad = None
        if use_webrtc:
            try:
                import webrtcvad

                self.vad = webrtcvad.Vad(2)
            except Exception:
                self.vad = None

    def _is_speech(self, frame: bytes, energy: float) -> bool:
        loud = energy > max(self.floor * 2.8, 420)
        if not loud:
            return False
        if self.vad is not None and len(frame) == FRAME_BYTES:
            try:
                return self.vad.is_speech(frame, RATE)
            except Exception:
                return True
        return True

    def feed(self, frame: bytes) -> str | None:
        """Returns "start", "end" or None. After "end", take the audio with pop()."""
        e = rms(frame)
        self.level = min(1.0, e / 6000)
        speech = self._is_speech(frame, e)
        if not self.active:
            self.floor = 0.97 * self.floor + 0.03 * min(e, self.floor * 3) if not speech else self.floor
            self.floor = max(80.0, min(self.floor, 3000.0))
            self.pre.append(frame)
            self.recent.append(speech)
            if sum(self.recent) >= 4:
                self.active = True
                self.buf = list(self.pre)
                self.silent = 0
                self.recent.clear()
                return "start"
            return None
        self.buf.append(frame)
        self.silent = 0 if speech else self.silent + 1
        if self.silent >= self.end_frames or len(self.buf) >= self.max_frames:
            self.active = False
            self.pre.clear()
            return "end"
        return None

    def audio(self) -> bytes:
        return b"".join(self.buf)

    def pop(self) -> bytes:
        pcm = b"".join(self.buf[: max(1, len(self.buf) - self.silent + 4)])
        self.buf = []
        return pcm

    def force_end(self) -> bytes | None:
        if not self.active:
            return None
        self.active = False
        return self.pop()


# ---------------------------------------------------------------------------------------
VOCAB = ("WinFall, Notepad, Chrome, Edge, File Explorer, Downloads, Excel, Word, PowerPoint, Outlook, Gmail, "
         "WhatsApp, YouTube, Google, Settings, Calculator, Teams, Zoom, Spotify")
STT_PROMPT = ("Transcribe the speech in this audio exactly, in the language spoken. Do not translate and do not answer "
              "it. Reply with the transcript only. If there is no clear speech, reply with nothing. "
              f"Words you may hear: {VOCAB}.")
UNDERSTAND_PROMPT = (
    "You are the ears of WinFall, an assistant that operates this Windows computer when the user speaks to it.\n"
    "1. Transcribe the speech exactly, in the language spoken. Do not translate it and do not answer it. Never "
    f"guess or invent words. Words you may hear: {VOCAB}.\n"
    "2. Decide if the speaker is talking to the computer assistant: giving it an instruction (open, click, type, "
    "write, search, scroll, close, go to, play, send, find, show...) or asking it something. It is NOT for the "
    "assistant if it is conversation with other people, a phone call, TV or video audio, music, or unclear sound.\n"
    'Reply with JSON only: {"text": "<transcript>", "for_assistant": true or false}. '
    'If there is no clear speech: {"text": "", "for_assistant": false}.')


def normalize(pcm: bytes) -> bytes:
    """Bring a quiet recording up to a healthy level (speech-to-text is more accurate)."""
    a = array("h")
    a.frombytes(pcm[: len(pcm) // 2 * 2])
    if not a:
        return pcm
    if sys.byteorder == "big":
        a.byteswap()
    peak = max(abs(min(a)), max(a)) or 1
    gain = min(6.0, 26000 / peak)
    if gain <= 1.15:
        return pcm
    b = array("h", (max(-32767, min(32767, int(x * gain))) for x in a))
    if sys.byteorder == "big":
        b.byteswap()
    return b.tobytes()


def _parse_understood(raw: str) -> tuple[str, bool | None]:
    import re as _re

    m = _re.search(r"\{.*\}", raw, _re.S)
    if m:
        try:
            obj = json.loads(m.group(0))
            return _clean(str(obj.get("text") or "")), bool(obj.get("for_assistant"))
        except ValueError:
            pass
    return _clean(raw), None


@dataclass
class VoiceSource:
    kind: str  # cloud | windows
    vendor: str
    model: str
    label: str  # for the UI, e.g. "OpenRouter (google/gemini-3.1-flash-lite)"


def voice_source(s: Settings) -> VoiceSource:
    """Which service turns speech into text. 'auto' uses your model's provider."""
    spec = s.stt if s.stt and s.stt != "auto" else ""
    v = vendor_of(s.provider)
    model = s.provider.split(":", 1)[1] if ":" in s.provider else ""
    if spec:
        sv, _, sm = spec.partition(":")
        sv = sv.lower()
        if sv == "windows":
            return VoiceSource("windows", "windows", "", "Windows speech (on this PC)")
        if sv == "local":
            return VoiceSource("cloud", "local", sm or "http://127.0.0.1:8178/v1", "Whisper on this PC")
        return VoiceSource("cloud", sv, sm, f"{_name(sv)} ({sm})" if sm else _name(sv))
    if v == "openrouter":
        m = model if model.startswith(("google/gemini", "openai/gpt-4o-audio")) else "google/gemini-3.1-flash-lite"
        return VoiceSource("cloud", "openrouter", m, f"OpenRouter ({m})")
    if v == "gemini":
        return VoiceSource("cloud", "gemini", model or "gemini-3.1-flash-lite", f"Google Gemini ({model})")
    if v == "openai":
        return VoiceSource("cloud", "openai", "gpt-4o-mini-transcribe", "OpenAI (gpt-4o-mini-transcribe)")
    if v == "groq":
        return VoiceSource("cloud", "groq", "whisper-large-v3-turbo", "Groq (whisper-large-v3-turbo)")
    why = {"anthropic": "Anthropic has no speech model"}.get(v, "your model runs on this PC")
    return VoiceSource("windows", "windows", "", f"Windows speech, on this PC ({why})")


# Live words while you speak come from the fastest model; the final words from your chosen one.
PARTIAL_MODEL = {"openrouter": "google/gemini-3.1-flash-lite", "gemini": "gemini-3.1-flash-lite"}

_AUDIO_CACHE: dict[str, bool] = {}


def openrouter_hears(model: str) -> bool:
    """Does this OpenRouter model accept audio? (cached; asks OpenRouter once)"""
    if model in _AUDIO_CACHE:
        return _AUDIO_CACHE[model]
    try:
        rows = net.client().get("https://openrouter.ai/api/v1/models", timeout=8).json().get("data", [])
        for m in rows:
            _AUDIO_CACHE[m["id"]] = "audio" in ((m.get("architecture") or {}).get("input_modalities") or [])
    except Exception:
        pass
    return _AUDIO_CACHE.get(model, False)


def best_source(s: Settings) -> VoiceSource:
    """voice_source(), plus: on OpenRouter, use your own model for voice when it can hear."""
    src = voice_source(s)
    if src.vendor == "openrouter" and (s.stt in ("", "auto")):
        model = s.provider.split(":", 1)[1]
        if model != src.model and openrouter_hears(model):
            return VoiceSource("cloud", "openrouter", model, f"OpenRouter ({model})")
    return src


def _name(v: str) -> str:
    from .config import vendor_name

    return vendor_name(v)


def transcribe(pcm: bytes, src: VoiceSource, language: str = "") -> str:
    """Plain transcript (used for the live words while you speak)."""
    return _call(pcm, src, language, understand=False)[0]


def understand(pcm: bytes, src: VoiceSource, language: str = "") -> tuple[str, bool | None]:
    """(transcript, is it for WinFall?). The second value is None when the service can only transcribe."""
    return _call(pcm, src, language, understand=True)


def _call(pcm: bytes, src: VoiceSource, language: str, understand: bool) -> tuple[str, bool | None]:
    if len(pcm) < RATE * 2 * 0.25:
        return "", False
    audio = wav_bytes(normalize(pcm))
    v = src.vendor
    c = net.client()
    try:
        if v in ("openai", "groq", "local"):
            if v == "local":
                base = src.model.rstrip("/")
                if (urlparse(base).hostname or "") not in ("127.0.0.1", "localhost", "::1"):
                    raise VoiceError("local speech-to-text only talks to this PC")
                headers, model = {}, "whisper-1"
            else:
                key = get_key(v)
                if not key:
                    raise VoiceError(f"no {v} key for speech-to-text")
                base = "https://api.openai.com/v1" if v == "openai" else "https://api.groq.com/openai/v1"
                headers, model = {"Authorization": f"Bearer {key}"}, src.model
            data = {"model": model, "response_format": "json", "temperature": "0"}  # no prompt: Whisper may echo it
            if language:
                data["language"] = language
            r = c.post(f"{base}/audio/transcriptions", data=data, headers=headers,
                       files={"file": ("speech.wav", audio, "audio/wav")}, timeout=30)
            _check(r, v)
            return _clean(r.json().get("text") or ""), None
        b64 = base64.b64encode(audio).decode("ascii")
        prompt = (UNDERSTAND_PROMPT if understand else STT_PROMPT) + (
            f" The speaker's language code is {language}." if language else "")
        if v == "openrouter":
            key = get_key("openrouter")
            if not key:
                raise VoiceError("no OpenRouter key")
            model = src.model if understand else PARTIAL_MODEL.get("openrouter", src.model)
            body = {"model": model, "temperature": 0, "max_tokens": 300, "messages": [{"role": "user", "content": [
                {"type": "text", "text": prompt},
                {"type": "input_audio", "input_audio": {"data": b64, "format": "wav"}}]}]}
            r = c.post("https://openrouter.ai/api/v1/chat/completions", json=body, timeout=30,
                       headers={"Authorization": f"Bearer {key}", "X-Title": "WinFall"})
            _check(r, v)
            raw = r.json()["choices"][0]["message"].get("content") or ""
            return _parse_understood(raw) if understand else (_clean(raw), None)
        if v == "gemini":
            key = get_key("gemini")
            if not key:
                raise VoiceError("no Gemini key")
            gen = {"temperature": 0, "maxOutputTokens": 300}
            if understand:
                gen["responseMimeType"] = "application/json"
            body = {"contents": [{"parts": [{"text": prompt}, {"inline_data": {"mime_type": "audio/wav", "data": b64}}]}],
                    "generationConfig": gen}
            model = src.model if understand else PARTIAL_MODEL.get("gemini", src.model)
            r = c.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                       json=body, headers={"x-goog-api-key": key}, timeout=30)
            _check(r, v)
            parts = r.json()["candidates"][0]["content"].get("parts") or []
            raw = " ".join(p.get("text", "") for p in parts if not p.get("thought"))
            return _parse_understood(raw) if understand else (_clean(raw), None)
    except VoiceError:
        raise
    except (KeyError, IndexError, ValueError):
        return "", None
    except Exception as e:  # network trouble
        raise VoiceError(f"speech-to-text could not reach {_name(v)} ({type(e).__name__})") from None
    raise VoiceError(f"unknown speech-to-text {v!r}")


def _check(r, v: str) -> None:
    if r.status_code >= 400:
        hint = {401: "the key was refused", 402: "out of credit", 429: "rate limited"}.get(r.status_code, "failed")
        raise VoiceError(f"{_name(v)} speech-to-text: {hint} (HTTP {r.status_code})")


_PHANTOM = {"", "no speech", "nothing", "(no speech)", "[no speech]", "silence", "you", "thank you", "thanks",
            "thank you for watching", "thanks for watching", "bye", "bye bye", "okay", "so", "um", "uh",
            "please subscribe", "subtitles by the amara.org community", "[music]", "(music)", "music", "[silence]",
            "[blank_audio]", "(silence)", "..."}
_VOCAB_WORDS = {w.strip().lower() for w in VOCAB.split(",")}


def _clean(t: str) -> str:
    """Drop what speech-to-text invents from silence or noise."""
    t = t.strip().strip('"').strip()
    low = t.lower().strip(".!?, ")
    if low in _PHANTOM:
        return ""
    words = [w.strip(" .").lower() for w in t.split(",")]
    if len(words) >= 3 and sum(w in _VOCAB_WORDS for w in words) >= 3:
        return ""  # the hint list echoed back, not speech
    if "words you may hear" in low or "transcribe the speech" in low:
        return ""
    return t


# ---------------------------------------------------------------------------------------
class Engine:
    """Microphone + segmenter + transcription, with live partials."""

    PARTIAL_EVERY = 1.1  # seconds between live transcripts while you speak

    def __init__(self, settings: Settings, on_start: Callable[[], None], on_partial: Callable[[str], None],
                 on_final: Callable[..., None], on_error: Callable[[str], None]) -> None:
        self.s = settings
        self.src = voice_source(settings)  # refined by start() once the network is checked
        self.on_start, self.on_partial, self.on_final, self.on_error = on_start, on_partial, on_final, on_error
        self.seg = Segmenter()
        self.q: queue.Queue[bytes] = queue.Queue(maxsize=400)
        self.stream = None
        self.running = False
        self.paused = False
        self.utt = 0  # utterance id, so late partials of an old utterance are dropped
        self._partial_busy = False
        self._last_partial = 0.0
        self._win: WindowsLive | None = None
        self._carry = b""

    @property
    def level(self) -> float:
        return self.seg.level if not self.paused else 0.0

    @property
    def speaking(self) -> bool:
        return self.seg.active and not self.paused

    def start(self) -> None:
        try:
            import sounddevice as sd
        except Exception as e:  # noqa: BLE001  (missing PortAudio, no audio stack)
            raise VoiceError(f"audio is not available: {e}") from None

        self.src = best_source(self.s)
        self.running = True

        def cb(indata, frames, t, status):
            if self.paused:
                return
            data = self._carry + bytes(indata)
            n = len(data) // FRAME_BYTES * FRAME_BYTES
            self._carry = data[n:]
            for i in range(0, n, FRAME_BYTES):
                try:
                    self.q.put_nowait(data[i : i + FRAME_BYTES])
                except queue.Full:
                    pass

        try:
            self.stream = sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=FRAME_BYTES // 2,
                                            callback=cb)
            self.stream.start()
        except Exception as e:
            self.running = False
            raise VoiceError(f"could not open the microphone: {e}. Check Windows Settings > Privacy > Microphone.") from None
        threading.Thread(target=self._loop, name="winfall-listen", daemon=True).start()
        if self.src.kind == "windows":
            self._win = WindowsLive(self.s.stt_language, self._win_partial, self._win_final, self.on_error)
            self._win.start()

    def stop(self) -> None:
        self.running = False
        s, self.stream = self.stream, None
        if s is not None:
            try:
                s.stop()
                s.close()
            except Exception:
                pass
        if self._win:
            self._win.stop()
            self._win = None

    def pause(self) -> None:
        self.paused = True
        if self.seg.active:
            self.seg.force_end()
            self.utt += 1
        if self._win:
            self._win.muted = True

    def resume(self) -> None:
        self.paused = False
        if self._win:
            self._win.muted = False

    def force_end(self) -> None:
        """End the current utterance now (push to talk released)."""
        pcm = self.seg.force_end()
        if pcm:
            self._finish(pcm)

    # ---- worker -------------------------------------------------------------------
    def _loop(self) -> None:
        while self.running:
            try:
                frame = self.q.get(timeout=0.2)
            except queue.Empty:
                continue
            ev = self.seg.feed(frame)
            if ev == "start":
                self.utt += 1
                self._last_partial = time.monotonic()
                self._safe(self.on_start)
            elif ev == "end":
                self._finish(self.seg.pop())
            elif self.seg.active and self.src.kind == "cloud":
                now = time.monotonic()
                if not self._partial_busy and now - self._last_partial >= self.PARTIAL_EVERY:
                    self._last_partial = now
                    self._partial(self.seg.audio(), self.utt)

    def _partial(self, pcm: bytes, utt: int) -> None:
        self._partial_busy = True

        def work():
            try:
                text = transcribe(pcm, self.src, self.s.stt_language)
                if text and utt == self.utt and self.seg.active:
                    self._safe(lambda: self.on_partial(text))
            except Exception:
                pass
            finally:
                self._partial_busy = False

        threading.Thread(target=work, daemon=True).start()

    def _finish(self, pcm: bytes) -> None:
        if self.src.kind == "windows":
            return  # Windows speech sends its own final text
        utt = self.utt

        def work():
            for_me = None
            try:
                text, for_me = understand(pcm, self.src, self.s.stt_language)
            except VoiceError as e:
                msg = str(e)
                self._safe(lambda: self.on_error(msg))
                text = ""
            if utt == self.utt:
                self._safe(lambda: self.on_final(text, for_me))

        threading.Thread(target=work, daemon=True).start()

    def _win_partial(self, text: str) -> None:
        if not self.paused:
            self._safe(lambda: self.on_partial(text))

    def _win_final(self, text: str) -> None:
        if not self.paused:
            self._safe(lambda: self.on_final(text, None))

    @staticmethod
    def _safe(fn) -> None:
        try:
            fn()
        except Exception:
            pass


# ---------------------------------------------------------------------------------------
_WIN_LIVE_PS = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Speech
$lang = $args[0]
try {
  if ($lang) { $r = New-Object System.Speech.Recognition.SpeechRecognitionEngine([Globalization.CultureInfo]::new($lang)) }
  else { $r = New-Object System.Speech.Recognition.SpeechRecognitionEngine }
} catch { $r = New-Object System.Speech.Recognition.SpeechRecognitionEngine }
$r.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
$r.SetInputToDefaultAudioDevice()
Register-ObjectEvent -InputObject $r -EventName SpeechHypothesized -SourceIdentifier WFH | Out-Null
Register-ObjectEvent -InputObject $r -EventName SpeechRecognized -SourceIdentifier WFR | Out-Null
$r.RecognizeAsync([System.Speech.Recognition.RecognizeMode]::Multiple)
[Console]::Out.WriteLine("READY`t")
[Console]::Out.Flush()
while ($true) {
  $e = Wait-Event
  $t = $e.SourceEventArgs.Result.Text
  if ($e.SourceIdentifier -eq 'WFH') { [Console]::Out.WriteLine("P`t" + $t) } else { [Console]::Out.WriteLine("F`t" + $t) }
  [Console]::Out.Flush()
  Remove-Event -EventIdentifier $e.EventIdentifier
}
"""


class WindowsLive:
    """Windows' built-in recognizer in a helper process, streaming guesses as you talk."""

    def __init__(self, language: str, on_partial, on_final, on_error) -> None:
        self.language = language
        self.on_partial, self.on_final, self.on_error = on_partial, on_final, on_error
        self.proc: subprocess.Popen | None = None
        self.muted = False
        self._dir = tempfile.mkdtemp(prefix="winfall-")

    def start(self) -> None:
        if sys.platform != "win32":
            self.on_error("Windows speech is only available on Windows")
            return
        ps1 = os.path.join(self._dir, "listen.ps1")
        with open(ps1, "w", encoding="utf-8-sig") as f:
            f.write(_WIN_LIVE_PS)
        try:
            self.proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", ps1,
                 self.language or ""],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=CREATE_NO_WINDOW)
        except Exception as e:
            self.on_error(f"Windows speech could not start: {e}")
            return
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        assert self.proc and self.proc.stdout
        for raw in self.proc.stdout:
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            kind, _, text = line.partition("\t")
            if self.muted or not text.strip():
                continue
            if kind == "P":
                self.on_partial(text.strip())
            elif kind == "F":
                self.on_final(text.strip())
        if self.proc and self.proc.poll() not in (None, 0):
            self.on_error("Windows speech stopped. Install a speech language in Windows Settings > Time & "
                          "language > Speech, or pick a model whose provider has a voice model.")

    def stop(self) -> None:
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            try:
                p.kill()
            except Exception:
                pass


# ---------------------------------------------------------------------------------------
def test_microphone(settings: Settings, seconds: float, on_level, on_text, on_done) -> Callable[[], None]:
    """Listen for one utterance (up to `seconds`) and transcribe it. Returns a cancel function."""
    state = {"done": False}

    def finish(ok, text):
        if not state["done"]:
            state["done"] = True
            eng.stop()
            on_done(ok, text)

    def final(text, for_me=None):
        finish(bool(text), text)

    def err(msg):
        finish(False, msg)

    eng = Engine(settings, lambda: None, on_text, final, err)
    try:
        eng.start()
    except VoiceError as e:
        on_done(False, str(e))
        return lambda: None
    t0 = time.monotonic()

    def watch():
        while not state["done"]:
            on_level(eng.level)
            if time.monotonic() - t0 > seconds and not eng.speaking:
                if eng.src.kind == "windows":
                    finish(False, "Didn't hear anything clear. Speak a little louder and try again.")
                else:
                    finish(False, "Didn't hear anything. Check your microphone and try again.")
            time.sleep(0.05)

    threading.Thread(target=watch, daemon=True).start()
    return lambda: finish(False, "Cancelled")


def describe(settings: Settings) -> str:
    return voice_source(settings).label


def dumps(x) -> str:  # tiny helper for logs
    return json.dumps(x, ensure_ascii=False)
