"""Abstração de provedores de LLM e adaptador leve Gemini (Interactions API)."""

from __future__ import annotations

import json
import os
import re
from typing import Any, Protocol, runtime_checkable

DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"

_CODE_FENCE_PATTERN = re.compile(
    r"^\s*```(?:json)?\s*\r?\n?(.*?)\r?\n?```\s*$",
    flags=re.IGNORECASE | re.DOTALL,
)


class LLMProviderError(RuntimeError):
    """Erro de configuração ou comunicação com o provedor de IA."""


@runtime_checkable
class LLMProvider(Protocol):
    """Protocolo mínimo para provedores que retornam texto JSON estruturado."""

    def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        json_schema: dict[str, Any] | None = None,
    ) -> str:
        """Gera uma resposta JSON a partir de instruções de sistema e entrada compacta."""


class GeminiProvider:
    """Adaptador oficial baseado na Interactions API do SDK google-genai."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str = DEFAULT_GEMINI_MODEL,
        client: Any | None = None,
    ) -> None:
        clean_model = model.strip()
        if not clean_model:
            raise LLMProviderError("O nome do modelo Gemini não pode ser vazio.")
        self.api_key = api_key
        self.model = clean_model
        self._client = client

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client

        resolved_key = (self.api_key or os.environ.get("GEMINI_API_KEY", "")).strip()
        if not resolved_key:
            raise LLMProviderError(
                "Variável de ambiente GEMINI_API_KEY ausente. "
                "Defina GEMINI_API_KEY antes de acionar recursos de IA."
            )

        try:
            from google import genai
        except ImportError as exc:
            raise LLMProviderError(
                "SDK 'google-genai' não encontrado. Instale a dependência 'google-genai'."
            ) from exc

        self._client = genai.Client(api_key=resolved_key)
        return self._client

    def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        json_schema: dict[str, Any] | None = None,
    ) -> str:
        """Executa chamada via Interactions API retornando o texto JSON produzido."""
        client = self._get_client()
        kwargs: dict[str, Any] = {
            "model": self.model,
            "system_instruction": system_prompt,
            "input": user_prompt,
            "store": False,
        }
        if json_schema is not None:
            kwargs["response_format"] = {
                "type": "text",
                "mime_type": "application/json",
                "schema": json_schema,
            }

        try:
            interaction = client.interactions.create(**kwargs)
        except LLMProviderError:
            raise
        except Exception as exc:
            raise LLMProviderError(
                f"Falha na chamada ao provedor Gemini ({self.model}): {exc}"
            ) from exc

        return str(interaction.output_text or "")


def parse_json_object(raw_text: str) -> dict[str, Any]:
    """Extrai e valida um objeto JSON, removendo cercas markdown opcionais."""
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise ValueError("Resposta JSON vazia recebida do provedor de IA.")

    cleaned = raw_text.strip()
    match = _CODE_FENCE_PATTERN.match(cleaned)
    if match is not None:
        cleaned = match.group(1).strip()

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Falha ao fazer parse do JSON retornado pela IA: {exc.msg}.") from exc

    if not isinstance(parsed, dict):
        raise ValueError("A resposta da IA deve ser um objeto JSON na raiz.")

    return parsed
