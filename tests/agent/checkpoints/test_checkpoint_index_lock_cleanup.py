"""A timed-out git call must clear the index lock it left behind.

``subprocess.run(timeout=...)`` kills the git child, and that child was the only
process that would have released git's own ``GIT_INDEX_FILE`` lock. One slow
``git add -A`` on a large working directory (under the 50k-file skip guard, so
no skip) therefore strands ``indexes/<hash>.lock``, and every later snapshot
fails with "Unable to create ...: File exists" — the loop that wedged
checkpoints on iMacPro until someone deleted the file by hand.

The cleanup is deliberately narrow: only this call's own lock, and only when it
was taken after the call started.
"""

import os
import subprocess
import time
from pathlib import Path

import pytest

from agent.checkpoints.manager import _run_git


@pytest.fixture()
def index_file(tmp_path):
    path = tmp_path / "store" / "indexes" / "b8db263a0673f76d"
    path.parent.mkdir(parents=True)
    return path


@pytest.fixture()
def work_dir(tmp_path):
    path = tmp_path / "work"
    path.mkdir()
    return path


@pytest.fixture(autouse=True)
def fake_git(monkeypatch):
    """Skip the executable probe; each test replaces the spawn itself."""
    monkeypatch.setattr(
        "agent.checkpoints.manager.resolve_usable_git", lambda env: "/usr/bin/git",
    )


def _timeout_after(prepare):
    """A ``subprocess.run`` stand-in that runs *prepare* (the lock git would take)
    and then times out, as a git killed mid-command does."""
    def run(cmd, **kwargs):
        prepare()
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout"))
    return run


def _stamp_now(path: Path) -> None:
    """Set *path*'s mtime to now — after ``_run_git`` read its start time."""
    stamp = time.time_ns()
    os.utime(path, ns=(stamp, stamp))


def test_a_lock_taken_by_the_timed_out_command_is_removed(
    monkeypatch, index_file, work_dir,
):
    lock = Path(str(index_file) + ".lock")
    monkeypatch.setattr(
        "agent.checkpoints.manager.subprocess.run",
        _timeout_after(lambda: (lock.write_text(""), _stamp_now(lock))),
    )

    ok, out, err = _run_git(
        ["add", "-A"], index_file.parents[1], str(work_dir), index_file=index_file,
    )

    assert (ok, out) == (False, "")
    assert "timed out" in err
    assert not lock.exists()


def test_a_lock_older_than_the_call_is_left_alone(
    monkeypatch, index_file, work_dir,
):
    lock = Path(str(index_file) + ".lock")
    lock.write_text("")
    old = time.time() - 60
    os.utime(lock, (old, old))
    monkeypatch.setattr(
        "agent.checkpoints.manager.subprocess.run", _timeout_after(lambda: None),
    )

    ok, _, err = _run_git(
        ["add", "-A"], index_file.parents[1], str(work_dir), index_file=index_file,
    )

    assert ok is False
    assert "timed out" in err
    assert lock.exists()


def test_no_index_file_means_no_lock_is_cleared(
    monkeypatch, index_file, work_dir,
):
    """Without ``index_file`` git uses its default index: no lock here is this call's."""
    lock = Path(str(index_file) + ".lock")
    lock.write_text("")
    _stamp_now(lock)
    monkeypatch.setattr(
        "agent.checkpoints.manager.subprocess.run", _timeout_after(lambda: None),
    )

    ok, _, err = _run_git(["add", "-A"], index_file.parents[1], str(work_dir))

    assert ok is False
    assert "timed out" in err
    assert lock.exists()


def test_a_cleanup_that_cannot_unlink_still_returns_the_timeout(
    monkeypatch, index_file, work_dir,
):
    """Deletion errors are swallowed: the contract here is "returns a failure tuple"."""
    lock = Path(str(index_file) + ".lock")
    lock.mkdir()
    (lock / "held").write_text("")
    monkeypatch.setattr(
        "agent.checkpoints.manager.subprocess.run",
        _timeout_after(lambda: _stamp_now(lock)),
    )

    ok, out, err = _run_git(
        ["add", "-A"], index_file.parents[1], str(work_dir), index_file=index_file,
    )

    assert (ok, out) == (False, "")
    assert "timed out" in err
    assert lock.is_dir()
