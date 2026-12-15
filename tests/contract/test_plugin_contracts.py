"""Testes de contrato para o plugin Antigravity (`plugin/`) e suas Skills."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
PLUGIN_DIR = REPO_ROOT / "plugin"
MANIFEST_PATH = PLUGIN_DIR / "plugin.json"
RULES_PATH = PLUGIN_DIR / "rules" / "AGENTS.md"
SKILLS_DIR = PLUGIN_DIR / "skills"

EXPECTED_SKILLS: tuple[str, ...] = (
    "job-tailor-cv",
    "job-tracker",
    "job-daily-check",
    "email-sync",
)

SEMVER_PATTERN = re.compile(r"^\d+\.\d+\.\d+$")
FRONTMATTER_PATTERN = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n", re.DOTALL)


def _parse_frontmatter(skill_file: Path) -> dict[str, object]:
    """Extrai e valida o frontmatter YAML de um arquivo `SKILL.md`."""
    content = skill_file.read_text(encoding="utf-8")
    match = FRONTMATTER_PATTERN.match(content)
    assert match is not None, f"{skill_file} deve iniciar com frontmatter YAML delimitado por ---"

    loaded = yaml.safe_load(match.group(1))
    assert isinstance(loaded, dict), f"Frontmatter de {skill_file} deve ser um mapeamento YAML"
    return loaded


@pytest.mark.contract
def test_plugin_manifest_exists_and_has_required_fields() -> None:
    """Garante que `plugin/plugin.json` existe, é válido e declara caminhos relativos existentes."""
    assert MANIFEST_PATH.is_file(), "Manifesto plugin/plugin.json não encontrado"

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    assert isinstance(manifest, dict)

    assert manifest.get("name") == "cv-copilot"

    version = manifest.get("version")
    assert isinstance(version, str) and SEMVER_PATTERN.match(version)

    description = manifest.get("description")
    assert isinstance(description, str) and len(description.strip()) >= 15

    rules = manifest.get("rules")
    assert isinstance(rules, list) and rules, "Manifesto deve declarar ao menos um arquivo de rules"
    for rel_rule in rules:
        assert isinstance(rel_rule, str)
        assert not Path(rel_rule).is_absolute(), f"Caminho de rule deve ser relativo: {rel_rule}"
        assert (PLUGIN_DIR / rel_rule).is_file(), f"Arquivo de rule ausente: {rel_rule}"

    skills = manifest.get("skills")
    assert isinstance(skills, list) and skills, "Manifesto deve declarar as skills do plugin"
    declared_skill_names: set[str] = set()
    for rel_skill in skills:
        assert isinstance(rel_skill, str)
        assert not Path(rel_skill).is_absolute(), f"Caminho de skill deve ser relativo: {rel_skill}"
        skill_path = PLUGIN_DIR / rel_skill
        assert skill_path.is_file(), f"Arquivo de skill ausente: {rel_skill}"
        declared_skill_names.add(skill_path.parent.name)

    assert set(EXPECTED_SKILLS).issubset(declared_skill_names)


@pytest.mark.contract
def test_expected_skills_have_valid_yaml_frontmatter() -> None:
    """Valida que cada pasta em `plugin/skills/*/` possui `SKILL.md` com `name` e `description`."""
    assert SKILLS_DIR.is_dir(), "Diretório plugin/skills não encontrado"

    skill_dirs = sorted(p for p in SKILLS_DIR.iterdir() if p.is_dir())
    found_names = {p.name for p in skill_dirs}
    assert set(EXPECTED_SKILLS).issubset(
        found_names
    ), f"Skills obrigatórias ausentes: {set(EXPECTED_SKILLS) - found_names}"

    for skill_dir in skill_dirs:
        skill_file = skill_dir / "SKILL.md"
        assert skill_file.is_file(), f"SKILL.md ausente em {skill_dir}"

        frontmatter = _parse_frontmatter(skill_file)
        assert (
            frontmatter.get("name") == skill_dir.name
        ), f"Campo 'name' em {skill_file} deve ser igual ao diretório '{skill_dir.name}'"

        description = frontmatter.get("description")
        assert (
            isinstance(description, str) and len(description.strip()) >= 15
        ), f"Campo 'description' em {skill_file} deve ser uma string não vazia"


@pytest.mark.contract
def test_agent_rules_exist_and_define_core_guardrails() -> None:
    """Garante que `plugin/rules/AGENTS.md` define as regras operacionais obrigatórias."""
    assert RULES_PATH.is_file(), "Arquivo plugin/rules/AGENTS.md não encontrado"

    content = RULES_PATH.read_text(encoding="utf-8")
    lowered = content.lower()

    assert "zero-token" in lowered, "AGENTS.md deve documentar o princípio Zero-Token"
    assert "cv-copilot" in lowered, "AGENTS.md deve orientar o uso prioritário da CLI cv-copilot"
    assert "anti-alucinação" in lowered, "AGENTS.md deve conter a seção de regra anti-alucinação"
    assert "master_profile" in lowered, "AGENTS.md deve vincular fatos ao master_profile"
    assert "captcha" in lowered, "AGENTS.md deve conter guardrail de navegador para CAPTCHA"
    assert (
        "requer ação manual" in lowered
    ), "AGENTS.md deve exigir marcação de 'Requer Ação Manual' em bloqueios"
    assert (
        "diff" in lowered and "--auto" in lowered
    ), "AGENTS.md deve exigir exibição de diff e confirmação (salvo --auto)"
    assert ".docx" in lowered and ".pdf" in lowered
