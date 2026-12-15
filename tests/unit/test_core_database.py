"""Testes unitários para o repositório SQLite (JobRepository) e deduplicação de URLs."""

from __future__ import annotations

from pathlib import Path

import pytest

from cv_copilot.core import JobRecord, JobRepository, JobStatus


@pytest.mark.unit
def test_upsert_generates_sequential_ids_and_retrieves_job(tmp_path: Path) -> None:
    """Insere vagas sequenciais gerando JOB-001 e JOB-002 e recupera via get_job."""
    repo = JobRepository(tmp_path / "tracker.db")
    repo.init_schema()

    first = repo.upsert_job(
        JobRecord(
            empresa="Acme Corp",
            cargo="Engenheiro de Software Python",
            plataforma="LinkedIn",
            url="https://jobs.acme.com/vagas/101",
            modelo_trabalho="Remoto",
            localidade="Brasil",
        )
    )
    second = repo.upsert_job(
        JobRecord(
            empresa="Beta Tech",
            cargo="Backend Developer",
            plataforma="Greenhouse",
            url="https://boards.greenhouse.io/beta/jobs/202",
        )
    )

    assert first.id == "JOB-001"
    assert second.id == "JOB-002"
    assert first.data_descoberta is not None
    assert first.ultima_atualizacao is not None

    loaded = repo.get_job("JOB-001")
    assert loaded is not None
    assert loaded.empresa == "Acme Corp"
    assert loaded.cargo == "Engenheiro de Software Python"
    assert loaded.status is JobStatus.SALVA
    assert repo.get_job("JOB-999") is None


@pytest.mark.unit
def test_upsert_deduplicates_by_normalized_url(tmp_path: Path) -> None:
    """Inserir mesma URL com parâmetros utm_*, barra final ou fragmento atualiza sem duplicar."""
    repo = JobRepository(tmp_path / "tracker.db")
    repo.init_schema()

    created = repo.upsert_job(
        JobRecord(
            empresa="Acme Corp",
            cargo="Python Engineer",
            plataforma="LinkedIn",
            url="https://jobs.acme.com/positions/42",
            score_ats=82.5,
            observacoes="Vaga interessante",
        )
    )

    updated = repo.upsert_job(
        JobRecord(
            empresa="Acme Corp",
            cargo="Senior Python Engineer",
            plataforma="LinkedIn",
            url="https://JOBS.ACME.COM/positions/42/?utm_source=linkedin&fbclid=xyz#apply",
            modelo_trabalho="Remoto",
        )
    )

    all_jobs = repo.list_jobs()
    assert len(all_jobs) == 1
    assert updated.id == created.id == "JOB-001"
    assert updated.cargo == "Senior Python Engineer"
    assert updated.modelo_trabalho == "Remoto"
    assert updated.url == "https://jobs.acme.com/positions/42"
    assert updated.score_ats == 82.5
    assert updated.observacoes == "Vaga interessante"
    assert updated.data_descoberta == created.data_descoberta


@pytest.mark.unit
def test_list_jobs_filters_by_status_and_active_only(tmp_path: Path) -> None:
    """Filtra vagas por status exato e exclui estados finais quando active_only=True."""
    repo = JobRepository(tmp_path / "tracker.db")
    repo.init_schema()

    statuses = [
        JobStatus.SALVA,
        JobStatus.CANDIDATURA_ENVIADA,
        JobStatus.ENTREVISTA_TECNICA,
        JobStatus.REQUER_ACAO_MANUAL,
        JobStatus.REJEITADA,
        JobStatus.ENCERRADA,
        JobStatus.SEM_RESPOSTA,
    ]
    for idx, status in enumerate(statuses, start=1):
        repo.upsert_job(
            JobRecord(
                empresa=f"Empresa {idx}",
                cargo=f"Cargo {idx}",
                status=status,
                url=f"https://example.com/jobs/{idx}",
            )
        )

    active_jobs = repo.list_jobs(active_only=True)
    active_statuses = {job.status for job in active_jobs}
    assert active_statuses == {
        JobStatus.SALVA,
        JobStatus.CANDIDATURA_ENVIADA,
        JobStatus.ENTREVISTA_TECNICA,
        JobStatus.REQUER_ACAO_MANUAL,
    }

    only_interview = repo.list_jobs(status=JobStatus.ENTREVISTA_TECNICA)
    assert len(only_interview) == 1
    assert only_interview[0].status is JobStatus.ENTREVISTA_TECNICA

    inactive_filtered = repo.list_jobs(status=JobStatus.REJEITADA, active_only=True)
    assert inactive_filtered == []


@pytest.mark.unit
def test_update_status_updates_status_timestamp_and_note(tmp_path: Path) -> None:
    """Atualiza status e registra observação na vaga existente."""
    repo = JobRepository(tmp_path / "tracker.db")
    repo.init_schema()

    created = repo.upsert_job(
        JobRecord(
            empresa="Cloud Inc",
            cargo="Data Engineer",
            url="https://cloud.example.com/jobs/7",
            observacoes="Indicação interna",
        )
    )

    updated = repo.update_status(
        created.id,
        JobStatus.ENTREVISTA_RH,
        note="Entrevista marcada para sexta-feira",
    )

    assert updated.status is JobStatus.ENTREVISTA_RH
    assert updated.observacoes is not None
    assert "Indicação interna" in updated.observacoes
    assert "Entrevista marcada para sexta-feira" in updated.observacoes

    persisted = repo.get_job(created.id)
    assert persisted is not None
    assert persisted.status is JobStatus.ENTREVISTA_RH
    assert persisted.observacoes == updated.observacoes


@pytest.mark.unit
def test_update_status_raises_for_unknown_job_id(tmp_path: Path) -> None:
    """Lança KeyError ao tentar atualizar status de uma vaga inexistente."""
    repo = JobRepository(tmp_path / "tracker.db")
    repo.init_schema()

    with pytest.raises(KeyError, match="JOB-404"):
        repo.update_status("JOB-404", JobStatus.REJEITADA)


@pytest.mark.unit
def test_upsert_allows_multiple_jobs_without_url(tmp_path: Path) -> None:
    """Permite cadastrar múltiplas vagas sem URL sem violar unicidade."""
    repo = JobRepository(tmp_path / "tracker.db")
    repo.init_schema()

    job_a = repo.upsert_job(JobRecord(empresa="Alpha", cargo="Dev A"))
    job_b = repo.upsert_job(JobRecord(empresa="Beta", cargo="Dev B"))

    assert job_a.id == "JOB-001"
    assert job_b.id == "JOB-002"
    assert len(repo.list_jobs()) == 2
