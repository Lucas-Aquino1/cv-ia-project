"""Extração determinística de texto e auditoria ATS de currículos existentes."""

from __future__ import annotations

from pathlib import Path

from docx import Document
from pypdf import PdfReader

from cv_copilot.resume.ats_matcher import AtsReport, calculate_ats_score


def _iter_docx_lines(doc: Document) -> list[str]:
    """Coleta linhas de texto de cabeçalhos, parágrafos, tabelas e rodapés do .docx."""
    lines: list[str] = []

    for section in doc.sections:
        for container in (section.header, section.footer):
            for paragraph in container.paragraphs:
                text = paragraph.text.strip()
                if text:
                    lines.append(text)

    for paragraph in doc.paragraphs:
        text = paragraph.text.strip()
        if text:
            lines.append(text)

    for table in doc.tables:
        for row in table.rows:
            row_cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if row_cells:
                lines.append(" | ".join(row_cells))

    return lines


def _extract_docx_text(docx_path: Path) -> str:
    doc = Document(str(docx_path))
    return "\n".join(_iter_docx_lines(doc))


def _extract_pdf_text(pdf_path: Path) -> str:
    reader = PdfReader(str(pdf_path))
    pages_text: list[str] = []
    for page in reader.pages:
        extracted = (page.extract_text() or "").strip()
        if extracted:
            pages_text.append(extracted)
    return "\n".join(pages_text)


def extract_resume_text(resume_path: Path) -> str:
    """Extrai texto determinísticamente de arquivos de currículo (.docx, .pdf, .txt, .md)."""
    path = Path(resume_path)
    if not path.exists():
        raise FileNotFoundError(f"Arquivo de currículo não encontrado: {path}")

    suffix = path.suffix.lower()
    if suffix == ".docx":
        return _extract_docx_text(path)
    if suffix == ".pdf":
        return _extract_pdf_text(path)
    if suffix in {".txt", ".md"}:
        return path.read_text(encoding="utf-8")

    raise ValueError(
        f"Formato de currículo não suportado: '{suffix}'. Formatos aceitos: .docx, .pdf, .txt, .md."
    )


def audit_existing_resume(
    resume_path: Path,
    job_text: str,
    synonyms: dict[str, set[str]] | None = None,
) -> AtsReport:
    """Extrai texto de um currículo existente e calcula seu Score ATS contra uma vaga."""
    resume_text = extract_resume_text(resume_path)
    return calculate_ats_score(resume_text, job_text, synonyms=synonyms)
