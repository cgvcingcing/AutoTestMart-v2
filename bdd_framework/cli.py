"""Unified Click command line interface."""

from __future__ import annotations

from functools import wraps
from pathlib import Path

import click

from bdd_framework.artifact_cleanup import clean_generated_artifacts
from bdd_framework.artifact_config import (
    design_feature_input_paths,
    output_binding_dir,
    output_feature_dir,
)
from bdd_framework.contract_service import run_contract_checks
from bdd_framework.design_artifacts import generate_design_artifacts
from bdd_framework.execution_service import run_behave
from bdd_framework.feature_compiler import compile_bindings
from bdd_framework.openapi_generator import generate_from_openapi
from bdd_framework.openapi_index import build_operation_index
from bdd_framework.pipeline import run_pipeline
from bdd_framework.report_service import generate_quality_reports
from bdd_framework.scenario_binding import generate_bindings, load_binding_documents
from bdd_framework.workspace_config import configure_workspace, load_workspace_config, validate_workspace_inputs


def _configure(config: str | None) -> None:
    configure_workspace(config)
    load_workspace_config()


def _with_workspace(function):
    """Load the external workspace only when a command actually executes."""
    @click.pass_context
    @wraps(function)
    def wrapped(ctx: click.Context, *args, **kwargs):
        config = ctx.find_root().obj.get("config")
        _configure(str(config) if config else None)
        return function(*args, **kwargs)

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
def validate_command() -> None:
    config = load_workspace_config()
    errors = validate_workspace_inputs(config)
    if errors:
        raise click.ClickException("外置工作区校验失败：\n- " + "\n- ".join(errors))
    operations = build_operation_index()
    click.echo(f"workspace: valid; openapi operations: {len(operations)}")


@main.command("prepare")
@_with_workspace
def prepare_command() -> None:
    config = load_workspace_config()
    for root in (config.generated_root, config.runtime_root, config.report_root):
        root.mkdir(parents=True, exist_ok=True)
    click.echo("external workspace prepared")


@main.command("scaffold")
@click.argument("raw", required=False, type=click.Path(path_type=Path))
@click.option("--name", help="Output artifact name; defaults to the source stem.")
@_with_workspace
def scaffold_command(raw: Path | None, name: str | None) -> None:
    """Generate reviewable design scaffolds from external text inputs."""
    for result in generate_design_artifacts(raw=raw, name=name):
        click.echo(f"{result.kind}: {result.path}")


@main.group("binding")
def binding_group() -> None:
    """Generate or validate scenario bindings."""


@binding_group.command("generate")
@_with_workspace
def binding_generate() -> None:
    results = generate_bindings(design_feature_input_paths(), output_binding_dir())
    for result in results:
        click.echo(f"binding: {result.path}")


@binding_group.command("validate")
@_with_workspace
def binding_validate() -> None:
    documents = load_binding_documents(output_binding_dir())
    click.echo(f"bindings: valid ({len(documents)} documents)")


@main.command("generate")
@click.option("--operation-id")
@click.option("--source-id")
@_with_workspace
def generate_command(operation_id: str | None, source_id: str | None) -> None:
    for result in generate_from_openapi(operation_id=operation_id, source_id=source_id):
        click.echo(f"case: {result.case_path}; dataset: {result.dataset_path}")


@main.command("compile")
@click.option("--allow-unresolved", is_flag=True)
@_with_workspace
def compile_command(allow_unresolved: bool) -> None:
    configured = bool(load_workspace_config().behavior("fail_on_unresolved_binding", True))
    result = compile_bindings(
        output_binding_dir(),
        output_feature_dir(),
        fail_on_unresolved=False if allow_unresolved else configured,
    )
    for path in result.feature_paths:
        click.echo(f"feature: {path}")


@main.command("run")
@click.option("--tags")
@click.option("--allure/--no-allure", default=True, show_default=True)
@_with_workspace
def run_command(tags: str | None, allure: bool) -> None:
    result = run_behave(tags=tags, allure=allure)
    if result.exit_code:
        raise SystemExit(result.exit_code)


@main.command("report")
@_with_workspace
def report_command() -> None:
    paths = generate_quality_reports()
    click.echo(f"reports: {len(paths)}")


@main.command("contract")
@click.argument("openapi", required=False, type=click.Path(path_type=Path))
@click.option("--base-url")
@click.option("--checks", default="all")
@_with_workspace
def contract_command(openapi: Path | None, base_url: str | None, checks: str) -> None:
    result = run_contract_checks(openapi=openapi, base_url=base_url, checks=checks, emit=click.echo)
    click.echo(f"contract documents: {result.document_count}; summary: {result.summary_path}")
    if result.exit_code:
        raise SystemExit(result.exit_code)


@main.command("clean")
@click.option("--dry-run", is_flag=True)
@_with_workspace
def clean_command(dry_run: bool) -> None:
    result = clean_generated_artifacts(dry_run=dry_run, emit=click.echo)
    action = "would remove" if dry_run else "removed"
    click.echo(f"{action}: {len(result.affected_paths)} path(s); retained: {result.retained_records}")


@main.command("pipeline")
@click.option("--no-clean", is_flag=True, help="Skip manifest cleanup even when configured.")
@click.option("--tags")
@_with_workspace
def pipeline_command(no_clean: bool, tags: str | None) -> None:
    result = run_pipeline(clean=False if no_clean else None, tags=tags, emit=click.echo)
    click.echo(f"features: {len(result.feature_paths)}; reports: {len(result.report_paths)}")
    if result.behave_exit_code:
        raise SystemExit(result.behave_exit_code)


if __name__ == "__main__":
    main()
