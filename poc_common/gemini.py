from __future__ import annotations
import time
from dataclasses import dataclass
from typing import Any, Optional


def approx_token_count(text: str) -> int:
    return max(1, len(text) // 4)


def parse_usage(usage: Any) -> tuple[int, int, int, int]:
    return (
        getattr(usage, "prompt_token_count", 0) or 0,
        getattr(usage, "cached_content_token_count", 0) or 0,
        getattr(usage, "candidates_token_count", 0) or 0,
        getattr(usage, "total_token_count", 0) or 0,
    )


@dataclass
class CallResult:
    text: str
    prompt_tokens: int
    cached_tokens: int
    candidates_tokens: int
    total_tokens: int
    ttft_s: float
    latency_s: float


def get_client(api_key: str):
    from google import genai
    return genai.Client(api_key=api_key)


def create_cache(client, model: str, static_block: str, ttl_seconds: int = 3600,
                 system_instruction: Optional[str] = None) -> str:
    from google.genai import types
    cache = client.caches.create(
        model=model,
        config=types.CreateCachedContentConfig(
            contents=[static_block],
            system_instruction=system_instruction,
            ttl=f"{ttl_seconds}s",
        ),
    )
    return cache.name


def generate(client, model: str, prompt: str, cached_content: Optional[str] = None,
             response_json: bool = True) -> CallResult:
    """Streaming call so we can capture true time-to-first-token."""
    from google.genai import types
    cfg = types.GenerateContentConfig(
        cached_content=cached_content,
        response_mime_type="application/json" if response_json else None,
    )
    t0 = time.perf_counter()
    ttft = None
    chunks: list[str] = []
    usage = None
    for chunk in client.models.generate_content_stream(model=model, contents=prompt, config=cfg):
        if ttft is None:
            ttft = time.perf_counter() - t0
        if chunk.text:
            chunks.append(chunk.text)
        if getattr(chunk, "usage_metadata", None):
            usage = chunk.usage_metadata
    latency = time.perf_counter() - t0
    p, c, cand, tot = parse_usage(usage) if usage else (0, 0, 0, 0)
    return CallResult("".join(chunks), p, c, cand, tot, ttft or latency, latency)
