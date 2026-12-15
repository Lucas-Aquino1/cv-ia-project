"""Motor determinístico bilíngue (PT-BR e EN) de matching e classificação de e-mails."""

from __future__ import annotations

import re
import unicodedata
from email.utils import parseaddr

from cv_copilot.core.models import JobRecord, JobStatus
from cv_copilot.email_sync.models import EmailClassification, EmailMatchResult, EmailMessage

KNOWN_ATS_DOMAINS: frozenset[str] = frozenset(
    {
        "greenhouse.io",
        "greenhouse-mail.io",
        "lever.co",
        "gupy.io",
        "myworkday.com",
        "myworkdayjobs.com",
        "ashbyhq.com",
        "linkedin.com",
        "smartrecruiters.com",
        "icims.com",
        "bamboohr.com",
        "recruitee.com",
        "workablemail.com",
    }
)

_ROLE_STOPWORDS: frozenset[str] = frozenset(
    {
        "and",
        "for",
        "the",
        "with",
        "para",
        "com",
        "das",
        "dos",
        "uma",
        "pessoa",
    }
)

_RECRUITER_LOCALPART_TOKENS: tuple[str, ...] = (
    "recruiting",
    "recruiter",
    "recrutamento",
    "talent",
    "careers",
    "career",
    "hiring",
    "jobs",
    "people",
    "vagas",
    "selecao",
    "rh",
)

_RECRUITING_CONTEXT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bprocesso seletivo\b"),
    re.compile(r"\bcandidatura\b"),
    re.compile(r"\bsua inscricao\b"),
    re.compile(r"\byour application\b"),
    re.compile(r"\bhiring process\b"),
    re.compile(r"\bjob application\b"),
    re.compile(r"\brecruiting team\b"),
    re.compile(r"\btalent acquisition\b"),
)

_STATUS_RULES: tuple[
    tuple[EmailClassification, JobStatus, str, tuple[re.Pattern[str], ...]],
    ...,
] = (
    (
        EmailClassification.REJEITADA,
        JobStatus.REJEITADA,
        "Regra determinística de rejeição/encerramento de candidatura.",
        (
            re.compile(r"\bnot (?:be )?moving forward\b"),
            re.compile(r"\bnot to move forward\b"),
            re.compile(r"\bdecided not to proceed\b"),
            re.compile(r"\bwill not be proceeding\b"),
            re.compile(r"\bnot proceeding with your application\b"),
            re.compile(r"\bunable to move forward\b"),
            re.compile(r"\bpursue other candidates\b"),
            re.compile(r"\bmoving forward with other candidates\b"),
            re.compile(r"\bpursuing other candidates\b"),
            re.compile(r"\bselected another candidate\b"),
            re.compile(r"\bchosen another candidate\b"),
            re.compile(r"\bregret to inform\b"),
            re.compile(r"\bnot selected for\b"),
            re.compile(r"\b(?:position|role) has been filled\b"),
            re.compile(r"\bwon'?t be moving forward\b"),
            re.compile(r"\bwill not be extending an offer\b"),
            re.compile(r"\bunable to offer you\b"),
            re.compile(r"\bnot a fit at this time\b"),
            re.compile(r"\bnao seguiremos com\b"),
            re.compile(r"\bnao vamos seguir com\b"),
            re.compile(r"\bnao daremos continuidade\b"),
            re.compile(r"\bnao prosseguiremos\b"),
            re.compile(r"\bdecidimos nao (?:prosseguir|seguir)\b"),
            re.compile(r"\bnao foi selecionad[oa]\b"),
            re.compile(r"\bnao foi aprovad[oa]\b"),
            re.compile(r"\bnao avancou\b"),
            re.compile(r"\bseguir(?:emos)? com outros candidatos\b"),
            re.compile(r"\bseguindo com outros perfis\b"),
            re.compile(r"\boutros candidatos mais alinhados\b"),
            re.compile(r"\bvaga (?:foi )?encerrada\b"),
            re.compile(r"\bprocesso (?:foi )?encerrado\b"),
            re.compile(r"\bnao seguiremos adiante\b"),
            re.compile(
                r"\binfelizmente\b.{0,80}\bnao\b.{0,40}"
                r"\b(?:seguir|avancar|prosseguir|selecionad[oa]|aprovad[oa]|continuar)\b"
            ),
        ),
    ),
    (
        EmailClassification.PROPOSTA,
        JobStatus.PROPOSTA,
        "Regra determinística de proposta formal ou aprovação final.",
        (
            re.compile(r"\bformal job offer\b"),
            re.compile(r"\bjob offer\b"),
            re.compile(r"\bformal offer\b"),
            re.compile(r"\bofficial offer\b"),
            re.compile(r"\boffer letter\b"),
            re.compile(r"\bextend(?:ing)? (?:a |an )?(?:formal |official )?offer\b"),
            re.compile(r"\b(?:pleased|happy|delighted|excited|thrilled) to offer you\b"),
            re.compile(r"\boffer of employment\b"),
            re.compile(r"\bwritten offer\b"),
            re.compile(r"\bproposta de (?:emprego|trabalho)\b"),
            re.compile(r"\bproposta formal\b"),
            re.compile(r"\bcarta proposta\b"),
            re.compile(r"\bproposta salarial\b"),
            re.compile(r"\b(?:enviar|apresentar|fazer) (?:a )?(?:nossa |uma )?proposta\b"),
            re.compile(r"\bvoce foi aprovad[oa]\b"),
            re.compile(r"\bvoce foi selecionad[oa]\b"),
            re.compile(r"\baprovad[oa] no processo seletivo\b"),
            re.compile(r"\boferta (?:de emprego|formal)\b"),
        ),
    ),
    (
        EmailClassification.ENTREVISTA_TECNICA,
        JobStatus.ENTREVISTA_TECNICA,
        "Regra determinística de entrevista técnica.",
        (
            re.compile(r"\btechnical interview\b"),
            re.compile(r"\btech interview\b"),
            re.compile(r"\bcoding interview\b"),
            re.compile(r"\blive coding\b"),
            re.compile(r"\bpair programming\b"),
            re.compile(r"\bsystem design interview\b"),
            re.compile(r"\barchitecture interview\b"),
            re.compile(r"\bengineering interview\b"),
            re.compile(r"\btechnical screen\b"),
            re.compile(r"\btechnical round\b"),
            re.compile(r"\binterview with (?:the |our )?engineer(?:ing|s)\b"),
            re.compile(r"\btech lead interview\b"),
            re.compile(r"\bentrevista tecnica\b"),
            re.compile(r"\bentrevista de (?:codigo|arquitetura|system design)\b"),
            re.compile(r"\bentrevista com (?:o |a )?(?:time tecnico|equipe tecnica|tech lead)\b"),
            re.compile(r"\bentrevista com engenharia\b"),
            re.compile(r"\bbate[- ]papo tecnico\b"),
            re.compile(r"\bconversa tecnica\b"),
        ),
    ),
    (
        EmailClassification.TESTE_CASE,
        JobStatus.TESTE_CASE,
        "Regra determinística de teste técnico, desafio ou estudo de caso.",
        (
            re.compile(r"\btechnical test\b"),
            re.compile(r"\bcoding test\b"),
            re.compile(r"\bcoding challenge\b"),
            re.compile(r"\btake[- ]home\b"),
            re.compile(r"\btechnical assessment\b"),
            re.compile(r"\bonline assessment\b"),
            re.compile(r"\bskills assessment\b"),
            re.compile(r"\bcase study\b"),
            re.compile(r"\bpractical (?:test|challenge)\b"),
            re.compile(r"\b(?:coding|technical|home) assignment\b"),
            re.compile(r"\b(?:hackerrank|codility|codesignal|testgorilla|coderbyte)\b"),
            re.compile(r"\bsubmit your solution\b"),
            re.compile(r"\bcomplete the assessment\b"),
            re.compile(r"\bteste tecnico\b"),
            re.compile(r"\bdesafio tecnico\b"),
            re.compile(r"\bcase pratico\b"),
            re.compile(r"\bestudo de caso\b"),
            re.compile(r"\bprova tecnica\b"),
            re.compile(r"\bavaliacao tecnica\b"),
            re.compile(r"\b(?:teste|exercicio) pratico\b"),
            re.compile(r"\bdesafio de codigo\b"),
            re.compile(r"\benvio do case\b"),
            re.compile(r"\bprazo (?:para |de )?entrega do (?:teste|desafio|case)\b"),
        ),
    ),
    (
        EmailClassification.ENTREVISTA_RH,
        JobStatus.ENTREVISTA_RH,
        "Regra determinística de entrevista inicial / triagem com RH.",
        (
            re.compile(r"\binterview invitation\b"),
            re.compile(r"\binvite you to (?:an? )?(?:initial )?(?:recruiter |hr )?interview\b"),
            re.compile(r"\binvite you to an initial recruiter screen\b"),
            re.compile(r"\bschedule (?:an?|your) interview\b"),
            re.compile(r"\bbook your interview\b"),
            re.compile(r"\bphone screen\b"),
            re.compile(r"\binitial screen\b"),
            re.compile(r"\brecruiter screen\b"),
            re.compile(r"\brecruiter call\b"),
            re.compile(r"\bscreening call\b"),
            re.compile(r"\bintro(?:ductory)? call\b"),
            re.compile(r"\bhr interview\b"),
            re.compile(r"\bpeople interview\b"),
            re.compile(r"\bcultur(?:al|e)(?: fit)? interview\b"),
            re.compile(r"\binterview with our recruiter\b"),
            re.compile(r"\bconvite para entrevista\b"),
            re.compile(r"\bagendar (?:uma |sua )?entrevista\b"),
            re.compile(r"\bagendamento de entrevista\b"),
            re.compile(r"\bentrevista (?:com o rh|com rh|de rh)\b"),
            re.compile(r"\bentrevista (?:inicial|de triagem|comportamental)\b"),
            re.compile(r"\bentrevista (?:de fit cultural|cultural)\b"),
            re.compile(r"\bentrevista com (?:recrutador[a]?|people)\b"),
            re.compile(r"\bbate[- ]papo inicial\b"),
            re.compile(r"\bconversa inicial com\b"),
            re.compile(r"\bmarcar (?:um bate[- ]papo|uma entrevista)\b"),
            re.compile(r"\betapa de entrevista\b"),
        ),
    ),
    (
        EmailClassification.EM_ANALISE,
        JobStatus.EM_ANALISE,
        "Regra determinística de confirmação de recebimento ou perfil em análise.",
        (
            re.compile(r"\bapplication received\b"),
            re.compile(r"\bwe (?:have )?received your application\b"),
            re.compile(r"\bthank(?:s| you) for applying\b"),
            re.compile(r"\bthank(?:s| you) for your application\b"),
            re.compile(r"\bapplication (?:has been|was) submitted\b"),
            re.compile(r"\bsuccessfully applied\b"),
            re.compile(r"\bapplication is (?:currently )?under review\b"),
            re.compile(r"\b(?:currently )?reviewing your (?:application|resume|profile)\b"),
            re.compile(r"\bunder consideration\b"),
            re.compile(r"\breceived your resume\b"),
            re.compile(r"\brecebemos sua candidatura\b"),
            re.compile(r"\bcandidatura (?:recebida|enviada|confirmada|em analise)\b"),
            re.compile(r"\bobrigad[oa] por se candidatar\b"),
            re.compile(r"\bagradecemos sua candidatura\b"),
            re.compile(r"\binscricao (?:recebida|confirmada)\b"),
            re.compile(r"\b(?:curriculo|perfil) (?:esta )?em analise\b"),
            re.compile(r"\banalisando seu (?:curriculo|perfil)\b"),
            re.compile(r"\brecebemos seu curriculo\b"),
            re.compile(r"\bestamos avaliando sua candidatura\b"),
        ),
    ),
)


def _normalize_text(text: str) -> str:
    """Remove acentos, converte para minúsculas e colapsa espaços."""
    decomposed = unicodedata.normalize("NFKD", text)
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", ascii_only).strip().lower()


def _compact_alnum(text: str) -> str:
    """Mantém apenas caracteres alfanuméricos normalizados (útil para domínios)."""
    return re.sub(r"[^a-z0-9]", "", _normalize_text(text))


def _contains_phrase(haystack: str, needle: str) -> bool:
    """Verifica presença de frase inteira respeitando fronteiras de palavra."""
    if not haystack or not needle:
        return False
    return re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", haystack) is not None


def extract_sender_domain(sender: str) -> str:
    """Extrai o domínio em minúsculas a partir de um cabeçalho From/sender."""
    cleaned = sender.strip()
    if not cleaned:
        return ""

    _, addr = parseaddr(cleaned)
    candidate = addr.strip() if addr else cleaned
    if "@" not in candidate:
        return ""

    _, _, domain = candidate.rpartition("@")
    domain = domain.strip().strip(">").strip().lower()
    if not domain or " " in domain:
        return ""
    return domain


def is_ats_sender(sender: str) -> bool:
    """Indica se o remetente pertence a um domínio ou subdomínio ATS conhecido."""
    domain = extract_sender_domain(sender)
    if not domain:
        return False
    return any(
        domain == ats_domain or domain.endswith(f".{ats_domain}")
        for ats_domain in KNOWN_ATS_DOMAINS
    )


def _extract_sender_localpart(sender: str) -> str:
    _, addr = parseaddr(sender.strip())
    candidate = addr.strip() if addr else sender.strip()
    if "@" not in candidate:
        return ""
    localpart, _, _ = candidate.rpartition("@")
    return _normalize_text(localpart)


def _match_open_job(
    msg: EmailMessage,
    open_jobs: list[JobRecord],
    sender_domain: str,
    norm_sender: str,
    norm_subject: str,
    norm_snippet: str,
    norm_body: str,
) -> tuple[JobRecord | None, int]:
    """Cruza remetente, assunto e corpo com vagas abertas para escolher o melhor match."""
    domain_labels = tuple(label for label in sender_domain.split(".") if label)
    best_job: JobRecord | None = None
    best_score = 0

    for job in open_jobs:
        norm_company = _normalize_text(job.empresa)
        if not norm_company:
            continue

        company_score = 0
        if _contains_phrase(norm_subject, norm_company):
            company_score += 6
        if _contains_phrase(norm_sender, norm_company):
            company_score += 5
        if _contains_phrase(norm_snippet, norm_company):
            company_score += 3
        if _contains_phrase(norm_body, norm_company):
            company_score += 2

        compact_company = _compact_alnum(job.empresa)
        if len(compact_company) >= 4 and any(
            compact_company == label or compact_company in label for label in domain_labels
        ):
            company_score += 5

        if company_score == 0:
            continue

        role_score = 0
        norm_role = _normalize_text(job.cargo)
        if norm_role:
            if _contains_phrase(norm_subject, norm_role):
                role_score += 5
            elif _contains_phrase(norm_body, norm_role):
                role_score += 3
            else:
                role_tokens = [
                    token
                    for token in re.findall(r"[a-z0-9]+", norm_role)
                    if len(token) >= 3 and token not in _ROLE_STOPWORDS
                ]
                for token in role_tokens:
                    if _contains_phrase(norm_subject, token):
                        role_score += 2
                    elif _contains_phrase(norm_body, token):
                        role_score += 1

        platform_score = 0
        compact_platform = _compact_alnum(job.plataforma)
        if compact_platform and compact_platform in sender_domain.replace("-", ""):
            platform_score += 1

        total_score = company_score + role_score + platform_score
        if total_score > best_score:
            best_score = total_score
            best_job = job

    return best_job, best_score


def _has_recruiting_context(
    msg: EmailMessage,
    norm_text: str,
) -> bool:
    """Detecta contexto forte de recrutamento quando o remetente não é ATS conhecido."""
    has_unsubscribe = any(key.lower() == "list-unsubscribe" for key in msg.raw_headers)
    if has_unsubscribe:
        return False

    localpart = _extract_sender_localpart(msg.sender)
    sender_looks_recruiting = any(token in localpart for token in _RECRUITER_LOCALPART_TOKENS)
    text_looks_recruiting = any(
        pattern.search(norm_text) for pattern in _RECRUITING_CONTEXT_PATTERNS
    )

    return sender_looks_recruiting and text_looks_recruiting


def classify_email_deterministic(
    msg: EmailMessage,
    open_jobs: list[JobRecord],
) -> EmailMatchResult:
    """Classifica um e-mail com 0 tokens cruzando vagas abertas, ATS e regras bilíngues."""
    sender_domain = extract_sender_domain(msg.sender)
    ats_sender = is_ats_sender(msg.sender)

    norm_sender = _normalize_text(msg.sender)
    norm_subject = _normalize_text(msg.subject)
    norm_snippet = _normalize_text(msg.snippet)
    norm_body = _normalize_text(msg.body)
    norm_full = " ".join(part for part in (norm_subject, norm_snippet, norm_body) if part)

    matched_job, _match_score = _match_open_job(
        msg=msg,
        open_jobs=open_jobs,
        sender_domain=sender_domain,
        norm_sender=norm_sender,
        norm_subject=norm_subject,
        norm_snippet=norm_snippet,
        norm_body=norm_body,
    )

    is_relevant = matched_job is not None or ats_sender or _has_recruiting_context(msg, norm_full)
    if not is_relevant:
        return EmailMatchResult(
            message=msg,
            classification=EmailClassification.IGNORED,
            suggested_status=None,
            matched_job_id=None,
            matched_company=None,
            confidence="high",
            reason=(
                "Mensagem sem vínculo com vagas abertas, domínios ATS ou contexto de recrutamento."
            ),
            needs_ai=False,
        )

    matched_job_id = matched_job.id if matched_job is not None else None
    matched_company = matched_job.empresa if matched_job is not None else None

    for classification, suggested_status, reason, patterns in _STATUS_RULES:
        if any(pattern.search(norm_full) for pattern in patterns):
            confidence = "high" if matched_job is not None else "medium"
            return EmailMatchResult(
                message=msg,
                classification=classification,
                suggested_status=suggested_status,
                matched_job_id=matched_job_id,
                matched_company=matched_company,
                confidence=confidence,
                reason=reason,
                needs_ai=False,
            )

    return EmailMatchResult(
        message=msg,
        classification=EmailClassification.AMBIGUOUS,
        suggested_status=None,
        matched_job_id=matched_job_id,
        matched_company=matched_company,
        confidence="low",
        reason=(
            "E-mail associado a vaga aberta ou domínio ATS, porém sem padrão determinístico "
            "claro de mudança de status."
        ),
        needs_ai=True,
    )
