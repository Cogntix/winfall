"""Voice: record push-to-talk audio, turn it into text, and speak replies.

Speech to text (`stt` setting):
    openai:gpt-4o-mini-transcribe     OpenAI (default)
    groq:whisper-large-v3-turbo       Groq, fast and cheap
    gemini:gemini-2.5-flash           Gemini, using your Gemini key
    local:http://127.0.0.1:8178/v1    a whisper.cpp server on this PC: voice stays local
    windows                           Windows' built-in recognizer: offline, no key (English works best)

Spoken replies use Windows' built-in voices (System.Speech), offline.
"""

from __future__ import annotations

import base64
import io
import os
import subprocess
import sys
import tempfile
import threading
import wave
from urllib.parse import urlparse

import httpx

from .config import get_key

RATE = 16_000
MAX_SECONDS = 60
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


class Recorder:
    """Records 16 kHz mono while the talk hotkey is held."""

    def __init__(self) -> None:
        self._chunks: list[bytes] = []
        self._stream = None
        self._lock = threading.Lock()
        self.level = 0.0  # 0..1, for the companion's listening rings

    def start(self) -> None:
        import sounddevice as sd

        self._chunks = []

        def cb(indata, frames, t, status):
            data = bytes(indata)
            with self._lock:
                if sum(len(c) for c in self._chunks) < RATE * 2 * MAX_SECONDS:
                    self._chunks.append(data)
            # rough level meter without numpy
            if data:
                step = max(2, len(data) // 64) & ~1
                peak = max(abs(int.from_bytes(data[i : i + 2], "little", signed=True)) for i in range(0, len(data) - 1, step))
                self.level = min(1.0, peak / 12000)

        try:
            self._stream = sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16", callback=cb, blocksize=1600)
            self._stream.start()
        except Exception as e:
            self._stream = None
            raise VoiceError(f"could not open the microphone: {e}. Check Settings > Privacy & security > Microphone.") from None

    def stop(self) -> bytes:
        s, self._stream = self._stream, None
        if s is not None:
            try:
                s.stop()
                s.close()
            except Exception:
                pass
        self.level = 0.0
        with self._lock:
            pcm = b"".join(self._chunks)
        return pcm

    @staticmethod
    def seconds(pcm: bytes) -> float:
        return len(pcm) / (RATE * 2)


def _check_loopback(url: str) -> None:
    host = (urlparse(url).hostname or "").lower()
    if host not in ("127.0.0.1", "::1", "localhost"):
        raise VoiceError("local speech-to-text only talks to 127.0.0.1, so your voice stays on this PC")


def transcribe(pcm: bytes, spec: str, language: str = "") -> str:
    if Recorder.seconds(pcm) < 0.3:
        return ""
    audio = wav_bytes(pcm)
    spec = spec.strip()
    vendor, _, model = spec.partition(":")
    vendor = vendor.lower()
    if vendor == "windows":
        return _windows_stt(audio)
    if vendor == "gemini":
        return _gemini_stt(audio, model or "gemini-2.5-flash", language)
    if vendor == "local":
        base = model or "http://127.0.0.1:8178/v1"
        _check_loopback(base)
        return _openai_stt(audio, base, None, "whisper-1", language, trust_env=False)
    if vendor in ("openai", "groq"):
        key = get_key(vendor)
        if not key:
            raise VoiceError(f"speech-to-text needs a {vendor} key (Settings), or pick 'windows' or a local server")
        base = "https://api.openai.com/v1" if vendor == "openai" else "https://api.groq.com/openai/v1"
        default = "gpt-4o-mini-transcribe" if vendor == "openai" else "whisper-large-v3-turbo"
        return _openai_stt(audio, base, key, model or default, language)
    raise VoiceError(f"unknown speech-to-text {spec!r}")


def _openai_stt(audio: bytes, base: str, key: str | None, model: str, language: str, trust_env: bool = True) -> str:
    data = {"model": model, "response_format": "json"}
    if language:
        data["language"] = language
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    try:
        with httpx.Client(timeout=60, trust_env=trust_env, follow_redirects=False) as c:
            r = c.post(f"{base.rstrip('/')}/audio/transcriptions", data=data,
                       files={"file": ("speech.wav", audio, "audio/wav")}, headers=headers)
    except httpx.HTTPError as e:
        raise VoiceError(f"speech-to-text failed: {type(e).__name__}") from None
    if r.status_code >= 400:
        raise VoiceError(f"speech-to-text failed (HTTP {r.status_code})")
    try:
        return (r.json().get("text") or "").strip()
    except ValueError:
        return r.text.strip()


def _gemini_stt(audio: bytes, model: str, language: str) -> str:
    key = get_key("gemini")
    if not key:
        raise VoiceError("Gemini speech-to-text needs a Gemini key")
    prompt = "Transcribe this audio exactly. Reply with the transcript only."
    if language:
        prompt += f" The speaker uses language code {language}."
    body = {"contents": [{"parts": [{"text": prompt},
                                    {"inline_data": {"mime_type": "audio/wav", "data": base64.b64encode(audio).decode()}}]}]}
    r = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                   json=body, headers={"x-goog-api-key": key}, timeout=60)
    if r.status_code >= 400:
        raise VoiceError(f"Gemini speech-to-text failed (HTTP {r.status_code})")
    try:
        parts = r.json()["candidates"][0]["content"]["parts"]
        return " ".join(p.get("text", "") for p in parts).strip()
    except (KeyError, IndexError, ValueError):
        return ""


_WIN_STT_PS = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Speech
$r = New-Object System.Speech.Recognition.SpeechRecognitionEngine
$r.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
$r.SetInputToWaveFile($args[0])
$out = @()
while ($true) { $res = $r.Recognize(); if ($res -eq $null) { break }; $out += $res.Text }
[Console]::Out.Write(($out -join ' '))
"""


def _windows_stt(audio: bytes) -> str:
    if sys.platform != "win32":
        raise VoiceError("the 'windows' recognizer only runs on Windows")
    with tempfile.TemporaryDirectory() as d:
        wav = os.path.join(d, "speech.wav")
        ps1 = os.path.join(d, "stt.ps1")
        with open(wav, "wb") as f:
            f.write(audio)
        with open(ps1, "w", encoding="utf-8-sig") as f:
            f.write(_WIN_STT_PS)
        p = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", ps1, wav],
            capture_output=True, timeout=60, creationflags=CREATE_NO_WINDOW,
        )
        if p.returncode != 0:
            raise VoiceError("Windows speech recognition is not available. Install a speech language in "
                             "Settings > Time & language > Speech, or pick another speech-to-text.")
        return p.stdout.decode("utf-8", "replace").strip()


_TTS_PS = r"""
[Console]::InputEncoding = [Text.Encoding]::UTF8
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$voices = @($s.GetInstalledVoices() | Where-Object { $_.Enabled } | ForEach-Object { $_.VoiceInfo })
$pick = $voices | Where-Object { $_.Name -match 'Aria|Jenny|Zira|Hazel|Susan|Heera|Catherine|Linda|Eva' } | Select-Object -First 1
if (-not $pick) { $pick = $voices | Where-Object { $_.Gender -eq 'Female' } | Select-Object -First 1 }
if ($pick) { $s.SelectVoice($pick.Name) }
$s.Rate = -1
$s.Volume = 80
$s.SetOutputToDefaultAudioDevice()
[Console]::Out.WriteLine("READY`t" + $s.Voice.Name)
[Console]::Out.Flush()
while ($true) {
  $line = [Console]::In.ReadLine()
  if ($line -eq $null) { break }
  if ($line.Trim().Length -eq 0) { continue }
  $text = [System.Security.SecurityElement]::Escape($line)
  $ssml = "<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='en-US'><prosody rate='-4%' pitch='-3%'>" + $text + "</prosody></speak>"
  try { $s.SpeakSsml($ssml) } catch { $s.Speak($line) }
  [Console]::Out.WriteLine("END`t")
  [Console]::Out.Flush()
}
"""


class Speaker:
    """Replies in a soft female Windows voice. The voice helper stays running, so a
    reply starts at once; stop() cuts it off and quietly starts a fresh helper."""

    def __init__(self) -> None:
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self.speaking = False
        self.voice_name = ""
        self._dir = tempfile.mkdtemp(prefix="winfall-tts-")

    def _ensure(self) -> subprocess.Popen | None:
        if sys.platform != "win32":
            return None
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        ps1 = os.path.join(self._dir, "speak.ps1")
        with open(ps1, "w", encoding="utf-8-sig") as f:
            f.write(_TTS_PS)
        try:
            self._proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", ps1],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                creationflags=CREATE_NO_WINDOW)
        except Exception:
            self._proc = None
            return None
        threading.Thread(target=self._read, args=(self._proc,), daemon=True).start()
        return self._proc

    def _read(self, proc: subprocess.Popen) -> None:
        assert proc.stdout
        for raw in proc.stdout:
            kind, _, rest = raw.decode("utf-8", "replace").rstrip("\r\n").partition("\t")
            if kind == "READY":
                self.voice_name = rest
            elif kind == "END" and proc is self._proc:
                self.speaking = False
        if proc is self._proc:
            self.speaking = False

    def warm(self) -> None:
        """Start the voice helper early, so the first reply has no delay."""
        threading.Thread(target=lambda: self._ensure(), daemon=True).start()

    def speak(self, text: str) -> None:
        text = " ".join(str(text).split())
        if not text:
            return
        with self._lock:
            p = self._ensure()
            if p is None or p.stdin is None:
                return
            try:
                self.speaking = True
                p.stdin.write((text[:600] + "\n").encode("utf-8"))
                p.stdin.flush()
            except Exception:
                self.speaking = False

    def stop(self) -> None:
        with self._lock:
            p, self._proc = self._proc, None
            was = self.speaking
            self.speaking = False
            if p and p.poll() is None and was:
                try:
                    p.kill()
                except Exception:
                    pass
            elif p and p.poll() is None:
                self._proc = p  # idle helper: keep it
        if was:
            self.warm()
