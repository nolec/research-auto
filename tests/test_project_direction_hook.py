import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


HOOK = Path(__file__).resolve().parents[1] / "src/project_direction_hook.py"
SESSION = "research-auto-test-chat"
DIRECTION = "국내 웹에서 반복되는 불편을 찾아 유료 기회로 검증한다."


@pytest.fixture
def workspace(tmp_path):
    script = tmp_path / "src/project_direction_hook.py"
    script.parent.mkdir()
    script.write_bytes(HOOK.read_bytes())
    goal_script = tmp_path / "scripts/omc_task_goal.py"
    goal_script.parent.mkdir()
    goal_script.write_text(
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "assert sys.argv[1:] == ['show', '--target', str(Path(__file__).parents[1])]\n"
        "path = Path(__file__).parents[1] / 'test-goal.json'\n"
        "if os.environ.get('CODEX_THREAD_ID') != 'research-auto-test-chat':\n"
        "    print(json.dumps({'status': 'missing'}))\n"
        "else:\n"
        "    print(path.read_text())\n"
    )
    direction = tmp_path / "docs/project-goal.md"
    direction.parent.mkdir()
    direction.write_text(f"# 프로젝트 목표\n\n{DIRECTION}\n", encoding="utf-8")
    (tmp_path / "test-goal.json").write_text('{"status":"active","objective":"current goal"}')
    return tmp_path, script, direction


def invoke(workspace, event="UserPromptSubmit", **fields):
    root, script, _ = workspace
    payload = {
        "hook_event_name": event,
        "session_id": SESSION,
        "cwd": str(root),
        **fields,
    }
    return subprocess.run(
        [sys.executable, "-B", str(script)],
        cwd=root,
        env={**os.environ, "CODEX_THREAD_ID": "unrelated-inherited-chat"},
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        check=True,
    )


@pytest.mark.parametrize(
    ("event", "fields"),
    [("UserPromptSubmit", {}), ("SessionStart", {"source": "compact"})],
)
def test_active_goal_brings_back_project_direction_and_check(workspace, event, fields):
    output = json.loads(invoke(workspace, event, **fields).stdout)["hookSpecificOutput"]
    assert output["hookEventName"] == event
    context = output["additionalContext"]
    assert DIRECTION in context
    assert "최신 명시적 요청" in context
    assert "방향" in context and "벗어난" in context
    assert "current goal" not in context


@pytest.mark.parametrize("status", ["missing", "finished", "plan_changed", "unavailable"])
def test_does_not_add_direction_when_goal_is_not_restored(workspace, status):
    root, _, _ = workspace
    (root / "test-goal.json").write_text(json.dumps({"status": status}))
    assert invoke(workspace).stdout == ""


def test_other_session_or_startup_has_no_direction_context(workspace):
    assert invoke(workspace, session_id="unrelated-inherited-chat").stdout == ""
    assert invoke(workspace, "SessionStart", source="startup").stdout == ""


def test_missing_or_oversize_direction_does_not_interrupt_hook(workspace):
    _, _, direction = workspace
    direction.write_text("x" * 20_000)
    assert invoke(workspace).stdout == ""
    direction.unlink()
    assert invoke(workspace).stdout == ""


def test_project_direction_does_not_follow_symlink(workspace):
    root, _, direction = workspace
    outside = root / "other-direction.md"
    outside.write_text("unrelated external document")
    direction.unlink()
    direction.symlink_to(outside)
    assert invoke(workspace).stdout == ""
