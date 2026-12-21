"""Supply Research-Auto's direction when OMC restores an active task goal."""

import json
import os
from pathlib import Path
import stat
import subprocess
import sys


_ROOT = Path(__file__).resolve().parents[1]
_EVENT_LIMIT = 1024 * 1024
_DIRECTION_LIMIT = 4096


def _has_active_goal(root, cwd, session):
    result = subprocess.run(
        [sys.executable, "-B", str(root / "scripts/omc_task_goal.py"), "show", "--target", str(root)],
        cwd=cwd,
        env={**os.environ, "CODEX_THREAD_ID": session},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=4,
    )
    if result.returncode:
        return False
    goal = json.loads(result.stdout)
    return isinstance(goal, dict) and goal.get("status") == "active"


def _read_direction(root):
    directory = os.open(root / "docs", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fd = os.open(
            "project-goal.md", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory,
        )
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                return ""
            raw = stream.read(_DIRECTION_LIMIT + 1)
    finally:
        os.close(directory)
    return raw.decode("utf-8").strip() if len(raw) <= _DIRECTION_LIMIT else ""


def main():
    try:
        raw = sys.stdin.buffer.read(_EVENT_LIMIT + 1)
        if len(raw) > _EVENT_LIMIT:
            return
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            return
        event = payload.get("hook_event_name")
        if event != "UserPromptSubmit" and not (event == "SessionStart" and payload.get("source") == "compact"):
            return
        cwd, session = payload.get("cwd"), payload.get("session_id")
        if not isinstance(cwd, str) or not Path(cwd).is_absolute() or not isinstance(session, str):
            return
        if not _has_active_goal(_ROOT, cwd, session):
            return
        direction = _read_direction(_ROOT)
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError):
        return
    if direction:
        context = (
            "복원된 작업 목표를 아래 프로젝트 방향과 대조하고, 직접 기여하거나 이를 지원하는지 확인한다. "
            "실질적으로 벗어난 경우 사용자에게 차이를 짧게 알린다. 최신 명시적 요청을 우선하며 "
            "이 점검으로 작업을 막거나 재승인을 요구하지 않는다.\n\n"
            f"{direction}"
        )
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": event,
            "additionalContext": context,
        }}, ensure_ascii=False))


if __name__ == "__main__":
    main()
