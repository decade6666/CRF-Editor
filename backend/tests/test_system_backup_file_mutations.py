"""C7-B mutation inventory + behavioral gate integration.

Two halves:

1. A closed AST classification of every real mutation sink (unlink/remove/rmtree/
   rename/replace/exclusive-write) under ``backend/src``. A new, unclassified sink
   fails this test instead of being silently accepted, and an empty result is
   rejected — so the inventory cannot pass by accident or by substring matching.

2. Behavioral proof that the two managed-removal choke points
   (``logo_storage_service.delete_file`` and
   ``design_baseline_storage_service.cleanup_published``) actually route through
   ``system_backup_guard.removal_slot``: during an active capture they report the
   existing honest False/cleanup-incomplete result and leave the file in place
   (no deferred delete, no false reclaimed success).
"""

from __future__ import annotations

import ast
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.services import design_baseline_storage_service as history_storage
from src.services import logo_storage_service as logo_storage
from src.services import system_backup_guard as guard

SRC_ROOT = Path(__file__).resolve().parents[1] / "src"

# ---- closed sink classification (module path, enclosing qualname, sink kind) ----
# Buckets:
#   protected_removal  – must run inside removal_slot (managed removal choke points)
#   uncommitted_create – exclusive creation of an own file before it is bound
#   uncommitted_stage  – write into a private stage before atomic publication
#   publication        – atomic rename that makes a staged object live
#   temp               – temp/uncommitted path with no persistent owner
#   stream_sink        – write to a caller-provided stream/devnull (not a path)
#   owner_separate     – private backup-store sink owned by slice A (self-owned)
#   retained_set_removal – private sealed-set unlink under its matching removal lease;
#                          classification does not certify retention/authorization policy.
#
# C8 recovery static categories (static ownership completeness ONLY; not permission,
# security, readiness, or cleanup guarantees):
#   recovery_lock_inode – persistent exclusive lock inode beside DB; lifecycle must
#                         retain the lock for the process lifetime.
#   recovery_control_anchor – own exclusive marker temp/atomic replace/cleanup; not a
#                          managed live payload; exact configured marker placement and
#                          transaction ordering remain unproven.
#   recovery_sidecar – caller-path manifest/sidecar/receipt atomic writes; caller
#                      containment/role remains an obligation, not certified here.
#   recovery_pair_removal – fixed protection/stage/old names recorded in recovery_pair_removal; static ownership only, not a capture or cleanup guarantee.
#   recovery_switch_open – OPEN label only for the durable rename that can move between
#                          artifacts and LIVE managed namespaces; live switch/startup
#                          coordinator/capture exclusion/true drain are NOT proven.
#                          Enablement blocker for A2c/B/C-D integration; NEVER a
#                          certification of publication or protected removal.
CLASSIFICATION: dict[tuple[str, str, str], str] = {
    ("config.py", "save_config", "open(write)"): "temp",
    ("config.py", "update_config", "os.replace"): "temp",
    ("config.py", "update_config", "os.unlink"): "temp",
    ("config.py", "update_config", "tempfile.mkstemp"): "temp",
    ("routers/export.py", "_remove_temp_file", "os.unlink"): "temp",
    ("routers/export.py", "export_word", "tempfile.NamedTemporaryFile"): "temp",
    ("routers/projects.py", "import_auto", ".unlink"): "temp",
    ("routers/projects.py", "import_database_merge", ".unlink"): "temp",
    ("routers/projects.py", "import_project_db", ".unlink"): "temp",
    ("services/database_export_service.py", "_remove_export_files", "os.unlink"): "temp",
    ("services/database_export_service.py", "export_full_database", "tempfile.NamedTemporaryFile"): "temp",
    ("services/design_baseline_service.py", "_publish", "path.open(write)"): "uncommitted_stage",
    ("services/design_baseline_storage_service.py", "_unlink_known_directory", "os.rmdir"): "protected_removal",
    ("services/design_baseline_storage_service.py", "_unlink_known_directory", "os.unlink"): "protected_removal",
    ("services/design_baseline_storage_service.py", "publish_stage", ".rename"): "publication",
    ("services/docx_import_service.py", "cleanup_temp", "os.remove"): "temp",
    ("services/docx_import_service.py", "purge_expired_uploads", ".unlink"): "temp",
    ("services/docx_screenshot_service.py", "_convert_to_images", ".save(write)"): "temp",
    ("services/docx_screenshot_service.py", "_convert_to_pdf_libreoffice", "shutil.rmtree"): "temp",
    ("services/docx_screenshot_service.py", "_convert_to_pdf_libreoffice", "tempfile.mkdtemp"): "temp",
    ("services/docx_screenshot_service.py", "cleanup", "shutil.rmtree"): "temp",
    ("services/docx_screenshot_service.py", "cleanup_old_caches", "shutil.rmtree"): "temp",
    ("services/export_service.py", "_save_document", ".save(write)"): "stream_sink",
    ("services/frozen_render_service.py", "render_pair_in_process", "path.open(write)"): "uncommitted_stage",
    ("services/frozen_render_windows_process.py", "_worker_pipes", "open(write)"): "stream_sink",
    ("services/logo_storage_service.py", "delete_file", ".unlink"): "protected_removal",
    ("services/logo_storage_service.py", "_write_new_exclusive", "os.open(create/write)"): "uncommitted_create",
    # after_rollback removes only this transaction's fresh, uncommitted Logo files.
    ("services/project_clone_service.py", "_cleanup_project_clone_files", ".unlink"): "uncommitted_create",
    ("services/project_clone_service.py", "_copy_logo_file", ".unlink"): "uncommitted_create",
    ("services/project_clone_service.py", "_copy_logo_file", "shutil.copy2"): "uncommitted_create",
    ("services/project_clone_service.py", "_copy_logo_file", "os.open(create/write)"): "uncommitted_create",
    # D's private transport spool only; capacity/authorization findings remain OPEN.
    ("services/system_backup_admin.py", "spool_transport", "os.mkdir"): "temp",
    ("services/system_backup_admin.py", "spool_transport", "os.open(create/write)"): "temp",
    ("services/system_backup_admin.py", "spool_transport", "path.open(write)"): "temp",
    ("services/system_backup_admin.py", "spool_transport", "os.unlink"): "temp",
    ("services/system_backup_admin.py", "stream_spool", "os.unlink"): "temp",
    ("services/system_backup_admin.py", "stream_spool", "os.rmdir"): "temp",
    ("services/system_backup_admin.py", "cleanup_transport", "os.unlink"): "temp",
    ("services/system_backup_admin.py", "cleanup_transport", "os.rmdir"): "temp",
    # Sealed backup sets are not captured live managed files; D owns the set lease.
    ("services/system_backup_retention.py", "_unlink_exact", "os.unlink"): "retained_set_removal",
    ("services/system_backup_retention.py", "_unlink_exact", "os.rmdir"): "retained_set_removal",
    # C's exact task-owned render/staging paths; never captured live managed files.
    ("services/system_backup_pairs.py", "render_project_pair", "tempfile.mkdtemp"): "uncommitted_stage",
    ("services/system_backup_pairs.py", "write_sidecars", "os.open(create/write)"): "uncommitted_stage",
    ("services/system_backup_service.py", "_install_rendered", ".write_bytes"): "uncommitted_stage",
    ("services/system_backup_service.py", "_publish", "os.rename"): "publication",
    ("services/system_backup_service.py", "_write_project_index", "os.open(create/write)"): "uncommitted_stage",
    ("services/system_backup_service.py", "_seal", ".write_bytes"): "uncommitted_stage",
    ("services/system_backup_service.py", "run_full_backup", "shutil.rmtree"): "uncommitted_stage",
    ("services/system_backup_storage.py", "_open_control_inode", "os.open(create/write)"): "owner_separate",
    ("services/system_backup_storage.py", "copy_file_verified", "os.open(create/write)"): "owner_separate",
    ("services/system_backup_storage.py", "ensure_private_file", "os.open(create/write)"): "owner_separate",
    ("services/system_backup_storage.py", "_open_trusted_child", "os.mkdir"): "owner_separate",
    ("services/system_backup_storage.py", "_safe_unlink", "os.unlink"): "owner_separate",
    ("services/system_backup_storage.py", "remove_known_tree", "os.rmdir"): "owner_separate",
    ("services/system_backup_storage.py", "remove_known_tree", "os.unlink"): "owner_separate",
    # C8 recovery static inventory: ownership accounting only, not runtime/readiness or
    # capture/retention exclusion proof; OPEN boundaries noted beside each group.
    ("services/system_recovery_bootstrap.py", "acquire_process_lock", "os.open(create/write)"): "recovery_lock_inode",
    # Own exclusive marker temp in trusted parent, same-directory replace and own cleanup;
    # configured marker placement/path equivalence with switched paths is not established here.
    ("services/system_recovery_generation.py", "_write_marker", "os.open(create/write)"): "recovery_control_anchor",
    ("services/system_recovery_generation.py", "_write_marker", "os.replace"): "recovery_control_anchor",
    ("services/system_recovery_generation.py", "_write_marker", "os.unlink"): "recovery_control_anchor",
    # Exclusive new protection directory; not permission to delete committed protection.
    ("services/system_recovery_protection.py", "_create_dir_exclusive", "os.mkdir"): "uncommitted_create",
    # Only per-call created list, path-based failure cleanup; no guarantee cleanup completes.
    ("services/system_recovery_protection.py", "_cleanup_created", ".unlink"): "uncommitted_create",
    ("services/system_recovery_protection.py", "_cleanup_created", "shutil.rmtree"): "uncommitted_create",
    # Fresh private recovery scratch; retention/admin traversal exclusion remains OPEN.
    ("services/system_recovery_protection.py", "capture_protection", "tempfile.mkdtemp"): "temp",
    ("services/system_recovery_protection.py", "capture_protection", "shutil.rmtree"): "temp",
    # New exclusive stage siblings; abandoned-stage lifecycle/retention recognition is OPEN.
    ("services/system_recovery_service.py", "stage_target", "os.mkdir"): "uncommitted_stage",
    # Caller destination exclusive create/own unlink; caller/sibling stage/protection
    # capture-retention-enumeration exclusion is unproven (preview scratch stays private).
    ("services/system_recovery_storage.py", "copy_file_verified", "os.open(create/write)"): "uncommitted_create",
    ("services/system_recovery_storage.py", "copy_file_verified", "os.unlink"): "uncommitted_create",
    # HARD OPEN: rename can move LIVE managed namespaces; capture exclusion/startup
    # coordinator/true drain NOT proven. Enablement blocker, never publication/removal.
    ("services/system_recovery_storage.py", "rename_durable", "os.rename"): "recovery_switch_open",
    # Caller-path manifest/sidecar/receipt sidecars (service receipt write lives in
    # _mark_receipt_authoritative); caller containment/role remains an unproven obligation.
    ("services/system_recovery_storage.py", "write_immutable_file", "os.open(create/write)"): "recovery_sidecar",
    ("services/system_recovery_storage.py", "write_immutable_file", "os.unlink"): "recovery_sidecar",
    ("services/system_recovery_storage.py", "write_atomic_file", "os.open(create/write)"): "recovery_sidecar",
    ("services/system_recovery_storage.py", "write_atomic_file", "os.replace"): "recovery_sidecar",
    ("services/system_recovery_storage.py", "write_atomic_file", "os.unlink"): "recovery_sidecar",
    # Fixed protection/stage/old names of a pair recorded in recovery_pair_removal; does not use removal_slot; static ownership only, not a capture or cleanup guarantee.
    ("services/system_recovery_retention.py", "_remove_row", "os.unlink"): "recovery_pair_removal",
    ("services/system_recovery_retention.py", "_remove_row", "shutil.rmtree"): "recovery_pair_removal",
    # Fresh private recovery scratch; arbitrary-root exclusion/cleanup completion unproven.
    ("services/system_recovery_verify.py", "preview_recovery_source", "tempfile.mkdtemp"): "temp",
    ("services/system_recovery_verify.py", "preview_recovery_source", "shutil.rmtree"): "temp",
    ("services/toc_pagination.py", "compute_heading_pages", "tempfile.TemporaryDirectory"): "temp",
    ("services/upload_streaming.py", "_remove_partial", ".unlink"): "temp",
    ("services/upload_streaming.py", "stream_upload_to_file", "os.open(create/write)"): "temp",
}

_PATH_METHODS = {"unlink", "rmdir", "rename", "write_bytes", "write_text", "touch"}
_MODULE_FUNCS = {
    ("os", "unlink"),
    ("os", "remove"),
    ("os", "rmdir"),
    ("os", "rename"),
    ("os", "replace"),
    ("shutil", "rmtree"),
    ("shutil", "move"),
    ("shutil", "copy"),
    ("shutil", "copy2"),
    ("shutil", "copyfile"),
    ("shutil", "copyfileobj"),
    ("shutil", "unpack_archive"),
    ("tempfile", "mkstemp"),
    ("tempfile", "mkdtemp"),
    ("tempfile", "NamedTemporaryFile"),
    ("tempfile", "TemporaryDirectory"),
    ("os", "makedirs"),
    ("os", "mkdir"),
}
_WRITE_ATTRS = {"save", "extractall"}


def _classify_call(node: ast.Call, local_vars: dict[str, ast.AST] | None = None) -> str | None:
    func = node.func
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        if (func.value.id, func.attr) in _MODULE_FUNCS:
            return f"{func.value.id}.{func.attr}"
    if isinstance(func, ast.Attribute) and func.attr in _PATH_METHODS:
        return "." + func.attr
    if isinstance(func, ast.Attribute) and func.attr in _WRITE_ATTRS:
        return "." + func.attr + "(write)"
    if isinstance(func, ast.Attribute) and func.attr == "open":
        mode = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == "mode"), None)
        if isinstance(mode, ast.Constant) and isinstance(mode.value, str) and any(c in mode.value for c in "wax+"):
            return "path.open(write)"
    if isinstance(func, ast.Name) and func.id == "open":
        mode = node.args[1] if len(node.args) > 1 else next((k.value for k in node.keywords if k.arg == "mode"), None)
        if isinstance(mode, ast.Constant) and isinstance(mode.value, str) and any(c in mode.value for c in "wax+"):
            return "open(write)"
    if (
        isinstance(func, ast.Attribute)
        and isinstance(func.value, ast.Name)
        and func.value.id == "os"
        and func.attr == "open"
    ):
        flag = node.args[1] if len(node.args) > 1 else next((k.value for k in node.keywords if k.arg == "flags"), None)
        names: list[str] = []
        seen: set[str] = set()

        def _walk(expr: ast.AST) -> None:
            if isinstance(expr, ast.Attribute):
                names.append(expr.attr)
            elif isinstance(expr, ast.Name) and local_vars and expr.id in local_vars and expr.id not in seen:
                seen.add(expr.id)
                _walk(local_vars[expr.id])
            elif isinstance(expr, ast.BinOp):
                _walk(expr.left)
                _walk(expr.right)
            elif isinstance(expr, ast.Call):
                for arg in expr.args:
                    _walk(arg)

        if flag is not None:
            _walk(flag)
        if any(x in ("O_CREAT", "O_WRONLY", "O_RDWR", "O_TRUNC", "O_EXCL", "O_APPEND") for x in names):
            return "os.open(create/write)"
    return None


def _discover_sinks(tree: ast.AST, module: str) -> set[tuple[str, str, str]]:
    found: set[tuple[str, str, str]] = set()
    stack: list[str] = []
    local_stack: list[dict[str, ast.AST]] = [{}]

    def _collect_locals(fn: ast.AST) -> dict[str, ast.AST]:
        locals_: dict[str, ast.AST] = {}
        for child in ast.walk(fn):
            if isinstance(child, ast.Assign):
                for target in child.targets:
                    if isinstance(target, ast.Name):
                        locals_[target.id] = child.value
        return locals_

    class _Visitor(ast.NodeVisitor):
        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            stack.append(node.name)
            local_stack.append(_collect_locals(node))
            self.generic_visit(node)
            local_stack.pop()
            stack.pop()

        visit_AsyncFunctionDef = visit_FunctionDef  # type: ignore[assignment]

        def visit_Call(self, node: ast.Call) -> None:
            kind = _classify_call(node, local_stack[-1])
            if kind is not None:
                found.add((module, ".".join(stack) or "<module>", kind))
            self.generic_visit(node)

    _Visitor().visit(tree)
    return found


def _scan_source() -> set[tuple[str, str, str]]:
    found: set[tuple[str, str, str]] = set()
    for path in sorted(SRC_ROOT.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        found |= _discover_sinks(tree, str(path.relative_to(SRC_ROOT)))
    return found


@pytest.mark.unit
def test_should_classify_every_mutation_sink_with_no_unclassified_or_missing_entry() -> None:
    discovered = _scan_source()
    assert discovered, "inventory must not be empty"
    unclassified = discovered - set(CLASSIFICATION)
    assert not unclassified, f"unclassified mutation sinks require review: {sorted(unclassified)}"
    stale = set(CLASSIFICATION) - discovered
    assert not stale, f"classification lists sinks that no longer exist: {sorted(stale)}"


@pytest.mark.unit
def test_should_flag_a_new_injected_sink_as_unclassified() -> None:
    # A brand-new sink in a synthetic module must surface as an unclassified key,
    # proving detection is structural (not an empty/substring-only pass).
    injected = ast.parse(
        "from pathlib import Path\n\n"
        "def new_writer(p):\n"
        "    Path(p).write_bytes(b'x')\n"
        "    import shutil\n"
        "    shutil.rmtree(p)\n"
    )
    discovered = _discover_sinks(injected, "synthetic_new_module.py")
    assert ("synthetic_new_module.py", "new_writer", ".write_bytes") in discovered
    assert ("synthetic_new_module.py", "new_writer", "shutil.rmtree") in discovered
    assert discovered - set(CLASSIFICATION)


@pytest.mark.unit
def test_should_resolve_local_flag_variable_for_exclusive_create_sink() -> None:
    # An exclusive create whose flags live in a local variable must not evade the
    # inventory by hiding the O_CREAT/O_EXCL names behind a name.
    tree = ast.parse(
        "import os\n\n"
        "def exclusive(p):\n"
        "    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL\n"
        "    fd = os.open(p, flags, 0o644)\n"
        "    return fd\n"
    )
    discovered = _discover_sinks(tree, "synthetic_create.py")
    assert ("synthetic_create.py", "exclusive", "os.open(create/write)") in discovered


@pytest.mark.unit
def test_should_not_treat_read_only_and_string_replace_as_sinks() -> None:
    # Guards against false positives: `.replace()` on strings, `Path.open('rb')`,
    # and plain `read_bytes()` are not mutation sinks.
    tree = ast.parse(
        "from pathlib import Path\n\n"
        "def read_only(p):\n"
        "    label = p.replace('a', 'b')\n"
        "    Path(p).open('rb').read()\n"
        "    return Path(p).read_bytes()\n"
    )
    assert _discover_sinks(tree, "synthetic_readonly.py") == set()


# ---- behavioral: choke points obey the capture gate ----


@pytest.fixture
def logo_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(logo_storage, "get_config", lambda: SimpleNamespace(upload_path=str(tmp_path)))
    return tmp_path


@pytest.mark.unit
def test_should_report_cleanup_incomplete_and_keep_file_when_capture_active(logo_dir) -> None:
    rel = logo_storage.prepare_new_file("logos", b"\x89PNG\r\n\x1a\n", "png")
    entered = threading.Event()
    release = threading.Event()

    def capturer() -> None:
        with guard.capture_protection(timeout=2.0):
            entered.set()
            release.wait(10.0)

    t = threading.Thread(target=capturer)
    t.start()
    assert entered.wait(2.0)
    # Managed removal is refused (honest False), and the file is NOT deleted.
    assert logo_storage.delete_file("logos", rel) is False
    assert (logo_dir / "logos" / rel).read_bytes() == b"\x89PNG\r\n\x1a\n"
    release.set()
    t.join(2.0)
    # After the capture releases, removal proceeds normally — no deferred delete.
    assert logo_storage.delete_file("logos", rel) is True
    assert not (logo_dir / "logos" / rel).exists()


@pytest.fixture
def history_root(tmp_path):
    from src.config import AppConfig, DatabaseConfig, StorageConfig

    config = AppConfig(
        database=DatabaseConfig(path=str(tmp_path / "data.db")),
        storage=StorageConfig(upload_path=str(tmp_path / "uploads")),
    )
    return history_storage.history_root(config)


@pytest.mark.unit
def test_should_report_cleanup_incomplete_and_keep_object_when_capture_active(history_root) -> None:
    root = history_root
    key = "a" * 32
    obj = root / "objects" / key
    obj.mkdir(parents=True)
    (obj / "ecrf.docx").write_bytes(b"original")

    entered = threading.Event()
    release = threading.Event()

    def capturer() -> None:
        with guard.capture_protection(timeout=2.0):
            entered.set()
            release.wait(10.0)

    t = threading.Thread(target=capturer)
    t.start()
    assert entered.wait(2.0)
    assert history_storage.cleanup_published(root, key) is False
    assert (obj / "ecrf.docx").read_bytes() == b"original"
    release.set()
    t.join(2.0)
    assert history_storage.cleanup_published(root, key) is True
    assert not obj.exists()
