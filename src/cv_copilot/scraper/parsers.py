"""Parsers determinísticos (0 tokens) para extração de dados de páginas de vagas."""

from __future__ import annotations

import html as html_lib
import json
import re
import unicodedata
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlparse

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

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
        "voce",
        "sobre",
        "vaga",
        "experiencia",
        "requisitos",
        "responsabilidades",
        "trabalho",
        "equipe",
        "empresa",
        "candidatura",
        "beneficios",
        "conhecimento",
        "desenvolvimento",
        "nosso",
        "nossa",
        "sera",
        "atuacao",
        "atuara",
        "pessoa",
        "estamos",
        "buscando",
        "hibrido",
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

# Todas as frases são comparadas em texto normalizado (minúsculo e sem acentos).
_CLOSED_JOB_PHRASES: tuple[str, ...] = (
    "no longer accepting applications",
    "this job is no longer available",
    "job is no longer available",
    "this position is closed",
    "position has been filled",
    "job has expired",
    "this job has expired",
    "sorry, this job is closed",
    "job closed",
    "vaga encerrada",
    "vaga foi encerrada",
    "esta vaga nao esta mais disponivel",
    "vaga expirada",
    "inscricoes encerradas",
    "candidaturas encerradas",
    "processo seletivo encerrado",
)

_MANUAL_ACTION_PHRASES: tuple[str, ...] = (
    "sign in to apply",
    "log in to apply",
    "sign in to view",
    "log in to view",
    "verify you are human",
    "please verify you are a human",
    "checking your browser",
    "attention required! | cloudflare",
    "enable javascript and cookies to continue",
    "complete the security check",
    "faca login para continuar",
    "faca login para se candidatar",
    "entre para se candidatar",
    "acesse sua conta para continuar",
)

_SPA_ROOT_IDS: frozenset[str] = frozenset({"root", "app", "__next", "__nuxt"})
_NON_VISIBLE_TAGS: frozenset[str] = frozenset({"script", "style", "noscript", "svg"})
_NOISE_TAGS: frozenset[str] = _NON_VISIBLE_TAGS | frozenset({"nav", "header", "footer", "aside"})
_BLOCK_TAGS: frozenset[str] = frozenset(
    {"p", "div", "section", "article", "li", "h1", "h2", "h3", "h4", "h5", "h6", "br", "tr"}
)
_MIN_FALLBACK_TEXT_LENGTH = 50
_SPA_SHORT_TEXT_THRESHOLD = 100

_ASCII_WORD_RE = re.compile(r"[a-z]+")
_MULTI_SPACE_RE = re.compile(r"[ \t\r\f\v]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")


def _strip_accents(text: str) -> str:
    """Remove diacríticos Unicode para comparações lexicais determinísticas."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _normalize_text(raw_text: str, *, preserve_newlines: bool = True) -> str:
    """Normaliza espaços e quebras de linha preservando a estrutura legível do texto."""
    if not raw_text:
        return ""
    if not preserve_newlines:
        return _MULTI_SPACE_RE.sub(" ", raw_text.replace("\n", " ")).strip()
    lines = [_MULTI_SPACE_RE.sub(" ", line).strip() for line in raw_text.splitlines()]
    non_empty_lines = [line for line in lines if line]
    return _MULTI_NEWLINE_RE.sub("\n\n", "\n".join(non_empty_lines)).strip()


def _normalize_for_matching(text: str) -> str:
    """Normaliza texto para busca determinística de frases (minúsculo, sem acentos)."""
    return _normalize_text(_strip_accents(text).lower(), preserve_newlines=False)


def _normalize_html_lang(html_lang: str | None) -> str | None:
    if not html_lang:
        return None
    normalized = html_lang.strip().lower()
    if normalized.startswith("pt"):
        return "pt-BR"
    if normalized.startswith("en"):
        return "en"
    return None


def _score_language_tokens(text: str) -> tuple[int, int]:
    tokens = _ASCII_WORD_RE.findall(_strip_accents(text).lower())
    pt_score = sum(1 for token in tokens if token in _PT_STOPWORDS)
    en_score = sum(1 for token in tokens if token in _EN_STOPWORDS)
    return pt_score, en_score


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
    pt_score, en_score = _score_language_tokens(text)
    if pt_score > en_score:
        return "pt-BR"
    if en_score > pt_score:
        return "en"

    return _normalize_html_lang(html_lang) or "en"


def _iter_visible_chunks(node: Tag | BeautifulSoup, excluded_tags: frozenset[str]) -> Iterator[str]:
    """Percorre a árvore DOM sem mutá-la, ignorando comentários e tags excluídas."""
    for child in node.children:
        if isinstance(child, Comment):
            continue
        if isinstance(child, NavigableString):
            text = str(child)
            if text:
                yield text
            continue
        if isinstance(child, Tag):
            if child.name in excluded_tags:
                continue
            is_block = child.name in _BLOCK_TAGS
            if is_block:
                yield "\n"
            yield from _iter_visible_chunks(child, excluded_tags)
            if is_block:
                yield "\n"


def _extract_visible_text(root: Tag | BeautifulSoup, excluded_tags: frozenset[str]) -> str:
    return _normalize_text("".join(_iter_visible_chunks(root, excluded_tags)))


def _clean_html_fragment(fragment: str) -> str:
    """Remove tags HTML de um trecho e normaliza espaços preservando legibilidade."""
    if not fragment:
        return ""
    soup = BeautifulSoup(html_lib.unescape(fragment), "html.parser")
    return _extract_visible_text(soup, _NON_VISIBLE_TAGS)


def _match_phrase(text: str, phrases: tuple[str, ...]) -> str | None:
    normalized = _normalize_for_matching(text)
    for phrase in phrases:
        if phrase in normalized:
            return phrase
    return None


def _is_empty_spa_shell(soup: BeautifulSoup, visible_text: str) -> bool:
    text_len = len(visible_text)
    if text_len < _MIN_FALLBACK_TEXT_LENGTH:
        return True
    if text_len < _SPA_SHORT_TEXT_THRESHOLD:
        has_spa_root = any(soup.find(id=root_id) is not None for root_id in _SPA_ROOT_IDS)
        has_spa_attr = bool(
            soup.find(attrs={"data-reactroot": True}) or soup.find(attrs={"ng-app": True})
        )
        return has_spa_root or has_spa_attr
    return False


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

    normalized = _normalize_for_matching(text)
    if re.search(r"\b(hibrido|hybrid)\b", normalized):
        return "Híbrido"
    if re.search(r"\b(remoto|remote|home\s*office|telecommute|100%\s*remoto)\b", normalized):
        return "Remoto"
    if re.search(r"\b(presencial|on-?site|in-?office)\b", normalized):
        return "Presencial"
    return ""


def _extract_html_lang(soup: BeautifulSoup) -> str | None:
    html_tag = soup.find("html")
    if html_tag and isinstance(html_tag.get("lang"), str):
        return html_tag["lang"].strip()
    return None


def _get_meta_content(
    soup: BeautifulSoup,
    *,
    prop: str | None = None,
    name: str | None = None,
) -> str:
    attrs: dict[str, str] = {}
    if prop:
        attrs["property"] = prop
    if name:
        attrs["name"] = name
    tag = soup.find("meta", attrs=attrs)
    if tag and isinstance(tag.get("content"), str):
        return tag["content"].strip()
    return ""


def _extract_title_and_company(soup: BeautifulSoup) -> tuple[str, str, dict[str, str]]:
    og_title = _get_meta_content(soup, prop="og:title")
    og_site_name = _get_meta_content(soup, prop="og:site_name")
    og_description = _get_meta_content(soup, prop="og:description")
    page_title = soup.title.get_text(" ", strip=True) if soup.title else ""
    h1_tag = soup.find("h1")
    h1_text = (
        _normalize_text(h1_tag.get_text(" ", strip=True), preserve_newlines=False) if h1_tag else ""
    )

    empresa = og_site_name or _get_meta_content(soup, name="author")
    cargo = h1_text or og_title or page_title

    if not empresa and page_title:
        for sep in (" | ", " - ", " — "):
            if sep in page_title:
                parts = [part.strip() for part in page_title.split(sep) if part.strip()]
                if len(parts) >= 2:
                    empresa = parts[-1]
                    if not cargo or cargo == page_title:
                        cargo = parts[0]
                    break

    meta_info: dict[str, str] = {}
    if og_title:
        meta_info["og_title"] = og_title
    if og_site_name:
        meta_info["og_site_name"] = og_site_name
    if og_description:
        meta_info["og_description"] = og_description
    return cargo, empresa, meta_info


def _select_main_container(soup: BeautifulSoup) -> Tag | BeautifulSoup:
    main_tag = soup.find("main")
    if isinstance(main_tag, Tag):
        article_in_main = main_tag.find("article")
        if isinstance(article_in_main, Tag):
            return article_in_main
        return main_tag

    article_tag = soup.find("article")
    if isinstance(article_tag, Tag):
        return article_tag

    role_main = soup.find(attrs={"role": "main"})
    if isinstance(role_main, Tag):
        return role_main

    return soup.body if soup.body is not None else soup


def _build_jsonld_snapshot(
    job_posting: dict[str, Any],
    *,
    url: str,
    effective_url: str,
    plataforma: str,
    html_lang: str | None,
) -> JobSnapshot:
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
    for source_key, target_key in (
        ("datePosted", "date_posted"),
        ("validThrough", "valid_through"),
        ("employmentType", "employment_type"),
        ("identifier", "identifier"),
    ):
        value = job_posting.get(source_key)
        if value:
            raw_metadata[target_key] = (
                value if source_key in ("employmentType", "identifier") else str(value)
            )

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


def parse_job_html(html: str, url: str, final_url: str | None = None) -> JobSnapshot:
    """Extrai dados estruturados de uma página HTML de vaga sem chamadas externas ou IA."""
    effective_url = final_url or url
    plataforma = detect_platform(effective_url)
    soup = BeautifulSoup(html or "", "html.parser")
    html_lang = _extract_html_lang(soup)

    body_root: Tag | BeautifulSoup = soup.body if soup.body is not None else soup
    visible_text = _extract_visible_text(body_root, _NON_VISIBLE_TAGS)
    page_title = soup.title.get_text(" ", strip=True) if soup.title else ""
    combined_signal_text = f"{page_title}\n{visible_text}".strip()

    closed_phrase = _match_phrase(combined_signal_text, _CLOSED_JOB_PHRASES)
    if closed_phrase is not None:
        return JobSnapshot(
            url=url,
            final_url=effective_url,
            outcome=ScrapeOutcome.CLOSED,
            plataforma=plataforma,
            idioma=detect_language(combined_signal_text, html_lang=html_lang),
            extraction_method="none",
            raw_metadata={
                "reason": "closed_phrase_detected",
                "matched_phrase": closed_phrase,
            },
        )

    job_posting = _extract_json_ld_job_posting(soup)
    if job_posting is not None:
        return _build_jsonld_snapshot(
            job_posting,
            url=url,
            effective_url=effective_url,
            plataforma=plataforma,
            html_lang=html_lang,
        )

    manual_phrase = _match_phrase(combined_signal_text, _MANUAL_ACTION_PHRASES)
    if manual_phrase is not None:
        return JobSnapshot(
            url=url,
            final_url=effective_url,
            outcome=ScrapeOutcome.MANUAL_ACTION_REQUIRED,
            plataforma=plataforma,
            idioma=detect_language(combined_signal_text, html_lang=html_lang),
            extraction_method="none",
            raw_metadata={
                "reason": "login_or_captcha_wall",
                "matched_phrase": manual_phrase,
            },
        )

    if _is_empty_spa_shell(soup, visible_text):
        return JobSnapshot(
            url=url,
            final_url=effective_url,
            outcome=ScrapeOutcome.NEEDS_BROWSER,
            plataforma=plataforma,
            idioma=detect_language(visible_text, html_lang=html_lang),
            extraction_method="none",
            raw_metadata={"reason": "empty_or_spa_shell"},
        )

    cargo, empresa, og_metadata = _extract_title_and_company(soup)
    main_container = _select_main_container(soup)
    description_text = _extract_visible_text(main_container, _NOISE_TAGS)

    if len(description_text) < _MIN_FALLBACK_TEXT_LENGTH:
        return JobSnapshot(
            url=url,
            final_url=effective_url,
            outcome=ScrapeOutcome.NEEDS_BROWSER,
            empresa=empresa,
            cargo=cargo,
            plataforma=plataforma,
            idioma=detect_language(f"{cargo} {description_text}", html_lang=html_lang),
            extraction_method="none",
            raw_metadata={"reason": "insufficient_visible_content", **og_metadata},
        )

    localidade = _get_meta_content(soup, name="geo.placename")
    if not localidade:
        loc_tag = soup.find(attrs={"itemprop": "addressLocality"})
        if isinstance(loc_tag, Tag):
            localidade = loc_tag.get_text(" ", strip=True)

    modelo_trabalho = _infer_work_mode(f"{cargo} {localidade} {description_text}")
    idioma = detect_language(f"{cargo} {description_text}", html_lang=html_lang)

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
        extraction_method="html_fallback",
        raw_metadata=og_metadata,
    )
