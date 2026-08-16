"""Thin Anthropic SDK wrapper for story_intelligence's LLM calls.

Single import site for the `anthropic` package -- callers depend on this
module, not on `anthropic` directly, mirroring how `settings/db.py` is the
single Mongo client import site.
"""

from functools import lru_cache
from typing import TypeVar

import anthropic
from pydantic import BaseModel

from settings import Config

ResponseModelT = TypeVar("ResponseModelT", bound=BaseModel)


class LLMRefusalError(RuntimeError):
    """The model declined to produce output (stop_reason == 'refusal')."""


class LLMEmptyResponseError(RuntimeError):
    """The model returned no parseable text content block."""


class LLMNotConfiguredError(RuntimeError):
    """ANTHROPIC_API_KEY is unset -- LLM-backed features are disabled.

    Deliberately raised before ever touching the Anthropic SDK, so this
    surfaces as one clear message instead of the SDK's own
    "Could not resolve authentication method" TypeError deep in its request
    building -- both to callers/tests and, via api/app.py's catch-all
    exception handler, to the frontend.
    """


@lru_cache(maxsize=1)
def _client() -> anthropic.Anthropic:
    # Lazy/cached construction: importing this module must not require
    # ANTHROPIC_API_KEY to be set -- tests inject a fake extractor and never
    # reach this function.
    return anthropic.Anthropic(api_key=Config.ANTHROPIC_API_KEY)


def call_structured(
    *,
    system_prompt: str,
    user_payload: str,
    response_model: type[ResponseModelT],
    model: str | None = None,
    max_tokens: int = 8000,
) -> ResponseModelT:
    """Single-shot structured-output call.

    Raises `LLMRefusalError` on model refusal, `LLMEmptyResponseError` if the
    response has no parseable text block, and otherwise propagates whatever
    the SDK raises (including pydantic `ValidationError` on schema-invalid
    output) -- callers run inside `ContextWorker`'s per-job try/except, which
    already treats any exception as a failed, retryable job.
    """
    if not Config.ANTHROPIC_API_KEY:
        raise LLMNotConfiguredError(
            "ANTHROPIC_API_KEY is not set -- LLM-backed fact extraction is disabled in this environment."
        )
    response = _client().messages.parse(
        model=model or Config.FACT_EXTRACTION_MODEL,
        max_tokens=max_tokens,
        system=[{"type": "text", "text": system_prompt, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": user_payload}],
        output_format=response_model,
    )
    if response.stop_reason == "refusal":
        raise LLMRefusalError(f"model refused to extract facts: {response.stop_reason!r} details={response.stop_details!r}")
    parsed = next((block.parsed_output for block in response.content if getattr(block, "type", None) == "text"), None)
    if parsed is None:
        raise LLMEmptyResponseError(f"no parseable text content block in response (stop_reason={response.stop_reason!r})")
    return parsed
