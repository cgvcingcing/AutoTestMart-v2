"""Process-safe, re-entrant lock for local project persistence."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from threading import RLock, get_ident
import time
from typing import Iterator


class DirectoryLockError(RuntimeError):
    """Raised when a local project directory lock cannot be acquired."""


_GUARD = RLock()
_HELD: dict[Path, tuple[int, int]] = {}
_CORRUPT_GRACE_SECONDS = 5.0


@contextmanager
def directory_lock(directory: Path, operation: str) -> Iterator[None]:
    """Serialize persistent changes across processes for one project directory."""
    path = (directory / ".orchestration.lock").resolve()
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


def _acquire(path: Path, operation: str, *, corrupt_grace_seconds: float = _CORRUPT_GRACE_SECONDS) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "pid": os.getpid(),
        "operation": operation,
        "started_at": datetime.now(timezone.utc).isoformat(),
    }
    for _ in range(3):
        try:
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            owner = _read_owner(path)
            pid = owner.get("pid")
            if isinstance(pid, int) and not _process_exists(pid):
                path.unlink(missing_ok=True)
                continue
            if not isinstance(pid, int) and _is_stale_corrupt_lock(path, corrupt_grace_seconds):
                path.unlink(missing_ok=True)
                continue
            detail = ", ".join(
                f"{key}={owner.get(key)}" for key in ("pid", "operation", "started_at")
                if owner.get(key) not in (None, "")
            )
            raise DirectoryLockError(f"当前目录已有任务正在写入：{detail or path}") from None
        else:
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                    json.dump(payload, file, ensure_ascii=False)
                    file.flush()
                    os.fsync(file.fileno())
            except BaseException:
                path.unlink(missing_ok=True)
                raise
            return
    raise DirectoryLockError(f"无法获取目录写入锁：{path}")


def _is_stale_corrupt_lock(path: Path, grace_seconds: float) -> bool:
    try:
        age = time.time() - path.stat().st_mtime
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return age >= grace_seconds


def _read_owner(path: Path) -> dict[str, object]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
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
