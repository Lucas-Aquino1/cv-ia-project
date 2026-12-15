"""Interface de linha de comando (CLI) determinística do CV Copilot."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import unicodedata
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from cv_copilot import __version__
from cv_copilot.ai import (
    GeminiProvider,
    LLMProvider,
    LLMProviderError,
    TailorValidationError,
    classify_ambiguous_email,
    generate_tailored_patch,
)
from cv_copilot.core import (
    AppConfig,
    JobRecord,
    JobRepository,
    JobStatus,
    load_config,
    sync_spreadsheet,
)
from cv_copilot.core.models import utc_now_iso
from cv_copilot.email_sync import (
    EmailClient,
    GmailApiClient,
    ImapGmailClient,
    classify_email_deterministic,
    load_checkpoint,
    save_checkpoint,
)
from cv_copilot.resume import (
    HallucinationError,
    audit_existing_resume,
    calculate_ats_score,
    convert_docx_to_pdf,
    load_master_profile,
    load_synonyms,
    render_resume_docx,
    validate_cv_patch,
)
from cv_copilot.scraper import (
    JobSnapshot,
    ScrapeOutcome,
    fetch_job_url,
    fetch_job_with_playwright,
    parse_job_html,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]


def check_environment() -> dict[str, object]:
    """Coleta informações diagnósticas básicas do ambiente local."""
    word_path = Path(r"C:\Program Files\Microsoft Office\root\Office16\WINWORD.EXE")
    return {
        "version": __version__,
        "python": sys.version.split()[0],
        "git_available": shutil.which("git") is not None,
        "soffice_available": shutil.which("soffice") is not None,
        "word_available": word_path.exists(),
    }


def _slugify(value: str, fallback: str = "item") -> str:
    """Converte texto livre em slug seguro para nomes de arquivos e pastas."""
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", normalized.lower()).strip("-")
    return cleaned[:48] or fallback


def _safe_filename_part(value: str, fallback: str = "Candidato") -> str:
    """Normaliza nome para composição de arquivos de currículo."""
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", normalized).strip("_")
    return cleaned[:40] or fallback


def _emit_output(payload: Any, as_json: bool, text_lines: list[str]) -> None:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for line in text_lines:
            print(line)


def _application_dir(cfg: AppConfig, job: JobRecord) -> Path:
    """Localiza ou define a pasta de artefatos de uma vaga (`applications/<id>-<slug>`)."""
    base = cfg.paths.applications_dir
    if base.is_dir():
        existing = sorted(p for p in base.glob(f"{job.id}-*") if p.is_dir())
        if existing:
            return existing[0]
    company_slug = _slugify(job.empresa, fallback="empresa")
    role_slug = _slugify(job.cargo, fallback="vaga")
    return base / f"{job.id}-{company_slug}-{role_slug}"


def _resolve_synonyms_path(cfg: AppConfig, explicit: Path | None) -> Path | None:
    if explicit is not None:
        return explicit
    candidates: list[Path] = []
    if cfg.source_path is not None:
        candidates.append(cfg.source_path.parent / "synonyms.yaml")
    candidates.append(Path.cwd() / "config" / "synonyms.yaml")
    candidates.append(_REPO_ROOT / "config" / "synonyms.yaml")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _resolve_profile_path(cfg: AppConfig, language: str, explicit: Path | None) -> Path:
    if explicit is not None:
        return explicit
    candidates: list[Path] = []
    for key in (language, cfg.language_default):
        if key and key in cfg.profiles:
            candidates.append(cfg.profiles[key])
    candidates.append(_REPO_ROOT / "profiles" / "master_profile.example.yaml")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        "Perfil-mestre não encontrado. Informe `--profile` ou configure `profiles` no config.yaml."
    )


def _resolve_template_path(cfg: AppConfig, language: str, explicit: Path | None) -> Path:
    if explicit is not None:
        return explicit
    candidates: list[Path] = []
    for key in (language, cfg.language_default):
        if key and key in cfg.templates:
            candidates.append(cfg.templates[key])
    candidates.append(_REPO_ROOT / "templates" / "cv_template.example.docx")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        "Template .docx não encontrado. Informe `--template` ou configure `templates` no YAML."
    )


def _outcome_to_status(outcome: ScrapeOutcome, explicit_status: str | None) -> JobStatus:
    if explicit_status:
        return JobStatus(explicit_status)
    if outcome is ScrapeOutcome.CLOSED:
        return JobStatus.ENCERRADA
    if outcome in {ScrapeOutcome.MANUAL_ACTION_REQUIRED, ScrapeOutcome.NEEDS_BROWSER}:
        return JobStatus.REQUER_ACAO_MANUAL
    return JobStatus.SALVA


def _serialize_snapshot(snapshot: JobSnapshot) -> dict[str, Any]:
    data = asdict(snapshot)
    data["outcome"] = snapshot.outcome.value
    return data


def _load_job_context(
    cfg: AppConfig,
    repo: JobRepository,
    *,
    job_id: str | None,
    job_file: Path | None,
    url: str | None,
) -> tuple[str, JobRecord | None, Path | None]:
    """Obtém texto da vaga a partir de `--job-file`, `--job-id` ou `--url`."""
    job: JobRecord | None = None
    app_dir: Path | None = None

    if job_id:
        repo.init_schema()
        job = repo.get_job(job_id)
        if job is None:
            raise KeyError(f"Vaga não encontrada no SQLite: {job_id}")
        app_dir = _application_dir(cfg, job)

    if job_file is not None:
        if not job_file.is_file():
            raise FileNotFoundError(f"Arquivo da vaga não encontrado: {job_file}")
        suffix = job_file.suffix.lower()
        raw_content = job_file.read_text(encoding="utf-8")
        if suffix == ".json":
            loaded = json.loads(raw_content)
            text = str(loaded.get("description_text") or "")
        elif suffix in {".html", ".htm"}:
            text = parse_job_html(raw_content, url=url or str(job_file)).description_text
        else:
            text = raw_content
        return text, job, app_dir

    if job is not None and app_dir is not None:
        snapshot_path = app_dir / "job_snapshot.json"
        if not snapshot_path.is_file():
            raise FileNotFoundError(
                f"Snapshot da vaga não encontrado em {snapshot_path}. Informe `--job-file`."
            )
        loaded = json.loads(snapshot_path.read_text(encoding="utf-8"))
        return str(loaded.get("description_text") or ""), job, app_dir

    if url:
        snapshot = fetch_job_url(url)
        if snapshot.outcome is not ScrapeOutcome.OK or not snapshot.description_text.strip():
            raise RuntimeError(
                f"Não foi possível extrair descrição da URL ({snapshot.outcome.value}): {url}"
            )
        return snapshot.description_text, None, None

    raise ValueError("Informe ao menos uma origem da vaga: `--job-id`, `--job-file` ou `--url`.")


def _cmd_init(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    repo = JobRepository(cfg.paths.database)
    repo.init_schema()
    cfg.paths.applications_dir.mkdir(parents=True, exist_ok=True)
    report = sync_spreadsheet(repo, cfg.paths.spreadsheet)

    payload = {
        "database": str(cfg.paths.database),
        "spreadsheet": str(cfg.paths.spreadsheet),
        "applications_dir": str(cfg.paths.applications_dir),
        "exported_count": report.exported_count,
    }
    _emit_output(
        payload,
        args.json,
        [
            f"Banco SQLite inicializado: {cfg.paths.database}",
            f"Planilha sincronizada: {cfg.paths.spreadsheet}",
            f"Diretório de candidaturas: {cfg.paths.applications_dir}",
        ],
    )
    return 0


def _cmd_add_job(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    repo = JobRepository(cfg.paths.database)
    repo.init_schema()

    snapshot: JobSnapshot
    if args.html_file is not None:
        html_path = Path(args.html_file)
        if not html_path.is_file():
            print(f"Erro: arquivo HTML não encontrado: {html_path}", file=sys.stderr)
            return 1
        html = html_path.read_text(encoding="utf-8")
        snapshot = parse_job_html(html, url=args.url or html_path.as_uri())
    elif args.url:
        snapshot = fetch_job_url(args.url)
    elif args.empresa and args.cargo:
        snapshot = JobSnapshot(
            url="",
            final_url="",
            outcome=ScrapeOutcome.OK,
            empresa=args.empresa,
            cargo=args.cargo,
            plataforma=args.plataforma or "",
            idioma=args.idioma or cfg.language_default,
        )
    else:
        print(
            "Erro: informe `--url`, `--html-file` ou `--empresa` + `--cargo`.",
            file=sys.stderr,
        )
        return 1

    if snapshot.outcome is ScrapeOutcome.ERROR and not (args.empresa and args.cargo):
        print(
            f"Erro ao coletar vaga ({snapshot.outcome.value}): {args.url}",
            file=sys.stderr,
        )
        return 1

    status = _outcome_to_status(snapshot.outcome, args.status)
    record = JobRecord(
        empresa=args.empresa or snapshot.empresa,
        cargo=args.cargo or snapshot.cargo,
        status=status,
        plataforma=args.plataforma or snapshot.plataforma,
        url=args.url or snapshot.final_url or snapshot.url,
        idioma=args.idioma or snapshot.idioma or cfg.language_default,
        modelo_trabalho=snapshot.modelo_trabalho,
        localidade=snapshot.localidade,
    )
    saved = repo.upsert_job(record)

    app_dir = _application_dir(cfg, saved)
    app_dir.mkdir(parents=True, exist_ok=True)
    snapshot_path = app_dir / "job_snapshot.json"
    snapshot_path.write_text(
        json.dumps(_serialize_snapshot(snapshot), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    if not args.no_sync:
        sync_spreadsheet(repo, cfg.paths.spreadsheet)

    payload = {
        "id": saved.id,
        "empresa": saved.empresa,
        "cargo": saved.cargo,
        "status": saved.status.value,
        "plataforma": saved.plataforma,
        "idioma": saved.idioma,
        "url": saved.url,
        "outcome": snapshot.outcome.value,
        "snapshot_path": str(snapshot_path),
    }
    _emit_output(
        payload,
        args.json,
        [
            f"Vaga registrada: {saved.id} | {saved.empresa or '-'} - {saved.cargo or '-'}",
            f"Status: {saved.status.value} (coleta: {snapshot.outcome.value})",
            f"Snapshot salvo em: {snapshot_path}",
        ],
    )
    return 0


def _cmd_list_jobs(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    repo = JobRepository(cfg.paths.database)
    repo.init_schema()

    status_filter = JobStatus(args.status) if args.status else None
    jobs = repo.list_jobs(status=status_filter, active_only=args.active_only)

    payload = [
        {
            "id": job.id,
            "empresa": job.empresa,
            "cargo": job.cargo,
            "status": job.status.value,
            "plataforma": job.plataforma,
            "score_ats": job.score_ats,
            "ultima_atualizacao": job.ultima_atualizacao,
            "proxima_acao": job.proxima_acao,
        }
        for job in jobs
    ]
    if jobs:
        lines = [
            f"{job.id} | {job.status.value} | {job.empresa or '-'} | {job.cargo or '-'} | "
            f"ATS: {job.score_ats if job.score_ats is not None else '-'}"
            for job in jobs
        ]
    else:
        lines = ["Nenhuma vaga encontrada."]

    _emit_output(payload, args.json, lines)
    return 0


def _cmd_sync_sheet(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    repo = JobRepository(cfg.paths.database)
    repo.init_schema()
    report = sync_spreadsheet(repo, cfg.paths.spreadsheet)

    payload = {
        "spreadsheet": str(cfg.paths.spreadsheet),
        "exported_count": report.exported_count,
        "imported_updates": report.imported_updates,
        "updated_job_ids": report.updated_job_ids,
        "backup_path": str(report.backup_path) if report.backup_path else None,
    }
    _emit_output(
        payload,
        args.json,
        [
            f"Planilha sincronizada: {cfg.paths.spreadsheet}",
            f"Linhas exportadas: {report.exported_count} | "
            f"Atualizações importadas: {report.imported_updates} | "
            f"IDs atualizados: {', '.join(report.updated_job_ids) or '-'}",
        ],
    )
    return 0


def _cmd_match_ats(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    repo = JobRepository(cfg.paths.database)

    job_text, job, app_dir = _load_job_context(
        cfg,
        repo,
        job_id=args.job_id,
        job_file=args.job_file,
        url=args.url,
    )
    language = job.idioma if job and job.idioma else cfg.language_default
    profile_path = _resolve_profile_path(cfg, language, args.profile)
    profile = load_master_profile(profile_path)

    synonyms_path = _resolve_synonyms_path(cfg, args.synonyms)
    synonyms = load_synonyms(synonyms_path) if synonyms_path is not None else None
    report = calculate_ats_score(profile, job_text, synonyms=synonyms)

    report_path: Path | None = None
    if job is not None and app_dir is not None:
        app_dir.mkdir(parents=True, exist_ok=True)
        report_path = app_dir / "ats_report.json"
        report_payload = {
            "job_id": job.id,
            "score": report.score,
            "matched_keywords": report.matched_keywords,
            "missing_keywords": report.missing_keywords,
            "synonym_hits": report.synonym_hits,
        }
        report_path.write_text(
            json.dumps(report_payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        repo.upsert_job(replace(job, score_ats=float(report.score)))

    payload = {
        "job_id": job.id if job else None,
        "score": report.score,
        "matched_keywords": report.matched_keywords,
        "missing_keywords": report.missing_keywords,
        "synonym_hits": report.synonym_hits,
        "report_path": str(report_path) if report_path else None,
    }
    _emit_output(
        payload,
        args.json,
        [
            f"Score ATS: {report.score}/100",
            f"Keywords encontradas ({len(report.matched_keywords)}): "
            f"{', '.join(report.matched_keywords) or '-'}",
            f"Keywords ausentes ({len(report.missing_keywords)}): "
            f"{', '.join(report.missing_keywords) or '-'}",
        ],
    )
    return 0


def _cmd_render_cv(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    repo = JobRepository(cfg.paths.database)

    job: JobRecord | None = None
    app_dir: Path | None = None
    if args.job_id:
        repo.init_schema()
        job = repo.get_job(args.job_id)
        if job is None:
            print(f"Erro: vaga não encontrada: {args.job_id}", file=sys.stderr)
            return 1
        app_dir = _application_dir(cfg, job)

    language = job.idioma if job and job.idioma else cfg.language_default
    profile_path = _resolve_profile_path(cfg, language, args.profile)
    template_path = _resolve_template_path(cfg, language, args.template)
    profile = load_master_profile(profile_path)

    validated_patch = None
    if args.patch is not None:
        patch_path = Path(args.patch)
        if not patch_path.is_file():
            print(f"Erro: arquivo de patch não encontrado: {patch_path}", file=sys.stderr)
            return 1
        patch_data = json.loads(patch_path.read_text(encoding="utf-8"))
        try:
            validated_patch = validate_cv_patch(profile, patch_data)
        except HallucinationError as exc:
            print(f"Erro anti-alucinação ao validar patch: {exc}", file=sys.stderr)
            return 1

    if args.output_docx is not None:
        output_docx = Path(args.output_docx)
    else:
        target_dir = app_dir or (cfg.paths.applications_dir / "manual")
        candidate_part = _safe_filename_part(profile.candidate.full_name, fallback="Candidato")
        company_part = _safe_filename_part(job.empresa if job else "Geral", fallback="Geral")
        output_docx = target_dir / f"Curriculo_{candidate_part}_{company_part}.docx"

    rendered_docx = render_resume_docx(template_path, profile, validated_patch, output_docx)

    rendered_pdf: Path | None = None
    if not args.no_pdf:
        backend = args.pdf_backend or cfg.pdf.converter
        rendered_pdf = convert_docx_to_pdf(
            rendered_docx,
            pdf_path=args.output_pdf,
            backend=backend,
        )

    if job is not None:
        cv_version = str(rendered_pdf or rendered_docx)
        repo.upsert_job(replace(job, curriculo_versao=cv_version))

    payload = {
        "job_id": job.id if job else None,
        "docx_path": str(rendered_docx),
        "pdf_path": str(rendered_pdf) if rendered_pdf else None,
    }
    lines = [f"Currículo DOCX gerado: {rendered_docx}"]
    if rendered_pdf is not None:
        lines.append(f"Currículo PDF gerado: {rendered_pdf}")
    _emit_output(payload, args.json, lines)
    return 0


def _cmd_audit_cv(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    repo = JobRepository(cfg.paths.database)

    job_text, _, _ = _load_job_context(
        cfg,
        repo,
        job_id=args.job_id,
        job_file=args.job_file,
        url=args.url,
    )
    synonyms_path = _resolve_synonyms_path(cfg, args.synonyms)
    synonyms = load_synonyms(synonyms_path) if synonyms_path is not None else None

    results: list[dict[str, Any]] = []
    for resume_path in args.resumes:
        report = audit_existing_resume(resume_path, job_text, synonyms=synonyms)
        results.append(
            {
                "resume": str(resume_path),
                "score": report.score,
                "matched_keywords": report.matched_keywords,
                "missing_keywords": report.missing_keywords,
                "synonym_hits": report.synonym_hits,
            }
        )

    results.sort(key=lambda item: item["score"], reverse=True)
    lines = [
        f"{idx}. {item['resume']} — Score ATS: {item['score']}/100 "
        f"(ausentes: {', '.join(item['missing_keywords'][:8]) or 'nenhuma'})"
        for idx, item in enumerate(results, start=1)
    ]
    _emit_output(results, args.json, lines)
    return 0


def _create_ai_provider(model: str) -> LLMProvider:
    """Instancia o provedor plugável de IA (injetável/mockável nos testes)."""
    return GeminiProvider(model=model)


def _create_email_client(
    backend: str,
    *,
    token_path: Path | None = None,
    credentials_path: Path | None = None,
) -> EmailClient:
    """Instancia o cliente de e-mail configurado (IMAP ou Gmail API)."""
    if backend == "gmail-api":
        return GmailApiClient(token_path=token_path, credentials_path=credentials_path)
    if backend == "imap":
        return ImapGmailClient()
    raise ValueError(f"Backend de e-mail não suportado: {backend}")


def _format_daily_digest(
    checked_at: str,
    summary: dict[str, Any],
    active_with_next_action: list[JobRecord],
) -> str:
    """Formata o resumo diário em Markdown (`daily_digest.md`)."""
    lines = [
        "# Resumo Diário — CV Copilot",
        "",
        f"- **Execução (UTC):** {checked_at}",
        f"- **Vagas verificadas:** {summary['checked_count']}",
        f"- **Método HTTP/JSON-LD:** {summary['http_count']}",
        f"- **Método Playwright (fallback):** {summary['playwright_count']}",
        "",
        "## Vagas Encerradas Automaticamente (`Salva` -> `Encerrada`)",
    ]
    closed_saved: list[dict[str, Any]] = summary["closed_saved"]
    if closed_saved:
        for item in closed_saved:
            lines.append(f"- `{item['id']}` — **{item['empresa']}** ({item['cargo']})")
    else:
        lines.append("- Nenhuma.")

    lines.extend(["", "## Alertas: Vagas Já Candidatadas Detectadas como Encerradas"])
    closed_applied: list[dict[str, Any]] = summary["closed_applied_alerts"]
    if closed_applied:
        for item in closed_applied:
            lines.append(
                f"- `{item['id']}` — **{item['empresa']}** ({item['cargo']}) | "
                f"Status preservado: `{item['status']}` (revisão humana recomendada)"
            )
    else:
        lines.append("- Nenhum alerta.")

    lines.extend(["", "## Requer Ação Manual (CAPTCHA / Login / Bloqueio)"])
    manual_items: list[dict[str, Any]] = summary["manual_action_required"]
    if manual_items:
        for item in manual_items:
            lines.append(
                f"- `{item['id']}` — **{item['empresa']}** ({item['cargo']}) | "
                f"Motivo: `{item['reason']}`"
            )
    else:
        lines.append("- Nenhuma vaga bloqueada.")

    errors: list[dict[str, Any]] = summary["errors"]
    if errors:
        lines.extend(["", "## Erros de Coleta"])
        for item in errors:
            lines.append(f"- `{item['id']}` — **{item['empresa']}**: {item['error']}")

    lines.extend(["", "## Vagas Ativas com Próxima Ação Pendente"])
    if active_with_next_action:
        for job in active_with_next_action:
            lines.append(
                f"- `{job.id}` — **{job.empresa or '-'}** ({job.cargo or '-'}) "
                f"[{job.status.value}]: {job.proxima_acao}"
            )
    else:
        lines.append("- Nenhuma próxima ação cadastrada.")

    lines.append("")
    return "\n".join(lines)


def _cmd_tailor_cv(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    repo = JobRepository(cfg.paths.database)

    job_text, job, app_dir = _load_job_context(
        cfg,
        repo,
        job_id=args.job_id,
        job_file=args.job_file,
        url=args.url,
    )
    language = job.idioma if job and job.idioma else cfg.language_default
    profile_path = _resolve_profile_path(cfg, language, args.profile)
    profile = load_master_profile(profile_path)

    synonyms_path = _resolve_synonyms_path(cfg, args.synonyms)
    synonyms = load_synonyms(synonyms_path) if synonyms_path is not None else None
    ats_report = calculate_ats_score(profile, job_text, synonyms=synonyms)

    model = args.model or cfg.ai.model
    provider = _create_ai_provider(model)
    try:
        tailor_result = generate_tailored_patch(
            profile,
            job_text,
            provider,
            ats_report=ats_report,
        )
    except (TailorValidationError, LLMProviderError) as exc:
        print(f"Erro ao gerar cv_patch via IA: {exc}", file=sys.stderr)
        return 1

    target_dir = app_dir or (cfg.paths.applications_dir / "manual")
    target_dir.mkdir(parents=True, exist_ok=True)
    patch_path = Path(args.output_patch) if args.output_patch else (target_dir / "cv_patch.json")
    patch_path.parent.mkdir(parents=True, exist_ok=True)
    patch_path.write_text(
        json.dumps(tailor_result.patch, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    if job is not None:
        report_path = target_dir / "ats_report.json"
        report_path.write_text(
            json.dumps(
                {
                    "job_id": job.id,
                    "score": ats_report.score,
                    "matched_keywords": ats_report.matched_keywords,
                    "missing_keywords": ats_report.missing_keywords,
                    "synonym_hits": ats_report.synonym_hits,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        job = repo.upsert_job(replace(job, score_ats=float(ats_report.score)))

    should_render = bool(args.auto or not cfg.ai.require_confirmation)
    rendered_docx: Path | None = None
    rendered_pdf: Path | None = None
    if should_render:
        template_path = _resolve_template_path(cfg, language, args.template)
        candidate_part = _safe_filename_part(profile.candidate.full_name, fallback="Candidato")
        company_part = _safe_filename_part(job.empresa if job else "Geral", fallback="Geral")
        output_docx = target_dir / f"Curriculo_{candidate_part}_{company_part}.docx"
        rendered_docx = render_resume_docx(
            template_path, profile, tailor_result.validated, output_docx
        )
        if not args.no_pdf:
            backend = args.pdf_backend or cfg.pdf.converter
            rendered_pdf = convert_docx_to_pdf(rendered_docx, backend=backend)
        if job is not None:
            repo.upsert_job(replace(job, curriculo_versao=str(rendered_pdf or rendered_docx)))

    payload = {
        "job_id": job.id if job else None,
        "model": model,
        "attempts": tailor_result.attempts,
        "ats_score": ats_report.score,
        "patch_path": str(patch_path),
        "requires_confirmation": not should_render,
        "docx_path": str(rendered_docx) if rendered_docx else None,
        "pdf_path": str(rendered_pdf) if rendered_pdf else None,
        "changed_fields": sorted(tailor_result.patch.keys()),
    }
    lines = [
        f"Score ATS base: {ats_report.score}/100 | Tentativas IA: {tailor_result.attempts}",
        f"Patch validado salvo em: {patch_path}",
        f"Campos ajustados: {', '.join(sorted(tailor_result.patch.keys())) or '-'}",
    ]
    if rendered_docx is not None:
        lines.append(f"Currículo DOCX gerado: {rendered_docx}")
    if rendered_pdf is not None:
        lines.append(f"Currículo PDF gerado: {rendered_pdf}")
    if not should_render:
        lines.append(
            f"Revise o diff e execute `cv-copilot render-cv --patch {patch_path}` "
            "(ou reexecute com `--auto`)."
        )
    _emit_output(payload, args.json, lines)
    return 0


def _run_email_sync(
    cfg: AppConfig,
    repo: JobRepository,
    *,
    backend: str,
    checkpoint_path: Path,
    limit: int,
    use_ai: bool,
    model: str,
    dry_run: bool,
    no_sync: bool,
) -> dict[str, Any]:
    repo.init_schema()
    open_jobs = repo.list_jobs(active_only=True)
    jobs_by_id = {job.id: job for job in open_jobs}
    checkpoint = load_checkpoint(checkpoint_path)

    client = _create_email_client(backend)
    messages, next_checkpoint = client.fetch_new_messages(checkpoint, limit=limit)

    provider: LLMProvider | None = None
    applied_updates: list[dict[str, Any]] = []
    ambiguous_items: list[dict[str, Any]] = []
    ignored_count = 0

    for msg in messages:
        match = classify_email_deterministic(msg, open_jobs)
        matched_job_id = match.matched_job_id
        suggested_status = match.suggested_status
        classification = match.classification.value
        reason = match.reason

        if match.needs_ai:
            if use_ai:
                if provider is None:
                    provider = _create_ai_provider(model)
                ai_res = classify_ambiguous_email(
                    msg.subject,
                    msg.sender,
                    msg.snippet or msg.body,
                    open_jobs,
                    provider,
                )
                matched_job_id = ai_res.matched_job_id
                suggested_status = ai_res.suggested_status
                reason = ai_res.reason
                if matched_job_id is None or suggested_status is None:
                    ambiguous_items.append(
                        {
                            "message_id": msg.message_id,
                            "subject": msg.subject,
                            "sender": msg.sender,
                            "reason": reason,
                        }
                    )
                    continue
            else:
                ambiguous_items.append(
                    {
                        "message_id": msg.message_id,
                        "subject": msg.subject,
                        "sender": msg.sender,
                        "reason": reason,
                    }
                )
                continue

        if matched_job_id is None or suggested_status is None:
            ignored_count += 1
            continue

        target_job = jobs_by_id.get(matched_job_id)
        if target_job is None:
            ignored_count += 1
            continue

        previous_status = target_job.status.value
        email_summary = f"{msg.date} | {msg.subject}".strip(" |")
        if not dry_run:
            updated = repo.upsert_job(
                replace(
                    target_job,
                    status=suggested_status,
                    ultimo_email_resumo=email_summary,
                )
            )
            jobs_by_id[updated.id] = updated

        applied_updates.append(
            {
                "job_id": target_job.id,
                "empresa": target_job.empresa,
                "previous_status": previous_status,
                "new_status": suggested_status.value,
                "classification": classification,
                "subject": msg.subject,
                "reason": reason,
            }
        )

    if not dry_run:
        save_checkpoint(checkpoint_path, next_checkpoint)
        if not no_sync:
            sync_spreadsheet(repo, cfg.paths.spreadsheet)

    return {
        "backend": backend,
        "dry_run": dry_run,
        "messages_fetched": len(messages),
        "applied_count": len(applied_updates),
        "updates": applied_updates,
        "ambiguous": ambiguous_items,
        "ignored_count": ignored_count,
        "checkpoint_path": str(checkpoint_path),
        "last_uid": next_checkpoint.last_uid,
        "last_history_id": next_checkpoint.last_history_id,
    }


def _cmd_sync_email(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    repo = JobRepository(cfg.paths.database)
    checkpoint_path = (
        Path(args.checkpoint)
        if args.checkpoint is not None
        else (cfg.paths.database.parent / "email_checkpoint.json")
    )
    payload = _run_email_sync(
        cfg,
        repo,
        backend=args.backend,
        checkpoint_path=checkpoint_path,
        limit=args.limit,
        use_ai=args.use_ai,
        model=args.model or cfg.ai.model,
        dry_run=args.dry_run,
        no_sync=args.no_sync,
    )
    lines = [
        f"E-mails analisados ({payload['backend']}): {payload['messages_fetched']} | "
        f"Atualizações: {payload['applied_count']} | "
        f"Ambíguos: {len(payload['ambiguous'])} | Ignorados: {payload['ignored_count']}",
    ]
    for upd in payload["updates"]:
        lines.append(
            f"- {upd['job_id']} ({upd['empresa']}): {upd['previous_status']} -> {upd['new_status']}"
        )
    _emit_output(payload, args.json, lines)
    return 0


def _cmd_check_daily(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    repo = JobRepository(cfg.paths.database)
    repo.init_schema()

    checked_at = utc_now_iso()
    active_jobs = repo.list_jobs(active_only=True)

    http_count = 0
    playwright_count = 0
    closed_saved: list[dict[str, Any]] = []
    closed_applied_alerts: list[dict[str, Any]] = []
    manual_action_required: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    for job in active_jobs:
        if not job.url:
            continue
        snapshot = fetch_job_url(job.url)
        used_playwright = False
        if snapshot.outcome is ScrapeOutcome.NEEDS_BROWSER and not args.no_playwright:
            snapshot = fetch_job_with_playwright(
                job.url,
                user_data_dir=cfg.paths.playwright_profile,
                headless=not args.headed,
            )
            used_playwright = True

        if used_playwright:
            playwright_count += 1
        else:
            http_count += 1

        new_status = job.status
        if snapshot.outcome is ScrapeOutcome.MANUAL_ACTION_REQUIRED:
            new_status = JobStatus.REQUER_ACAO_MANUAL
            reason = str(snapshot.raw_metadata.get("reason") or "login_ou_captcha")
            manual_action_required.append(
                {
                    "id": job.id,
                    "empresa": job.empresa,
                    "cargo": job.cargo,
                    "reason": reason,
                }
            )
        elif snapshot.outcome is ScrapeOutcome.CLOSED:
            if job.status is JobStatus.SALVA:
                new_status = JobStatus.ENCERRADA
                closed_saved.append({"id": job.id, "empresa": job.empresa, "cargo": job.cargo})
            else:
                closed_applied_alerts.append(
                    {
                        "id": job.id,
                        "empresa": job.empresa,
                        "cargo": job.cargo,
                        "status": job.status.value,
                    }
                )
        elif snapshot.outcome is ScrapeOutcome.ERROR:
            errors.append(
                {
                    "id": job.id,
                    "empresa": job.empresa,
                    "error": str(snapshot.raw_metadata.get("error") or "erro_coleta"),
                }
            )

        repo.upsert_job(replace(job, status=new_status, ultima_checagem=checked_at))

    email_summary: dict[str, Any] | None = None
    if args.sync_email:
        checkpoint_path = cfg.paths.database.parent / "email_checkpoint.json"
        email_summary = _run_email_sync(
            cfg,
            repo,
            backend=args.email_backend,
            checkpoint_path=checkpoint_path,
            limit=50,
            use_ai=False,
            model=cfg.ai.model,
            dry_run=False,
            no_sync=True,
        )

    if not args.no_sync:
        sync_spreadsheet(repo, cfg.paths.spreadsheet)

    refreshed_active = [item for item in repo.list_jobs(active_only=True) if item.proxima_acao]
    digest_path = (
        Path(args.digest)
        if args.digest is not None
        else (cfg.paths.database.parent / "daily_digest.md")
    )
    digest_path.parent.mkdir(parents=True, exist_ok=True)

    summary_payload: dict[str, Any] = {
        "checked_at": checked_at,
        "checked_count": http_count + playwright_count,
        "http_count": http_count,
        "playwright_count": playwright_count,
        "closed_saved": closed_saved,
        "closed_applied_alerts": closed_applied_alerts,
        "manual_action_required": manual_action_required,
        "errors": errors,
        "email_sync": email_summary,
        "digest_path": str(digest_path),
    }
    digest_md = _format_daily_digest(checked_at, summary_payload, refreshed_active)
    digest_path.write_text(digest_md, encoding="utf-8")

    lines = [
        f"Verificação diária concluída: {summary_payload['checked_count']} vagas "
        f"(HTTP: {http_count}, Playwright: {playwright_count})",
        f"Encerradas (Salva): {len(closed_saved)} | "
        f"Alertas (Candidatadas): {len(closed_applied_alerts)} | "
        f"Requer Ação Manual: {len(manual_action_required)}",
        f"Resumo salvo em: {digest_path}",
    ]
    _emit_output(summary_payload, args.json, lines)
    return 0


def _build_common_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Caminho alternativo para config.yaml (padrão: config/config.yaml).",
    )
    common.add_argument(
        "--json",
        action="store_true",
        help="Imprime a saída estruturada em JSON.",
    )
    return common


def build_parser() -> argparse.ArgumentParser:
    """Constrói o parser principal da CLI com os subcomandos determinísticos."""
    parser = argparse.ArgumentParser(
        prog="cv-copilot",
        description="Copilot determinístico para gestão de vagas e adaptação de currículos.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )

    common = _build_common_parser()
    subparsers = parser.add_subparsers(dest="command")

    subparsers.add_parser("doctor", help="Verifica dependências locais do ambiente.")

    subparsers.add_parser(
        "init",
        parents=[common],
        help="Inicializa tracker.db, vagas.xlsx e diretório applications.",
    )

    add_job_parser = subparsers.add_parser(
        "add-job",
        parents=[common],
        help="Extrai metadados determinísticos de uma vaga e salva no SQLite.",
    )
    add_job_parser.add_argument("--url", default="", help="URL da vaga.")
    add_job_parser.add_argument(
        "--html-file",
        type=Path,
        default=None,
        help="Arquivo HTML local da vaga para extração offline.",
    )
    add_job_parser.add_argument("--empresa", default="", help="Override do nome da empresa.")
    add_job_parser.add_argument("--cargo", default="", help="Override do título da vaga.")
    add_job_parser.add_argument("--plataforma", default="", help="Override da plataforma ATS.")
    add_job_parser.add_argument("--idioma", default="", help="Override do idioma (pt-BR ou en).")
    add_job_parser.add_argument("--status", default=None, help="Status inicial da vaga.")
    add_job_parser.add_argument(
        "--no-sync",
        action="store_true",
        help="Não sincroniza vagas.xlsx automaticamente após salvar.",
    )

    list_parser = subparsers.add_parser(
        "list-jobs",
        parents=[common],
        help="Lista vagas cadastradas no SQLite.",
    )
    list_parser.add_argument("--status", default=None, help="Filtra por status exato.")
    list_parser.add_argument(
        "--active-only",
        action="store_true",
        help="Exclui vagas finalizadas (Rejeitada, Encerrada, Sem Resposta).",
    )

    subparsers.add_parser(
        "sync-sheet",
        parents=[common],
        help="Sincroniza bidirecionalmente SQLite e vagas.xlsx.",
    )

    match_parser = subparsers.add_parser(
        "match-ats",
        parents=[common],
        help="Calcula Score ATS lexical comparando master_profile com a vaga.",
    )
    match_parser.add_argument("--job-id", default=None, help="ID da vaga cadastrada (ex: JOB-001).")
    match_parser.add_argument(
        "--job-file",
        type=Path,
        default=None,
        help="Arquivo local (.json, .html, .txt) com a descrição da vaga.",
    )
    match_parser.add_argument("--url", default=None, help="URL direta da vaga para cálculo ATS.")
    match_parser.add_argument(
        "--profile",
        type=Path,
        default=None,
        help="Caminho do master_profile.{lang}.yaml.",
    )
    match_parser.add_argument(
        "--synonyms",
        type=Path,
        default=None,
        help="Caminho do arquivo synonyms.yaml.",
    )

    render_parser = subparsers.add_parser(
        "render-cv",
        parents=[common],
        help="Valida cv_patch.json contra alucinações e gera .docx e .pdf.",
    )
    render_parser.add_argument("--job-id", default=None, help="ID da vaga vinculada.")
    render_parser.add_argument(
        "--patch",
        type=Path,
        default=None,
        help="Caminho do arquivo cv_patch.json.",
    )
    render_parser.add_argument(
        "--profile", type=Path, default=None, help="Caminho do perfil-mestre."
    )
    render_parser.add_argument(
        "--template",
        type=Path,
        default=None,
        help="Caminho do template Word (.docx) com tags docxtpl.",
    )
    render_parser.add_argument(
        "--output-docx",
        type=Path,
        default=None,
        help="Caminho de saída do arquivo .docx.",
    )
    render_parser.add_argument(
        "--output-pdf",
        type=Path,
        default=None,
        help="Caminho de saída do arquivo .pdf.",
    )
    render_parser.add_argument(
        "--no-pdf",
        action="store_true",
        help="Gera apenas .docx sem converter para .pdf.",
    )
    render_parser.add_argument(
        "--pdf-backend",
        choices=("auto", "word", "libreoffice"),
        default=None,
        help="Backend para conversão .docx -> .pdf.",
    )

    audit_parser = subparsers.add_parser(
        "audit-cv",
        parents=[common],
        help="Audita um ou mais currículos existentes (.docx/.pdf) contra uma vaga.",
    )
    audit_parser.add_argument("--url", default=None, help="URL da vaga.")
    audit_parser.add_argument("--job-id", default=None, help="ID da vaga cadastrada.")
    audit_parser.add_argument(
        "--job-file",
        type=Path,
        default=None,
        help="Arquivo local (.json, .html, .txt) com a descrição da vaga.",
    )
    audit_parser.add_argument(
        "--cv",
        "--resume",
        dest="resumes",
        type=Path,
        nargs="+",
        required=True,
        help="Um ou mais caminhos de currículos (.docx, .pdf, .txt, .md) para auditar.",
    )
    audit_parser.add_argument(
        "--synonyms",
        type=Path,
        default=None,
        help="Caminho do arquivo synonyms.yaml.",
    )

    tailor_parser = subparsers.add_parser(
        "tailor-cv",
        parents=[common],
        help="Gera cv_patch.json via IA (payload compacto + anti-alucinação) e renderiza CV.",
    )
    tailor_parser.add_argument("--job-id", default=None, help="ID da vaga cadastrada.")
    tailor_parser.add_argument(
        "--job-file",
        type=Path,
        default=None,
        help="Arquivo local (.json, .html, .txt) com a descrição da vaga.",
    )
    tailor_parser.add_argument("--url", default=None, help="URL direta da vaga.")
    tailor_parser.add_argument("--profile", type=Path, default=None, help="Caminho do perfil.")
    tailor_parser.add_argument("--template", type=Path, default=None, help="Template .docx.")
    tailor_parser.add_argument("--synonyms", type=Path, default=None, help="Arquivo synonyms.yaml.")
    tailor_parser.add_argument("--model", default=None, help="Modelo Gemini (padrão do config).")
    tailor_parser.add_argument(
        "--output-patch",
        type=Path,
        default=None,
        help="Caminho de saída para cv_patch.json.",
    )
    tailor_parser.add_argument(
        "--auto",
        action="store_true",
        help="Renderiza .docx/.pdf imediatamente sem aguardar confirmação manual.",
    )
    tailor_parser.add_argument(
        "--no-pdf",
        action="store_true",
        help="Gera apenas .docx ao usar --auto.",
    )
    tailor_parser.add_argument(
        "--pdf-backend",
        choices=("auto", "word", "libreoffice"),
        default=None,
        help="Backend para conversão .docx -> .pdf.",
    )

    email_parser = subparsers.add_parser(
        "sync-email",
        parents=[common],
        help="Sincroniza e-mails do Gmail por regras determinísticas (0 tokens) e checkpoint.",
    )
    email_parser.add_argument(
        "--backend",
        choices=("imap", "gmail-api"),
        default="imap",
        help="Adaptador de leitura de e-mail (padrão: imap).",
    )
    email_parser.add_argument(
        "--checkpoint",
        type=Path,
        default=None,
        help="Caminho do arquivo JSON de checkpoint incremental.",
    )
    email_parser.add_argument(
        "--limit",
        type=int,
        default=50,
        help="Número máximo de mensagens novas por execução.",
    )
    email_parser.add_argument(
        "--use-ai",
        action="store_true",
        help="Aciona IA apenas para e-mails classificados como ambíguos.",
    )
    email_parser.add_argument("--model", default=None, help="Modelo Gemini para ambíguos.")
    email_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simula a triagem sem alterar SQLite, planilha ou checkpoint.",
    )
    email_parser.add_argument(
        "--no-sync",
        action="store_true",
        help="Não sincroniza vagas.xlsx ao final.",
    )

    daily_parser = subparsers.add_parser(
        "check-daily",
        parents=[common],
        help="Verifica vagas ativas (HTTP + fallback Playwright) e gera daily_digest.md.",
    )
    daily_parser.add_argument(
        "--no-playwright",
        action="store_true",
        help="Desabilita o fallback Playwright para páginas SPA.",
    )
    daily_parser.add_argument(
        "--headed",
        action="store_true",
        help="Abre o navegador Playwright em modo visível (não headless).",
    )
    daily_parser.add_argument(
        "--digest",
        type=Path,
        default=None,
        help="Caminho de saída para daily_digest.md.",
    )
    daily_parser.add_argument(
        "--sync-email",
        action="store_true",
        help="Executa também a triagem determinística de e-mails durante a checagem.",
    )
    daily_parser.add_argument(
        "--email-backend",
        choices=("imap", "gmail-api"),
        default="imap",
        help="Backend de e-mail quando --sync-email estiver ativo.",
    )
    daily_parser.add_argument(
        "--no-sync",
        action="store_true",
        help="Não sincroniza vagas.xlsx ao final.",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    """Ponto de entrada da CLI."""
    parser = build_parser()
    args = parser.parse_args(argv)

    handlers = {
        "init": _cmd_init,
        "add-job": _cmd_add_job,
        "list-jobs": _cmd_list_jobs,
        "sync-sheet": _cmd_sync_sheet,
        "match-ats": _cmd_match_ats,
        "render-cv": _cmd_render_cv,
        "audit-cv": _cmd_audit_cv,
        "tailor-cv": _cmd_tailor_cv,
        "sync-email": _cmd_sync_email,
        "check-daily": _cmd_check_daily,
    }

    if args.command == "doctor":
        info = check_environment()
        for key, value in info.items():
            print(f"{key}: {value}")
        return 0

    handler = handlers.get(args.command)
    if handler is not None:
        try:
            return handler(args)
        except (FileNotFoundError, KeyError, ValueError, RuntimeError) as exc:
            print(f"Erro: {exc}", file=sys.stderr)
            return 1

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
