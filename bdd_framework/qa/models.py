"""Explicit states for drafts, skipped tasks, and feedback rounds."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class Mode(StrEnum):
    REVIEW = "review"
    DESIGN = "design"
    DATA = "data"
    API = "api"
    ANALYSIS = "analysis"
    REPORT = "report"


MODE_LABELS = {
    Mode.REVIEW: "需求审阅", Mode.DESIGN: "测试设计", Mode.DATA: "数据准备",
    Mode.API: "接口检查", Mode.ANALYSIS: "失败分析", Mode.REPORT: "结果整理",
}
GROUP_LABELS = {"requirements": "需求资料", "interfaces": "接口资料", "samples": "数据样本"}


class Visual(StrictModel):
    """An image the interactive agent must look at; tiles cover large images."""
    index: int
    path: str
    alt: str = ""
    near_text: str = ""
    width: int = 0
    height: int = 0
    overview: str = ""
    tiles: list[str] = Field(default_factory=list)


class Source(StrictModel):
    group: Literal["requirements", "interfaces", "samples"]
    path: str
    digest: str = ""
    size: int = 0
    modified_ns: int = 0
    status: Literal["text", "native", "unreadable"]
    text: str = ""
    visuals: list[str] = Field(default_factory=list)
    images: list[Visual] = Field(default_factory=list)
    derived_files: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    duration_ms: float = 0


class Question(StrictModel):
    category: Literal["business", "rules", "data", "inputs", "execution"] = "business"
    question: str = Field(min_length=1, max_length=4000)
    reason: str = ""
    affected_modes: list[Mode] = Field(default_factory=list)
    materials: list[str] = Field(default_factory=list)


class SourceRef(StrictModel):
    path: str
    digest: str
    visuals_reviewed: bool = False


class TaskPlan(StrictModel):
    mode: Mode
    depends_on: list[Mode] = Field(default_factory=list)


class Task(StrictModel):
    mode: Mode
    depends_on: list[Mode] = Field(default_factory=list)
    status: Literal["pending", "drafted", "skipped", "failed"] = "pending"
    summary: str = ""
    details: str = ""
    questions: list[Question] = Field(default_factory=list)
    sources: list[SourceRef] = Field(default_factory=list)
    checks: list[str] = Field(default_factory=list)
    origin_round: int = 1


class Draft(StrictModel):
    requirement_id: str
    round_number: int = Field(ge=1)
    source_fingerprint: str
    status: Literal["drafted", "skipped", "failed"] = "drafted"
    summary: str = Field(min_length=1, max_length=4000)
    details: str = Field(default="", max_length=100_000)
    questions: list[Question] = Field(default_factory=list)
    sources: list[SourceRef] = Field(default_factory=list)


class Feedback(StrictModel):
    round_number: int
    path: str
    digest: str
    text: str
    diff: str = ""
    affected_modes: list[Mode] = Field(default_factory=list)
    received_at: str = Field(default_factory=now)


class Session(StrictModel):
    version: Literal["qa-1.0"] = "qa-1.0"
    session_id: str = Field(default_factory=lambda: uuid4().hex)
    requirement_id: str
    config_path: str
    title: str = Field(min_length=1, max_length=200)
    requirement_key: str
    input_paths: dict[str, str | None]
    round_number: int = Field(default=1, ge=1)
    phase: Literal["working", "publishing", "awaiting_feedback", "stopped"] = "working"
    sources: list[Source] = Field(default_factory=list)
    source_fingerprint: str
    input_issues: list[Question] = Field(default_factory=list)
    tasks: list[Task]
    feedback: list[Feedback] = Field(default_factory=list)
    result_file: str = ""
    review_file: str = ""
    review_digest: str = ""
    changes: list[str] = Field(default_factory=list)
    stop_reason: str = ""
    created_at: str = Field(default_factory=now)
    updated_at: str = Field(default_factory=now)
    timings_ms: dict[str, float] = Field(default_factory=dict)
