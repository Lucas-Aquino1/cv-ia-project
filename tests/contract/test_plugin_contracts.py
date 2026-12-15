"""Testes de contrato para o plugin Antigravity (`plugin/`) e suas Skills."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

from cv_copilot.cli import build_parser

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

# Catálogo canônico preparado para a Onda 2: quando os subcomandos do Marco 1
# forem integrados em `cv_copilot.cli.build_parser()`, basta habilitar a asserção
# direta `MARCO1_CLI_COMMANDS.issubset(_registered_cli_commands())`.
MARCO1_CLI_COMMANDS: frozenset[str] = frozenset(
    {
        "doctor",
        "init",
        "add-job",
        "list-jobs",
        "sync-sheet",
        "match-ats",
        "render-cv",
        "audit-cv",
    }
)
PLANNED_MARCO3_COMMANDS: frozenset[str] = frozenset(
    {
        "check-daily",
        "sync-email",
        "tailor-cv",
    }
)
OFFICIAL_CLI_COMMANDS: frozenset[str] = MARCO1_CLI_COMMANDS | PLANNED_MARCO3_COMMANDS

REQUIRED_SKILL_SECTIONS: tuple[str, ...] = (
    "## Objetivo",
    "## Comandos CLI",
    "## Fluxo de Execução",
    "## Saída Esperada",
    "## Guardrails",
)

SEMVER_PATTERN = re.compile(r"^\d+\.\d+\.\d+$")
FRONTMATTER_PATTERN = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n", re.DOTALL)
CLI_INVOCATION_PATTERN = re.compile(r"\bcv-copilot[ \t]+(?!-)([a-zA-Z0-9_-]+)")
FORBIDDEN_PATH_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "caminho absoluto Windows com Users",
        re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+", re.IGNORECASE),
    ),
    ("caminho absoluto Windows com drive", re.compile(r"\b[A-Za-z]:\\")),
    (
        "caminho absoluto POSIX de usuário",
        re.compile(r"(?<![A-Za-z0-9._-])/(?:Users|home)/[^\s`]+"),
    ),
    ("caminho de pasta OneDrive", re.compile(r"OneDrive[\\/]", re.IGNORECASE)),
    ("caminho de virtualenv local", re.compile(r"\.venvs[\\/]", re.IGNORECASE)),
)


def _registered_cli_commands() -> set[str]:
    """Extrai os subcomandos registrados dinamicamente em `build_parser()`."""
    parser = build_parser()
    commands: set[str] = set()
    for action in parser._actions:
        if hasattr(action, "choices") and isinstance(action.choices, dict):
            commands.update(str(name) for name in action.choices)
    return commands


def _extract_cli_subcommands(markdown_text: str) -> list[str]:
    """Retorna todos os subcomandos invocados via `cv-copilot <subcomando>`."""
    return CLI_INVOCATION_PATTERN.findall(markdown_text)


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
    missing_skills = sorted(set(EXPECTED_SKILLS) - found_names)
    assert not missing_skills, f"Skills obrigatórias ausentes: {missing_skills}"

    for skill_dir in skill_dirs:
        skill_file = skill_dir / "SKILL.md"
        assert skill_file.is_file(), f"SKILL.md ausente em {skill_dir}"

        frontmatter = _parse_frontmatter(skill_file)
        name_msg = f"Campo 'name' em {skill_file} deve ser igual ao diretório '{skill_dir.name}'"
        assert frontmatter.get("name") == skill_dir.name, name_msg

        description = frontmatter.get("description")
        desc_ok = isinstance(description, str) and len(description.strip()) >= 15
        assert desc_ok, f"Campo 'description' em {skill_file} deve ser uma string não vazia"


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
    manual_msg = "AGENTS.md deve exigir marcação de 'Requer Ação Manual' em bloqueios"
    assert "requer ação manual" in lowered, manual_msg
    diff_msg = "AGENTS.md deve exigir exibição de diff e confirmação (salvo --auto)"
    assert "diff" in lowered and "--auto" in lowered, diff_msg
    assert ".docx" in lowered and ".pdf" in lowered


@pytest.mark.contract
def test_skill_cli_invocations_match_official_catalog() -> None:
    """Garante que todas as invocações `cv-copilot <subcomando>` pertencem ao catálogo oficial."""
    registered = _registered_cli_commands()
    missing_official = sorted(OFFICIAL_CLI_COMMANDS - registered)
    missing_msg = f"Subcomandos oficiais ausentes em build_parser(): {missing_official}"
    assert not missing_official, missing_msg
    unexpected_registered = sorted(registered - OFFICIAL_CLI_COMMANDS)
    reg_msg = f"Subcomandos em build_parser() fora do catálogo oficial: {unexpected_registered}"
    assert not unexpected_registered, reg_msg

    skill_files = sorted(SKILLS_DIR.glob("*/SKILL.md"))
    assert skill_files, "Nenhum SKILL.md encontrado em plugin/skills"

    for skill_file in skill_files:
        content = skill_file.read_text(encoding="utf-8")
        invocations = _extract_cli_subcommands(content)
        assert invocations, f"{skill_file} deve documentar ao menos um comando `cv-copilot`"

        unknown = sorted(set(invocations) - OFFICIAL_CLI_COMMANDS)
        rel_path = skill_file.relative_to(REPO_ROOT)
        assert not unknown, f"Comandos CLI fora do catálogo oficial em {rel_path}: {unknown}"


@pytest.mark.contract
def test_skills_follow_standardized_sections_and_cli_blocks() -> None:
    """Valida que todas as skills seguem seções padronizadas de saída e invocações CLI."""
    skill_files = sorted(SKILLS_DIR.glob("*/SKILL.md"))
    assert skill_files, "Nenhum SKILL.md encontrado em plugin/skills"

    for skill_file in skill_files:
        content = skill_file.read_text(encoding="utf-8")
        rel_path = skill_file.relative_to(REPO_ROOT)
        headings = {line.strip() for line in content.splitlines() if line.startswith("## ")}

        missing_sections = [s for s in REQUIRED_SKILL_SECTIONS if s not in headings]
        sec_msg = f"Seções obrigatórias ausentes em {rel_path}: {missing_sections}"
        assert not missing_sections, sec_msg

        cli_section_match = re.search(
            r"^## Comandos CLI\r?\n(.*?)(?=^## |\Z)",
            content,
            flags=re.MULTILINE | re.DOTALL,
        )
        assert cli_section_match is not None
        cli_section = cli_section_match.group(1)

        code_blocks = re.findall(
            r"```(?:bash|sh|shell|powershell)?\r?\n(.*?)```",
            cli_section,
            re.S,
        )
        block_msg = (
            f"A seção '## Comandos CLI' em {rel_path} deve conter um bloco de código padronizado"
        )
        assert code_blocks, block_msg
        block_commands = _extract_cli_subcommands("\n".join(code_blocks))
        cmd_msg = f"O bloco de código em '## Comandos CLI' de {rel_path} deve invocar `cv-copilot`"
        assert block_commands, cmd_msg


@pytest.mark.contract
def test_plugin_files_contain_no_personal_or_machine_specific_paths() -> None:
    """Impede caminhos absolutos de máquina pessoal ou diretórios privados dentro de `plugin/`."""
    plugin_files = sorted(p for p in PLUGIN_DIR.rglob("*") if p.is_file())
    assert plugin_files, "Nenhum arquivo encontrado em plugin/"

    for file_path in plugin_files:
        content = file_path.read_text(encoding="utf-8")
        rel_path = file_path.relative_to(REPO_ROOT)
        for label, pattern in FORBIDDEN_PATH_PATTERNS:
            match = pattern.search(content)
            if match is not None:
                pytest.fail(
                    f"Privacidade violada ({label}) em {rel_path}: trecho '{match.group(0)}'"
                )
