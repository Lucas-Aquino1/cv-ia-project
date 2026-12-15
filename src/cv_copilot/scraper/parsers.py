"""Parsers determinísticos (0 tokens) para extração de dados de páginas de vagas."""

from __future__ import annotations

import html as html_lib
import json
import re
from typing import Any
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from cv_copilot.scraper.models import JobSnapshot, ScrapeOutcome

_PLATFORM_DOMAIN_RULES: tuple[tuple[str, str], ...] = (
    ("greenhouse.io", "Greenhouse"),
    ("lever.co", "Lever"),
    ("gupy.io", "Gupy"),
    ("linkedin.com", "LinkedIn"),
    ("myworkdayjobs.com", "Workday"),
    ("myworkday.com", "Workday"),
    ("workday.com", "Workday"),
    ("ashbyhq.com", "Ashby"),
    ("smartrecruiters.com", "SmartRecruiters"),
    ("bamboohr.com", "BambooHR"),
    ("workable.com", "Workable"),
    ("breezy.hr", "Breezy"),
    ("solides.com.br", "Sólides"),
    ("vagas.com.br", "Vagas.com"),
    ("inhire.app", "InHire"),
    ("kenoby.com", "Kenoby"),
    ("glassdoor.com", "Glassdoor"),
    ("indeed.com", "Indeed"),
    ("wellfound.com", "Wellfound"),
)

_PT_STOPWORDS: frozenset[str] = frozenset(
    {
        "de",
        "da",
        "do",
        "das",
        "dos",
        "para",
        "com",
        "em",
        "uma",
        "um",
        "que",
        "por",
        "como",
        "mais",
        "você",
        "sobre",
        "vaga",
        "experiência",
        "requisitos",
        "responsabilidades",
        "trabalho",
        "equipe",
        "empresa",
        "candidatura",
        "benefícios",
        "conhecimento",
        "desenvolvimento",
        "nosso",
        "nossa",
        "será",
        "atuação",
        "atuará",
        "pessoa",
        "estamos",
        "buscando",
        "híbrido",
        "remoto",
        "presencial",
    }
)

_EN_STOPWORDS: frozenset[str] = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "you",
        "will",
        "our",
        "this",
        "that",
        "from",
        "are",
        "have",
        "your",
        "about",
        "role",
        "experience",
        "requirements",
        "responsibilities",
        "team",
        "work",
        "company",
        "skills",
        "engineering",
        "position",
        "benefits",
        "strong",
        "build",
        "join",
        "looking",
        "hiring",
        "remote",
        "hybrid",
    }
)

_WORD_RE = re.compile(r"[a-zà-ÿ]+")
_MULTI_SPACE_RE = re.compile(r"[ \t\r\f\v]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")


def detect_platform(url: str) -> str:
    """Identifica o ATS ou portal de vagas com base no domínio da URL."""
    hostname = (urlparse(url).hostname or "").lower()
    if not hostname:
        return "Site próprio"

    for domain, label in _PLATFORM_DOMAIN_RULES:
        if hostname == domain or hostname.endswith(f".{domain}"):
            return label
    return "Site próprio"


def detect_language(text: str, html_lang: str | None = None) -> str:
    """Detecta se o texto da vaga está em `pt-BR` ou `en` por heurística de stopwords."""
    tokens = _WORD_RE.findall(text.lower())
    pt_score = sum(1 for token in tokens if token in _PT_STOPWORDS)
    en_score = sum(1 for token in tokens if token in _EN_STOPWORDS)

    if pt_score > en_score:
        return "pt-BR"
    if en_score > pt_score:
        return "en"

    if html_lang:
        normalized_lang = html_lang.strip().lower()
        if normalized_lang.startswith("pt"):
            return "pt-BR"
        if normalized_lang.startswith("en"):
            return "en"

    return "en"


def _clean_html_fragment(fragment: str) -> str:
    """Remove tags HTML de um trecho e normaliza espaços preservando legibilidade."""
    if not fragment:
        return ""
    unescaped = html_lib.unescape(fragment)
    soup = BeautifulSoup(unescaped, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    raw_text = soup.get_text(separator="\n")
    lines = [_MULTI_SPACE_RE.sub(" ", line).strip() for line in raw_text.splitlines()]
    non_empty_lines = [line for line in lines if line]
    return _MULTI_NEWLINE_RE.sub("\n\n", "\n".join(non_empty_lines)).strip()


def _is_job_posting_type(raw_type: Any) -> bool:
    if isinstance(raw_type, str):
        return raw_type.strip().lower() == "jobposting"
    if isinstance(raw_type, list):
        return any(
            isinstance(item, str) and item.strip().lower() == "jobposting" for item in raw_type
        )
    return False


def _find_job_posting_in_payload(payload: Any) -> dict[str, Any] | None:
    if isinstance(payload, dict):
        if _is_job_posting_type(payload.get("@type")):
            return payload
        graph = payload.get("@graph")
        if isinstance(graph, list):
            for node in graph:
                found = _find_job_posting_in_payload(node)
                if found is not None:
                    return found
        return None

    if isinstance(payload, list):
        for item in payload:
            found = _find_job_posting_in_payload(item)
            if found is not None:
                return found

    return None


def _extract_json_ld_job_posting(soup: BeautifulSoup) -> dict[str, Any] | None:
    for script in soup.find_all("script", attrs={"type": re.compile(r"ld\+json", re.IGNORECASE)}):
        raw_content = script.string or script.get_text()
        if not raw_content or not raw_content.strip():
            continue
        try:
            payload = json.loads(raw_content)
        except json.JSONDecodeError:
            continue
        job_posting = _find_job_posting_in_payload(payload)
        if job_posting is not None:
            return job_posting
    return None


def _extract_company_from_jsonld(job_posting: dict[str, Any]) -> str:
    org = job_posting.get("hiringOrganization")
    if isinstance(org, dict):
        name = org.get("name")
        if isinstance(name, str):
            return name.strip()
    elif isinstance(org, str):
        return org.strip()
    return ""


def _format_address(address: Any) -> str:
    if isinstance(address, str):
        return address.strip()
    if not isinstance(address, dict):
        return ""
    parts: list[str] = []
    for key in ("addressLocality", "addressRegion", "addressCountry"):
        value = address.get(key)
        if isinstance(value, dict):
            value = value.get("name", "")
        if isinstance(value, str) and value.strip() and value.strip() not in parts:
            parts.append(value.strip())
    return ", ".join(parts)


def _extract_location_from_jsonld(job_posting: dict[str, Any]) -> str:
    job_location = job_posting.get("jobLocation")
    locations = job_location if isinstance(job_location, list) else [job_location]
    formatted: list[str] = []
    for loc in locations:
        if isinstance(loc, dict):
            addr_str = _format_address(loc.get("address"))
            if not addr_str and isinstance(loc.get("name"), str):
                addr_str = loc["name"].strip()
            if addr_str and addr_str not in formatted:
                formatted.append(addr_str)
        elif isinstance(loc, str) and loc.strip() and loc.strip() not in formatted:
            formatted.append(loc.strip())

    if formatted:
        return " | ".join(formatted)

    applicant_req = job_posting.get("applicantLocationRequirements")
    if isinstance(applicant_req, dict) and isinstance(applicant_req.get("name"), str):
        return applicant_req["name"].strip()
    return ""


def _infer_work_mode(text: str, job_location_type: Any = None) -> str:
    if isinstance(job_location_type, str) and job_location_type.strip().upper() == "TELECOMMUTE":
        return "Remoto"

    lowered = text.lower()
    if re.search(r"\b(h[ií]brido|hybrid)\b", lowered):
        return "Híbrido"
    if re.search(r"\b(remoto|remote|home\s*office|telecommute|100%\s*remoto)\b", lowered):
        return "Remoto"
    if re.search(r"\b(presencial|on-?site|in-?office)\b", lowered):
        return "Presencial"
    return ""


def _extract_html_lang(soup: BeautifulSoup) -> str | None:
    html_tag = soup.find("html")
    if html_tag and html_tag.get("lang"):
        lang_val = html_tag.get("lang")
        if isinstance(lang_val, str):
            return lang_val.strip()
    return None


def parse_job_html(html: str, url: str, final_url: str | None = None) -> JobSnapshot:
    """Extrai dados estruturados de uma página HTML de vaga sem chamadas externas ou IA."""
    effective_url = final_url or url
    plataforma = detect_platform(effective_url)
    soup = BeautifulSoup(html or "", "html.parser")
    html_lang = _extract_html_lang(soup)

    job_posting = _extract_json_ld_job_posting(soup)
    if job_posting is not None:
        cargo = str(job_posting.get("title") or "").strip()
        empresa = _extract_company_from_jsonld(job_posting)
        localidade = _extract_location_from_jsonld(job_posting)
        description_text = _clean_html_fragment(str(job_posting.get("description") or ""))
        modelo_trabalho = _infer_work_mode(
            f"{cargo} {localidade} {description_text}",
            job_location_type=job_posting.get("jobLocationType"),
        )
        idioma = detect_language(f"{cargo} {description_text}", html_lang=html_lang)

        raw_metadata: dict[str, Any] = {}
        if job_posting.get("datePosted"):
            raw_metadata["date_posted"] = str(job_posting["datePosted"])
        if job_posting.get("validThrough"):
            raw_metadata["valid_through"] = str(job_posting["validThrough"])
        if job_posting.get("employmentType"):
            raw_metadata["employment_type"] = job_posting["employmentType"]
        if job_posting.get("identifier"):
            raw_metadata["identifier"] = job_posting["identifier"]

        return JobSnapshot(
            url=url,
            final_url=effective_url,
            outcome=ScrapeOutcome.OK,
            empresa=empresa,
            cargo=cargo,
            plataforma=plataforma,
            idioma=idioma,
            modelo_trabalho=modelo_trabalho,
            localidade=localidade,
            description_text=description_text,
            extraction_method="json_ld",
            raw_metadata=raw_metadata,
        )

    return JobSnapshot(
        url=url,
        final_url=effective_url,
        outcome=ScrapeOutcome.NEEDS_BROWSER,
        plataforma=plataforma,
        idioma=detect_language("", html_lang=html_lang),
        extraction_method="none",
    )
