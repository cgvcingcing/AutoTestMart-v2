"""Unified Click command line interface."""

from __future__ import annotations

from functools import wraps
from pathlib import Path

import click

from bdd_framework.application.cleanup import clean_generated_artifacts
from bdd_framework.application.contract_service import run_contract_checks
from bdd_framework.application.design_artifacts import generate_design_artifacts
from bdd_framework.application.execution_service import run_behave
from bdd_framework.bdd.compiler import compile_bindings
from bdd_framework.openapi.generator import generate_from_openapi
from bdd_framework.openapi.index import build_operation_index
from bdd_framework.application.pipeline import run_pipeline
from bdd_framework.application.report_service import generate_quality_reports
from bdd_framework.binding.generator import generate_bindings
from bdd_framework.binding.repository import load_binding_documents
from bdd_framework.config.workspace import (
    WorkspaceConfig,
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
    for root in (workspace.generated_root, workspace.runtime_root, workspace.report_root):
        root.mkdir(parents=True, exist_ok=True)
    click.echo("external workspace prepared")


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
    if result.exit_code:
        raise SystemExit(result.exit_code)


@main.command("report")
@_with_workspace
def report_command(workspace: WorkspaceConfig) -> None:
    paths = generate_quality_reports(workspace)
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
    click.echo(f"features: {len(result.feature_paths)}; reports: {len(result.report_paths)}")
    if result.behave_exit_code:
        raise SystemExit(result.behave_exit_code)


@main.command("config-schema")
@click.argument("output", type=click.Path(path_type=Path))
def config_schema_command(output: Path) -> None:
    """Export the current public workspace configuration JSON Schema."""
    click.echo(str(export_config_schema(output.expanduser().resolve())))


if __name__ == "__main__":
    main()
