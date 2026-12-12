"""Small hermetic checks for guest-cold evidence, never a scale gate pass."""

from __future__ import annotations

import ctypes
import errno
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from typing import Any, Callable
from unittest.mock import MagicMock

import pytest

from tests import quick_cold_helpers as cold
from tests import test_design_quick_scale as scale

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux-only guest-cold observation tooling")


@pytest.mark.unit
@pytest.mark.parametrize("value", [0, 123456])
def test_should_parse_process_block_read_bytes_without_using_character_counts(value: int) -> None:
    observed = cold.parse_process_io(f"rchar: 999999\nread_bytes: {value}\nsyscr: 8\n")

    assert observed == {"status": "valid", "read_bytes": value}


@pytest.mark.unit
@pytest.mark.parametrize("text", ["rchar: 9", "read_bytes: -1", "read_bytes: nope", "read_bytes: 1\nread_bytes: 2"])
def test_should_refuse_missing_or_malformed_process_read_counters(text: str) -> None:
    assert cold.parse_process_io(text)["status"] == "invalid"


@pytest.mark.unit
def test_should_match_device_major_minor_instead_of_a_hard_coded_disk_name() -> None:
    text = "8 16 arbitrary-name 10 0 25 0 0 0 0 0 0 0 0\n8 0 sdd 10 0 999 0 0 0 0 0 0 0 0\n"

    observed = cold.parse_diskstats(text, "8:16")

    assert observed == {"status": "valid", "device": "8:16", "device_read_bytes": 25 * 512}


@pytest.mark.unit
@pytest.mark.parametrize("text", ["", "8 16 disk 0 0 -1", "8 16 disk 0 0 nope", "8 16 disk"])
def test_should_refuse_missing_or_malformed_device_counters(text: str) -> None:
    assert cold.parse_diskstats(text, "8:16")["status"] == "invalid"


@pytest.mark.unit
@pytest.mark.parametrize(
    "filesystem,expected", [("ext4", "valid"), ("tmpfs", "invalid"), ("9p", "invalid"), ("overlay", "invalid")]
)
def test_should_require_a_matching_block_backed_mount(filesystem: str, expected: str) -> None:
    mountinfo = f"1 0 8:16 / /rw rw - {filesystem} /dev/arbitrary rw\n"

    observed = cold.parse_mountinfo(mountinfo, Path("/rw/owned"), "8:16")

    assert observed["status"] == expected


@pytest.mark.unit
def test_should_choose_the_longest_matching_mount_and_decode_escaped_spaces() -> None:
    mountinfo = "1 0 8:16 / /rw rw - ext4 /dev/a rw\n2 1 8:16 / /rw/a\\040b rw - tmpfs tmpfs rw\n"

    assert cold.parse_mountinfo(mountinfo, Path("/rw/a b/owned"), "8:16")["status"] == "invalid"


def _kernel(monkeypatch: pytest.MonkeyPatch, *, pages: list[int], cache_errno: int | None = None) -> Any:
    current = [0]

    def mincore(_address: Any, _length: Any, vector: Any) -> int:
        current[0] = pages.pop(0) if len(pages) > 1 else pages[0]
        for index in range(len(vector)):
            vector[index] = 1 if index < current[0] else 0
        return 0

    def cachestat(_fd: Any, _range: Any, output: Any, _flags: Any) -> int:
        if cache_errno is not None:
            ctypes.set_errno(cache_errno)
            return -1
        ctypes.cast(output, ctypes.POINTER(cold._CacheStat)).contents.nr_cache = current[0]
        return 0

    libc = SimpleNamespace(
        mmap=MagicMock(return_value=4096),
        mincore=MagicMock(side_effect=mincore),
        munmap=MagicMock(return_value=0),
        cachestat=MagicMock(side_effect=cachestat),
    )
    monkeypatch.setattr(cold.ctypes, "CDLL", lambda *_args, **_kwargs: libc)
    return libc


@pytest.mark.unit
def test_should_measure_residency_without_dereferencing_or_populating_the_mapping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    libc = _kernel(monkeypatch, pages=[0])

    result = cold._probe_residency(99, 8192)

    assert result["status"] == "valid" and result["resident_pages"] == 0
    assert result["cachestat_pages"] == 0
    assert libc.mmap.call_args.args[2:4] == (1, 1)
    libc.munmap.assert_called_once()


@pytest.mark.unit
def test_should_record_only_enosys_as_a_cachestat_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    _kernel(monkeypatch, pages=[0], cache_errno=errno.ENOSYS)

    result = cold._probe_residency(99, 8192)

    assert result["status"] == "valid"
    assert result["cachestat_status"] == "ENOSYS"
    assert result["cachestat_pages"] is None


@pytest.mark.unit
def test_should_refuse_other_cachestat_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    _kernel(monkeypatch, pages=[0], cache_errno=errno.EIO)

    assert cold._probe_residency(99, 8192)["status"] == "invalid"


@pytest.mark.unit
def test_should_refuse_disagreement_between_the_two_residency_probes(monkeypatch: pytest.MonkeyPatch) -> None:
    libc = _kernel(monkeypatch, pages=[0])

    def disagree(_fd: Any, _range: Any, output: Any, _flags: Any) -> int:
        ctypes.cast(output, ctypes.POINTER(cold._CacheStat)).contents.nr_cache = 1
        return 0

    libc.cachestat.side_effect = disagree

    assert cold._probe_residency(99, 8192)["status"] == "invalid"


@pytest.mark.unit
@pytest.mark.parametrize("stage", ["mmap", "mincore", "munmap"])
def test_should_reject_kernel_query_errors_and_release_only_successfully_created_mappings(
    monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    libc = _kernel(monkeypatch, pages=[0])
    ctypes.set_errno(errno.EIO)
    function = getattr(libc, stage)
    function.side_effect = None
    function.return_value = ctypes.c_void_p(-1).value if stage == "mmap" else -1

    assert cold._probe_residency(99, 8192)["status"] == "invalid"
    assert libc.munmap.call_count == (0 if stage == "mmap" else 1)


@pytest.mark.unit
def test_should_refuse_empty_residency_input_before_loading_libc(monkeypatch: pytest.MonkeyPatch) -> None:
    load = MagicMock()
    monkeypatch.setattr(cold.ctypes, "CDLL", load)

    assert cold._probe_residency(99, 0)["status"] == "invalid"
    load.assert_not_called()


@pytest.mark.unit
def test_should_probe_the_verified_raw_syscall_and_record_enosys(monkeypatch: pytest.MonkeyPatch) -> None:
    libc = _kernel(monkeypatch, pages=[0])
    libc.cachestat = None
    libc.syscall = MagicMock(return_value=-1)
    monkeypatch.setattr(cold.platform, "machine", lambda: "x86_64")
    ctypes.set_errno(errno.ENOSYS)

    result = cold._probe_residency(99, 8192)

    assert result["status"] == "valid" and result["cachestat_status"] == "ENOSYS"
    assert libc.syscall.call_args.args[0].value == 451


@pytest.mark.unit
def test_should_not_guess_a_raw_syscall_number_for_an_unverified_architecture(monkeypatch: pytest.MonkeyPatch) -> None:
    libc = _kernel(monkeypatch, pages=[0])
    libc.cachestat = None
    monkeypatch.setattr(cold.platform, "machine", lambda: "unverified")

    assert cold._probe_residency(99, 8192)["status"] == "invalid"


@pytest.mark.unit
def test_should_not_retry_a_failed_residency_query_as_if_it_were_only_a_warm_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _kernel(monkeypatch, pages=[0], cache_errno=errno.EIO)
    monkeypatch.setattr(cold.os, "fsync", lambda _: None)
    monkeypatch.setattr(cold.os, "posix_fadvise", lambda *_: None)

    result = cold._evict_fd(99, 8192)

    assert result["status"] == "invalid" and len(result["attempts"]) == 1


@pytest.mark.unit
@pytest.mark.parametrize("pages,expected,attempts", [([1, 0], "valid", 2), ([1, 1], "invalid", 2), ([0], "valid", 1)])
def test_should_fsync_before_advisory_eviction_and_record_at_most_one_retry(
    monkeypatch: pytest.MonkeyPatch, pages: list[int], expected: str, attempts: int
) -> None:
    _kernel(monkeypatch, pages=pages)
    calls: list[str] = []
    monkeypatch.setattr(cold.os, "fsync", lambda _fd: calls.append("fsync"))
    monkeypatch.setattr(cold.os, "posix_fadvise", lambda *_args: calls.append("dontneed"))

    result = cold._evict_fd(99, 8192)

    assert result["status"] == expected
    assert len(result["attempts"]) == attempts
    assert calls == ["fsync", "dontneed"] * attempts


@pytest.mark.unit
@pytest.mark.parametrize("linked", [False, True])
def test_should_never_evict_a_path_outside_the_explicit_run_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, linked: bool
) -> None:
    root = tmp_path / "run"
    root.mkdir()
    outside = tmp_path / "outside.db"
    outside.write_bytes(b"owned but outside")
    path = outside
    if linked:
        path = root / "linked.db"
        path.symlink_to(outside)
    advise = MagicMock()
    monkeypatch.setattr(cold.os, "posix_fadvise", advise)

    result = cold.evict_file(root, path)

    assert result["status"] == "invalid"
    advise.assert_not_called()


@pytest.mark.unit
def test_should_refuse_a_hard_link_before_advising_its_shared_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = tmp_path / "original.db"
    original.write_bytes(b"shared")
    linked = tmp_path / "hard.db"
    os.link(original, linked)
    advise = MagicMock()
    monkeypatch.setattr(cold.os, "posix_fadvise", advise)

    assert cold.evict_file(tmp_path, linked)["status"] == "invalid"
    advise.assert_not_called()


@pytest.mark.unit
def test_should_refuse_residency_for_a_file_not_owned_by_the_caller(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "foreign.db"
    path.write_bytes(b"not actually foreign")
    info = path.stat()
    monkeypatch.setattr(
        cold.os,
        "fstat",
        lambda _: SimpleNamespace(
            st_uid=os.geteuid() + 1, st_nlink=1, st_mode=info.st_mode, st_dev=info.st_dev, st_size=info.st_size
        ),
    )

    assert cold.file_residency(tmp_path, path)["status"] == "invalid"


@pytest.mark.unit
@pytest.mark.parametrize(
    "resident,read_bytes,device_bytes,expected",
    [
        (0, 90, 90, "valid"),
        (1, 100, 100, "invalid"),
        (0, 89, 100, "invalid"),
        (0, 90, 89, "invalid"),
        (0, -1, 100, "invalid"),
    ],
)
def test_should_require_zero_residency_and_independent_process_and_device_reads(
    resident: int, read_bytes: int, device_bytes: int, expected: str
) -> None:
    files = [{"status": "valid", "resident_pages": resident, "cachestat_pages": resident}]
    before = {"status": "valid", "device": "8:16", "read_bytes": 100, "device_read_bytes": 100}
    after = {**before, "read_bytes": 100 + read_bytes, "device_read_bytes": 100 + device_bytes}

    assert cold.classify_cold(files, before, after, 100)["status"] == expected


@pytest.mark.unit
def test_should_not_classify_warm_or_missing_observations_as_cold() -> None:
    assert cold.classify_cold([], {}, {}, 100)["status"] == "invalid"


@pytest.mark.unit
def test_should_block_host_space_without_a_confirmed_drive_before_querying_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    statvfs = MagicMock()
    monkeypatch.setattr(cold.os, "statvfs", statvfs)

    result = cold.check_space(tmp_path, 100, host_root=None, confirmed=False, virtual_capacity=10000, reserve=100)

    assert result["status"] == "blocked"
    statvfs.assert_not_called()


@pytest.mark.unit
@pytest.mark.parametrize("host_free,expected", [(8100, "valid"), (8099, "blocked")])
def test_should_bound_host_growth_using_device_capacity_minus_guest_used_plus_reserve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, host_free: int, expected: str
) -> None:
    def statvfs(path: Path) -> Any:
        if path == tmp_path:
            return SimpleNamespace(f_frsize=1, f_blocks=5000, f_bfree=3000, f_bavail=2900)
        return SimpleNamespace(f_frsize=1, f_bavail=host_free)

    monkeypatch.setattr(cold.os, "statvfs", statvfs)

    result = cold.check_space(
        tmp_path, 100, host_root=Path("/confirmed-drive"), confirmed=True, virtual_capacity=10000, reserve=100
    )

    assert result["status"] == expected
    assert result["required_host_bytes"] == 8100


@pytest.mark.unit
@pytest.mark.parametrize("partition,virtual", [(False, False), (True, False), (False, True)])
def test_should_use_the_whole_backing_device_and_refuse_unresolved_virtual_mappings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, partition: bool, virtual: bool
) -> None:
    root = tmp_path / "run"
    root.mkdir()
    disk = tmp_path / "sys" / ("virtual" if virtual else "physical") / "block" / "arbitrary"
    disk.mkdir(parents=True)
    (disk / "size").write_text("128\n")
    target = disk
    if partition:
        target = disk / "partition1"
        target.mkdir()
        (target / "partition").write_text("1\n")
        (target / "size").write_text("16\n")
    resolve = Path.resolve

    def resolve_path(path: Path, **kwargs: Any) -> Path:
        return target if str(path).startswith("/sys/dev/block/") else resolve(path, **kwargs)

    monkeypatch.setattr(Path, "resolve", resolve_path)

    result = cold.virtual_capacity(root)

    assert result["status"] == ("blocked" if virtual else "valid")
    if not virtual:
        assert result["virtual_capacity_bytes"] == 128 * 512


@pytest.mark.unit
def test_should_detect_source_changes_between_start_and_end_without_hashing_databases(tmp_path: Path) -> None:
    source = tmp_path / "source.py"
    source.write_text("value = 1\n")
    start = cold.source_manifest(tmp_path, [source])
    assert start["status"] == "valid"
    assert cold.verify_sources(tmp_path, start)["status"] == "valid"
    source.write_text("value = 2\n")

    assert cold.verify_sources(tmp_path, start)["status"] == "invalid"


@pytest.mark.unit
def test_should_refuse_non_source_paths_in_a_provenance_manifest(tmp_path: Path) -> None:
    database = tmp_path / "run.db"
    database.write_bytes(b"must not rewarm data")

    assert cold.source_manifest(tmp_path, [database])["status"] == "invalid"


@pytest.mark.unit
def test_should_write_bounded_exclusive_evidence_with_an_injected_non_temp_root(tmp_path: Path) -> None:
    root = tmp_path / "persistent"
    root.mkdir()
    deny = (tmp_path / "os-temp",)

    result = cold.write_evidence(root, "result.json", {"scope": "synthetic"}, temp_roots=deny)

    assert result["status"] == "valid"
    assert json.loads((root / "result.json").read_text()) == {"scope": "synthetic"}
    assert (root / "result.json").stat().st_mode & 0o777 == 0o600
    assert cold.write_evidence(root, "result.json", {"scope": "replacement"}, temp_roots=deny)["status"] == "invalid"
    assert json.loads((root / "result.json").read_text()) == {"scope": "synthetic"}


@pytest.mark.unit
def test_should_refuse_temp_missing_and_oversize_evidence_before_writing(tmp_path: Path) -> None:
    assert cold.write_evidence(tmp_path, "result.json", {}, temp_roots=(tmp_path,))["status"] == "invalid"
    assert cold.write_evidence(tmp_path / "missing", "result.json", {}, temp_roots=())["status"] == "invalid"
    assert (
        cold.write_evidence(tmp_path, "result.json", {"text": "x" * 100}, temp_roots=(), limit=10)["status"]
        == "invalid"
    )
    assert not (tmp_path / "result.json").exists()


@pytest.mark.unit
@pytest.mark.parametrize("observation", [None, {"status": "invalid"}, {"status": "valid"}])
def test_should_never_accept_warm_or_invalid_results_in_a_cold_run(observation: dict[str, Any] | None) -> None:
    report: dict[str, Any] = {"measurement_mode": "guest-cold", "operations": {}}
    result: dict[str, Any] = {"sampler_errors": [], "actual_max_sample_gap_seconds": 0.01}
    if observation is not None:
        result["cold"] = observation

    with pytest.raises(AssertionError, match="F2 invalid.*cold"):
        scale._record_operation(report, "cold-operation", lambda: result, lambda _: [])


@pytest.mark.unit
def test_should_preserve_a_measured_stop_before_classifying_invalid_cold_observations() -> None:
    report: dict[str, Any] = {"measurement_mode": "guest-cold", "operations": {}}
    result = {"cold": {"status": "invalid"}, "sampler_errors": ["OSError"]}

    with pytest.raises(pytest.fail.Exception, match="F2 STOP"):
        scale._record_operation(report, "cold-operation", lambda: result, lambda _: ["writer hold >=5s"])

    assert report["stop"]["reasons"] == ["writer hold >=5s"]


@pytest.mark.unit
def test_should_close_both_backup_connections_before_cold_eviction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, destination = MagicMock(), MagicMock()
    source.__enter__.return_value = source
    destination.__enter__.return_value = destination
    monkeypatch.setattr(scale.sqlite3, "connect", MagicMock(side_effect=[source, destination]))

    scale._copy_db(tmp_path / "source.db", tmp_path / "copy.db")

    source.close.assert_called_once()
    destination.close.assert_called_once()


@pytest.mark.unit
@pytest.mark.parametrize(
    "module_name,suffix", [("main", ".py"), ("src._c6_foreign", ".py"), ("src._c6_bytecode", ".pyc")]
)
def test_should_refuse_loaded_production_code_from_a_different_checkout_before_hashing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, module_name: str, suffix: str
) -> None:
    outside = tmp_path / ("outside" + suffix)
    outside.write_bytes(b"synthetic path metadata; never executed")
    monkeypatch.setitem(scale.sys.modules, module_name, SimpleNamespace(__file__=str(outside)))
    report: dict[str, Any] = {}
    source_root = Path(scale.__file__).resolve().parents[1]

    with pytest.raises(AssertionError, match="F2 invalid.*outside.*source root"):
        scale._start_cold_report(tmp_path, {"evidence_root": str(tmp_path)}, report, source_root)

    assert "source_start" not in report
    assert not list(tmp_path.glob("environment-*.json"))


@pytest.mark.unit
def test_should_block_large_cold_measurements_when_the_human_premises_are_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in (
        "CRF_C6_F2_EVIDENCE_CLASS",
        "CRF_C6_F2_CONFIRMED_HOST_MOUNT",
        "CRF_C6_F2_EVIDENCE_DIR",
        "CRF_C6_F2_QUIET_GUEST",
    ):
        monkeypatch.delenv(name, raising=False)

    assert scale._cold_settings()["status"] == "blocked"


@pytest.mark.unit
def test_should_block_the_actual_cold_entry_before_creating_any_scale_fixture(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CRF_C6_F2_SCALE", "guest-cold")
    for name in (
        "CRF_C6_F2_EVIDENCE_CLASS",
        "CRF_C6_F2_CONFIRMED_HOST_MOUNT",
        "CRF_C6_F2_EVIDENCE_DIR",
        "CRF_C6_F2_QUIET_GUEST",
    ):
        monkeypatch.delenv(name, raising=False)
    create = MagicMock(side_effect=AssertionError("fixture creation must not run"))
    monkeypatch.setattr(scale.tempfile, "mkdtemp", create)

    with pytest.raises(pytest.fail.Exception, match="F2 NOT RUN"):
        scale.test_should_measure_f2_storage_export_and_purge_components(monkeypatch)

    create.assert_not_called()


@pytest.mark.unit
def test_should_report_sensitivity_against_the_fastest_same_kind_baseline() -> None:
    report = {
        "operations": {
            "a:M5-full-baseline": {"seconds": 0.1},
            "b:M5-full-baseline": {"seconds": 0.3},
            "a:M5-full-history": {"seconds": 4.9},
            "b:M5-full-history": {"seconds": 5.1},
            "a:M5-user-baseline": {"seconds": 0.01},
        }
    }

    result = scale._minimum_baseline_sensitivity(report)

    assert result == {
        "full": {"minimum_baseline_seconds": 0.1, "maximum_history_seconds": 5.1, "increment_seconds": 5.0}
    }


@pytest.mark.unit
def test_should_not_fabricate_baseline_sensitivity_for_an_incomplete_pair() -> None:
    assert scale._minimum_baseline_sensitivity({"operations": {"a:M5-full-baseline": {"seconds": 1.0}}}) == {}


@pytest.mark.unit
@pytest.mark.parametrize("changed", [False, True])
def test_should_persist_end_source_provenance_without_turning_a_changed_run_into_a_pass(
    tmp_path: Path, changed: bool
) -> None:
    source = tmp_path / "tracked.py"
    source.write_text("value = 1\n")
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    report: dict[str, Any] = {"operations": {}, "source_start": cold.source_manifest(tmp_path, [source])}
    if changed:
        source.write_text("value = 2\n")

    result = scale._finish_cold_report(
        tmp_path / "owned-run", {"evidence_root": str(evidence)}, report, tmp_path, temp_roots=()
    )

    assert result["status"] == ("invalid" if changed else "valid")
    saved = json.loads((evidence / "result-owned-run.json").read_text())
    assert saved["source_end"]["status"] == ("invalid" if changed else "valid")
    manifest = json.loads((evidence / "manifest-owned-run.json").read_text())
    assert manifest["result"]["sha256"] == result["result"]["sha256"]


@pytest.mark.unit
def test_should_keep_the_warm_path_free_of_cold_observation_io(monkeypatch: pytest.MonkeyPatch) -> None:
    open_file = MagicMock()
    monkeypatch.setattr(cold.os, "open", open_file)

    with cold.observe_operation(Path("/not-created"), Path("/not-created/source.db"), 0, enabled=False) as result:
        assert result == {}

    open_file.assert_not_called()


@pytest.mark.integration
def test_should_verify_small_owned_file_eviction_against_an_independent_kernel_recheck(
    tmp_path: Path, record_property: Callable[[str, Any], None]
) -> None:
    path = tmp_path / "small.db"
    path.write_bytes(b"x" * (os.sysconf("SC_PAGE_SIZE") * 4))
    device = cold.block_device(tmp_path)
    before = cold.file_residency(tmp_path, path)
    if device["status"] != "valid":
        assert before["status"] == "invalid"
        assert cold.evict_file(tmp_path, path)["status"] == "invalid"
        record_property("kernel_evidence", json.dumps({"device": device, "before": before}))
        return
    assert before["status"] == "valid", before
    assert before["resident_pages"] > 0

    evicted = cold.evict_file(tmp_path, path)
    independent = cold.file_residency(tmp_path, path)

    assert independent["status"] == "valid", independent
    assert independent["resident_pages"] == 0, independent
    assert evicted["status"] == "valid", evicted
    assert independent["cachestat_pages"] in (None, 0)
    record_property(
        "kernel_evidence",
        json.dumps({"device": device, "before": before, "evicted": evicted, "independent": independent}),
    )


@pytest.mark.integration
def test_should_join_zero_residency_and_real_process_and_device_reads_for_one_small_file(
    tmp_path: Path, record_property: Callable[[str, Any], None]
) -> None:
    path = tmp_path / "read.db"
    data = b"r" * (os.sysconf("SC_PAGE_SIZE") * 4)
    path.write_bytes(data)
    device = cold.block_device(tmp_path)

    with cold.observe_operation(tmp_path, path, len(data), enabled=True) as observation:
        if device["status"] == "valid":
            assert observation["status"] == "prepared", observation
            assert path.read_bytes() == data
        else:
            assert observation["status"] == "invalid"

    if device["status"] == "valid":
        assert observation["status"] == "valid", observation
        assert observation["process_read_bytes"] >= len(data) * 0.9
        assert observation["device_read_bytes"] >= observation["process_read_bytes"]
    record_property("kernel_io_evidence", json.dumps(observation))
