"""Pluggable, structured AI artifact generation with a deterministic scaffold provider."""

from __future__ import annotations

from hashlib import sha256
import os
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from bdd_framework.config.workspace import WorkspaceConfig, load_workspace_config


class ArtifactDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    draft_id: str
    artifact_type: Literal["clarification", "prd", "bdd"]
    provider: str
    source_hash: str
    scaffold: bool
    content: str = Field(min_length=1)


class ArtifactProvider(Protocol):
    name: str
    def generate(self, artifact_type: str, source: str, context: str = "") -> str: ...


class TemplateArtifactProvider:
    name = "template"

    def generate(self, artifact_type: str, source: str, context: str = "") -> str:
        if artifact_type == "clarification":
            return _clarification_scaffold(source)
        if artifact_type == "prd":
            return _prd_scaffold(source, context)
        if artifact_type == "bdd":
            return _bdd_scaffold(source)
        raise ValueError(f"不支持的 artifact_type：{artifact_type}")


class LiteLlmArtifactProvider:
    name = "litellm"

    def __init__(self, config: dict):
        try:
            from litellm import completion
        except ImportError as exc:
            raise RuntimeError("ai.provider=litellm 需要安装可选依赖：pip install 'autotestmart[ai]'") from exc
        self._completion = completion
        self.config = config

    def generate(self, artifact_type: str, source: str, context: str = "") -> str:
        key_name = self.config.get("api_key_env")
        api_key = os.environ.get(key_name) if key_name else None
        if key_name and not api_key:
            raise RuntimeError(f"未设置 AI 密钥环境变量：{key_name}")
        response = self._completion(
            model=self.config["model"],
            api_key=api_key,
            api_base=self.config.get("api_base"),
            timeout=self.config.get("timeout_seconds", 60),
            messages=[
                {"role": "system", "content": "生成可审查的中文测试工程草稿，不伪造需求事实；未知项必须明确标记待确认。"},
                {"role": "user", "content": f"artifact_type={artifact_type}\ncontext:\n{context}\nsource:\n{source}"},
            ],
        )
        return str(response.choices[0].message.content or "").strip()


def _provider(workspace: WorkspaceConfig | None = None) -> ArtifactProvider:
    config = (workspace or load_workspace_config()).ai()
    return LiteLlmArtifactProvider(config) if config.get("provider") == "litellm" else TemplateArtifactProvider()


def _draft(
    artifact_type: str,
    source: str,
    context: str = "",
    workspace: WorkspaceConfig | None = None,
) -> ArtifactDraft:
    provider = _provider(workspace)
    source_hash = sha256((source + "\0" + context).encode("utf-8")).hexdigest()
    return ArtifactDraft(
        draft_id=f"{artifact_type}-{source_hash[:16]}", artifact_type=artifact_type,
        provider=provider.name, source_hash=source_hash, scaffold=provider.name == "template",
        content=provider.generate(artifact_type, source, context),
    )


def _write(draft: ArtifactDraft, output_path: Path) -> Path:
    header = (
        f"<!-- draft_id: {draft.draft_id}; provider: {draft.provider}; "
        f"source_hash: {draft.source_hash}; scaffold: {str(draft.scaffold).lower()} -->\n"
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(header + draft.content.rstrip() + "\n", encoding="utf-8")
    return output_path


def generate_clarification(
    raw_path: Path,
    output_path: Path,
    workspace: WorkspaceConfig | None = None,
) -> Path:
    return _write(_draft("clarification", raw_path.read_text(encoding="utf-8"), workspace=workspace), output_path)


def generate_prd(
    raw_path: Path,
    clarification_path: Path,
    output_path: Path,
    workspace: WorkspaceConfig | None = None,
) -> Path:
    clarification = clarification_path.read_text(encoding="utf-8") if clarification_path.exists() else ""
    return _write(_draft("prd", raw_path.read_text(encoding="utf-8"), clarification, workspace), output_path)


def generate_bdd(
    prd_path: Path,
    output_path: Path,
    workspace: WorkspaceConfig | None = None,
) -> Path:
    return _write(_draft("bdd", prd_path.read_text(encoding="utf-8"), workspace=workspace), output_path)


def _clarification_scaffold(source: str) -> str:
    return f"""# 待澄清需求点（模板脚手架）

## 完整输入材料

{source}

## 待确认问题

- 业务目标、参与者和触发条件是什么？
- 成功、失败、边界及权限规则是什么？
- 哪些结果可由 API 直接观测，哪些需要端到端验证？
- OpenAPI、环境、鉴权和外置数据源是否齐备？
"""


def _prd_scaffold(source: str, clarification: str) -> str:
    return f"""# 规范化 PRD 草稿（模板脚手架）

## 原始需求全文

{source}

## 澄清记录全文

{clarification or '尚未提供，以下内容不得视为已确认需求。'}

## 待人工结构化

- 背景与目标
- 参与者、前置条件与业务流程
- 业务规则、异常和边界
- 验收标准与可观测范围
"""


def _bdd_scaffold(source: str) -> str:
    digest = sha256(source.encode("utf-8")).hexdigest()[:10].upper()
    return f"""# language: zh-CN
# 来源 PRD 全文保留在上游资产；本文件是未确认脚手架，不是可执行 Feature。
@ai-generated @template-scaffold @design-bdd @unresolved
功能: 根据 PRD 生成的业务测试设计草稿

  @SCN-DRAFT-{digest} @REQ-DRAFT-{digest} @unresolved
  场景: 待测试设计者依据 PRD 细化业务行为
    假如 已从 PRD 确认业务前置条件
    当 业务参与者执行已确认动作
    那么 系统应产生可观察且已确认的业务结果
"""
