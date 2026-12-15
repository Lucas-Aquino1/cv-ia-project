"""Testes unitários para modelos de domínio, normalização de URL e carregamento de configuração."""

from __future__ import annotations

from pathlib import Path

import pytest

from cv_copilot.core import AppConfig, JobRecord, JobStatus, load_config, normalize_url


@pytest.mark.unit
def test_load_config_reads_example_yaml_directly() -> None:
    """Carrega config.example.yaml diretamente e valida campos principais."""
    repo_root = Path(__file__).resolve().parents[2]
    example_path = repo_root / "config" / "config.example.yaml"

    cfg = load_config(example_path)

    assert isinstance(cfg, AppConfig)
    assert cfg.language_default == "pt-BR"
    assert cfg.paths.database == Path("data/tracker.db")
    assert cfg.paths.spreadsheet == Path("data/vagas.xlsx")
    assert cfg.paths.applications_dir == Path("applications")
    assert cfg.paths.playwright_profile == Path("data/playwright_profile")
    assert cfg.profiles["pt-BR"] == Path("profiles/master_profile.pt.yaml")
    assert cfg.templates["en"] == Path("templates/cv_template.en.docx")
    assert cfg.pdf.converter == "auto"
    assert cfg.ai.provider == "gemini"
    assert cfg.ai.require_confirmation is True
    assert cfg.source_path == example_path


@pytest.mark.unit
def test_load_config_falls_back_to_example_when_config_yaml_missing(tmp_path: Path) -> None:
    """Usa config.example.yaml como fallback seguro quando config.yaml não existe."""
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    example_file = config_dir / "config.example.yaml"
    example_file.write_text(
        """language_default: "en"
paths:
  database: "data/custom.db"
  spreadsheet: "data/custom.xlsx"
  applications_dir: "applications"
  playwright_profile: "data/playwright"
profiles:
  en: "profiles/master_profile.en.yaml"
templates:
  en: "templates/cv_template.en.docx"
pdf:
  converter: "libreoffice"
statuses:
  - "Salva"
  - "Candidatura Enviada"
ai:
  provider: "gemini"
  model: "gemini-2.5-flash"
  require_confirmation: true
""",
        encoding="utf-8",
    )

    cfg = load_config(config_dir / "config.yaml")

    assert cfg.language_default == "en"
    assert cfg.paths.database == Path("data/custom.db")
    assert cfg.pdf.converter == "libreoffice"
    assert cfg.statuses == [JobStatus.SALVA, JobStatus.CANDIDATURA_ENVIADA]
    assert cfg.source_path == example_file


@pytest.mark.unit
def test_load_config_prefers_config_yaml_over_example_when_present(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Prioriza config/config.yaml do diretório atual quando presente."""
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "config.example.yaml").write_text(
        'language_default: "pt-BR"\nstatuses:\n  - "Salva"\n',
        encoding="utf-8",
    )
    local_config = config_dir / "config.yaml"
    local_config.write_text(
        'language_default: "en"\nstatuses:\n  - "Salva"\n  - "Proposta"\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)

    cfg = load_config()

    assert cfg.language_default == "en"
    assert cfg.statuses == [JobStatus.SALVA, JobStatus.PROPOSTA]
    assert cfg.source_path == local_config


@pytest.mark.unit
def test_load_config_validates_all_expected_statuses() -> None:
    """Confirma que todos os 11 status do pipeline correspondem ao config.example.yaml."""
    repo_root = Path(__file__).resolve().parents[2]
    cfg = load_config(repo_root / "config" / "config.example.yaml")

    expected = [
        JobStatus.SALVA,
        JobStatus.CANDIDATURA_ENVIADA,
        JobStatus.EM_ANALISE,
        JobStatus.TESTE_CASE,
        JobStatus.ENTREVISTA_RH,
        JobStatus.ENTREVISTA_TECNICA,
        JobStatus.PROPOSTA,
        JobStatus.REJEITADA,
        JobStatus.ENCERRADA,
        JobStatus.SEM_RESPOSTA,
        JobStatus.REQUER_ACAO_MANUAL,
    ]
    assert cfg.statuses == expected
    assert [status.value for status in expected] == [
        "Salva",
        "Candidatura Enviada",
        "Em Análise",
        "Teste/Case",
        "Entrevista RH",
        "Entrevista Técnica",
        "Proposta",
        "Rejeitada",
        "Encerrada",
        "Sem Resposta (Ghosting)",
        "Requer Ação Manual",
    ]


@pytest.mark.unit
def test_load_config_rejects_invalid_status(tmp_path: Path) -> None:
    """Lança ValueError quando o YAML contém um status desconhecido."""
    bad_cfg = tmp_path / "config.yaml"
    bad_cfg.write_text(
        'language_default: "pt-BR"\nstatuses:\n  - "Status Inexistente"\n',
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Status Inexistente"):
        load_config(bad_cfg)


@pytest.mark.unit
def test_load_config_raises_when_missing_without_fallback(tmp_path: Path) -> None:
    """Lança FileNotFoundError quando nem o arquivo nem fallback existem."""
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / "inexistente.yaml")


@pytest.mark.unit
@pytest.mark.parametrize(
    ("raw_url", "expected"),
    [
        (
            "https://Example.COM/jobs/123/?utm_source=linkedin&utm_medium=social",
            "https://example.com/jobs/123",
        ),
        (
            "https://boards.greenhouse.io/acme/jobs/42?gh_jid=42&fbclid=abc123&gclid=xyz#apply",
            "https://boards.greenhouse.io/acme/jobs/42?gh_jid=42",
        ),
        (
            "  https://company.gupy.io/jobs/999///?utm_campaign=spring  ",
            "https://company.gupy.io/jobs/999",
        ),
        (
            "https://lever.co/acme/",
            "https://lever.co/acme",
        ),
        (
            "https://acme.com/",
            "https://acme.com",
        ),
        ("", ""),
    ],
)
def test_normalize_url_removes_tracking_fragments_and_trailing_slash(
    raw_url: str, expected: str
) -> None:
    """Remove parâmetros utm_*, fbclid, gclid, fragmentos e barras finais na URL."""
    assert normalize_url(raw_url) == expected


@pytest.mark.unit
def test_job_record_defaults_and_status_coercion() -> None:
    """Valida criação de JobRecord com valores padrão e coerção de status string."""
    job = JobRecord(
        empresa="Acme Corp",
        cargo="Backend Engineer",
        status="Em Análise",  # type: ignore[arg-type]
        url="https://acme.com/jobs/1",
    )

    assert job.status is JobStatus.EM_ANALISE
    assert job.idioma == "pt-BR"
    assert job.id == ""
    assert job.score_ats is None
