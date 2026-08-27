"""Unified Click command line interface."""

from __future__ import annotations

from functools import wraps
import json
from pathlib import Path

import click

from bdd_framework.application.cleanup import clean_generated_artifacts
from bdd_framework.application.design_artifacts import generate_design_artifacts
from bdd_framework.bdd.compiler import compile_bindings
from bdd_framework.openapi.generator import generate_from_openapi
from bdd_framework.openapi.index import build_operation_index
from bdd_framework.orchestration import (
    approve_gate,
    approve_execution,
    initialize_orchestration,
    load_orchestration_state,
    refresh_orchestration_state,
    prepare_execution_assets,
    record_failure_analysis,
    run_gated_pipeline,
)
from bdd_framework.orchestration.models import GateStatus
from bdd_framework.application.report_service import generate_quality_reports
from bdd_framework.application.requirements import record_normalized_requirement
from bdd_framework.binding.generator import generate_bindings
from bdd_framework.binding.repository import approve_binding, load_binding_documents
from bdd_framework.generation import generate_controlled_data
from bdd_framework.config.workspace import (
    WorkspaceConfig,
    WorkspaceConfigError,
    configure_workspace,
    export_config_schema,
    load_workspace_config,
    preflight_workspace_config,
    validate_workspace_inputs,
)
from bdd_framework.infrastructure.workspace_lock import workspace_lock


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
        with workspace_lock(workspace, ctx.command_path):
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
    """Coordinate the AI-led, human-gated automation workflow."""


@ai_group.command("preflight")
@click.option("--json-output", is_flag=True, help="Emit machine-readable JSON.")
@click.pass_context
def ai_preflight_command(ctx: click.Context, json_output: bool) -> None:
    """Inspect all currently discoverable startup prerequisites without writes."""
    config = ctx.find_root().obj.get("config")
    if config is None:
        raise click.ClickException("ai preflight 必须使用 --config 指定 ai-bdd.yaml")
    result = preflight_workspace_config(config)
    if json_output:
        click.echo(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        click.echo(f"preflight: {'passed' if result['valid'] else 'blocked'}")
        for error in result.get("errors", []):
            click.echo(f"- {error}")
    if not result["valid"]:
        raise SystemExit(2)


@ai_group.command("init")
@click.option("--reset", is_flag=True, help="Start a new orchestration session.")
@click.option("--reviewer", required=True, help="Single human reviewer identity for this workspace.")
@_with_workspace
def ai_init_command(reset: bool, reviewer: str, workspace: WorkspaceConfig) -> None:
    state = initialize_orchestration(workspace, reset=reset, reviewer=reviewer)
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


@ai_group.command("record-requirement")
@click.argument("content_file", type=click.Path(path_type=Path, exists=True, dir_okay=False))
@_with_workspace
def ai_record_requirement_command(content_file: Path, workspace: WorkspaceConfig) -> None:
    """Persist AI-normalized Markdown with current source fingerprints."""
    path = record_normalized_requirement(workspace, content_file)
    click.echo(f"normalized requirement: {path}")


@ai_group.command("approve-execution")
@click.option("--reviewer", required=True, help="Registered human reviewer identity.")
@click.option("--note", required=True, help="Current run scope and side-effect confirmation.")
@click.option("--tags", help="Behave tag expression approved for this single run.")
@click.option("--allure/--no-allure", default=False, show_default=True)
@_with_workspace
def ai_approve_execution_command(
    reviewer: str,
    note: str,
    tags: str | None,
    allure: bool,
    workspace: WorkspaceConfig,
) -> None:
    state = approve_execution(
        workspace,
        reviewer=reviewer,
        note=note,
        tags=tags,
        allure=allure,
    )
    approval = state.execution_approval
    click.echo(
        f"execution approved once: project={workspace.model.workspace.project_name}; "
        f"requirement={workspace.model.workspace.requirement_name}; "
        f"environment={workspace.model.environment.name}; tags={tags or 'all'}; allure={allure}; "
        f"reviewer={approval.reviewer if approval else reviewer}"
    )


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
    if state.gates["G9"].status != GateStatus.PASSED:
        raise click.ClickException(
            f"G9 未通过：{state.gates['G9'].summary}"
        )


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
        workspace=workspace,
    )
    click.echo(f"binding confirmed: {scenario_id}; {path}")


@main.group("data")
def data_group() -> None:
    """Maintain controlled synthetic test data under inputs.generated_data."""


@data_group.command("generate")
@click.option("--spec", "spec_name", help="Spec name under <generated-data>/specs; defaults to all.")
@click.option("--seed", type=int, help="Default seed when the spec omits one; spec values win.")
@_with_workspace
def data_generate_command(
    spec_name: str | None,
    seed: int | None,
    workspace: WorkspaceConfig,
) -> None:
    for result in generate_controlled_data(workspace, spec=spec_name, seed=seed):
        tables = ", ".join(result.tables) or "none"
        click.echo(f"generated: {result.name} ({result.mode}, seed={result.seed}); tables: {tables}")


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


@main.command("report")
@click.option("--run-id", help="Generate reports for one isolated run.")
@_with_workspace
def report_command(run_id: str | None, workspace: WorkspaceConfig) -> None:
    paths = generate_quality_reports(workspace, run_id=run_id)
    click.echo(f"reports: {len(paths)}")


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
