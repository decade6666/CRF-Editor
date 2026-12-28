"""C8 step 2 crash tests: a killed deletion is finished by the next normal start."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_protection import protection_artifact_paths
from src.services.system_recovery_storage import build_layout
from tests.recovery_pair_removal_file_helpers import (
    _assert_crash_recovery,
    _child,
    _historical_case,
    _retention,
    _snapshot_case,
    non_decreasing_control_clock,
)

pytestmark = pytest.mark.usefixtures(non_decreasing_control_clock.__name__)


@pytest.mark.parametrize("point", ["manifest", "database", "directory", "last_file", "removed_at"])
def test_should_finish_deletion_after_killed_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, point: str
) -> None:
    case = _historical_case(tmp_path, monkeypatch, outcome="completed", victim_kind="old")
    case.control.close()
    layout = build_layout(case.config)
    protection_paths = protection_artifact_paths(case.config, layout, case.victim.protection_id)
    manifest, db_path = protection_paths[0], protection_paths[1]
    logos_dir = layout.spec("logos").artifact_path("protection", case.victim.protection_id)
    live_before = _snapshot_case(case)["live"]
    retention = _retention()

    def run_child() -> None:
        if point in {"manifest", "database"}:
            real_unlink = os.unlink
            target = manifest if point == "manifest" else db_path

            def dying_unlink(path, *args, **kwargs):
                result = real_unlink(path, *args, **kwargs)
                if Path(path) == target:
                    os._exit(9)
                return result

            retention.os.unlink = dying_unlink
        elif point == "directory":
            real_rmtree = shutil.rmtree

            def dying_rmtree(path, *args, **kwargs):
                if Path(path) == logos_dir:
                    for child in Path(path).rglob("*"):
                        if child.is_file():
                            child.unlink()
                            break
                    os._exit(9)
                return real_rmtree(path, *args, **kwargs)

            dying_rmtree.avoids_symlink_attacks = real_rmtree.avoids_symlink_attacks
            retention.shutil.rmtree = dying_rmtree
        else:
            real_finish = SystemRecoveryControl.finish_pair_removal

            def dying_finish(self, pair_id, **kwargs):
                if point == "last_file":
                    os._exit(9)
                result = real_finish(self, pair_id, **kwargs)
                os._exit(9)
                return result

            SystemRecoveryControl.finish_pair_removal = dying_finish
        retention.finish_pair_removals(case.config)

    assert _child(run_child) == 9
    _assert_crash_recovery(case, monkeypatch, live_before)
