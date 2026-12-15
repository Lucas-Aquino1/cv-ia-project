"""Cálculo determinístico de Score ATS lexical com dicionário de sinônimos (0 tokens)."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

from cv_copilot.resume.profile import MasterProfile

_STOPWORDS: frozenset[str] = frozenset(
    {
        # Português
        "a",
        "ao",
        "aos",
        "as",
        "ate",
        "até",
        "beneficios",
        "benefícios",
        "bom",
        "boa",
        "buscamos",
        "candidato",
        "candidata",
        "cargo",
        "com",
        "como",
        "conhecimento",
        "conhecimentos",
        "da",
        "das",
        "de",
        "desejavel",
        "desejável",
        "desenvolvedor",
        "desenvolvedora",
        "desenvolvimento",
        "dev",
        "dia",
        "diferencial",
        "diferenciais",
        "do",
        "dominio",
        "domínio",
        "dos",
        "e",
        "em",
        "empresa",
        "entre",
        "equipe",
        "esta",
        "está",
        "estar",
        "experiencia",
        "experiência",
        "fazer",
        "foco",
        "formacao",
        "formação",
        "hibrido",
        "híbrido",
        "mais",
        "mas",
        "na",
        "nas",
        "no",
        "nos",
        "nossa",
        "nosso",
        "obrigatorio",
        "obrigatório",
        "oportunidade",
        "os",
        "ou",
        "para",
        "pelo",
        "pela",
        "pessoa",
        "pleno",
        "por",
        "pratica",
        "prática",
        "presencial",
        "procuramos",
        "profissional",
        "projeto",
        "projetos",
        "que",
        "remoto",
        "requisito",
        "requisitos",
        "responsabilidades",
        "se",
        "sem",
        "senior",
        "sênior",
        "ser",
        "sistema",
        "sistemas",
        "sobre",
        "software",
        "solucoes",
        "soluções",
        "sua",
        "suas",
        "seu",
        "seus",
        "ter",
        "time",
        "trabalhar",
        "trabalho",
        "um",
        "uma",
        "vaga",
        "vagas",
        "voce",
        "você",
        # Inglês
        "about",
        "all",
        "an",
        "and",
        "are",
        "at",
        "be",
        "benefits",
        "build",
        "building",
        "by",
        "candidate",
        "company",
        "developer",
        "engineer",
        "engineering",
        "experience",
        "for",
        "from",
        "have",
        "hybrid",
        "in",
        "into",
        "is",
        "it",
        "job",
        "knowledge",
        "looking",
        "must",
        "nice",
        "of",
        "on",
        "or",
        "our",
        "plus",
        "position",
        "preferred",
        "remote",
        "required",
        "requirements",
        "responsibilities",
        "role",
        "seeking",
        "skills",
        "strong",
        "team",
        "that",
        "the",
        "their",
        "this",
        "to",
        "we",
        "will",
        "with",
        "work",
        "working",
        "years",
        "you",
        "your",
    }
)

_TOKEN_PATTERN = re.compile(r"[a-z0-9][a-z0-9+#./-]*[a-z0-9+#]|[a-z0-9]{2,}")
_BOUNDARY_CHARS = r"a-z0-9_+#/"


@dataclass(frozen=True)
class AtsReport:
    """Resultado determinístico do cálculo de aderência ATS."""

    score: int
    matched_keywords: list[str] = field(default_factory=list)
    missing_keywords: list[str] = field(default_factory=list)
    synonym_hits: dict[str, str] = field(default_factory=dict)


def normalize_text(text: str) -> str:
    """Normaliza texto para lowercase preservando acentos e caracteres técnicos."""
    return " ".join(text.lower().split())


def strip_accents(text: str) -> str:
    """Remove acentos diacríticos mantendo caracteres ASCII básicos."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


@lru_cache(maxsize=512)
def _build_term_regex(term: str) -> re.Pattern[str]:
    escaped = re.escape(term)
    return re.compile(rf"(?<![{_BOUNDARY_CHARS}]){escaped}(?![{_BOUNDARY_CHARS}])")


def contains_term(text: str, term: str) -> bool:
    """Verifica presença lexical exata de um termo respeitando fronteiras de token."""
    clean_term = normalize_text(term)
    if not clean_term:
        return False

    norm_text = normalize_text(text)
    if _build_term_regex(clean_term).search(norm_text):
        return True

    ascii_term = strip_accents(clean_term)
    ascii_text = strip_accents(norm_text)
    return bool(_build_term_regex(ascii_term).search(ascii_text))


def _mask_term(text: str, term: str) -> str:
    """Substitui ocorrências de um termo por espaços para evitar recontagem."""
    clean_term = normalize_text(term)
    if not clean_term:
        return text
    masked = _build_term_regex(clean_term).sub(" ", text)
    ascii_term = strip_accents(clean_term)
    if ascii_term != clean_term:
        masked = _build_term_regex(ascii_term).sub(" ", strip_accents(masked))
    return masked


def tokenize_keywords(text: str) -> list[str]:
    """Extrai tokens lexicais significativos removendo stopwords e números puros."""
    ascii_text = strip_accents(normalize_text(text))
    tokens: list[str] = []
    seen: set[str] = set()
    for match in _TOKEN_PATTERN.finditer(ascii_text):
        token = match.group(0).strip(".-/")
        if len(token) < 2 or token.isdigit():
            continue
        if token in _STOPWORDS:
            continue
        if token not in seen:
            seen.add(token)
            tokens.append(token)
    return tokens


def load_synonyms(path: Path) -> dict[str, set[str]]:
    """Carrega dicionário determinístico de sinônimos ATS a partir de um arquivo YAML."""
    synonyms_path = Path(path)
    if not synonyms_path.exists():
        raise FileNotFoundError(f"Arquivo de sinônimos não encontrado: {synonyms_path}")

    raw = yaml.safe_load(synonyms_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("groups"), list):
        raise ValueError("Arquivo de sinônimos deve conter a chave 'groups' como lista.")

    synonyms: dict[str, set[str]] = {}
    for idx, group in enumerate(raw["groups"]):
        if not isinstance(group, dict):
            raise ValueError(f"Grupo de sinônimos inválido na posição {idx}.")
        canonical = group.get("canonical")
        aliases = group.get("aliases", [])
        if not isinstance(canonical, str) or not canonical.strip():
            raise ValueError(f"Campo 'canonical' inválido no grupo {idx}.")
        if not isinstance(aliases, list) or not all(isinstance(a, str) for a in aliases):
            raise ValueError(f"Campo 'aliases' inválido no grupo '{canonical}'.")

        norm_canonical = normalize_text(canonical)
        norm_aliases = {normalize_text(alias) for alias in aliases if alias.strip()}
        norm_aliases.discard(norm_canonical)
        synonyms[norm_canonical] = synonyms.get(norm_canonical, set()) | norm_aliases

    return synonyms


def _extract_profile_text(profile_text_or_skills: MasterProfile | str) -> str:
    if isinstance(profile_text_or_skills, MasterProfile):
        return profile_text_or_skills.to_searchable_text()
    return str(profile_text_or_skills)


def _evaluate_synonym_groups(
    profile_text: str,
    job_text: str,
    normalized_synonyms: dict[str, set[str]],
) -> tuple[set[str], set[str], dict[str, str], str]:
    matched: set[str] = set()
    missing: set[str] = set()
    synonym_hits: dict[str, str] = {}
    remaining_job_text = normalize_text(job_text)

    for canonical in sorted(normalized_synonyms):
        aliases = sorted(normalized_synonyms[canonical] - {canonical})
        variants = [canonical, *aliases]

        job_variants_found = [v for v in variants if contains_term(job_text, v)]
        if not job_variants_found:
            continue

        for variant in job_variants_found:
            remaining_job_text = _mask_term(remaining_job_text, variant)

        profile_variants_found = [v for v in variants if contains_term(profile_text, v)]
        if profile_variants_found:
            matched.add(canonical)
            job_aliases_found = [v for v in job_variants_found if v != canonical]
            profile_aliases_found = [v for v in profile_variants_found if v != canonical]
            if job_aliases_found:
                for alias in job_aliases_found:
                    synonym_hits[alias] = canonical
            elif canonical not in profile_variants_found and profile_aliases_found:
                synonym_hits[profile_aliases_found[0]] = canonical
        else:
            missing.add(canonical)

    return matched, missing, synonym_hits, remaining_job_text


def _mask_profile_multiword_terms(
    profile: MasterProfile,
    remaining_job_text: str,
    matched: set[str],
) -> str:
    multiword_terms = sorted(
        (term for term in profile.declared_skill_terms() if " " in term),
        key=len,
        reverse=True,
    )
    updated_text = remaining_job_text
    for phrase in multiword_terms:
        if contains_term(updated_text, phrase):
            matched.add(phrase)
            updated_text = _mask_term(updated_text, phrase)
    return updated_text


def calculate_ats_score(
    profile_text_or_skills: MasterProfile | str,
    job_text: str,
    synonyms: dict[str, set[str]] | None = None,
) -> AtsReport:
    """Calcula Score ATS determinístico (0-100) entre perfil/currículo e descrição da vaga."""
    if not job_text or not job_text.strip():
        return AtsReport(score=0, matched_keywords=[], missing_keywords=[], synonym_hits={})

    profile_text = _extract_profile_text(profile_text_or_skills)
    normalized_synonyms = {
        normalize_text(canonical): {normalize_text(alias) for alias in aliases if alias.strip()}
        for canonical, aliases in (synonyms or {}).items()
        if canonical.strip()
    }

    matched, missing, synonym_hits, remaining_job_text = _evaluate_synonym_groups(
        profile_text,
        job_text,
        normalized_synonyms,
    )

    if isinstance(profile_text_or_skills, MasterProfile):
        remaining_job_text = _mask_profile_multiword_terms(
            profile_text_or_skills,
            remaining_job_text,
            matched,
        )

    for token in tokenize_keywords(remaining_job_text):
        if token in matched or token in missing:
            continue
        if contains_term(profile_text, token):
            matched.add(token)
        else:
            missing.add(token)

    total = len(matched) + len(missing)
    score = round((len(matched) / total) * 100) if total else 0

    return AtsReport(
        score=score,
        matched_keywords=sorted(matched),
        missing_keywords=sorted(missing),
        synonym_hits=dict(sorted(synonym_hits.items())),
    )
