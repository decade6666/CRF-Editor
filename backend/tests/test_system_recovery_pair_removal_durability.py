"""C8 step 3 correction: a removal that finds every path absent still flushes parent directories."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_storage import build_layout
from tests.recovery_pair_removal_file_helpers import (
    _case_paths,
    _historical_case,
    _retention,
    non_decreasing_control_clock,
)

pytestmark = pytest.mark.usefixtures(non_decreasing_control_clock.__name__)


def _delete_everything(case) -> None:
    for path in _case_paths(case.config, case.victim):
        if not os.path.lexists(path):
            continue
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()


def _row_entries(case) -> tuple[tuple[Path, str, str], ...]:
    retention = _retention()
    row = case.control.list_pair_removals()[0]
    return retention._deletion_paths(case.config, build_layout(case.config), row)


def test_absent_paths_should_still_flush_every_parent_before_removed_at(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed", victim_kind="old")
    try:
        entries = _row_entries(case)
        expected_parents = set()
        for path, _expected, _location in entries:
            if os.path.lexists(path.parent):
                expected_parents.add(path.parent)
        assert expected_parents
        _delete_everything(case)
        assert all(not os.path.lexists(path) for path, _expected, _location in entries)
        events: list[tuple[str, str]] = []
        retention = _retention()
        real_fsync = retention.fsync_directory
        real_finish = SystemRecoveryControl.finish_pair_removal

        def spy_fsync(path: Path) -> None:
            events.append(("fsync", str(path)))
            real_fsync(path)

        def spy_finish(self: SystemRecoveryControl, pair_id: str, **kwargs):
            events.append(("finish", pair_id))
            return real_finish(self, pair_id, **kwargs)

        monkeypatch.setattr(retention, "fsync_directory", spy_fsync)
        monkeypatch.setattr(SystemRecoveryControl, "finish_pair_removal", spy_finish)
        assert retention.finish_pair_removals(case.config) is True
        assert events[-1][0] == "finish"
        flushed = [entry for kind, entry in events if kind == "fsync"]
        assert len(flushed) == len(set(flushed))
        assert set(flushed) == {str(parent) for parent in expected_parents}
        assert all(index < len(events) - 1 for index, (kind, _value) in enumerate(events) if kind == "fsync")
        assert case.control.list_pair_removals()[0].removed_at is not None
    finally:
        case.control.close()


def test_parent_flush_error_should_leave_row_unfinished_and_next_run_finishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed", victim_kind="old")
    try:
        _delete_everything(case)
        retention = _retention()

        def failing(_path: Path) -> None:
            raise OSError(5, "injected parent flush")

        with monkeypatch.context() as patch:
            patch.setattr(retention, "fsync_directory", failing)
            assert retention.finish_pair_removals(case.config) is False
        assert case.control.list_pair_removals()[0].removed_at is None
        assert retention.finish_pair_removals(case.config) is True
        assert case.control.list_pair_removals()[0].removed_at is not None
    finally:
        case.control.close()
