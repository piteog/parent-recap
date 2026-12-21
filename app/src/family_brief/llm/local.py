"""A model on the Household's own network, through Ollama (local-only mode, local_only.py).

What Ollama does quietly and this doesn't let pass: a prompt over the context window is cut without
an error, so the window is asked for by the prompt's size and a cut one fails the call; and a model
with `remote_host` runs on ollama.com though it's asked for on this computer, so it is refused."""
from __future__ import annotations

from typing import Any

import requests

from .. import local_only
from ..config import LLMConfig
from . import parse, retry
from .backend import Finding, LLMReply

REPLY_TOKENS = 6000
STEP = 8192  # windows are asked for in steps, so nights of about the same size reload nothing
# UTF-8 bytes to a token, on the low side: Finnish takes more tokens than English.
BYTES_PER_TOKEN = 2.6


class LocalError(RuntimeError):
    """The model on the Household's network didn't write a reply."""


def window(prompt_bytes: int, most: int) -> int:
    """The context window for a prompt of `prompt_bytes`, in tokens, at most `most`."""
    need = int(prompt_bytes / BYTES_PER_TOKEN) + REPLY_TOKENS
    return min(-(-need // STEP) * STEP, most)


class Local:
    name = "local"
    display_name = "The local model"

    def __init__(self, llm: LLMConfig) -> None:
        self._url = llm.local_url.rstrip("/")
        self._model = llm.model or llm.local_model
        self._most = llm.local_context

    @property
    def probe_host(self) -> str:
        return ""  # on this network: there is no internet host to wait for

    def program(self) -> str | None:
        return None

    def install_hint(self) -> str:
        return f"install Ollama and run: ollama pull {self._model}"

    def install_line(self) -> str | None:
        return None

    def program_env(self) -> dict[str, str]:
        return {}

    def test_token(self, token: str) -> str | None:
        return "a local model has no token"

    def _post(self, path: str, body: dict[str, Any], timeout: float) -> requests.Response:
        try:
            # A redirect could lead off the network; the guard would refuse it, and this says so.
            return requests.post(self._url + path, json=body, timeout=timeout, allow_redirects=False)
        except requests.Timeout:
            raise TimeoutError(f"the model at {self._url} didn't answer within {timeout:g}s") from None
        except requests.RequestException as e:
            raise LocalError(f"couldn't reach the model at {self._url} ({type(e).__name__})") from None

    def _ready(self) -> None:
        """Raises LocalError unless the model is there and runs where it's asked."""
        if not local_only.own_url(self._url):
            raise LocalError("llm.local_url isn't on your own network")
        shown = self._post("/api/show", {"model": self._model}, 30)
        if shown.status_code == 404:
            raise LocalError(f"{self._model} isn't there: run ollama pull {self._model}")
        if shown.status_code != 200:
            raise LocalError(f"the model at {self._url} answered HTTP {shown.status_code}")
        about = shown.json()
        if about.get("remote_host") or about.get("remote_model"):
            raise LocalError(f"{self._model} is a cloud model, which would send the messages to ollama.com")

    def run(self, prompt: str, system_prompt: str, timeout: int, budget: int) -> LLMReply:
        self._ready()
        size = len(prompt.encode()) + len(system_prompt.encode())
        context = window(size, self._most)
        body = {"model": self._model, "stream": False, "format": "json", "think": False,
                "keep_alive": "2m",  # the translations follow; then its memory is given back
                "options": {"temperature": 0, "num_ctx": context, "num_predict": REPLY_TOKENS},
                "messages": [{"role": "system", "content": system_prompt},
                             {"role": "user", "content": prompt}]}
        what = f"{self._model} at {self._url} (prompt: {size} B, window: {context})"
        response, waited = retry.with_retry(
            lambda: self._post("/api/chat", body, timeout),
            lambda r: "busy" if r.status_code == 503 else None, timeout, what, budget)
        if response.status_code != 200:
            raise LocalError(f"the model answered HTTP {response.status_code}")
        reply = response.json()
        read, wrote = int(reply.get("prompt_eval_count") or 0), int(reply.get("eval_count") or 0)
        if reply.get("done_reason") == "length" or read + wrote >= context:
            raise LocalError(f"the night didn't fit the model's window ({read} + {wrote} of {context} "
                             "tokens): raise llm.local_context")
        text = (reply.get("message") or {}).get("content") or ""
        if not text.strip():
            raise LocalError("the model's reply is empty")
        data, repaired = parse.model_json(text)
        return LLMReply(data, text, {"input": read, "cache_write": 0, "cached_input": 0, "output": wrote},
                        repaired, waited, self._model)

    def check(self) -> list[Finding]:
        try:
            self._ready()
        except (LocalError, TimeoutError) as e:
            return [Finding("fail", "local", str(e))]
        return [Finding("ok", "local", f"{self._model} is ready at {self._url}")]
