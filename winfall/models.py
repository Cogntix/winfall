"""Live model lists, newest first, straight from each provider, so new models
show up in WinFall the day they launch. Only models that can read images are
kept where the provider says so (WinFall must see the screen)."""

from __future__ import annotations

import re

from . import net
from .config import get_key

LOCAL = {"ollama": "http://127.0.0.1:11434", "lmstudio": "http://127.0.0.1:1234/v1"}
_SKIP_OPENAI = re.compile(r"audio|realtime|transcribe|tts|embedding|whisper|dall-e|image|moderation|search|"
                          r"davinci|babbage|instruct|codex", re.I)
_SKIP_GEMINI = re.compile(r"embedding|aqa|tts|imagen|veo|live|native-audio|learnlm|gemma-3n", re.I)


class ModelListError(RuntimeError):
    pass


def fetch(vendor: str, base_url: str = "", limit: int = 80) -> list[str]:
    c = net.client()
    try:
        if vendor == "openrouter":
            r = c.get("https://openrouter.ai/api/v1/models", timeout=15)
            r.raise_for_status()
            rows = [m for m in r.json().get("data", [])
                    if "image" in ((m.get("architecture") or {}).get("input_modalities") or ["image"])
                    and not m["id"].endswith((":batch", ":free-batch"))]
            rows.sort(key=lambda m: m.get("created") or 0, reverse=True)
            return [m["id"] for m in rows][:limit]
        if vendor == "openai":
            r = c.get("https://api.openai.com/v1/models", headers=_bearer("openai"), timeout=15)
            r.raise_for_status()
            rows = [m for m in r.json().get("data", []) if re.match(r"(gpt|o\d|chatgpt)", m["id"]) and
                    not _SKIP_OPENAI.search(m["id"])]
            rows.sort(key=lambda m: m.get("created") or 0, reverse=True)
            return [m["id"] for m in rows][:limit]
        if vendor == "anthropic":
            key = get_key("anthropic")
            if not key:
                raise ModelListError("paste your key first")
            r = c.get("https://api.anthropic.com/v1/models?limit=100", timeout=15,
                      headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
            r.raise_for_status()
            rows = r.json().get("data", [])
            rows.sort(key=lambda m: m.get("created_at") or "", reverse=True)
            return [m["id"] for m in rows][:limit]
        if vendor == "gemini":
            key = get_key("gemini")
            if not key:
                raise ModelListError("paste your key first")
            r = c.get("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200", timeout=15,
                      headers={"x-goog-api-key": key})
            r.raise_for_status()
            ids = [m["name"].split("/", 1)[-1] for m in r.json().get("models", [])
                   if "generateContent" in (m.get("supportedGenerationMethods") or [])]
            ids = [i for i in ids if i.startswith("gemini") and not _SKIP_GEMINI.search(i)]
            return sorted(ids, key=_version_key, reverse=True)[:limit]
        if vendor == "groq":
            r = c.get("https://api.groq.com/openai/v1/models", headers=_bearer("groq"), timeout=15)
            r.raise_for_status()
            ids = [m["id"] for m in r.json().get("data", []) if not re.search(r"whisper|tts|guard|playai", m["id"])]
            vision = [i for i in ids if re.search(r"llama-4|vision|scout|maverick", i)]
            return (vision + [i for i in ids if i not in vision])[:limit]
        if vendor == "ollama":
            base = (base_url or LOCAL["ollama"]).rstrip("/").removesuffix("/v1")
            r = c.get(f"{base}/api/tags", timeout=5)
            r.raise_for_status()
            return [m["name"] for m in r.json().get("models", [])][:limit]
        if vendor in ("lmstudio", "openai-compatible"):
            base = (base_url or LOCAL.get(vendor, "")).rstrip("/")
            if not base:
                raise ModelListError("enter the server URL first")
            r = c.get(f"{base}/models", headers=_bearer(vendor, optional=True), timeout=5)
            r.raise_for_status()
            return [m["id"] for m in r.json().get("data", [])][:limit]
    except ModelListError:
        raise
    except Exception as e:  # noqa: BLE001
        code = getattr(getattr(e, "response", None), "status_code", None)
        if code in (401, 403):
            raise ModelListError("the key was refused") from None
        raise ModelListError("could not load the list") from None
    return []


def _bearer(vendor: str, optional: bool = False) -> dict:
    key = get_key(vendor)
    if not key:
        if optional:
            return {}
        raise ModelListError("paste your key first")
    return {"Authorization": f"Bearer {key}"}


def _version_key(i: str):
    nums = [int(x) for x in re.findall(r"\d+", i)[:3]]
    return (nums, "preview" not in i and "exp" not in i, i)
