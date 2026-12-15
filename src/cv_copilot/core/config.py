"""Carregamento e validação de configuração YAML do CV Copilot."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from cv_copilot.core.models import JobStatus


@dataclass(frozen=True)
class PathsConfig:
    """Caminhos locais configurados para banco, planilha e artefatos."""

    database: Path = Path("data/tracker.db")
    spreadsheet: Path = Path("data/vagas.xlsx")
    applications_dir: Path = Path("applications")
    playwright_profile: Path = Path("data/playwright_profile")


@dataclass(frozen=True)
class PdfConfig:
    """Configuração do conversor .docx para .pdf."""

    converter: str = "auto"


@dataclass(frozen=True)
class AiConfig:
    """Configuração da camada semântica opcional de IA."""

    provider: str = "gemini"
    model: str = "gemini-3.8-flash"
    require_confirmation: bool = True


@dataclass(frozen=True)
class AppConfig:
    """Configuração principal tipada da aplicação."""

    language_default: str = "pt-BR"
    paths: PathsConfig = field(default_factory=PathsConfig)
    profiles: dict[str, Path] = field(default_factory=dict)
    templates: dict[str, Path] = field(default_factory=dict)
    pdf: PdfConfig = field(default_factory=PdfConfig)
    statuses: list[JobStatus] = field(default_factory=lambda: list(JobStatus))
    ai: AiConfig = field(default_factory=AiConfig)
    source_path: Path | None = None


def _resolve_config_path(path: Path | None) -> Path:
    """Resolve o caminho do arquivo YAML aplicando fallback para config.example.yaml."""
    if path is not None:
        candidate = Path(path)
        if candidate.exists():
            return candidate
        if candidate.name == "config.yaml":
            fallback = candidate.parent / "config.example.yaml"
            if fallback.exists():
                return fallback
        raise FileNotFoundError(f"Arquivo de configuração não encontrado: {candidate}")

    search_dirs = [
        Path.cwd() / "config",
        Path(__file__).resolve().parents[3] / "config",
    ]
    for config_dir in search_dirs:
        primary = config_dir / "config.yaml"
        if primary.exists():
            return primary
        example = config_dir / "config.example.yaml"
        if example.exists():
            return example

    raise FileNotFoundError(
        "Nenhum arquivo config/config.yaml ou config/config.example.yaml encontrado."
    )


def _parse_statuses(raw_statuses: Any) -> list[JobStatus]:
    if raw_statuses is None:
        return list(JobStatus)
    if not isinstance(raw_statuses, list):
        raise ValueError("Campo 'statuses' deve ser uma lista de status válidos.")
    return [JobStatus(str(item)) for item in raw_statuses]


def load_config(path: Path | None = None) -> AppConfig:
    """Carrega config/config.yaml com fallback seguro para config/config.example.yaml."""
    resolved = _resolve_config_path(path)
    raw_data = yaml.safe_load(resolved.read_text(encoding="utf-8")) or {}
    if not isinstance(raw_data, dict):
        raise ValueError(f"Conteúdo YAML inválido em {resolved}: esperado mapeamento.")

    raw_paths = raw_data.get("paths") or {}
    paths = PathsConfig(
        database=Path(raw_paths.get("database", "data/tracker.db")),
        spreadsheet=Path(raw_paths.get("spreadsheet", "data/vagas.xlsx")),
        applications_dir=Path(raw_paths.get("applications_dir", "applications")),
        playwright_profile=Path(raw_paths.get("playwright_profile", "data/playwright_profile")),
    )

    profiles = {
        str(lang): Path(str(file_path))
        for lang, file_path in (raw_data.get("profiles") or {}).items()
    }
    templates = {
        str(lang): Path(str(file_path))
        for lang, file_path in (raw_data.get("templates") or {}).items()
    }

    raw_pdf = raw_data.get("pdf") or {}
    pdf = PdfConfig(converter=str(raw_pdf.get("converter", "auto")))

    raw_ai = raw_data.get("ai") or {}
    ai = AiConfig(
        provider=str(raw_ai.get("provider", "gemini")),
        model=str(raw_ai.get("model", "gemini-3.8-flash")),
        require_confirmation=bool(raw_ai.get("require_confirmation", True)),
    )

    statuses = _parse_statuses(raw_data.get("statuses"))

    return AppConfig(
        language_default=str(raw_data.get("language_default", "pt-BR")),
        paths=paths,
        profiles=profiles,
        templates=templates,
        pdf=pdf,
        statuses=statuses,
        ai=ai,
        source_path=resolved,
    )
