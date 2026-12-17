"""Planner models. One `vendor:model` string picks one; every adapter is a thin
streaming HTTP client (no vendor SDKs).

    openai:<model>            OpenAI Chat Completions
    anthropic:<model>         Anthropic Messages
    gemini:<model>            Google Gemini
    openrouter:<model id>     any model on OpenRouter, e.g. openrouter:anthropic/claude-haiku-4.5
    groq:<model> deepseek:<model>
    ollama:<model> lmstudio:<model>        local servers, no key
    openai-compatible:<model>              any server; set base_url in Settings or WINFALL_BASE_URL
    fake:demo                              scripted, offline, no key
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections.abc import Iterator

import httpx

from . import net
from .config import get_key, vendor_of

OPENAI_COMPATIBLE = {
    "openai": "https://api.openai.com/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "groq": "https://api.groq.com/openai/v1",
    "deepseek": "https://api.deepseek.com/v1",
    "ollama": "http://127.0.0.1:11434/v1",
    "lmstudio": "http://127.0.0.1:1234/v1",
    "openai-compatible": "",
}
KEYLESS = {"ollama", "lmstudio", "openai-compatible", "fake"}
VENDORS = sorted([*OPENAI_COMPATIBLE, "anthropic", "gemini", "fake"])

TIMEOUT = httpx.Timeout(120.0, connect=15.0)
# Room for a whole turn of drawing strokes. 1024 (0.7) cut long turns short, and reasoning
# models spent all of it thinking, so they answered with nothing ("the model stopped answering").
MAX_TOKENS = 4096
RETRIES = 3  # tries per request when the network or the provider has a hiccup
RETRY_WAIT = (1.0, 3.0, 6.0)
_REASONING_OPENAI = re.compile(r"^(o\d|gpt-[5-9])", re.I)


class ProviderError(RuntimeError):
    def __init__(self, msg: str, status: int = 0, retryable: bool = False) -> None:
        super().__init__(msg)
        self.status = status
        self.retryable = retryable


_RETRY_EXC = (httpx.TimeoutException, httpx.ConnectError, httpx.RemoteProtocolError, httpx.ReadError,
              httpx.WriteError)


def scrub(text: str) -> str:
    """Remove anything that looks like an API key from an error message."""
    return re.sub(r"(sk-[A-Za-z0-9_\-]{8,}|AIza[0-9A-Za-z_\-]{20,}|gsk_[A-Za-z0-9]{10,}|[A-Za-z0-9_\-]{40,})", "[key]", text)


class Provider:
    name = "base"
    lean = False  # set after the provider refused the reasoning settings: send plain requests

    def _stream(self, system: str, user: str, image_b64: str | None, cancel: threading.Event,
                max_tokens: int) -> Iterator[str]:
        raise NotImplementedError

    def stream(self, system: str, user: str, image_b64: str | None, cancel: threading.Event,
               max_tokens: int = MAX_TOKENS) -> Iterator[str]:
        """Stream the reply. A failure before the first word (timeout, dropped connection,
        rate limit, overloaded server) is retried a few times with a short pause, so one
        hiccup no longer ends the task with "the model is not responding"."""
        last: Exception | None = None
        for attempt in range(RETRIES):
            if cancel.is_set():
                return
            got = False
            try:
                for piece in self._stream(system, user, image_b64, cancel, max_tokens):
                    got = True
                    yield piece
                return
            except ProviderError as e:
                if got:
                    raise
                if e.status == 400 and not self.lean and re.search(r"reason|think|effort|budget", str(e), re.I):
                    self.lean = True  # this model doesn't take the reasoning settings: plain request
                    last = e
                    continue
                if not e.retryable:
                    raise
                last = e
            except _RETRY_EXC as e:
                if got:
                    raise
                last = e
            if attempt + 1 < RETRIES and cancel.wait(RETRY_WAIT[attempt]):
                return
        if isinstance(last, ProviderError):
            raise last
        if isinstance(last, httpx.TimeoutException):
            raise ProviderError(f"{self.name}: the model did not answer in time ({RETRIES} tries). "
                                "Check your internet connection, or pick a faster model in Settings.")
        raise ProviderError(f"{self.name}: could not reach the model ({type(last).__name__}). "
                            "Check your internet connection.")


def _iter_sse(resp: httpx.Response, cancel: threading.Event) -> Iterator[str]:
    """Yield the data payload of each server-sent event. "Stop" closes the connection at
    once, even while the model is still thinking and has sent nothing yet."""
    done = threading.Event()

    def watch():
        while not done.is_set():
            if cancel.wait(0.05):
                try:
                    resp.close()
                except Exception:  # noqa: BLE001
                    pass
                return

    threading.Thread(target=watch, daemon=True, name="winfall-cancel").start()
    try:
        yield from _sse_lines(resp, cancel)
    except (httpx.StreamClosed, httpx.ReadError, httpx.RemoteProtocolError):
        if not cancel.is_set():
            raise
    finally:
        done.set()


def _sse_lines(resp: httpx.Response, cancel: threading.Event) -> Iterator[str]:
    for line in resp.iter_lines():
        if cancel.is_set():
            return
        if line.startswith("data:"):
            data = line[5:].strip()
            if data and data != "[DONE]":
                yield data


def _raise_for(resp: httpx.Response, vendor: str) -> None:
    if resp.status_code < 400:
        return
    try:
        body = resp.read().decode("utf-8", "replace")[:500]
    except Exception:
        body = ""
    code = resp.status_code
    hint = {401: "the API key was refused", 403: "access denied", 404: "model not found",
            429: "rate limited or out of credit"}.get(code, "the provider is busy" if code >= 500 else "request failed")
    credit = code == 429 and re.search(r"credit|quota|billing|insufficient", body, re.I)
    raise ProviderError(scrub(f"{vendor}: {hint} (HTTP {code}) {body}"), status=code,
                        retryable=(code in (408, 409, 425, 429) and not credit) or code >= 500)


class OpenAICompatible(Provider):
    def __init__(self, vendor: str, model: str, base_url: str = "") -> None:
        self.vendor, self.model = vendor, model
        self.name = f"{vendor}:{model}"
        env_base = os.environ.get("WINFALL_BASE_URL", "")
        self.base = (base_url or env_base or OPENAI_COMPATIBLE[vendor]).rstrip("/")
        if not self.base:
            raise ProviderError("openai-compatible needs a base URL (Settings > Model > Base URL, or WINFALL_BASE_URL)")
        self.key = get_key(vendor)
        if not self.key and vendor not in KEYLESS:
            raise ProviderError(f"no API key for {vendor}: add it in Settings or set the environment variable")

    def _stream(self, system, user, image_b64, cancel, max_tokens):
        content: list | str
        if image_b64:
            content = [
                {"type": "text", "text": user},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
            ]
        else:
            content = user
        body = {
            "model": self.model,
            "stream": True,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
            "temperature": 0.2,
        }
        if self.vendor == "openai":
            body["max_completion_tokens"] = max_tokens
            body.pop("temperature")  # some OpenAI reasoning models reject it
            if _REASONING_OPENAI.match(self.model) and not self.lean:
                body["reasoning_effort"] = "low"  # think briefly: each step must start fast
        else:
            body["max_tokens"] = max_tokens
            if self.vendor == "openrouter" and not self.lean:
                body["reasoning"] = {"effort": "low", "exclude": True}  # ignored by models that don't reason
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        if self.vendor == "openrouter":
            headers["X-Title"] = "WinFall"
        client = net.client()
        with client.stream("POST", f"{self.base}/chat/completions", json=body, headers=headers) as resp:
            _raise_for(resp, self.vendor)
            for data in _iter_sse(resp, cancel):
                try:
                    obj = json.loads(data)
                except ValueError:
                    continue
                if "error" in obj:
                    err = str(obj["error"])
                    raise ProviderError(scrub(f"{self.vendor}: {err}"),
                                        retryable=bool(re.search(r"overload|timeout|unavailable|rate", err, re.I)))
                for ch in obj.get("choices") or []:
                    piece = (ch.get("delta") or {}).get("content")
                    if piece:
                        yield piece


class Anthropic(Provider):
    URL = "https://api.anthropic.com/v1/messages"

    def __init__(self, model: str) -> None:
        self.model = model
        self.name = f"anthropic:{model}"
        self.key = get_key("anthropic")
        if not self.key:
            raise ProviderError("no API key for anthropic: add it in Settings or set ANTHROPIC_API_KEY")

    def _stream(self, system, user, image_b64, cancel, max_tokens):
        content: list = []
        if image_b64:
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": image_b64}})
        content.append({"type": "text", "text": user})
        body = {
            "model": self.model,
            "max_tokens": max_tokens,
            "stream": True,
            # The instructions are the same every step: cache them so each step starts faster.
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": content}],
        }
        headers = {"x-api-key": self.key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
        client = net.client()
        with client.stream("POST", self.URL, json=body, headers=headers) as resp:
            _raise_for(resp, "anthropic")
            for data in _iter_sse(resp, cancel):
                try:
                    obj = json.loads(data)
                except ValueError:
                    continue
                t = obj.get("type")
                if t == "content_block_delta" and obj.get("delta", {}).get("type") == "text_delta":
                    yield obj["delta"]["text"]
                elif t == "error":
                    err = str(obj.get("error"))
                    raise ProviderError(scrub(f"anthropic: {err}"),
                                        retryable=bool(re.search(r"overload|api_error|timeout", err, re.I)))


class Gemini(Provider):
    def __init__(self, model: str) -> None:
        self.model = model
        self.name = f"gemini:{model}"
        self.key = get_key("gemini")
        if not self.key:
            raise ProviderError("no API key for gemini: add it in Settings or set GEMINI_API_KEY")

    def _stream(self, system, user, image_b64, cancel, max_tokens):
        parts: list = [{"text": user}]
        if image_b64:
            parts.append({"inline_data": {"mime_type": "image/jpeg", "data": image_b64}})
        body = {
            "system_instruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": parts}],
            # thinking counts against maxOutputTokens on Gemini: leave room for both
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": max_tokens * 2},
        }
        think = None if self.lean else _gemini_thinking(self.model)
        if think:
            body["generationConfig"]["thinkingConfig"] = think
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:streamGenerateContent?alt=sse"
        headers = {"x-goog-api-key": self.key, "Content-Type": "application/json"}
        client = net.client()
        with client.stream("POST", url, json=body, headers=headers) as resp:
            _raise_for(resp, "gemini")
            for data in _iter_sse(resp, cancel):
                try:
                    obj = json.loads(data)
                except ValueError:
                    continue
                for cand in obj.get("candidates") or []:
                    for p in (cand.get("content") or {}).get("parts") or []:
                        if p.get("text") and not p.get("thought"):
                            yield p["text"]


def _gemini_thinking(model: str) -> dict | None:
    """Keep Gemini's thinking short so each step starts quickly."""
    m = model.lower()
    if "gemini-3" in m:
        return {"thinkingLevel": "low"}
    if "2.5" in m:
        return {"thinkingBudget": 128 if "pro" in m else 0}
    return None


class Fake(Provider):
    """Scripted planner: no key, no network. Shows the companion flying around
    the screen and finishes in two turns."""

    def __init__(self, script: str = "demo") -> None:
        self.name = f"fake:{script}"
        self.turn = 0

    def stream(self, system, user, image_b64, cancel, max_tokens=MAX_TOKENS):
        m = re.search(r"Screenshot attached: (\d+)x(\d+)", user)
        w, h = (int(m.group(1)), int(m.group(2))) if m else (1280, 720)
        self.turn += 1
        guide = "Guide mode" in system
        if self.turn == 1:
            lines = [
                'say "Demo: this is a scripted model. Nothing leaves your PC."',
                f'point {w // 2} {h // 2} "Center of your screen"' if guide else f"move {w // 2} {h // 2}",
                f'circle {w // 4} {h // 4} 40 "Top left"' if guide else f"move {w // 4} {h // 4}",
                f'arrow {w // 4} {h // 4} {3 * w // 4} {3 * h // 4} "Like this"' if guide else f"move {3 * w // 4} {3 * h // 4}",
            ]
        else:
            lines = ['done "Demo finished. Pick a real model in Settings to do real work."']
        for ln in lines:
            if cancel.is_set():
                return
            for i in range(0, len(ln), 12):  # stream in small pieces like a real model
                time.sleep(0.02)
                yield ln[i : i + 12]
            yield "\n"


# A quick model of the same provider for routine steps (clicking through, typing,
# checking a result). The model you picked still plans the task and takes over
# whenever a step fails, nothing changes on screen, or you give a new instruction.
FAST_MODELS = {
    "anthropic": "claude-haiku-5-5",
    "gemini": "gemini-3.1-flash-lite",
}
FAST_OPENROUTER = {
    "anthropic/": "anthropic/claude-haiku-5-5",
    "google/": "google/gemini-3.1-flash-lite",
}


def fast_spec(spec: str) -> str | None:
    """The quick model to pair with `spec`, or None when the pick is already quick or unknown."""
    vendor, _, model = spec.partition(":")
    fast = None
    if vendor in FAST_MODELS:
        fast = f"{vendor}:{FAST_MODELS[vendor]}"
    elif vendor == "openrouter":
        for prefix, m in FAST_OPENROUTER.items():
            if model.startswith(prefix):
                fast = f"openrouter:{m}"
    if not fast or fast == spec:
        return None
    low = model.lower()
    if any(w in low for w in ("haiku", "flash-lite", "flash_lite", "mini", "nano", "8b")):
        return None  # already a quick model
    return fast


def make_provider(spec: str, base_url: str = "") -> Provider:
    if ":" not in spec:
        raise ProviderError(f"provider must look like vendor:model, got {spec!r}")
    vendor = vendor_of(spec)
    model = spec.split(":", 1)[1].strip()
    if vendor == "fake":
        return Fake(model or "demo")
    if not model:
        raise ProviderError(f"{vendor}: missing model name")
    if vendor in OPENAI_COMPATIBLE:
        return OpenAICompatible(vendor, model, base_url if vendor in ("openai-compatible", "ollama", "lmstudio") else "")
    if vendor == "anthropic":
        return Anthropic(model)
    if vendor == "gemini":
        return Gemini(model)
    raise ProviderError(f"unknown vendor {vendor!r}; use one of: {', '.join(VENDORS)}")


def _test_image_b64() -> str:
    """A small, plainly red picture: a vision model should call it red."""
    import base64
    import io

    from PIL import Image

    img = Image.new("RGB", (96, 96), (220, 30, 30))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def test_connection(spec: str, base_url: str = "", cancel: threading.Event | None = None) -> tuple[bool, str]:
    """Check that the model answers and can see a picture. Returns (ok, message for the user)."""
    cancel = cancel or threading.Event()
    try:
        p = make_provider(spec, base_url)
    except ProviderError as e:
        return False, str(e)
    out = ""
    try:
        for piece in p.stream(
            "You check images. Reply with one lowercase word.",
            "What is the main colour of the attached picture? Reply with one word.",
            _test_image_b64(),
            cancel,
        ):
            out += piece
            if len(out) > 80:
                break
    except ProviderError as e:
        msg = str(e)
        if re.search(r"image|vision|multimodal|modalit", msg, re.I):
            return False, "This model can't read pictures. WinFall needs a model that can see your screen; pick a vision model."
        return False, msg[:220]
    except httpx.ConnectError:
        where = "the local server" if vendor_of(spec) in ("ollama", "lmstudio", "openai-compatible") else vendor_of(spec)
        return False, f"Could not reach {where}. Check your internet connection" + (
            " or that the app is running" if where == "the local server" else "") + "."
    except httpx.TimeoutException:
        return False, "The model took too long to answer. Try again, or pick a faster model."
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"[:220]
    ans = out.strip().lower()
    if not ans:
        return False, "The model answered with nothing. Pick another model."
    if "red" not in ans and "rouge" not in ans and "rojo" not in ans:
        return False, "Connected, but the model could not read the test picture. WinFall needs a model that can see images."
    return True, "Connected. The model can see your screen."


INTENT_PROMPT = (
    'Someone near a Windows PC said (speech-to-text, may contain mistakes): "{text}"\n'
    "Is this an instruction or a question for the PC's voice assistant? Answer yes only if it clearly asks the "
    "computer to do or show something. Answer no for conversation with other people, background audio, or words "
    "that don't make sense. Reply with one word: yes or no."
)


def is_for_assistant(text: str, spec: str, base_url: str = "", timeout_s: float = 8.0) -> bool:
    """Ask the model whether a sentence was meant for WinFall. Unsure -> no."""
    p = make_provider(spec, base_url)
    out = ""
    cancel = threading.Event()
    t0 = time.monotonic()
    try:
        for piece in p.stream("Reply with one word: yes or no.", INTENT_PROMPT.format(text=text[:300]), None, cancel):
            out += piece
            if len(out) > 12 or time.monotonic() - t0 > timeout_s:
                cancel.set()
                break
    except Exception:  # noqa: BLE001
        return False
    return out.strip().lower().startswith("yes")
