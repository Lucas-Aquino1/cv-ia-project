"""Adaptador leve de IA (Gemini Free Tier) com validação anti-alucinação."""

from __future__ import annotations

from cv_copilot.ai.classifier import (
    EmailAiClassification,
    UnstructuredJobExtraction,
    classify_ambiguous_email,
    extract_unstructured_job,
)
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
    "EmailAiClassification",
    "GeminiProvider",
    "LLMProvider",
    "LLMProviderError",
    "TailorResult",
    "TailorValidationError",
    "UnstructuredJobExtraction",
    "build_compact_tailor_payload",
    "classify_ambiguous_email",
    "extract_unstructured_job",
    "generate_tailored_patch",
    "parse_json_object",
]
