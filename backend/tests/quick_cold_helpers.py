"""Stdlib-only guest-cold checks; never host-cold proof or permission to run.

Only newly owned files under an explicit root may be evicted. Fixed /proc
metadata is read in the measuring process; source/evidence roots are explicit
and separate. No libc calls, filesystem work or cache changes at import time.
"""

from __future__ import annotations

from contextlib import contextmanager
import ctypes
import errno
import hashlib
import json
import mmap
import os
from pathlib import Path
import platform
import re
import stat
import tempfile
from typing import Any, Iterator, Sequence


class _CacheRange(ctypes.Structure):
    _fields_ = [("off", ctypes.c_uint64), ("len", ctypes.c_uint64)]


class _CacheStat(ctypes.Structure):
    _fields_ = [
        (name, ctypes.c_uint64)
        for name in ("nr_cache", "nr_dirty", "nr_writeback", "nr_evicted", "nr_recently_evicted")
    ]


def _invalid(reason: str, error: Exception | None = None) -> dict[str, Any]:
    return {"status": "invalid", "reason": reason, **({"error_type": type(error).__name__} if error else {})}


@contextmanager
def _owned_file(root: Path, path: Path) -> Iterator[tuple[int, int]]:
    resolved_root = root.resolve(strict=True)
    resolved = path.resolve(strict=True)
    resolved.relative_to(resolved_root)
    if not resolved_root.is_dir():
        raise ValueError("not a directory")
    fd = os.open(resolved, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.geteuid()
            or info.st_nlink != 1
            or info.st_dev != resolved_root.stat().st_dev
        ):
            raise ValueError("not an exclusively owned same-device regular file")
        yield fd, info.st_size
    finally:
        os.close(fd)


def _cache_pages(libc: Any, fd: int) -> tuple[int | None, str]:
    area, result = _CacheRange(0, 0), _CacheStat()
    function = getattr(libc, "cachestat", None)
    if function is not None:
        function.argtypes = [ctypes.c_uint, ctypes.POINTER(_CacheRange), ctypes.POINTER(_CacheStat), ctypes.c_uint]
        function.restype = ctypes.c_int
        code = function(fd, ctypes.byref(area), ctypes.byref(result), 0)
    else:
        if platform.machine() != "x86_64":
            raise ValueError("cachestat syscall ABI not verified on this architecture")
        # Linux v6.6 arch/x86/entry/syscalls/syscall_64.tbl:451.
        libc.syscall.restype = ctypes.c_long
        code = libc.syscall(
            ctypes.c_long(451), ctypes.c_uint(fd), ctypes.byref(area), ctypes.byref(result), ctypes.c_uint(0)
        )
    if code == -1:
        error = ctypes.get_errno()
        if error == errno.ENOSYS:
            return None, "ENOSYS"
        raise OSError(error, "cachestat failed")
    return result.nr_cache, "available"


def _probe_residency(fd: int, size: int) -> dict[str, Any]:
    try:
        if size <= 0 or platform.system() != "Linux" or ctypes.sizeof(ctypes.c_void_p) != 8:
            return _invalid("unsupported residency input or ABI")
        libc = ctypes.CDLL(None, use_errno=True)
        libc.mmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_long]
        libc.mmap.restype = ctypes.c_void_p
        libc.mincore.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_ubyte)]
        libc.mincore.restype = ctypes.c_int
        libc.munmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
        libc.munmap.restype = ctypes.c_int
        address = libc.mmap(None, size, mmap.PROT_READ, mmap.MAP_SHARED, fd, 0)
        if address is None or address == ctypes.c_void_p(-1).value:
            raise OSError(ctypes.get_errno(), "mmap failed")
        try:
            pages = (size + os.sysconf("SC_PAGE_SIZE") - 1) // os.sysconf("SC_PAGE_SIZE")
            vector = (ctypes.c_ubyte * pages)()
            if libc.mincore(address, size, vector) == -1:
                raise OSError(ctypes.get_errno(), "mincore failed")
            resident = sum(value & 1 for value in vector)
            cached, availability = _cache_pages(libc, fd)
        finally:
            if libc.munmap(address, size) == -1:
                raise OSError(ctypes.get_errno(), "munmap failed")
        if cached is not None and cached != resident:
            return _invalid("residency probes disagree")
        return {
            "status": "valid",
            "resident_pages": resident,
            "cachestat_pages": cached,
            "cachestat_status": availability,
        }
    except (OSError, ValueError, AttributeError) as error:
        return _invalid("residency query failed", error)


def _evict_fd(fd: int, size: int) -> dict[str, Any]:
    attempts = []
    for _ in range(2):
        os.fsync(fd)
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        result = _probe_residency(fd, size)
        attempts.append(result)
        if result["status"] != "valid":
            return {**result, "attempts": attempts}
        if result["resident_pages"] == 0:
            return {**result, "attempts": attempts}
    return {**_invalid("pages remain resident after one retry"), "attempts": attempts}


def _inspect_file(root: Path, path: Path, *, evict: bool) -> dict[str, Any]:
    try:
        with _owned_file(root, path) as (fd, size):
            device = block_device(root)
            if device["status"] != "valid":
                return device
            result = _evict_fd(fd, size) if evict else _probe_residency(fd, size)
            return {**result, "bytes": size, "file": str(path.resolve().relative_to(root.resolve()))}
    except (OSError, ValueError, AttributeError) as error:
        return _invalid("run-owned file check failed", error)


def file_residency(root: Path, path: Path) -> dict[str, Any]:
    return _inspect_file(root, path, evict=False)


def evict_file(root: Path, path: Path) -> dict[str, Any]:
    return _inspect_file(root, path, evict=True)


def parse_process_io(text: str) -> dict[str, Any]:
    values = [line.partition(":")[2].strip() for line in text.splitlines() if line.partition(":")[0] == "read_bytes"]
    if len(values) != 1 or not values[0].isdecimal():
        return _invalid("missing or malformed process read_bytes")
    return {"status": "valid", "read_bytes": int(values[0])}


def parse_diskstats(text: str, device: str) -> dict[str, Any]:
    rows = [line.split() for line in text.splitlines() if ":".join(line.split()[:2]) == device]
    if len(rows) != 1 or len(rows[0]) < 6 or not rows[0][5].isdecimal():
        return _invalid("missing or malformed device read sectors")
    return {"status": "valid", "device": device, "device_read_bytes": int(rows[0][5]) * 512}


def parse_mountinfo(text: str, root: Path, device: str) -> dict[str, Any]:
    candidates = []
    for line in text.splitlines():
        left, separator, right = line.partition(" - ")
        fields, filesystem = left.split(), right.split()
        if not separator or len(fields) < 6 or len(filesystem) < 2 or fields[2] != device:
            continue
        mount = Path(re.sub(r"\\([0-7]{3})", lambda match: chr(int(match[1], 8)), fields[4]))
        if root.is_relative_to(mount):
            candidates.append((len(mount.parts), filesystem[0]))
    if not candidates:
        return _invalid("no matching filesystem device")
    filesystem = max(candidates)[1]
    if filesystem not in ("ext4", "xfs", "btrfs"):
        return _invalid("unsupported non-block filesystem")
    return {"status": "valid", "device": device, "filesystem": filesystem}


def block_device(root: Path) -> dict[str, Any]:
    try:
        root = root.resolve(strict=True)
        value = root.stat().st_dev
        device = f"{os.major(value)}:{os.minor(value)}"
        mount = parse_mountinfo(Path("/proc/self/mountinfo").read_text(), root, device)
        if mount["status"] != "valid":
            return mount
        return {**mount, **parse_diskstats(Path("/proc/diskstats").read_text(), device)}
    except (OSError, ValueError) as error:
        return _invalid("device query failed", error)


def read_counters(root: Path) -> dict[str, Any]:
    try:
        device = block_device(root)
        if device["status"] != "valid":
            return device
        return {**device, **parse_process_io(Path("/proc/self/io").read_text())}
    except (OSError, ValueError) as error:
        return _invalid("process counter query failed", error)


def classify_cold(
    files: Sequence[dict[str, Any]], before: dict[str, Any], after: dict[str, Any], expected: int
) -> dict[str, Any]:
    if not files or expected < 0 or before.get("status") != "valid" or after.get("status") != "valid":
        return _invalid("missing cold observation")
    if any(
        row.get("status") != "valid" or row.get("resident_pages") != 0 or row.get("cachestat_pages") not in (None, 0)
        for row in files
    ):
        return _invalid("file is not verifiably guest-cold")
    if before.get("device") != after.get("device"):
        return _invalid("counter device changed")
    process = after["read_bytes"] - before["read_bytes"]
    device = after["device_read_bytes"] - before["device_read_bytes"]
    result = {
        "mode": "guest-cold",
        "expected_cold_bytes": expected,
        "process_read_bytes": process,
        "device_read_bytes": device,
        "files": list(files),
        "label": "WSL2 guest-cold; Windows host/VHDX cache uncontrolled",
    }
    if process < 0 or device < process or process * 10 < expected * 9:
        return {**result, **_invalid("insufficient independent block reads")}
    return {**result, "status": "valid"}


def check_space(
    root: Path, required: int, *, host_root: Path | None, confirmed: bool, virtual_capacity: int, reserve: int = 1024**3
) -> dict[str, Any]:
    if confirmed is not True or host_root is None:
        return {"status": "blocked", "reason": "human-confirmed VHDX drive is missing"}
    try:
        guest = os.statvfs(root)
        host = os.statvfs(host_root)
        used = (guest.f_blocks - guest.f_bfree) * guest.f_frsize
        if required < 0 or reserve < 0 or virtual_capacity < used:
            return _invalid("invalid space inputs")
        bound = virtual_capacity - used + reserve
        guest_free, host_free = guest.f_bavail * guest.f_frsize, host.f_bavail * host.f_frsize
        return {
            "status": "valid" if guest_free >= required and host_free >= bound else "blocked",
            "guest_free_bytes": guest_free,
            "host_free_bytes": host_free,
            "required_host_bytes": bound,
        }
    except (OSError, ValueError) as error:
        return _invalid("space query failed", error)


def source_manifest(root: Path, paths: Sequence[Path]) -> dict[str, Any]:
    hashes = {}
    try:
        for path in paths:
            if path.suffix != ".py":
                return _invalid("provenance accepts Python source only, never database bytes")
            with _owned_file(root, path) as (fd, size):
                if size > 8 * 1024**2:
                    return _invalid("source file exceeds provenance bound")
                digest = hashlib.sha256()
                while data := os.read(fd, 65536):
                    digest.update(data)
            hashes[str(path.resolve().relative_to(root.resolve()))] = digest.hexdigest()
        return {"status": "valid", "sources": hashes} if hashes else _invalid("empty source manifest")
    except (OSError, ValueError) as error:
        return _invalid("source hash failed", error)


def verify_sources(root: Path, before: dict[str, Any]) -> dict[str, Any]:
    if before.get("status") != "valid" or not before.get("sources"):
        return _invalid("missing source manifest")
    after = source_manifest(root, [root / name for name in before["sources"]])
    return after if after == before else {**_invalid("source provenance changed"), "end_manifest": after}


def write_evidence(
    root: Path, name: str, data: dict[str, Any], *, temp_roots: Sequence[Path] | None = None, limit: int = 1024**2
) -> dict[str, Any]:
    try:
        resolved = root.resolve(strict=True)
        denied = (
            temp_roots
            if temp_roots is not None
            else (Path(tempfile.gettempdir()), Path("/tmp"), Path("/var/tmp"), Path("/dev/shm"), Path("/usr/tmp"))
        )
        if (
            resolved != root.absolute()
            or not resolved.is_dir()
            or any(resolved.is_relative_to(path.resolve()) for path in denied)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\.json", name)
        ):
            return _invalid("evidence requires an explicit existing non-temp directory and leaf JSON name")
        payload = json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")
        if len(payload) > limit:
            return _invalid("evidence exceeds size cap")
        directory = os.open(resolved, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.fsync(directory)
        finally:
            os.close(directory)
        return {"status": "valid", "file": name, "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}
    except (OSError, ValueError, TypeError) as error:
        return _invalid("evidence publication failed; existing files are never overwritten", error)


def virtual_capacity(root: Path) -> dict[str, Any]:
    try:
        device = root.resolve(strict=True).stat().st_dev
        sysfs = Path(f"/sys/dev/block/{os.major(device)}:{os.minor(device)}").resolve(strict=True)
        if (sysfs / "partition").exists():
            sysfs = sysfs.parent
        if "virtual" in sysfs.parts:
            return {"status": "blocked", "reason": "virtual block mapping cannot bound VHDX growth"}
        sectors = (sysfs / "size").read_text().strip()
        if not sectors.isdecimal() or int(sectors) == 0:
            return _invalid("invalid backing device size")
        return {"status": "valid", "virtual_capacity_bytes": int(sectors) * 512}
    except (OSError, ValueError) as error:
        return _invalid("backing device geometry unavailable", error)


@contextmanager
def observe_operation(root: Path, source: Path, expected: int, *, enabled: bool) -> Iterator[dict[str, Any]]:
    if not enabled:
        yield {}
        return
    files = [evict_file(root, source)]
    if files[0]["status"] != "valid":
        yield files[0]
        return
    try:
        wal = Path(str(source.resolve(strict=True)) + "-wal")
        if wal.is_symlink() or (wal.exists() and wal.stat().st_size):
            files.append(evict_file(root, wal))
    except OSError as error:
        files.append(_invalid("WAL observation failed", error))
    before = read_counters(root)
    prepared = classify_cold(files, before, before, 0)
    if prepared["status"] != "valid":
        yield prepared
        return
    result = {"status": "prepared"}
    try:
        yield result
    finally:
        finished = classify_cold(files, before, read_counters(root), expected)
        result.clear()
        result.update(finished)
