"""Language model client for Ollama and OpenAI-compatible servers."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass, replace
from typing import Any
from urllib.parse import urlsplit

import requests

from app.simulation import db

logger = logging.getLogger(__name__)

# Settings a person can change while ZELL runs. The server address and key stay
# in the environment so the browser can never point requests somewhere else.
EDITABLE = {
    "model": (str, None, None),
    "temperature": (float, 0.0, 2.0),
    "max_tokens": (int, 100, 4000),
    "concurrency": (int, 1, 32),
}


class LLMError(RuntimeError):
    """The model answered with something unusable."""


class LLMUnavailable(LLMError):
    """The model can't be reached at all, so retrying other agents won't help."""


@dataclass(frozen=True)
class LLMConfig:
    provider: str
    base_url: str
    model: str
    api_key: str = ""
    timeout: int = 1080
    max_tokens: int = 700
    temperature: float = 0.8
    top_p: float = 0.95
    context: int = 4096
    concurrency: int = 4


def config_from_env() -> LLMConfig:
    # An .env file may name a setting and leave it empty.
    def env(name: str, default: str) -> str:
        return os.getenv(name) or default

    provider = env("LLM_PROVIDER", "ollama").lower()
    url = env(
        "LLM_BASE_URL",
        "http://localhost:11434" if provider == "ollama" else "http://localhost:8080",
    )
    return LLMConfig(
        provider=provider,
        # OpenAI-style addresses are often copied with the version on the end.
        base_url=re.sub(r"/v1/?$", "", url.rstrip("/")),
        model=env("LLM_MODEL", "qwen2.5:1.5b-instruct"),
        api_key=env("LLM_API_KEY", ""),
        timeout=int(env("LLM_TIMEOUT", "1080")),
        max_tokens=int(env("LLM_MAX_TOKENS", "700")),
        temperature=float(env("LLM_TEMPERATURE", "0.8")),
        top_p=float(env("LLM_TOP_P", "0.95")),
        context=int(env("LLM_CONTEXT", "4096")),
        concurrency=int(env("LLM_MAX_CONCURRENT", "4")),
    )


def parse_json(text: str) -> dict[str, Any]:
    """Read the first JSON object, ignoring reasoning or prose around it."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    start = text.find("{")
    try:
        if start < 0:
            raise ValueError
        value, _ = json.JSONDecoder(strict=False).raw_decode(text[start:])
        if not isinstance(value, dict):
            raise ValueError
        return value
    except ValueError:
        raise LLMError("The model's answer wasn't valid JSON.") from None


def object_schema(fields: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": fields,
        "required": list(fields),
        "additionalProperties": False,
    }


def _without_lengths(rule: Any) -> Any:
    if isinstance(rule, list):
        return [_without_lengths(r) for r in rule]
    if isinstance(rule, dict):
        return {k: _without_lengths(v) for k, v in rule.items() if k != "maxLength"}
    return rule


_TYPES = {"string": str, "integer": int, "boolean": bool, "array": list}


def _whole(text: str, limit: int) -> str:
    """End a text that ran on at its last whole sentence, or failing that a word."""
    if len(text) < limit:
        return text
    text = text[:limit]
    end = max(text.rfind(mark) for mark in ".!?") + 1
    return text[:end] if end > limit // 4 else text.rpartition(" ")[0] + "…"


def _check(value: dict[str, Any], fields: dict[str, Any]) -> dict[str, Any]:
    """Servers without schema support can return anything, so verify it here."""
    for name, rule in fields.items():
        item = value.get(name)
        kind = _TYPES[rule["type"]]
        if kind is int and isinstance(item, float) and item.is_integer():
            item = value[name] = int(item)
        if not isinstance(item, kind) or (kind is int and isinstance(item, bool)):
            raise LLMError(f"The model's answer has no usable “{name}”.")
        if "enum" in rule and item not in rule["enum"]:
            raise LLMError(f"The model gave an unknown value for “{name}”.")
        if "maxLength" in rule:
            value[name] = _whole(item, rule["maxLength"])
    return {name: value[name] for name in fields}


class LLMService:
    def __init__(self, config: LLMConfig):
        self.config = config
        self._defaults = config
        self._slots = threading.BoundedSemaphore(config.concurrency)
        self._health: tuple[float, dict[str, Any]] = (0.0, {})
        self._modes = ["json_schema", "json_object", None]
        self.download: dict[str, Any] | None = None
        self.calls = 0
        self.seconds = 0.0
        self.output_tokens = 0
        self._lock = threading.Lock()
        self.configure(**db.get_setting("llm", {}))

    # ── Settings ─────────────────────────────────────────────────────────────

    def configure(self, **changes: Any) -> LLMConfig:
        clean = {}
        for name, value in changes.items():
            if name not in EDITABLE or value is None:
                continue
            kind, low, high = EDITABLE[name]
            value = kind(value)
            if low is not None and not low <= value <= high:
                raise ValueError(f"{name.replace('_', ' ')} must be {low} to {high}.")
            if value != "":
                clean[name] = value
        if clean.get("concurrency", self.config.concurrency) != self.config.concurrency:
            self._slots = threading.BoundedSemaphore(clean["concurrency"])
        self.config = replace(self.config, **clean)
        self._health = (0.0, {})
        return self.config

    def save_settings(self, **changes: Any) -> LLMConfig:
        self.configure(**changes)
        keep = {
            name: getattr(self.config, name)
            for name in EDITABLE
            if getattr(self.config, name) != getattr(self._defaults, name)
        }
        db.set_setting("llm", keep)
        return self.config

    def reset_settings(self) -> LLMConfig:
        self.configure(**{name: getattr(self._defaults, name) for name in EDITABLE})
        db.set_setting("llm", {})
        return self.config

    def settings(self) -> dict[str, Any]:
        address = urlsplit(self.config.base_url)
        return {
            **{name: getattr(self.config, name) for name in EDITABLE},
            "provider": self.config.provider,
            "server": f"{address.hostname}:{address.port}"
            if address.port
            else address.hostname,
            "has_key": bool(self.config.api_key),
            "defaults": {name: getattr(self._defaults, name) for name in EDITABLE},
            "limits": {name: limits for name, (_, *limits) in EDITABLE.items()},
            "calls": self.calls,
            "seconds_per_call": round(self.seconds / self.calls, 2)
            if self.calls
            else None,
            "tokens_per_second": round(self.output_tokens / self.seconds, 1)
            if self.seconds
            else None,
        }

    # ── Requests ─────────────────────────────────────────────────────────────

    def _request(self, method: str, path: str, timeout: Any, **kwargs: Any):
        headers = (
            {"Authorization": f"Bearer {self.config.api_key}"}
            if self.config.api_key
            else {}
        )
        try:
            return requests.request(
                method,
                self.config.base_url + path,
                headers=headers,
                timeout=timeout,
                **kwargs,
            )
        except requests.ReadTimeout:
            seconds = timeout[1] if isinstance(timeout, tuple) else timeout
            raise LLMUnavailable(
                f"The model server took longer than {seconds} seconds to answer."
            ) from None
        except requests.RequestException:
            raise LLMUnavailable(
                f"Can't reach the model server at {self.settings()['server']}."
            ) from None

    def _problem(self, response: requests.Response, model: str = "") -> LLMError:
        try:
            detail = response.json().get("error")
            detail = detail.get("message") if isinstance(detail, dict) else detail
        except (ValueError, AttributeError):
            detail = None
        detail = str(detail or response.reason or "no details")[:300]
        code = response.status_code
        if code == 404:
            return LLMUnavailable(
                f"“{model or self.config.model}” isn't available on the model server."
            )
        if code in (401, 403):
            return LLMUnavailable("The model server rejected the API key.")
        if code in (402, 429) or code >= 500:
            return LLMUnavailable(f"The model server refused the request: {detail}")
        return LLMError(f"The model server returned an error: {detail}")

    def _read(self, reply: requests.Response, model: str = "") -> dict[str, Any]:
        """What a server answered, or a problem that says what is wrong with it."""
        try:
            data = reply.json()
        except ValueError:
            data = None
        # Some servers report a wrong address or a full queue with status 200.
        if not reply.ok or (isinstance(data, dict) and data.get("error")):
            raise self._problem(reply, model)
        if not isinstance(data, dict):
            raise LLMUnavailable(
                f"The server at {self.settings()['server']} isn't a model server."
            )
        return data

    def _ollama(
        self, messages: list, options: dict, schema: dict | None
    ) -> tuple[str, int]:
        body = {
            "model": options["model"],
            "messages": messages,
            "stream": False,
            "think": False,
            "options": {
                "temperature": options["temperature"],
                "top_p": options["top_p"],
                "num_predict": options["max_tokens"],
                "num_ctx": self.config.context,
            },
        }
        if schema:
            body["format"] = schema
        if options["seed"] is not None:
            body["options"]["seed"] = options["seed"]
        reply = self._request("POST", "/api/chat", (5, self.config.timeout), json=body)
        data = self._read(reply, options["model"])
        text = (data.get("message") or {}).get("content") or ""
        return text, data.get("eval_count", 0)

    def _openai(
        self, messages: list, options: dict, schema: dict | None
    ) -> tuple[str, int]:
        body = {
            "model": options["model"],
            "messages": messages,
            "temperature": options["temperature"],
            "top_p": options["top_p"],
            "max_tokens": options["max_tokens"],
        }
        if options["seed"] is not None:
            body["seed"] = options["seed"]
        while True:
            mode = self._modes[0] if schema else None
            if mode == "json_schema":
                # Strict mode elsewhere refuses length limits. They are applied to the reply.
                shape = {
                    "name": "reply",
                    "schema": _without_lengths(schema),
                    "strict": True,
                }
                body["response_format"] = {"type": mode, "json_schema": shape}
            elif mode:
                body["response_format"] = {"type": mode}
            else:
                body.pop("response_format", None)
            reply = self._request(
                "POST", "/v1/chat/completions", (5, self.config.timeout), json=body
            )
            if reply.status_code == 400 and "max_completion_tokens" in reply.text:
                body["max_completion_tokens"] = body.pop("max_tokens", 700)
                continue
            # Not every server supports schemas. Remember what this one accepts.
            if reply.status_code in (400, 422) and mode:
                self._modes = self._modes[1:]
                continue
            data = self._read(reply, options["model"])
            first = (data.get("choices") or [{}])[0]
            text = (first.get("message") or {}).get("content") or ""
            return text, (data.get("usage") or {}).get("completion_tokens", 0)

    def generate(
        self,
        system_prompt: str,
        user_message: str,
        *,
        model: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        top_p: float | None = None,
        seed: int | None = None,
        schema: dict[str, Any] | None = None,
        history: list[tuple[str, str]] = [],
    ) -> str:
        """Ask the model. Raises LLMError instead of returning an empty answer."""
        cfg = self.config
        messages = [{"role": "system", "content": system_prompt}]
        for question, answer in history:
            messages.append({"role": "user", "content": question})
            messages.append({"role": "assistant", "content": answer})
        messages.append({"role": "user", "content": user_message})
        options = {
            "model": model or cfg.model,
            "max_tokens": max_tokens or cfg.max_tokens,
            "temperature": cfg.temperature if temperature is None else temperature,
            "top_p": cfg.top_p if top_p is None else top_p,
            "seed": seed,
        }
        call = self._ollama if cfg.provider == "ollama" else self._openai
        with self._slots:
            started = time.monotonic()
            text, tokens = call(messages, options, schema)
            elapsed = time.monotonic() - started
        with self._lock:
            self.calls += 1
            self.seconds += elapsed
            self.output_tokens += tokens
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
        if not text:
            raise LLMError("The model returned an empty answer.")
        return text

    def generate_json(
        self,
        system_prompt: str,
        user_message: str,
        fields: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Ask for an object with exactly these fields, retrying once if unusable."""
        seed = kwargs.pop("seed", None)
        for attempt in range(2):
            try:
                text = self.generate(
                    system_prompt,
                    user_message,
                    schema=object_schema(fields),
                    seed=None if seed is None else (seed + attempt) % 2**31,
                    **kwargs,
                )
                return _check(parse_json(text), fields)
            except LLMUnavailable:
                raise
            except LLMError:
                if attempt:
                    raise
        raise AssertionError("unreachable")

    # ── Models ───────────────────────────────────────────────────────────────

    def list_models(self) -> list[dict[str, Any]]:
        if self.config.provider == "ollama":
            data = self._read(self._request("GET", "/api/tags", 5))
            return [
                {
                    "name": m["name"],
                    "size_bytes": m.get("size"),
                    "parameters": (m.get("details") or {}).get("parameter_size"),
                }
                for m in data.get("models") or []
            ]
        data = self._read(self._request("GET", "/v1/models", 5))
        return [{"name": m["id"]} for m in data.get("data") or []]

    def health_check(self) -> dict[str, Any]:
        """Report whether answers are possible right now. Briefly cached."""
        checked, result = self._health
        if time.monotonic() - checked < (
            10 if result.get("status") == "healthy" else 3
        ):
            return {**result, "download": self.download}
        base = {"provider": self.config.provider, "model": self.config.model}
        try:
            names = {m["name"] for m in self.list_models()}
            wanted = self.config.model
            # Some OpenAI-compatible servers list nothing; that isn't a failure.
            ready = wanted in names or f"{wanted}:latest" in names or not names
            if self.config.provider == "ollama" and not names:
                ready = False
            result = {
                **base,
                "status": "healthy" if ready else "missing_model",
                "detail": None if ready else f"“{wanted}” isn't installed.",
            }
        except LLMError as error:
            result = {**base, "status": "unhealthy", "detail": str(error)}
        self._health = (time.monotonic(), result)
        return {**result, "download": self.download}

    def pull(self, name: str) -> None:
        """Download an Ollama model in the background."""
        if self.config.provider != "ollama":
            raise ValueError("Models can only be downloaded through Ollama.")
        if self.download and self.download["status"] == "downloading":
            raise ValueError(f"“{self.download['model']}” is still downloading.")
        self.download = {
            "model": name,
            "status": "downloading",
            "percent": 0,
            "error": None,
        }
        threading.Thread(
            target=self._pull, args=(name, self.download), daemon=True
        ).start()

    def _pull(self, name: str, state: dict[str, Any]) -> None:
        try:
            with self._request(
                "POST", "/api/pull", (5, 120), json={"model": name}, stream=True
            ) as reply:
                if not reply.ok:
                    raise self._problem(reply)
                for line in reply.iter_lines():
                    event = json.loads(line or "{}")
                    if event.get("error"):
                        raise LLMError(str(event["error"])[:300])
                    if event.get("total"):
                        state["percent"] = round(
                            100 * event.get("completed", 0) / event["total"]
                        )
            state.update(status="done", percent=100)
            self._health = (0.0, {})
        except (LLMError, ValueError, requests.RequestException) as error:
            logger.warning("Model download failed: %s", error)
            state.update(
                status="failed", error=str(error) or "The download was interrupted."
            )


_service: LLMService | None = None


def get_llm() -> LLMService:
    global _service
    if _service is None:
        _service = LLMService(config_from_env())
    return _service
