from __future__ import annotations


def approx_token_count(text: str) -> int:
    """Rough offline estimate (~4 chars/token). For billed truth use the SDK in POC 1."""
    return max(1, len(text) // 4)
