"""Process-safe, re-entrant lock for one external workspace orchestration task."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from threading import RLock, get_ident
from typing import Iterator

from bdd_framework.config.workspace import WorkspaceConfig, WorkspaceConfigError


_GUARD = RLock()
_HELD: dict[Path, tuple[int, int]] = {}


@contextmanager
def workspace_lock(workspace: WorkspaceConfig, operation: str) -> Iterator[None]:
    """Allow one mutating orchestration operation per workspace across processes."""
    with directory_lock(workspace.orchestration_dir(), operation):
        yield


@contextmanager
def directory_lock(directory: Path, operation: str) -> Iterator[None]:
    """Serialize persistent changes without requiring a legacy workspace config."""
    path = directory / ".orchestration.lock"
    owner = get_ident()
    with _GUARD:
        held = _HELD.get(path)
        if held and held[0] == owner:
            _HELD[path] = (owner, held[1] + 1)
            nested = True
        else:
            _acquire(path, operation)
            _HELD[path] = (owner, 1)
            nested = False
    try:
        yield
    finally:
        with _GUARD:
            held_owner, count = _HELD[path]
            remaining = count - 1
            if remaining:
                _HELD[path] = (held_owner, remaining)
            else:
                _HELD.pop(path, None)
                if not nested:
                    path.unlink(missing_ok=True)


def _acquire(path: Path, operation: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "pid": os.getpid(),
        "operation": operation,
        "started_at": datetime.now(timezone.utc).isoformat(),
    }
    for _ in range(2):
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            owner = _read_owner(path)
            pid = owner.get("pid")
            if isinstance(pid, int) and not _process_exists(pid):
                path.unlink(missing_ok=True)
                continue
            detail = ", ".join(
                f"{key}={owner.get(key)}" for key in ("pid", "operation", "started_at")
                if owner.get(key) not in (None, "")
            )
            raise WorkspaceConfigError(f"当前 workspace 已有 AI 编排任务运行：{detail or path}") from None
        else:
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                json.dump(payload, file, ensure_ascii=False)
                file.flush()
                os.fsync(file.fileno())
            return
    raise WorkspaceConfigError(f"无法获取 workspace 编排锁：{path}")


def _read_owner(path: Path) -> dict[str, object]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _process_exists(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True
