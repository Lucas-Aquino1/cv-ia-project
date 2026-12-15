"""Testes de integração para renderização docxtpl, conversão PDF e auditoria."""

from __future__ import annotations

from pathlib import Path

import pytest

from cv_copilot.resume import (
    AtsReport,
    audit_existing_resume,
    convert_docx_to_pdf,
    extract_resume_text,
    load_master_profile,
    load_synonyms,
    render_resume_docx,
    validate_cv_patch,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_PROFILE_PATH = REPO_ROOT / "profiles" / "master_profile.example.yaml"
SYNONYMS_PATH = REPO_ROOT / "config" / "synonyms.yaml"
EXAMPLE_TEMPLATE_PATH = REPO_ROOT / "templates" / "cv_template.example.docx"


def _write_minimal_pdf_with_text(pdf_path: Path, text: str) -> None:
    """Cria um arquivo PDF 1.4 válido com uma única linha de texto legível pelo pypdf."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream_body = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET\n".encode("latin-1")

    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n"
        ),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        (
            f"5 0 obj\n<< /Length {len(stream_body)} >>\nstream\n".encode("ascii")
            + stream_body
            + b"endstream\nendobj\n"
        ),
    ]

    header = b"%PDF-1.4\n"
    offsets: list[int] = []
    body = bytearray(header)
    for obj in objects:
        offsets.append(len(body))
        body.extend(obj)

    xref_pos = len(body)
    body.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    body.extend(b"0000000000 65535 f \n")
    for offset in offsets:
        body.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    body.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )
    pdf_path.write_bytes(bytes(body))


@pytest.mark.integration
def test_example_template_exists_with_anonymous_jinja_placeholders() -> None:
    assert EXAMPLE_TEMPLATE_PATH.exists()

    raw_text = extract_resume_text(EXAMPLE_TEMPLATE_PATH)

    assert "{{ candidate.full_name }}" in raw_text
    assert "{{ summary }}" in raw_text
    assert "experiences" in raw_text
    assert "skills.languages" in raw_text


@pytest.mark.integration
def test_render_resume_docx_applies_patch_and_audits_output(tmp_path: Path) -> None:
    profile = load_master_profile(EXAMPLE_PROFILE_PATH)
    synonyms = load_synonyms(SYNONYMS_PATH)
    patch = validate_cv_patch(
        profile,
        {
            "headline": "Engenheiro(a) Backend Python | FastAPI & Docker",
            "summary": "Especialista em Python, REST API, Docker, FastAPI e TDD com pytest.",
            "skills": {
                "languages": ["Python", "SQL"],
                "frameworks_tools": ["Docker", "FastAPI", "GitHub Actions", "pytest", "Git"],
            },
            "experiences": [
                {
                    "id": "exp_01",
                    "bullets": [
                        {
                            "id": "exp_01_b1",
                            "text": (
                                "Implementação de APIs REST escaláveis em Python "
                                "com Docker e suíte TDD em pytest."
                            ),
                        }
                    ],
                }
            ],
        },
    )

    output_docx = tmp_path / "out" / "Curriculo_Exemplo.docx"
    rendered = render_resume_docx(EXAMPLE_TEMPLATE_PATH, profile, patch, output_docx)

    assert rendered == output_docx
    assert output_docx.exists()

    extracted = extract_resume_text(output_docx)
    assert "Pessoa Exemplo" in extracted
    assert "Engenheiro(a) Backend Python | FastAPI & Docker" in extracted
    assert "Especialista em Python, REST API, Docker, FastAPI e TDD com pytest." in extracted
    assert "Implementação de APIs REST escaláveis em Python com Docker" in extracted
    assert "Docker, FastAPI, GitHub Actions" in extracted
    assert "{{" not in extracted
    assert "{%" not in extracted

    job_text = "Vaga Backend: Python, FastAPI, RESTful, Docker, CI/CD, Kubernetes."
    report = audit_existing_resume(output_docx, job_text, synonyms)

    assert isinstance(report, AtsReport)
    assert "python" in report.matched_keywords
    assert "fastapi" in report.matched_keywords
    assert "rest api" in report.matched_keywords
    assert "docker" in report.matched_keywords
    assert "ci/cd" in report.matched_keywords
    assert "kubernetes" in report.missing_keywords
    assert report.score >= 80


@pytest.mark.integration
def test_render_resume_docx_without_patch_uses_profile_defaults(tmp_path: Path) -> None:
    profile = load_master_profile(EXAMPLE_PROFILE_PATH)
    output_docx = tmp_path / "Curriculo_Base.docx"

    render_resume_docx(EXAMPLE_TEMPLATE_PATH, profile, None, output_docx)

    extracted = extract_resume_text(output_docx)
    assert profile.candidate.full_name in extracted
    assert profile.experiences[0].bullets[0].text in extracted
    assert "{{" not in extracted


@pytest.mark.integration
def test_extract_resume_text_and_audit_pdf_and_error_cases(tmp_path: Path) -> None:
    synonyms = load_synonyms(SYNONYMS_PATH)
    pdf_path = tmp_path / "curriculo.pdf"
    _write_minimal_pdf_with_text(
        pdf_path,
        "Backend Engineer Python PostgreSQL REST API Docker FastAPI",
    )

    text = extract_resume_text(pdf_path)
    assert "Python" in text
    assert "PostgreSQL" in text

    report = audit_existing_resume(
        pdf_path,
        "Buscamos dev com Python, Postgres, RESTful e Docker.",
        synonyms,
    )
    assert report.score == 100
    assert report.synonym_hits["postgres"] == "postgresql"
    assert report.synonym_hits["restful"] == "rest api"

    unsupported = tmp_path / "curriculo.xyz"
    unsupported.write_text("conteudo", encoding="utf-8")
    with pytest.raises(ValueError, match="Formato"):
        extract_resume_text(unsupported)

    with pytest.raises(FileNotFoundError):
        extract_resume_text(tmp_path / "ausente.pdf")


@pytest.mark.integration
def test_convert_docx_to_pdf_supports_word_libreoffice_and_auto_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import cv_copilot.resume.renderer as renderer_module

    docx_path = tmp_path / "sample.docx"
    docx_path.write_bytes(b"fake-docx")
    calls: list[tuple[str, Path, Path]] = []

    def fake_word(src: Path, dst: Path) -> Path:
        calls.append(("word", src, dst))
        dst.write_bytes(b"%PDF-1.4 word")
        return dst

    def fake_libreoffice(src: Path, dst: Path) -> Path:
        calls.append(("libreoffice", src, dst))
        dst.write_bytes(b"%PDF-1.4 libreoffice")
        return dst

    monkeypatch.setattr(renderer_module, "_convert_with_word", fake_word)
    monkeypatch.setattr(renderer_module, "_convert_with_libreoffice", fake_libreoffice)

    word_pdf = convert_docx_to_pdf(docx_path, tmp_path / "word.pdf", backend="word")
    assert word_pdf.read_bytes() == b"%PDF-1.4 word"
    assert calls[-1][0] == "word"

    lo_pdf = convert_docx_to_pdf(docx_path, tmp_path / "lo.pdf", backend="libreoffice")
    assert lo_pdf.read_bytes() == b"%PDF-1.4 libreoffice"
    assert calls[-1][0] == "libreoffice"

    def failing_word(src: Path, dst: Path) -> Path:
        calls.append(("word_fail", src, dst))
        raise RuntimeError("Word indisponível no Linux CI")

    monkeypatch.setattr(renderer_module, "_convert_with_word", failing_word)

    fallback_pdf = convert_docx_to_pdf(docx_path, backend="auto")
    assert fallback_pdf == docx_path.with_suffix(".pdf")
    assert fallback_pdf.read_bytes() == b"%PDF-1.4 libreoffice"
    assert [c[0] for c in calls[-2:]] == ["word_fail", "libreoffice"]

    with pytest.raises(ValueError, match="backend"):
        convert_docx_to_pdf(docx_path, backend="unsupported")

    with pytest.raises(FileNotFoundError):
        convert_docx_to_pdf(tmp_path / "inexistente.docx")
