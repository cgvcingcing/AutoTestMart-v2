"""Unified Click command line interface."""

from __future__ import annotations

from functools import wraps
import json
from pathlib import Path

import click

from bdd_framework.application.cleanup import clean_generated_artifacts
from bdd_framework.application.contract_service import run_contract_checks
from bdd_framework.application.design_artifacts import generate_design_artifacts
from bdd_framework.application.execution_service import run_behave
from bdd_framework.bdd.compiler import compile_bindings
from bdd_framework.openapi.generator import generate_from_openapi
from bdd_framework.openapi.index import build_operation_index
from bdd_framework.orchestration import (
    approve_gate,
    initialize_orchestration,
    load_orchestration_state,
    refresh_orchestration_state,
    prepare_execution_assets,
    record_failure_analysis,
    run_gated_pipeline,
)
from bdd_framework.application.pipeline import run_pipeline
from bdd_framework.application.report_service import generate_quality_reports
from bdd_framework.binding.generator import generate_bindings
from bdd_framework.binding.repository import approve_binding, load_binding_documents
from bdd_framework.config.workspace import (
    WorkspaceConfig,
    WorkspaceConfigError,
    configure_workspace,
    export_config_schema,
    load_workspace_config,
    validate_workspace_inputs,
)


def _configure(config: str | None) -> WorkspaceConfig:
    configure_workspace(config)
    return load_workspace_config()


def _with_workspace(function):
    """Load the external workspace only when a command actually executes."""
    @click.pass_context
    @wraps(function)
    def wrapped(ctx: click.Context, *args, **kwargs):
        config = ctx.find_root().obj.get("config")
        workspace = _configure(str(config) if config else None)
        ctx.obj["workspace"] = workspace
        return function(*args, workspace=workspace, **kwargs)

    return wrapped


def _with_read_only_workspace(function):
    """Load configuration without secret expansion or managed-root creation."""
    @click.pass_context
    @wraps(function)
    def wrapped(ctx: click.Context, *args, **kwargs):
        config = ctx.find_root().obj.get("config")
        configure_workspace(str(config) if config else None)
        workspace = load_workspace_config(read_only=True)
        return function(*args, workspace=workspace, **kwargs)

    return wrapped


@click.group()
@click.option("--config", type=click.Path(path_type=Path), envvar="AI_BDD_CONFIG")
@click.pass_context
def main(ctx: click.Context, config: Path | None) -> None:
    """AutoTestMart external-workspace automation CLI."""
    ctx.ensure_object(dict)
    ctx.obj["config"] = config


@main.command("validate")
@_with_workspace
def validate_command(workspace: WorkspaceConfig) -> None:
    errors = validate_workspace_inputs(workspace)
    if errors:
        raise click.ClickException("外置工作区校验失败：\n- " + "\n- ".join(errors))
    operations = build_operation_index(workspace=workspace)
    click.echo(f"workspace: valid; openapi operations: {len(operations)}")


@main.command("prepare")
@_with_workspace
def prepare_command(workspace: WorkspaceConfig) -> None:
    workspace.ensure_managed_roots()
    click.echo("external workspace prepared")


@main.group("ai")
def ai_group() -> None:
    """Coordinate the Codex-led, human-gated AI automation workflow."""


@ai_group.command("init")
@click.option("--reset", is_flag=True, help="Start a new orchestration session.")
@_with_workspace
def ai_init_command(reset: bool, workspace: WorkspaceConfig) -> None:
    state = initialize_orchestration(workspace, reset=reset)
    click.echo(f"AI orchestration session: {state.session_id}")
    _emit_gate_status(state)


@ai_group.command("status")
@click.option("--json-output", is_flag=True, help="Emit machine-readable JSON.")
@_with_read_only_workspace
def ai_status_command(json_output: bool, workspace: WorkspaceConfig) -> None:
    try:
        state = load_orchestration_state(workspace)
    except WorkspaceConfigError as exc:
        raise click.ClickException(str(exc)) from exc
    if json_output:
        click.echo(json.dumps(state.model_dump(mode="json"), ensure_ascii=False, indent=2))
    else:
        click.echo(f"AI orchestration session: {state.session_id}")
        _emit_gate_status(state)


@ai_group.command("refresh")
@_with_workspace
def ai_refresh_command(workspace: WorkspaceConfig) -> None:
    """Explicitly refresh derived gate state and persist it atomically."""
    state = refresh_orchestration_state(workspace)
    click.echo(f"AI orchestration session refreshed: {state.session_id}")
    _emit_gate_status(state)


@ai_group.command("approve")
@click.argument("gate_id", type=click.Choice(["G1", "G2", "G4", "G6"], case_sensitive=False))
@click.option("--reviewer", required=True, help="Human reviewer identity.")
@click.option("--note", required=True, help="Review conclusion and evidence summary.")
@_with_workspace
def ai_approve_command(gate_id: str, reviewer: str, note: str, workspace: WorkspaceConfig) -> None:
    state = approve_gate(
        workspace,
        gate_id.upper(),  # type: ignore[arg-type]
        reviewer=reviewer,
        note=note,
    )
    gate = state.gates[gate_id.upper()]
    click.echo(f"{gate.gate_id}: {gate.status.value}; {gate.summary}")


@ai_group.command("prepare")
@_with_workspace
def ai_prepare_command(workspace: WorkspaceConfig) -> None:
    state = prepare_execution_assets(workspace)
    click.echo("reviewable Case/Dataset and candidate Binding assets prepared")
    _emit_gate_status(state)


@ai_group.command("failure-note")
@click.option("--cause", required=True, help="Evidence-backed failure root cause.")
@click.option("--action", required=True, help="Controlled correction; business expectations are forbidden.")
@click.option("--evidence", multiple=True, type=click.Path(path_type=Path))
@_with_workspace
def ai_failure_note_command(
    cause: str,
    action: str,
    evidence: tuple[Path, ...],
    workspace: WorkspaceConfig,
) -> None:
    state = record_failure_analysis(
        workspace,
        cause=cause,
        action=action,
        evidence=[str(path.expanduser().resolve()) for path in evidence],
    )
    click.echo(f"failure analysis recorded; iterations: {state.failure_iterations}/{state.max_failure_iterations}")


@ai_group.command("pipeline")
@click.option("--tags")
@click.option("--allure/--no-allure", default=False, show_default=True)
@_with_workspace
def ai_pipeline_command(tags: str | None, allure: bool, workspace: WorkspaceConfig) -> None:
    state, result = run_gated_pipeline(
        workspace,
        tags=tags,
        allure=allure,
        emit=click.echo,
    )
    click.echo(
        f"run: {result.run_id or 'not-started'}; features: {len(result.feature_paths)}; "
        f"reports: {len(result.report_paths)}; "
        f"G9: {state.gates['G9'].status.value}; "
        f"performance: {result.performance_summary_path or 'not-created'}"
    )
    if result.behave_exit_code:
        raise SystemExit(result.behave_exit_code)


@main.command("scaffold")
@click.argument("raw", required=False, type=click.Path(path_type=Path))
@click.option("--name", help="Output artifact name; defaults to the source stem.")
@_with_workspace
def scaffold_command(raw: Path | None, name: str | None, workspace: WorkspaceConfig) -> None:
    """Generate reviewable design scaffolds from external text inputs."""
    for result in generate_design_artifacts(raw=raw, name=name, workspace=workspace):
        click.echo(f"{result.kind}: {result.path}")


@main.group("binding")
def binding_group() -> None:
    """Generate or validate scenario bindings."""


@binding_group.command("generate")
@_with_workspace
def binding_generate(workspace: WorkspaceConfig) -> None:
    results = generate_bindings(
        workspace.design_feature_inputs(),
        workspace.binding_dir(),
        workspace=workspace,
    )
    for result in results:
        click.echo(f"binding: {result.path}")


@binding_group.command("validate")
@_with_workspace
def binding_validate(workspace: WorkspaceConfig) -> None:
    documents = load_binding_documents(workspace.binding_dir())
    click.echo(f"bindings: valid ({len(documents)} documents)")


@binding_group.command("approve")
@click.argument("scenario_id")
@click.option("--reviewer", required=True)
@click.option("--note", required=True)
@_with_workspace
def binding_approve(
    scenario_id: str,
    reviewer: str,
    note: str,
    workspace: WorkspaceConfig,
) -> None:
    path, _ = approve_binding(
        workspace.binding_dir(),
        scenario_id,
        reviewer=reviewer,
        note=note,
    )
    click.echo(f"binding confirmed: {scenario_id}; {path}")


@main.command("generate")
@click.option("--operation-id")
@click.option("--source-id")
@_with_workspace
def generate_command(
    operation_id: str | None,
    source_id: str | None,
    workspace: WorkspaceConfig,
) -> None:
    for result in generate_from_openapi(
        operation_id=operation_id,
        source_id=source_id,
        workspace=workspace,
    ):
        click.echo(f"case: {result.case_path}; dataset: {result.dataset_path}")


@main.command("compile")
@click.option("--allow-unresolved", is_flag=True)
@_with_workspace
def compile_command(allow_unresolved: bool, workspace: WorkspaceConfig) -> None:
    configured = bool(workspace.behavior("fail_on_unresolved_binding", True))
    result = compile_bindings(
        workspace.binding_dir(),
        workspace.executable_feature_dir(),
        fail_on_unresolved=False if allow_unresolved else configured,
        workspace=workspace,
    )
    for path in result.feature_paths:
        click.echo(f"feature: {path}")


@main.command("run")
@click.option("--tags")
@click.option("--allure/--no-allure", default=False, show_default=True)
@_with_workspace
def run_command(tags: str | None, allure: bool, workspace: WorkspaceConfig) -> None:
    result = run_behave(tags=tags, allure=allure, workspace=workspace)
    click.echo(
        f"run: {result.run_id or 'not-started'}; "
        f"execution summary: {result.execution_summary_path or 'not-created'}"
    )
    if result.exit_code:
        raise SystemExit(result.exit_code)


@main.command("report")
@click.option("--run-id", help="Generate reports for one isolated run.")
@click.option("--legacy", is_flag=True, help="Read the legacy root-level execution summary.")
@_with_workspace
def report_command(run_id: str | None, legacy: bool, workspace: WorkspaceConfig) -> None:
    if run_id and legacy:
        raise click.ClickException("--run-id 与 --legacy 不能同时使用")
    paths = generate_quality_reports(workspace, run_id=run_id, legacy=legacy)
    click.echo(f"reports: {len(paths)}")


@main.command("contract")
@click.argument("openapi", required=False, type=click.Path(path_type=Path))
@click.option("--base-url")
@click.option("--checks", default="all")
@_with_workspace
def contract_command(
    openapi: Path | None,
    base_url: str | None,
    checks: str,
    workspace: WorkspaceConfig,
) -> None:
    result = run_contract_checks(
        openapi=openapi,
        base_url=base_url,
        checks=checks,
        emit=click.echo,
        workspace=workspace,
    )
    click.echo(f"contract documents: {result.document_count}; summary: {result.summary_path}")
    if result.exit_code:
        raise SystemExit(result.exit_code)


@main.command("clean")
@click.option("--dry-run", is_flag=True)
@_with_workspace
def clean_command(dry_run: bool, workspace: WorkspaceConfig) -> None:
    result = clean_generated_artifacts(
        dry_run=dry_run,
        emit=click.echo,
        workspace=workspace,
    )
    action = "would remove" if dry_run else "removed"
    click.echo(f"{action}: {len(result.affected_paths)} path(s); retained: {result.retained_records}")


@main.command("pipeline")
@click.option("--no-clean", is_flag=True, help="Skip manifest cleanup even when configured.")
@click.option("--tags")
@click.option("--allure/--no-allure", default=False, show_default=True)
@_with_workspace
def pipeline_command(
    no_clean: bool,
    tags: str | None,
    allure: bool,
    workspace: WorkspaceConfig,
) -> None:
    result = run_pipeline(
        clean=False if no_clean else None,
        tags=tags,
        allure=allure,
        emit=click.echo,
        workspace=workspace,
    )
    click.echo(
        f"run: {result.run_id or 'not-started'}; features: {len(result.feature_paths)}; "
        f"reports: {len(result.report_paths)}; "
        f"performance: {result.performance_summary_path or 'not-created'}"
    )
    if result.behave_exit_code:
        raise SystemExit(result.behave_exit_code)


@main.command("config-schema")
@click.argument("output", type=click.Path(path_type=Path))
def config_schema_command(output: Path) -> None:
    """Export the current public workspace configuration JSON Schema."""
    click.echo(str(export_config_schema(output.expanduser().resolve())))


def _emit_gate_status(state) -> None:
    for gate_id in sorted(state.gates):
        gate = state.gates[gate_id]
        click.echo(f"{gate_id} {gate.status.value}: {gate.summary or gate.title}")


if __name__ == "__main__":
    main()
