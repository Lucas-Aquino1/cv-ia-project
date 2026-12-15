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
from cv_copilot.core import (
    AppConfig,
    JobRecord,
    JobRepository,
    JobStatus,
    load_config,
    sync_spreadsheet,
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
from cv_copilot.scraper import JobSnapshot, ScrapeOutcome, fetch_job_url, parse_job_html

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
