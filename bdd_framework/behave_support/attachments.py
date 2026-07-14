"""Optional Allure attachment boundary for generic Behave steps."""

from __future__ import annotations

import json
from typing import Any


def attach_json(value: Any, *, name: str) -> None:
    """Attach JSON when reporting support is installed; otherwise do nothing."""
    try:
        import allure
    except ImportError:
        return
    allure.attach(
        json.dumps(value, ensure_ascii=False, indent=2),
        name=name,
        attachment_type=allure.attachment_type.JSON,
    )
