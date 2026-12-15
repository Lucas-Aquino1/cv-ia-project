"""Motor determinístico de currículos, Score ATS, validação e renderização."""

from __future__ import annotations

from cv_copilot.resume.ats_matcher import (
    AtsReport,
    calculate_ats_score,
    load_synonyms,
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

__all__ = [
    "AtsReport",
    "BulletItem",
    "CandidateInfo",
    "ExperienceItem",
    "MasterProfile",
    "ProjectItem",
    "SkillsSection",
    "calculate_ats_score",
    "load_master_profile",
    "load_synonyms",
]
