"""C8 additive bounded direct-parent recovery artifact inventory.

This module only observes configured parent directories. It never opens artifact
contents, follows links, writes filesystem state, or claims source eligibility or
startup readiness. For an otherwise complete scan it also compares configured
runtime root properties against lexical scan roots as metadata only; divergence or
resolution failure makes the inventory incomplete without following resolved
targets.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from src.config import _CONFIG_DIR, AppConfig
from src.services import system_backup_storage as storage
from src.services.system_backup_errors import SystemBackupError
from src.services.system_recovery_generation import (
    _MARKER_TEMP_RE,
    MARKER_NAME,
    MARKER_TEMP_PREFIX,
    _absolute_path,
    _artifact_name_pattern,
    _paths_overlap,
)
from src.services.system_recovery_types import (
    PARENT_SCAN_LIMIT,
    RecoveryArtifactEntry,
    RecoveryArtifactInventory,
    RecoveryArtifactScope,
    canonical_bytes,
)

_CAPABILITIES = {
    "O_DIRECTORY": bool(getattr(os, "O_DIRECTORY", 0)),
    "O_NOFOLLOW": bool(getattr(os, "O_NOFOLLOW", 0)),
    "scandir_fd": os.scandir in getattr(os, "supports_fd", ()),
    "stat_dir_fd": os.stat in getattr(os, "supports_dir_fd", ()),
    "stat_nofollow": os.stat in getattr(os, "supports_follow_symlinks", ()),
}
_RESERVED_SUBSTRING = ".crf-recovery-"
_TOKEN_LENGTH = 32


@dataclass(frozen=True)
class _BaseRule:
    base: str
    role: str
    allow_companions: bool


@dataclass(frozen=True)
class _Group:
    directory: Path
    roles: tuple[str, ...]
    bases: tuple[_BaseRule, ...]
    is_db_parent: bool


@dataclass(frozen=True)
class _LexicalPaths:
    db_path: str
    upload_path: str
    design_history_path: str
    system_backup_root: str


@dataclass(frozen=True)
class _Recognized:
    role: str
    kind: str | None
    token: str
    companion: str | None
    newline_alias: bool


@dataclass(frozen=True)
class _Observation:
    roles: tuple[str, ...]
    status: str
    device: int | None
    inode: int | None
    entries: tuple[RecoveryArtifactEntry, ...] = ()
    unknown: int = 0


def _config_relative(raw: str) -> Path:
    candidate = Path(raw)
    if not candidate.is_absolute():
        candidate = _CONFIG_DIR / candidate
    return _absolute_path(os.fspath(candidate))


def _lexical_paths(config: AppConfig) -> _LexicalPaths:
    db_path = _config_relative(config.database.path)
    upload_path = _config_relative(config.storage.upload_path)
    history_raw = config.storage.design_history_path
    history_path = (
        _config_relative(history_raw) if history_raw else _absolute_path(os.fspath(db_path.parent / "design_history"))
    )
    backup_raw = config.storage.system_backup_path
    backup_path = (
        _config_relative(backup_raw) if backup_raw else _absolute_path(os.fspath(db_path.parent / "system_backups"))
    )
    return _LexicalPaths(
        db_path=str(db_path),
        upload_path=str(upload_path),
        design_history_path=str(history_path),
        system_backup_root=str(backup_path),
    )


def _build_groups(paths: _LexicalPaths) -> tuple[_Group, ...]:
    db_path = _absolute_path(paths.db_path)
    upload_root = _absolute_path(paths.upload_path)
    history_root = _absolute_path(paths.design_history_path)
    specs = (
        (db_path.parent, _BaseRule(db_path.name, "database", True), True, "database"),
        (upload_root, _BaseRule("logos", "logos", False), False, "logos"),
        (upload_root, _BaseRule("organization-logos", "organization_logos", False), False, "organization_logos"),
        (history_root, _BaseRule("objects", "history_objects", False), False, "history_objects"),
    )
    bases: dict[Path, list[_BaseRule]] = {}
    roles: dict[Path, set[str]] = {}
    db_parents: dict[Path, bool] = {}
    for directory, rule, is_db_parent, role in specs:
        bases.setdefault(directory, []).append(rule)
        roles.setdefault(directory, set()).add(role)
        if is_db_parent:
            roles[directory].add("marker_temp")
        db_parents[directory] = db_parents.get(directory, False) or is_db_parent
    groups = [
        _Group(
            directory=directory,
            roles=tuple(sorted(roles[directory])),
            bases=tuple(bases[directory]),
            is_db_parent=db_parents[directory],
        )
        for directory in bases
    ]
    return tuple(sorted(groups, key=lambda group: group.roles))


def _empty_inventory(status: str) -> RecoveryArtifactInventory:
    return RecoveryArtifactInventory(
        status=status,
        scopes=(),
        entries=(),
        unknown_reserved_count=0,
        digest=_inventory_digest(status, (), (), 0),
    )


def _entry_sort_key(entry: RecoveryArtifactEntry) -> tuple[str, str, str, str, bool]:
    return (entry.role, entry.kind or "", entry.token, entry.companion or "", entry.newline_alias)


def _inventory_digest(
    status: str,
    scopes: tuple[RecoveryArtifactScope, ...],
    entries: tuple[RecoveryArtifactEntry, ...],
    unknown_reserved_count: int,
) -> str:
    payload = {
        "version": 1,
        "status": status,
        "scopes": [
            {
                "roles": list(scope.roles),
                "status": scope.status,
                "device": scope.device,
                "inode": scope.inode,
            }
            for scope in scopes
        ],
        "entries": [
            {
                "role": entry.role,
                "kind": entry.kind,
                "token": entry.token,
                "companion": entry.companion,
                "newline_alias": entry.newline_alias,
                "file_type": entry.file_type,
                "nlink": entry.nlink,
                "device": entry.device,
                "inode": entry.inode,
                "service_owned": entry.service_owned,
            }
            for entry in entries
        ],
        "unknown_reserved_count": unknown_reserved_count,
    }
    return hashlib.sha256(canonical_bytes(payload)).hexdigest()


def _parse_artifact(name: str, match: re.Match[str], rule: _BaseRule) -> _Recognized:
    end = match.end()
    prefix_length = len(rule.base) + len(_RESERVED_SUBSTRING)
    rest = name[:end][prefix_length:]
    kind, _separator, tail = rest.partition("-")
    companion = tail[_TOKEN_LENGTH:] or None
    return _Recognized(
        role=rule.role,
        kind=kind,
        token=tail[:_TOKEN_LENGTH],
        companion=companion,
        newline_alias=end != len(name),
    )


def _match_recognized(
    name: str, rules: tuple[tuple[_BaseRule, re.Pattern[str]], ...], is_db_parent: bool
) -> _Recognized | None:
    if is_db_parent:
        temp_match = _MARKER_TEMP_RE.match(name)
        if temp_match is not None:
            end = temp_match.end()
            return _Recognized(
                role="marker_temp",
                kind=None,
                token=name[len(MARKER_TEMP_PREFIX) : end],
                companion=None,
                newline_alias=end != len(name),
            )
    for rule, pattern in rules:
        match = pattern.match(name)
        if match is not None:
            return _parse_artifact(name, match, rule)
    return None


def _file_type(mode: int) -> str:
    if stat.S_ISREG(mode):
        return "regular"
    if stat.S_ISDIR(mode):
        return "directory"
    if stat.S_ISLNK(mode):
        return "symlink"
    return "other"


def _make_entry(recognized: _Recognized, info: os.stat_result) -> RecoveryArtifactEntry:
    return RecoveryArtifactEntry(
        role=recognized.role,
        kind=recognized.kind,
        token=recognized.token,
        companion=recognized.companion,
        newline_alias=recognized.newline_alias,
        file_type=_file_type(info.st_mode),
        nlink=info.st_nlink,
        device=info.st_dev,
        inode=info.st_ino,
        service_owned=info.st_uid == os.geteuid(),
    )


def _verify_parent_identity(directory: Path, fd: int, identity: tuple[int, int]) -> str | None:
    try:
        current = os.lstat(directory)
    except OSError:
        return "error"
    if stat.S_ISLNK(current.st_mode) or not stat.S_ISDIR(current.st_mode):
        return "unsafe"
    if (current.st_dev, current.st_ino) != identity:
        return "unsafe"
    try:
        opened = os.fstat(fd)
    except OSError:
        return "error"
    if (opened.st_dev, opened.st_ino) != identity:
        return "unsafe"
    return None


def _scan_opened(group: _Group, fd: int, initial: os.stat_result) -> _Observation:
    try:
        opened = os.fstat(fd)
    except OSError:
        return _Observation(group.roles, "error", None, None)
    identity = (opened.st_dev, opened.st_ino)
    if identity != (initial.st_dev, initial.st_ino):
        return _Observation(group.roles, "unsafe", identity[0], identity[1])
    rules = tuple(
        (rule, _artifact_name_pattern(rule.base, allow_companions=rule.allow_companions)) for rule in group.bases
    )
    entries: list[RecoveryArtifactEntry] = []
    unknown = 0
    overflow = False
    seen = 0
    try:
        with os.scandir(fd) as iterator:
            for item in iterator:
                seen += 1
                if seen > PARENT_SCAN_LIMIT:
                    overflow = True
                    break
                name = item.name
                if group.is_db_parent and name == MARKER_NAME:
                    continue
                recognized = _match_recognized(name, rules, group.is_db_parent)
                if recognized is None:
                    if _RESERVED_SUBSTRING in name:
                        unknown += 1
                    continue
                try:
                    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                except OSError:
                    return _Observation(group.roles, "error", identity[0], identity[1])
                entries.append(_make_entry(recognized, info))
    except OSError:
        return _Observation(group.roles, "error", identity[0], identity[1])
    check = _verify_parent_identity(group.directory, fd, identity)
    if check is not None:
        return _Observation(group.roles, check, identity[0], identity[1])
    if overflow:
        return _Observation(group.roles, "overflow", identity[0], identity[1])
    return _Observation(group.roles, "complete", identity[0], identity[1], tuple(entries), unknown)


def _scan_group(group: _Group) -> _Observation:
    try:
        initial = os.lstat(group.directory)
    except FileNotFoundError:
        return _Observation(group.roles, "absent", None, None)
    except OSError:
        return _Observation(group.roles, "error", None, None)
    if stat.S_ISLNK(initial.st_mode) or not stat.S_ISDIR(initial.st_mode):
        return _Observation(group.roles, "unsafe", None, None)
    try:
        with storage._walk_trusted(group.directory, create=False) as fd:
            return _scan_opened(group, fd, initial)
    except SystemBackupError:
        return _Observation(group.roles, "unsafe", None, None)
    except OSError:
        return _Observation(group.roles, "error", None, None)


def _mark_aliases(observations: list[_Observation]) -> list[_Observation]:
    counts: dict[tuple[int, int], int] = {}
    for observation in observations:
        if observation.device is None or observation.inode is None:
            continue
        key = (observation.device, observation.inode)
        counts[key] = counts.get(key, 0) + 1
    aliased = {key for key, count in counts.items() if count > 1}
    if not aliased:
        return observations
    result: list[_Observation] = []
    for observation in observations:
        if (
            observation.device is not None
            and observation.inode is not None
            and (observation.device, observation.inode) in aliased
        ):
            result.append(_Observation(observation.roles, "aliased", observation.device, observation.inode))
        else:
            result.append(observation)
    return result


def _runtime_root_mismatch(config: AppConfig, paths: _LexicalPaths) -> str | None:
    """Compare runtime root properties with lexical scan roots without following links."""
    try:
        runtime = (
            os.fspath(config.db_path),
            os.fspath(config.upload_path),
            os.fspath(config.design_history_path),
            os.fspath(config.system_backup_root),
        )
    except (OSError, RuntimeError, ValueError):
        return "error"
    lexical = (paths.db_path, paths.upload_path, paths.design_history_path, paths.system_backup_root)
    return None if runtime == lexical else "unsafe"


def inventory_recovery_artifacts(config: AppConfig) -> RecoveryArtifactInventory:
    paths = _lexical_paths(config)
    if _paths_overlap(cast(AppConfig, paths)):
        return _empty_inventory("path_overlap")
    if not all(_CAPABILITIES.values()):
        return _empty_inventory("unsupported")
    groups = _build_groups(paths)
    observations = _mark_aliases([_scan_group(group) for group in groups])
    if all(observation.status in {"complete", "absent"} for observation in observations):
        reason = _runtime_root_mismatch(config, paths)
        if reason is not None:
            observations = [_Observation(observation.roles, reason, None, None) for observation in observations]
    scopes = tuple(
        RecoveryArtifactScope(observation.roles, observation.status, observation.device, observation.inode)
        for observation in observations
    )
    entries: list[RecoveryArtifactEntry] = []
    unknown = 0
    for observation in observations:
        if observation.status == "complete":
            entries.extend(observation.entries)
            unknown += observation.unknown
    sorted_entries = tuple(sorted(entries, key=_entry_sort_key))
    overall = "complete" if all(scope.status in {"complete", "absent"} for scope in scopes) else "incomplete"
    return RecoveryArtifactInventory(
        status=overall,
        scopes=scopes,
        entries=sorted_entries,
        unknown_reserved_count=unknown,
        digest=_inventory_digest(overall, scopes, sorted_entries, unknown),
    )
