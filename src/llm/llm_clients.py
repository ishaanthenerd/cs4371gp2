"""
llm_clients.py: shared LLM helpers (Groq main model, Ollama second model).

Both providers accept the OpenAI chat-completions request format, so one code
path serves both. Every response is cached on disk with its retrieval time, and
calls to the same provider are spaced out.

Public API (other modules import these):
    call_llm(system_prompt, user_prompt, provider="groq", ...) -> str
    call_llm_json(system_prompt, user_prompt, provider="groq", ...) -> dict | list
    extract_json(text) -> dict | list
    STATS  (counters for Task 7: api_calls, cache_hits)

Environment variables:
    GROQ_API_KEY     required for provider="groq"
    GROQ_MODEL       default "openai/gpt-oss-120b"
    GEMINI_API_KEY   required for provider="gemini" (free key from Google AI Studio)
    GEMINI_MODEL     default "gemini-2.5-flash" (check AI Studio for current Flash names)
    OLLAMA_URL       default "http://localhost:11434"
    OLLAMA_MODEL     default "qwen2.5:1.5b"
    LLM_CACHE_DIR    default "<repo>/outputs/cache/llm" (i.e. ../../outputs/cache/llm from this file)
"""
import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

try:  # optional: load .env if python-dotenv is installed
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

# Default: <this file>/../../outputs/cache/llm (same outputs folder as the other tasks),
# independent of the directory you run from. Override with LLM_CACHE_DIR.
OUTPUTS_DIR = (Path(__file__).resolve().parent / "../../outputs").resolve()
CACHE_DIR = Path(os.getenv("LLM_CACHE_DIR", OUTPUTS_DIR / "cache" / "llm"))

# Minimum seconds between calls to the same provider (assignment: >= 1 s;
# Groq's free tier is ~30 requests/min, so 2.5 s keeps us safely under it).
MIN_INTERVAL = {"groq": 2.5, "ollama": 1.0, "gemini": 6.0}  # Gemini free tier ~10 req/min

STATS = {"api_calls": 0, "cache_hits": 0, "llm_seconds": 0.0, "throttle_seconds": 0.0}
_last_call: dict = {}


class LLMError(RuntimeError):
    pass


def _config(provider: str, model: str | None) -> dict:
    if provider == "groq":
        key = os.getenv("GROQ_API_KEY")
        if not key:
            raise LLMError("GROQ_API_KEY is not set")
        return {
            "url": "https://api.groq.com/openai/v1/chat/completions",
            "model": model or os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"),
            "headers": {"Authorization": f"Bearer {key}"},
            "timeout": 120,
            # gpt-oss is a reasoning model: reasoning tokens count toward this cap
            "token_param": {"max_completion_tokens": 8000},
        }
    if provider == "gemini":
        key = os.getenv("GEMINI_API_KEY")
        if not key:
            raise LLMError("GEMINI_API_KEY is not set")
        return {
            # Google's OpenAI-compatible endpoint: same request format as Groq/Ollama
            "url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
            "model": model or os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
            "headers": {"Authorization": f"Bearer {key}"},
            "timeout": 120,
            "token_param": {"max_tokens": 8000},  # thinking tokens count toward this
        }
    if provider == "ollama":
        base = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
        return {
            "url": f"{base}/v1/chat/completions",
            "model": model or os.getenv("OLLAMA_MODEL", "qwen2.5:1.5b"),
            "headers": {},
            "timeout": 600,  # first call loads the model into memory
            "token_param": {"max_tokens": 4000},
        }
    raise LLMError(f"Unknown provider: {provider!r} (use 'groq', 'gemini' or 'ollama')")


def _cache_path(key_material: dict) -> Path:
    digest = hashlib.sha256(
        json.dumps(key_material, sort_keys=True).encode()
    ).hexdigest()[:32]
    return CACHE_DIR / f"{key_material['provider']}_{digest}.json"


def _throttle(provider: str) -> None:
    wait = MIN_INTERVAL.get(provider, 1.0) - (time.time() - _last_call.get(provider, 0))
    if wait > 0:
        STATS["throttle_seconds"] += wait
        time.sleep(wait)
    _last_call[provider] = time.time()


def call_llm_meta(
    system_prompt: str,
    user_prompt: str,
    provider: str = "groq",
    model: str | None = None,
    temperature: float = 0.0,
    json_mode: bool = False,
    use_cache: bool = True,
    max_attempts: int = 4,
    reasoning_effort: str | None = None,
) -> dict:
    """Return {"text", "provider", "model", "retrieved_at", "from_cache"}."""
    cfg = _config(provider, model)
    key_material = {
        "provider": provider,
        "model": cfg["model"],
        "system": system_prompt,
        "user": user_prompt,
        "temperature": temperature,
        "json_mode": json_mode,
    }
    if reasoning_effort:                  # part of the key: different effort, different answer
        key_material["reasoning_effort"] = reasoning_effort
    path = _cache_path(key_material)

    if use_cache and path.exists():
        cached = json.loads(path.read_text())
        STATS["cache_hits"] += 1
        return {**cached, "from_cache": True}

    body = {
        "model": cfg["model"],
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": temperature,
        **cfg["token_param"],
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    if reasoning_effort and provider == "groq":     # gpt-oss: "low" | "medium" | "high"
        body["reasoning_effort"] = reasoning_effort

    last_err = "unknown error"
    for attempt in range(max_attempts):
        _throttle(provider)
        t_http = time.perf_counter()
        try:
            STATS["api_calls"] += 1
            resp = requests.post(
                cfg["url"], headers=cfg["headers"], json=body, timeout=cfg["timeout"]
            )
            STATS["llm_seconds"] += time.perf_counter() - t_http
        except requests.RequestException as exc:
            STATS["llm_seconds"] += time.perf_counter() - t_http
            last_err = f"network error: {exc}"
            if provider == "ollama":
                raise LLMError(
                    f"Could not reach Ollama at {cfg['url']} ({exc}). Is `ollama serve` running?"
                ) from exc
            time.sleep(2 ** attempt)
            continue

        if resp.status_code == 200:
            text = resp.json()["choices"][0]["message"].get("content") or ""
            result = {
                "text": text,
                "provider": provider,
                "model": cfg["model"],
                "retrieved_at": datetime.now(timezone.utc).isoformat(),
            }
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(result, indent=2))
            return {**result, "from_cache": False}

        last_err = f"HTTP {resp.status_code}: {resp.text[:300]}"
        if resp.status_code == 400 and "response_format" in body:
            # model/server doesn't support JSON mode: retry as plain text
            body.pop("response_format")
            continue
        if resp.status_code == 400 and "reasoning_effort" in body:
            body.pop("reasoning_effort")      # not supported by this model: retry without it
            continue
        if resp.status_code == 429 or resp.status_code >= 500:
            retry_after = resp.headers.get("retry-after")
            time.sleep(float(retry_after) if retry_after else 2 ** (attempt + 1))
            continue
        break  # other 4xx: retrying will not help

    raise LLMError(f"{provider} call failed: {last_err}")


def call_llm(system_prompt: str, user_prompt: str, provider: str = "groq", **kwargs) -> str:
    """Send one chat request and return the reply text."""
    return call_llm_meta(system_prompt, user_prompt, provider, **kwargs)["text"]


def extract_json(text: str):
    """Parse the first JSON object/array in text, tolerating ``` fences and chatter."""
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text
        text = text.rsplit("```", 1)[0]
    decoder = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch in "{[":
            try:
                obj, _ = decoder.raw_decode(text[i:])
                return obj
            except json.JSONDecodeError:
                continue
    raise ValueError("no valid JSON found in model output")


def call_llm_json(
    system_prompt: str,
    user_prompt: str,
    provider: str = "groq",
    retries: int = 2,
    **kwargs,
):
    """Like call_llm but returns parsed JSON; retries (uncached) if parsing fails."""
    meta = call_llm_json_meta(system_prompt, user_prompt, provider, retries, **kwargs)
    return meta["parsed"]


def call_llm_json_meta(
    system_prompt: str, user_prompt: str, provider: str = "groq", retries: int = 2, **kwargs
) -> dict:
    """Return call_llm_meta's dict plus "parsed" (the JSON) and "attempts"."""
    kwargs.setdefault("json_mode", True)
    last_exc = None
    for attempt in range(retries + 1):
        meta = call_llm_meta(
            system_prompt,
            user_prompt,
            provider,
            # a cached bad answer would just repeat at temperature 0
            use_cache=kwargs.pop("use_cache", True) if attempt == 0 else False,
            **kwargs,
        )
        try:
            return {**meta, "parsed": extract_json(meta["text"]), "attempts": attempt + 1}
        except ValueError as exc:
            last_exc = exc
            if attempt == 0:
                path = _cache_path(
                    {
                        "provider": provider,
                        "model": meta["model"],
                        "system": system_prompt,
                        "user": user_prompt,
                        "temperature": kwargs.get("temperature", 0.0),
                        "json_mode": kwargs.get("json_mode", False),
                    }
                )
                path.unlink(missing_ok=True)  # don't keep the bad answer cached
    raise LLMError(f"{provider} did not return valid JSON after {retries + 1} attempts: {last_exc}")


if __name__ == "__main__":
    import sys

    prov = sys.argv[1] if len(sys.argv) > 1 else "ollama"
    print(
        call_llm(
            "Reply with JSON only.",
            "Return a JSON object containing a greeting.",
            provider=prov,
            json_mode=True,
        )
    )