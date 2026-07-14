"""Binding application-layer result models and public constants."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from bdd_framework.domain import ASSET_SCHEMA_VERSION


BINDING_VERSION = ASSET_SCHEMA_VERSION
REVIEW_STATUSES = {"candidate", "confirmed", "blocked", "not_applicable"}


@dataclass(frozen=True)
class BindingGenerationResult:
    path: Path
    binding_count: int
    confirmed_count: int
    blocked_count: int
