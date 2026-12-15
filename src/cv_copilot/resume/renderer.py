"""Renderização determinística de currículos .docx via docxtpl e conversão para .pdf."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

from docxtpl import DocxTemplate

from cv_copilot.resume.patch_validator import ValidatedPatch
from cv_copilot.resume.profile import MasterProfile

_SUPPORTED_BACKENDS: frozenset[str] = frozenset({"auto", "word", "libreoffice"})


def _build_skills_context(
    profile: MasterProfile,
    patch: ValidatedPatch | None,
) -> dict[str, Any]:
    languages = list(profile.skills.languages)
    frameworks_tools = list(profile.skills.frameworks_tools)
    languages_spoken = list(profile.skills.languages_spoken)
    other = list(profile.skills.other)
    extra = {k: list(v) for k, v in profile.skills.extra.items()}

    if patch is not None and patch.skills_override is not None:
        if isinstance(patch.skills_override, dict):
            if "languages" in patch.skills_override:
                languages = list(patch.skills_override["languages"])
            if "frameworks_tools" in patch.skills_override:
                frameworks_tools = list(patch.skills_override["frameworks_tools"])
            if "languages_spoken" in patch.skills_override:
                languages_spoken = list(patch.skills_override["languages_spoken"])
            if "other" in patch.skills_override:
                other = list(patch.skills_override["other"])
            for key, items in patch.skills_override.items():
                if key not in {"languages", "frameworks_tools", "languages_spoken", "other"}:
                    extra[key] = list(items)
        else:
            priority = {item.lower(): idx for idx, item in enumerate(patch.skills_override)}
            languages.sort(key=lambda s: priority.get(s.lower(), len(priority)))
            frameworks_tools.sort(key=lambda s: priority.get(s.lower(), len(priority)))
            other.sort(key=lambda s: priority.get(s.lower(), len(priority)))
            known = {s.lower() for s in [*languages, *frameworks_tools, *other, *languages_spoken]}
            for skill in patch.skills_override:
                if skill.lower() not in known:
                    frameworks_tools.append(skill)
                    known.add(skill.lower())

    all_skills: list[str] = []
    seen: set[str] = set()
    ordered_buckets: list[list[str]] = [languages, frameworks_tools, other]
    if patch is not None and isinstance(patch.skills_override, list):
        ordered_buckets = [list(patch.skills_override), *ordered_buckets]
    for bucket in ordered_buckets:
        for item in bucket:
            key = item.strip().lower()
            if key and key not in seen:
                seen.add(key)
                all_skills.append(item.strip())

    result: dict[str, Any] = {
        "languages": languages,
        "frameworks_tools": frameworks_tools,
        "languages_spoken": languages_spoken,
        "other": other,
        "all": all_skills,
    }
    result.update(extra)
    return result


def build_render_context(
    profile: MasterProfile,
    patch: ValidatedPatch | None = None,
) -> dict[str, Any]:
    """Monta o contexto Jinja2 completo combinando MasterProfile e ValidatedPatch."""
    headline = patch.headline if (patch and patch.headline) else profile.candidate.headline
    summary = patch.summary if (patch and patch.summary) else profile.summary_base
    bullet_updates = patch.bullet_updates if patch else {}
    project_updates = patch.project_updates if patch else {}

    exp_by_id = {exp.id: exp for exp in profile.experiences}
    if patch and patch.experience_order:
        ordered_exp_ids = [
            *patch.experience_order,
            *(exp.id for exp in profile.experiences if exp.id not in patch.experience_order),
        ]
    else:
        ordered_exp_ids = [exp.id for exp in profile.experiences]

    experiences_ctx: list[dict[str, Any]] = []
    for exp_id in ordered_exp_ids:
        exp = exp_by_id[exp_id]
        experiences_ctx.append(
            {
                "id": exp.id,
                "company": exp.company,
                "role": exp.role,
                "period": exp.period,
                "bullets": [
                    {
                        "id": bullet.id,
                        "text": bullet_updates.get(bullet.id, bullet.text),
                        "tags": list(bullet.tags),
                    }
                    for bullet in exp.bullets
                ],
            }
        )

    proj_by_id = {proj.id: proj for proj in profile.projects}
    if patch and patch.project_order:
        ordered_proj_ids = [
            *patch.project_order,
            *(proj.id for proj in profile.projects if proj.id not in patch.project_order),
        ]
    else:
        ordered_proj_ids = [proj.id for proj in profile.projects]

    projects_ctx = [
        {
            "id": proj_by_id[proj_id].id,
            "name": proj_by_id[proj_id].name,
            "description": project_updates.get(proj_id, proj_by_id[proj_id].description),
            "tags": list(proj_by_id[proj_id].tags),
        }
        for proj_id in ordered_proj_ids
    ]

    return {
        "language": profile.language,
        "candidate": {
            "full_name": profile.candidate.full_name,
            "headline": headline,
            "location": profile.candidate.location,
            "email": profile.candidate.email,
            "linkedin": profile.candidate.linkedin,
            "github": profile.candidate.github,
            "phone": profile.candidate.phone,
            "website": profile.candidate.website,
        },
        "summary": summary,
        "experiences": experiences_ctx,
        "projects": projects_ctx,
        "skills": _build_skills_context(profile, patch),
    }


def render_resume_docx(
    template_path: Path,
    profile: MasterProfile,
    patch: ValidatedPatch | None,
    output_docx: Path,
) -> Path:
    """Renderiza um currículo .docx aplicando o patch validado sobre o template docxtpl."""
    src_template = Path(template_path)
    if not src_template.exists():
        raise FileNotFoundError(f"Template .docx não encontrado: {src_template}")

    dest_docx = Path(output_docx)
    dest_docx.parent.mkdir(parents=True, exist_ok=True)

    context = build_render_context(profile, patch)
    doc = DocxTemplate(str(src_template))
    doc.render(context, autoescape=True)
    doc.save(str(dest_docx))
    return dest_docx


def _convert_with_word(docx_path: Path, pdf_path: Path) -> Path:
    """Converte .docx para .pdf via docx2pdf / Microsoft Word COM (lazy import)."""
    try:
        from docx2pdf import convert  # noqa: PLC0415
    except ImportError as exc:
        raise RuntimeError(
            "Backend 'word' indisponível: pacote 'docx2pdf' não instalado neste ambiente."
        ) from exc

    try:
        convert(str(docx_path), str(pdf_path))
    except Exception as exc:
        raise RuntimeError(f"Falha ao converter .docx via Microsoft Word: {exc}") from exc

    if not pdf_path.exists():
        raise RuntimeError(f"Microsoft Word não gerou o arquivo PDF esperado: {pdf_path}")
    return pdf_path


def _convert_with_libreoffice(docx_path: Path, pdf_path: Path) -> Path:
    """Converte .docx para .pdf via LibreOffice headless (soffice)."""
    soffice_bin = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice_bin:
        raise RuntimeError(
            "Backend 'libreoffice' indisponível: executável 'soffice' não encontrado no PATH."
        )

    cmd = [
        soffice_bin,
        "--headless",
        "--convert-to",
        "pdf",
        "--outdir",
        str(pdf_path.parent),
        str(docx_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(
            f"Falha ao converter .docx via LibreOffice (exit={result.returncode}): "
            f"{result.stderr.strip() or result.stdout.strip()}"
        )

    generated = pdf_path.parent / f"{docx_path.stem}.pdf"
    if generated != pdf_path and generated.exists():
        generated.replace(pdf_path)

    if not pdf_path.exists():
        raise RuntimeError(f"LibreOffice não gerou o arquivo PDF esperado: {pdf_path}")
    return pdf_path


def convert_docx_to_pdf(
    docx_path: Path,
    pdf_path: Path | None = None,
    backend: str = "auto",
) -> Path:
    """Converte um currículo .docx para .pdf usando Word COM ou fallback LibreOffice."""
    src_docx = Path(docx_path)
    if not src_docx.exists():
        raise FileNotFoundError(f"Arquivo .docx não encontrado: {src_docx}")

    normalized_backend = backend.strip().lower()
    if normalized_backend not in _SUPPORTED_BACKENDS:
        raise ValueError(
            f"Parâmetro 'backend' inválido: '{backend}'. "
            f"Valores aceitos: {sorted(_SUPPORTED_BACKENDS)}."
        )

    target_pdf = Path(pdf_path) if pdf_path is not None else src_docx.with_suffix(".pdf")
    target_pdf.parent.mkdir(parents=True, exist_ok=True)

    if normalized_backend == "word":
        return _convert_with_word(src_docx, target_pdf)
    if normalized_backend == "libreoffice":
        return _convert_with_libreoffice(src_docx, target_pdf)

    try:
        return _convert_with_word(src_docx, target_pdf)
    except (RuntimeError, ImportError, OSError) as word_err:
        try:
            return _convert_with_libreoffice(src_docx, target_pdf)
        except (RuntimeError, OSError) as lo_err:
            raise RuntimeError(
                "Não foi possível converter .docx para .pdf em nenhum backend "
                f"(word: {word_err}; libreoffice: {lo_err})."
            ) from lo_err
