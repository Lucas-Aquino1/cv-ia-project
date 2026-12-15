"""Motor determinístico de currículos, Score ATS, validação e renderização."""

from __future__ import annotations

from cv_copilot.resume.ats_matcher import (
    AtsReport,
    calculate_ats_score,
    load_synonyms,
)
from cv_copilot.resume.audit import (
    audit_existing_resume,
    extract_resume_text,
)
from cv_copilot.resume.patch_validator import (
    HallucinationError,
    ValidatedPatch,
    validate_cv_patch,
)
from cv_copilot.resume.profile import (
    BulletItem,
    CandidateInfo,
    ExperienceItem,
    MasterProfile,
    ProjectItem,
    SkillsSection,
    load_master_profile,
)
from cv_copilot.resume.renderer import (
    convert_docx_to_pdf,
    render_resume_docx,
)

__all__ = [
    "AtsReport",
    "BulletItem",
    "CandidateInfo",
    "ExperienceItem",
    "HallucinationError",
    "MasterProfile",
    "ProjectItem",
    "SkillsSection",
    "ValidatedPatch",
    "audit_existing_resume",
    "calculate_ats_score",
    "convert_docx_to_pdf",
    "extract_resume_text",
    "load_master_profile",
    "load_synonyms",
    "render_resume_docx",
    "validate_cv_patch",
]
