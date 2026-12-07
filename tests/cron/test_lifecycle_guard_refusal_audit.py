"""The lifecycle guard's audit trail for refused host-interpreter kills.

When the guard refuses a kill aimed at the Python interpreter hosting the gateway, that refusal is
the only evidence the near-miss leaves behind: had the pattern slipped through, the gateway would
die with no exit path and nothing would name the caller. These tests pin that the refusal is
recorded with the session it came from, and that a retrying caller cannot flood the log.
"""

from __future__ import annotations

import logging

import pytest

from cron import lifecycle_guard

guard = lifecycle_guard


@pytest.fixture(autouse=True)
def _fresh_audit_state(monkeypatch):
    monkeypatch.setattr(guard, "_audit_seen", {})
    yield


def _records(caplog):
    return [r for r in caplog.records if r.name == "gateway.lifecycle_guard"]


def test_refusal_logged_at_warning_with_session(caplog):
    caplog.set_level(logging.DEBUG, logger="gateway.lifecycle_guard")
    guard.record_refusal("pkill -9 python3", surface="terminal", session_key="agent:main:dm:x")

    records = _records(caplog)
    assert len(records) == 1
    assert records[0].levelno == logging.WARNING
    message = records[0].getMessage()
    assert "pkill -9 python3" in message
    assert "surface=terminal" in message
    assert "agent:main:dm:x" in message


def test_repeat_inside_window_is_suppressed(caplog):
    caplog.set_level(logging.DEBUG, logger="gateway.lifecycle_guard")
    for _ in range(5):
        guard.record_refusal("pkill python", surface="terminal")

    assert len(_records(caplog)) == 1, "a retrying caller must not flood the log"

    guard.record_refusal("killall python3", surface="terminal")
    assert len(_records(caplog)) == 2, "a different command still gets its own line"


def test_same_command_other_session_is_a_new_entry(caplog):
    caplog.set_level(logging.DEBUG, logger="gateway.lifecycle_guard")
    guard.record_refusal("pkill python", surface="terminal", session_key="session-a")
    guard.record_refusal("pkill python", surface="terminal", session_key="session-b")
    assert len(_records(caplog)) == 2, "different sessions must be distinguishable"


def test_repeat_after_window_is_logged_with_earlier_count(caplog, monkeypatch):
    caplog.set_level(logging.DEBUG, logger="gateway.lifecycle_guard")
    clock = [1000.0]
    monkeypatch.setattr(guard.time, "monotonic", lambda: clock[0])

    guard.record_refusal("pkill python", surface="terminal")
    clock[0] += 1.0
    guard.record_refusal("pkill python", surface="terminal")
    assert len(_records(caplog)) == 1

    clock[0] += guard._AUDIT_REPEAT_WINDOW_S + 1
    guard.record_refusal("pkill python", surface="terminal")
    records = _records(caplog)
    assert len(records) == 2
    assert "repeated_earlier=1" in records[1].getMessage()


def test_preview_is_single_line_and_bounded(caplog):
    caplog.set_level(logging.DEBUG, logger="gateway.lifecycle_guard")
    guard.record_refusal("pkill python\n" + "x" * 5000, surface="execute_code")

    message = _records(caplog)[0].getMessage()
    assert "\n" not in message
    assert len(message) < 2000


def test_audit_never_raises(monkeypatch):
    """A guard must never crash the call it guards, whatever the audit path does."""
    monkeypatch.setattr(guard, "hashlib", None)  # any failure inside record_refusal
    guard.record_refusal("pkill python", surface="terminal")


def test_execute_code_surface_records_before_rejecting(monkeypatch):
    from tools import code_execution_lifecycle

    seen = []
    monkeypatch.setattr(guard, "record_refusal", lambda text, **kw: seen.append((text, kw)))

    rejection = code_execution_lifecycle.lifecycle_guard_rejection(
        "import subprocess\nsubprocess.run('pkill python', shell=True)")
    assert rejection is not None
    assert seen and seen[0][1]["surface"] == "execute_code"


def test_terminal_surface_records_before_rejecting(monkeypatch):
    from tools import terminal_tool_guards

    seen = []
    monkeypatch.setattr(guard, "record_refusal", lambda text, **kw: seen.append((text, kw)))
    monkeypatch.setattr("gateway.systemd_scope._is_supervised_gateway_process", lambda: True)

    blocked = terminal_tool_guards.gateway_lifecycle_block(
        command="pkill -9 python3", env=None, env_type="local", cwd="/tmp", workdir=None,
        session_key="agent:main:dm:x",
    )
    assert blocked is not None
    assert any(kw["session_key"] == "agent:main:dm:x" for _text, kw in seen)


def test_harmless_command_records_nothing(monkeypatch):
    from tools import code_execution_lifecycle

    seen = []
    monkeypatch.setattr(guard, "record_refusal", lambda text, **kw: seen.append((text, kw)))
    assert code_execution_lifecycle.lifecycle_guard_rejection("print('hello')") is None
    assert seen == []
