"""Path-only configuration for one local QA project."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator


class QAError(ValueError):
    pass


class PathConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requirements: Path | None = None
    interfaces: Path | None = None
    samples: Path | None = None
    output_dir: Path | None = None
    executors: Path | None = None

    @field_validator("requirements", "interfaces", "samples", "output_dir", "executors", mode="before")
    @classmethod
    def empty_path(cls, value: object) -> object:
        return None if value is None or isinstance(value, str) and not value.strip() else value


@dataclass(frozen=True)
class QAConfig:
    path: Path
    inputs: dict[str, Path | None]
    output_dir: Path
    executors: Path | None = None

    @property
    def project_dir(self) -> Path:
        directory = (self.path.parent / ".qa-agent").resolve()
        require_external(directory)
        if not directory.is_relative_to(self.path.parent):
            raise QAError("项目记录目录指向项目之外，请移除 .qa-agent 的目录链接。")
        return directory

    @property
    def requirement_key(self) -> str:
        source = self.inputs["requirements"] or self.inputs["interfaces"] or self.inputs["samples"]
        return sha256(f"{self.path}\n{source}".encode()).hexdigest()[:16]


def require_external(path: Path) -> None:
    target = path.resolve()
    package = Path(__file__).resolve().parents[1]
    if target.is_relative_to(package):
        raise QAError("业务配置、资料和产物需要放在 AutoTestMart 框架仓库之外。")
    for parent in (target, *target.parents):
        manifest = parent / "pyproject.toml"
        if not (parent / "bdd_framework").is_dir() or not manifest.is_file():
            continue
        try:
            if manifest.stat().st_size > 1_000_000:
                continue
            project = tomllib.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, tomllib.TOMLDecodeError):
            continue
        metadata = project.get("project", {})
        if isinstance(metadata, dict) and metadata.get("name") == "autotestmart":
            raise QAError("业务配置、资料和产物需要放在 AutoTestMart 框架仓库之外。")


def load_config(path: Path) -> QAConfig:
    path = path.expanduser().resolve()
    require_external(path)
    try:
        if path.stat().st_size > 100_000:
            raise QAError("路径配置文件过大，请只填写资料路径。")
        raw = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
        model = PathConfig.model_validate({} if raw is None else raw)
    except (OSError, UnicodeError, yaml.YAMLError):
        raise QAError("无法读取路径配置，请检查文件路径、UTF-8 编码和 YAML 格式。") from None
    except ValidationError as error:
        fields = ", ".join(".".join(str(part) for part in issue["loc"]) for issue in error.errors())
        raise QAError(f"路径配置不符合要求，请检查这些字段：{fields}。") from None

    def resolve(value: Path | None) -> Path | None:
        if value is None:
            return None
        expanded = value.expanduser()
        result = (expanded if expanded.is_absolute() else path.parent / expanded).resolve()
        require_external(result)
        return result

    inputs = {group: resolve(getattr(model, group)) for group in ("requirements", "interfaces", "samples")}
    if not any(inputs.values()):
        raise QAError("至少填写一个已有资料的路径；其他字段可以留空。")
    output = resolve(model.output_dir) or Path.home() / "Downloads"
    require_external(output)
    if any(root is not None and root.is_dir() and output.is_relative_to(root) for root in inputs.values()):
        raise QAError("结果目录位于资料目录内，会把产物重复当成输入。请把结果目录放在资料目录之外。")
    executors = resolve(model.executors)
    return QAConfig(path=path, inputs=inputs, output_dir=output, executors=executors)
