"""
Shared utilities: JSON extraction from LLM responses, timing, etc.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any, Dict

from logging_config import get_logger

logger = get_logger("utils")


# ─────────────────────────────────────────────────────────────────────────────
# JSON extraction
# ─────────────────────────────────────────────────────────────────────────────

def extract_json(result: Dict[str, Any]) -> Dict[str, Any]:
    """
    Robustly extract a JSON dict from an LLM result dict.

    Tries in order:
      1. result["parsed"]        — structured output from the gateway
      2. json.loads(text)        — the whole text is JSON
      3. ```json ... ``` block   — fenced code block
      4. first {...} in text     — bare JSON object

    Raises ValueError if all strategies fail.
    """
    # 1. Gateway-provided parsed object
    parsed = result.get("parsed")
    if parsed and isinstance(parsed, dict):
        logger.debug("extract_json: used result['parsed']")
        return parsed

    text: str = result.get("text", "")
    if not text:
        raise ValueError("LLM result has neither 'parsed' nor 'text'")

    # 2. Entire text is JSON
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            logger.debug("extract_json: json.loads(text) succeeded")
            return data
    except json.JSONDecodeError:
        pass

    # 3. ```json ... ``` fenced block
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if m:
        try:
            data = json.loads(m.group(1))
            if isinstance(data, dict):
                logger.debug("extract_json: extracted from ```json block")
                return data
        except json.JSONDecodeError:
            pass

    # 4. First bare {...} block
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if m:
        try:
            data = json.loads(m.group(0))
            if isinstance(data, dict):
                logger.debug("extract_json: extracted first {...} block")
                return data
        except json.JSONDecodeError:
            pass

    raise ValueError(
        f"Cannot extract JSON from LLM response (first 300 chars): {text[:300]}"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Timing helper
# ─────────────────────────────────────────────────────────────────────────────

class Timer:
    """Context manager that records elapsed seconds."""

    def __init__(self) -> None:
        self.elapsed: float = 0.0

    def __enter__(self) -> "Timer":
        self._start = time.perf_counter()
        return self

    def __exit__(self, *_: Any) -> None:
        self.elapsed = time.perf_counter() - self._start


# ─────────────────────────────────────────────────────────────────────────────
# Token / usage helper
# ─────────────────────────────────────────────────────────────────────────────

def log_llm_call(
    logger_: Any,
    module: str,
    auto_route: str | None,
    result: Dict[str, Any],
    elapsed: float,
) -> None:
    """Log standard LLM call metadata (provider, tokens, latency)."""
    provider = result.get("provider", "unknown")
    model = result.get("model", "unknown")
    in_tok = result.get("input_tokens", "?")
    out_tok = result.get("output_tokens", "?")
    router = result.get("router_decision")
    router_info = f" router_tier={router['tier']}" if router else ""
    logger_.info(
        "[%s] LLM call | route=%s provider=%s model=%s "
        "tokens(in=%s out=%s) latency=%.2fs%s",
        module,
        auto_route or "default",
        provider,
        model,
        in_tok,
        out_tok,
        elapsed,
        router_info,
    )
