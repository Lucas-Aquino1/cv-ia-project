"""Adaptador leve de IA (Gemini Free Tier) com validação anti-alucinação."""

from __future__ import annotations

from cv_copilot.ai.provider import (
    DEFAULT_GEMINI_MODEL,
    GeminiProvider,
    LLMProvider,
    LLMProviderError,
    parse_json_object,
)
from cv_copilot.ai.tailor import (
    TailorResult,
    TailorValidationError,
    build_compact_tailor_payload,
    generate_tailored_patch,
)

__all__ = [
    "DEFAULT_GEMINI_MODEL",
    "GeminiProvider",
    "LLMProvider",
    "LLMProviderError",
    "TailorResult",
    "TailorValidationError",
    "build_compact_tailor_payload",
    "generate_tailored_patch",
    "parse_json_object",
]
