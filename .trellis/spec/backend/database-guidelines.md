# Database Guidelines

> Database patterns and conventions for this project.

---

## Overview

- **Database**: SQLite with WAL mode for concurrent access
- **ORM**: SQLAlchemy 2.x with declarative models
- **Migrations**: Lightweight in-code migrations in `database.py`
- **Session Management**: Dependency injection with FastAPI

---

## SQLite Configuration

```python
# src/database.py
PRAGMA foreign_keys = ON        # Enforce FK constraints
PRAGMA journal_mode = WAL       # Write-Ahead Logging for concurrency
PRAGMA busy_timeout = 5000      # 5 second timeout for locks
PRAGMA synchronous = NORMAL     # Balance safety and performance
```

---

## Session Patterns

### Background Jobs Must Not Reuse Request-Scoped Dependencies

Background jobs (for example the recycle-bin cleanup loop) must create their own SQLAlchemy session from `Session(get_engine())` inside the worker thread / task. Do **not** call FastAPI request-scoped dependencies such as `get_session()` / `get_read_session()` from a background task.

Why:

- request-scoped dependencies are designed for HTTP lifecycle management, not long-lived loops
- `TestClient(app)` executes `lifespan`, so an accidentally started background job can reach the real configured database during tests
- background tasks should control their own transaction boundaries explicitly (for example one recycled project per transaction during hard-delete cleanup)

Rules:

1. Background loops create their own session inside the execution function.
2. Blocking SQLite I/O should run via `asyncio.to_thread(...)` (or equivalent) so the event loop stays responsive.
3. Tests must provide an env/flag guard to disable background jobs before importing `main`.

### `deleted_at` Time Semantics

`project.deleted_at` is written with `datetime.now()` (naive local wall-clock time). Cleanup cutoffs that compare against `deleted_at` must use the same naive-local convention.

Do **not** compare `deleted_at` to `datetime.now(timezone.utc)` or any aware datetime; SQLite `DateTime` storage in this project discards tzinfo, and mixing aware/naive values will shift the effective cutoff by the local UTC offset.

### Scenario: Hard Delete Ordering — Commit Before Unlinking the Logo

#### 1. Scope / Trigger

- Trigger: any code path that permanently deletes a recycled project — the recycle-bin cleanup loop (`recycle_bin_cleanup_service.run_recycle_bin_cleanup`, one recycled project per transaction) and the admin route `routers/admin.py::hard_delete_project`.
- Why ordered: the DB row is the source of truth. Unlinking the Logo file before the commit can return the project to the recycle bin pointing at a file that no longer exists.

#### 2. Signatures

```python
# backend/src/services/project_purge_service.py
def purge_project(session: Session, project: Project) -> Optional[str]: ...
#   delete + flush only; touches no files; returns the Logo relative file name (None when unset)

def reserve_project_history_purge(session, project_id, config): ...
#   context manager -> HistoryPurgeFiles; hold across DB deletion/commit/file cleanup
#   authoritative history schema/storage/lease contract: cross-stack-contracts.md §18

# backend/src/services/logo_storage_service.py  (the single Logo file policy, shared with org presets)
def delete_file(namespace: str, rel_name: str) -> bool: ...
#   safe_resolve (rejects absolute / traversal / nested / backslash names) + unlink;
#   missing or unresolvable name → False; any failure → logger.warning; never raises

# backend/src/database.py
def get_session():        # 预开事务；请求内 commit 后继续用会抛 InvalidRequestError
def get_plain_session():  # 裸 Session，供需要显式提交的服务使用
```

#### 3. Contracts

- Per-project order is fixed: re-check `deleted_at IS NOT NULL` → enter `reserve_project_history_purge(session, project.id, config)` → `logo_rel = purge_project(session, project)` → `session.commit()` → `history_files.cleanup_after_commit()` → `if logo_rel: delete_file(PROJECT_NAMESPACE, logo_rel)`. Keep the reservation through the cleanup; active history readers/captures block final purge. Formal-history file boundaries and product/full-set distinctions are owned by [cross-stack contract §18](../guides/cross-stack-contracts.md#18-administrator-formal-archives-and-frozen-rendering).
- `purge_project()` must not unlink: it returns the relative name so the caller can compensate after the commit. File removal goes through `logo_storage_service.delete_file` — the one Logo deletion policy shared with `project_profile_service` / `organization_preset_service` (path validation, `PROJECT_NAMESPACE`, warning-only failures). Do not introduce a second bespoke Logo-unlink helper.
- Failure scope: a failed DB delete / `commit()` rolls back — the project stays in the recycle bin and the Logo file is still in place, because it is deleted strictly after the commit. An error after a successful commit cannot roll that commit back; the worst residual state there is an orphan file, which is acceptable.
- `routers/admin.py::hard_delete_project` depends on `get_plain_session`, not `get_session`, because it must commit explicitly before unlinking (the same shape as the other composite-write services). A `get_session` request opens an outer `session.begin()`, and calling `commit()` inside it makes any later session use raise `InvalidRequestError` (see the `get_plain_session` docstring in `database.py`). The 404 (project missing) / 400 (not in the recycle bin) guards run before any write.
- The loop keeps one project per transaction, which bounds WAL write-lock windows and prevents a half-deleted graph if the process dies mid-loop.

#### 4. Validation & Error Matrix

| Condition | Expected behavior |
| --- | --- |
| DB delete / `commit()` fails | `rollback()`; the project stays in the recycle bin and the Logo file is untouched |
| Logo file missing, or its stored name is malformed (e.g. NUL) / unsafe (traversal) | Commit stands, request/loop succeeds; `delete_file` skips or warns and never raises (a NUL name is treated as "file missing" — `Path.exists()` swallows the `ValueError`) |
| `company_logo_path` is NULL | `purge_project` returns `None`; no deletion call |
| Project restored between plan and purge | Loop re-checks `deleted_at`, skips it; nothing deleted, nothing unlinked |
| Admin route on a missing / non-recycled project | 404 / 400 before any write |
| Success | Project graph gone, Logo file gone, `purged_count` incremented |

#### 5. Good / Base / Bad Cases

- **Good**: the cleanup purges a recycled project, commits, then deletes its Logo via `delete_file`; an `after_commit` probe observes the file still present at the delete commit and gone afterwards.
- **Base**: a project without a Logo (`company_logo_path` NULL) purges with `None` flowing through — no `delete_file` call.
- **Bad**: unlinking before `session.commit()`; a failed commit then loses the Logo of a project that is still in the recycle bin.

#### 6. Tests Required

- `backend/tests/test_recycle_bin_cleanup.py::test_run_cleanup_purges_graph_and_logo` — the shared `helpers.commit_probe` records `logo_path.exists()` per commit; the first commit that observes the project row gone must still see the file, and it must be absent afterwards.
- `backend/tests/test_recycle_bin_cleanup.py::test_run_cleanup_keeps_logo_when_commit_fails` — monkeypatched failing `commit()`; `purged_count == 0` and the Logo survives.
- `backend/tests/test_recycle_bin_cleanup.py::test_run_cleanup_skips_project_restored_between_plan_and_purge` — the `deleted_at` re-check.
- `backend/tests/test_admin_project_ops.py::test_hard_delete_removes_project_logo_file` — the same probe on the admin route. Assert on the first commit that observes the project row gone: the auth dependency's own `get_session` commits at request teardown, after the unlink.
- `backend/tests/test_admin_project_ops.py::test_hard_delete_tolerates_malformed_logo_path` — a tampered NUL `company_logo_path` deletes cleanly (204, row gone); the unresolvable name is treated as a missing file, never a request failure.
- `backend/tests/test_admin_project_ops.py::test_hard_delete_only_accepts_recycled_projects_and_physically_removes_that_graph` — guards + graph deletion.

#### 7. Wrong vs Correct

**Wrong**

```python
# Delete the file before the commit: a failed commit returns the project to the
# recycle bin with its Logo already gone — and a bespoke unlink bypasses the
# shared safe_resolve / warning policy
path = Path(get_config().upload_path) / "logos" / project.company_logo_path
path.unlink(missing_ok=True)
session.commit()
```

**Correct**

```python
with reserve_project_history_purge(session, project.id, config) as history_files:
    logo_rel = purge_project(session, project)  # delete + flush, returns the rel name
    session.commit()                            # DB row is now the source of truth
    history_files.cleanup_after_commit()        # explicit local originals only
    if logo_rel:
        delete_file(PROJECT_NAMESPACE, logo_rel)  # existing safe Logo policy
```

### Write Operations (with transaction)

```python
from src.database import get_session

@router.post("/items")
def create_item(data: ItemCreate, session: Session = Depends(get_session)):
    item = Item(**data.model_dump())
    session.add(item)
    session.commit()
    session.refresh(item)
    return item
```

### Read-Only Operations

```python
from src.database import get_read_session

@router.get("/items")
def list_items(session: Session = Depends(get_read_session)):
    return session.scalars(select(Item)).all()
```

**Why two session types?**
- `get_session` - Opens transaction, for writes
- `get_read_session` - No transaction overhead, for reads

### External SQLite Files Must Not Be Mutated During Read Flows

For template-library reads, treat the external `.db` as immutable input. Resolve and validate the path first, require the file to already exist, then open it read-only.

```python
# backend/src/services/import_service.py
@staticmethod
def _resolve_existing_template_path(template_path: str) -> str:
    db_path = ImportService._validate_runtime_template_path(template_path)
    if not Path(db_path).exists():
        raise FileNotFoundError(f"模板文件不存在: {template_path}")
    return db_path
```

```python
engine = create_engine(
    "sqlite+pysqlite://",
    creator=lambda: sqlite3.connect(db_path, check_same_thread=False),
)

@event.listens_for(engine, "connect")
def _set_readonly(dbapi_conn, connection_record):
    dbapi_conn.execute("PRAGMA query_only = ON")
```

**Rules**:
1. Never call `sqlite3.connect()` on an unvalidated path in a read flow — SQLite will create a new empty file if it does not exist.
2. Legacy compatibility for read flows must use read-only schema inspection (`PRAGMA table_info`) or read-only fallback queries, not `ALTER TABLE` against the source file.
3. When an optional legacy column is missing, fall back in memory (for example `paper_orientation="auto"`) and leave the external file unchanged.

---

## Migrations

Migrations are handled in `database.py` using SQLAlchemy's inspector:

```python
def run_migrations(engine):
    inspector = inspect(engine)
    existing_columns = {col["name"] for col in inspector.get_columns("users")}

    with engine.connect() as conn:
        if "new_field" not in existing_columns:
            conn.execute(text("ALTER TABLE users ADD COLUMN new_field TEXT"))
            conn.commit()
```

### Migration Pattern

1. Check if change already applied (idempotent)
2. Use `text()` for raw DDL
3. Commit after each migration
4. Run migrations at app startup in `main.py`

### When to Add Migration

- New column on existing table
- New index for performance
- Data backfill for new required fields

### When NOT to Use Migrations

- New table → Define in model, SQLAlchemy creates on startup
- Dropping columns → Not supported by SQLite; create new table and migrate data

### Scenario: Adding Nullable `FieldDefinition.checkbox_label`

#### 1. Scope / Trigger

- Trigger: adding or changing `FieldDefinition.checkbox_label`, the nullable persisted text for `field_type="复选"`.
- This is a migration/import contract: local databases migrate in place; project DB imports may patch their working copy; template-library reads must remain read-only.

#### 2. Signatures

```python
# backend/src/models/field_definition.py
checkbox_label: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

# backend/src/database.py
_migrate_add_field_definition_checkbox_label(engine) -> None
# Adds: field_definition.checkbox_label VARCHAR(255) NULL

# backend/src/services/import_service.py
_has_template_field_definition_checkbox_label(db_path: str) -> bool
_load_template_field_definitions(..., has_checkbox_label: bool) -> list[FieldDefinition | SimpleNamespace]
```

#### 3. Contracts

- The local startup migration is idempotent: probe `field_definition` first, then add nullable `VARCHAR(255)` only when absent; no backfill is required.
- Project DB import compatibility patches its import working copy before schema validation/ORM loading, so a legacy source missing the column imports with `checkbox_label=None`.
- Template preview/import probes `PRAGMA table_info(field_definition)`. If the column is absent, it selects only legacy columns and supplies `SimpleNamespace.checkbox_label=None` in memory; it MUST NOT run `ALTER TABLE` on the external template.
- Current clone, project import, and template import must explicitly copy `checkbox_label`; for `field_type="复选"`, codelist remapping remains `None`.

#### 4. Validation & Error Matrix

| Condition | Expected behavior |
| --- | --- |
| Local `field_definition` lacks `checkbox_label` | Startup adds nullable `VARCHAR(255)` exactly once. |
| Legacy project DB lacks the column | Compatibility patch makes the importable working copy nullable-compatible; imported value is `None`. |
| Legacy external template lacks the column | Preview/import returns or persists `None`; source schema remains unchanged. |
| Current source contains custom text | Clone/project/template paths preserve the exact text. |
| `复选` source carries stale `codelist_id` | Destination field definition keeps `codelist_id=None`; no codelist is merged solely for it. |

#### 5. Good / Base / Bad Cases

- **Good**: a current template with `checkbox_label="受试者已确认"` previews and imports the same value; a legacy template produces `None` without any source-file write.
- **Base**: `checkbox_label=None` is valid persisted data and the renderer later falls back to the default character `✔`.
- **Bad**: execute `ALTER TABLE` against a template file, or ORM-select a missing column and let legacy preview/import fail with `OperationalError`.

#### 6. Tests Required

- Migration test: legacy local `field_definition` gains one nullable `checkbox_label` column and preserves existing rows.
- Project import test: current and missing-column sources preserve custom text or produce `None`, respectively.
- Template test: `backend/tests/test_import_service.py::test_template_preview_and_import_preserve_checkbox_label` asserts preview/import fidelity and `codelist_id is None`.
- Template legacy test: `test_template_preview_and_import_default_checkbox_label_when_legacy_column_is_missing` asserts `None` fallback and verifies the external source still lacks the column.
- Clone test: `backend/tests/test_project_copy.py::test_copy_project_clones_full_graph` asserts custom text and null codelist are retained.

#### 7. Wrong vs Correct

**Wrong**

```python
# Missing-column template: mutate caller-owned input to satisfy the ORM.
conn.execute("ALTER TABLE field_definition ADD COLUMN checkbox_label VARCHAR(255)")
```

**Correct**

```python
has_checkbox_label = _has_template_field_definition_checkbox_label(db_path)
source_defs = _load_template_field_definitions(
    tmpl, field_definition_ids, has_checkbox_label=has_checkbox_label,
)
# Legacy fallback supplies checkbox_label=None in memory; template stays immutable.
```

### Scenario: OID (`code`) Copy Contract

#### 1. Scope / Trigger

- The OID surface is `form.code`, `field_definition.variable_name`, `codelist.code`, `codelist_option.code`, `unit.code` (plus `visit.code`). `Form` / `CodeList` / `Unit` all carry `UniqueConstraint("project_id", "code")`; `FieldDefinition` carries `UniqueConstraint("project_id", "variable_name")`.
- Copy paths that must preserve OIDs verbatim: project clone (`project_clone_service.py`), project `.db` import / merge (delegates to clone), and **template library import** (`import_service.py`).
- Routers mint a fresh OID only when the caller supplies none: `if not dump.get("code"): dump["code"] = generate_code(PREFIX)` (`routers/forms.py`, `routers/codelists.py`, `routers/units.py`, `routers/visits.py`).

#### 2. Signatures

```python
# backend/src/utils.py
generate_code(prefix: str) -> str
# Returns f"{prefix}_{YYYYMMDDHHmmss}_{6 random A-Z0-9}"

# backend/src/services/import_service.py
_make_unique_code(existing: set[str], base: str) -> str
# base_IMP → base_IMP2 → ... (shares the ladder loop with _make_unique_var via
# services/unique_name.first_free_name; the _IMP suffix + start index stay at this call site)

_resolve_import_code(existing_codes: set[str], source_code: Optional[str], prefix: str) -> str
# Non-empty source → strip and copy verbatim; empty/whitespace → mint; collision → _IMP ladder.
```

#### 3. Contracts

- Template import must preserve a non-empty source `code` verbatim (after `strip()`), mint only when empty, and dedupe with the `_IMP` ladder inside the target project — never rely on `IntegrityError` catch to resolve collisions (the route's `except Exception` would surface an opaque 500).
- The caller must add the resolved code to `existing_codes` before/at write so intra-batch collisions (units/codelists are selected without a `project_id` filter, so cross-source-project duplicates are possible) cannot violate the unique constraint.
- The codelist/unit **reuse** branches (symbol match; name + option signature match) must never overwrite the target's existing OID — no new row is constructed there.
- **No charset re-validation on import**: `OID_PATTERN = ^[A-Za-z0-9._-]+$` (`schemas/_common.py`) is enforced only at Create/Update schema boundaries (edit-time only, no migration); clone/project/template import may carry legacy non-conforming OIDs.

#### 4. Validation & Error Matrix

| Condition | Expected behavior |
| --- | --- |
| Source `code` non-empty, target free | Copied verbatim (whitespace stripped). |
| Source `code` empty / whitespace / NULL | New `PREFIX_<ts>_<rand>` minted. |
| Source `code` collides with target | `base_IMP` → `base_IMP2` → …; existing row untouched. |
| Same template imported twice | First pass copies OIDs; second pass reuses units/codelists by signature and suffixes form OID; never raises `IntegrityError`. |
| Legacy source with non-ASCII `code` | Imported as-is (no charset validation on import paths). |

#### 5. Good / Base / Bad Cases

- **Good**: a template with `form.code="DM"`, `unit.code="MG"`, `codelist.code="CL_SEX"` imports those exact values into an empty target project; re-importing suffixes colliding ones with `_IMP`.
- **Base**: source OID is NULL → freshly minted; a target row is reused → its existing OID stays.
- **Bad**: dropping the source OID and always minting (the pre-fix behavior), or letting a `UniqueConstraint` violation surface as an opaque 500.

#### 6. Tests Required

- `backend/tests/test_import_service.py`: OID preservation / empty-mint / `_IMP` ladder for form, unit, codelist; reuse branches keep target OIDs; double-import does not raise; whitespace strip; non-ASCII passthrough; intra-batch dedup across source projects; pure `test_resolve_import_code_ladder`.

### Scenario: Label OID Startup Normalization

#### 1. Scope / Trigger

- Trigger: touching `_normalize_label_variable_names` or `_LABEL_PLACEHOLDER_RE` in `backend/src/database.py`, or changing how labels (`field_type = '标签'`) receive `variable_name`.
- Labels are hidden from the field library but still occupy the project-wide `UniqueConstraint(project_id, variable_name)`, so a user-typed OID left on a label blocks that OID invisibly (409 for later fields).

#### 2. Contracts

- `_normalize_label_variable_names(engine)` runs in `init_db()` right after `_normalize_log_row_presentation(engine)`.
- Placeholder rule `_LABEL_PLACEHOLDER_RE = ^FIELD_\d{14}_[A-Z0-9]{6}` (prefix match) must stay identical to the frontend `SYSTEM_FIELD_VARIABLE_NAME_RE` (cross-stack contract, see cross-stack-contracts §10).
- Only `field_type = '标签'` rows whose `variable_name` is NULL or fails the rule are rewritten; each new name is `generate_code("FIELD")` drawn until unique within its project (the used-set covers all of the project's OIDs and grows per draw); everything happens in one `engine.begin()` transaction.
- Idempotent by construction (placeholders match the rule); guards skip a missing table or missing `id`/`project_id`/`variable_name`/`field_type` columns; logs `已为 %d 条标签字段定义重新生成系统 OID` only when rows changed.
- Labels imported from older templates / project `.db` files keep their source OIDs until the next restart — import paths intentionally do not normalize.
- Residual risk (accepted): a form's `annotation_positions` may keep a key equal to a released OID; a future field reusing that OID inherits only that vertical offset.

#### 3. Tests Required

- `backend/tests/test_label_variable_name_migration.py`: user-typed label OIDs (`AGE`, `标签A`, `''`, lowercase suffix) re-minted; placeholder / `_copy` / `_IMP2` kept; non-label rows untouched; collision retry via monkeypatched `src.database.generate_code`; idempotent second run; missing table / missing column no-ops; released OID reusable in the same project; two projects holding the same label OID are each re-minted and released independently (per-project uniqueness); `init_db()` invokes the normalization on its engine (wiring guard with a spied `_normalize_label_variable_names`).

### Scenario: Adding a New `form_field` Column

#### 1. Scope / Trigger

- Trigger: adding, renaming, deleting, or changing the default/enum semantics of any persisted `form_field` column.
- This requires code-spec depth because `form_field` is not updated in one place: the table can be rebuilt from canonical DDL, external project DBs are schema-validated before import, and three copy paths (project clone, template import, same-project form copy) share one helper.
- Historical cause: `bg_color` / `text_color` / `label_bold` / `label_font_size` were once copied by hand at each site, and `forms.py::copy_form` silently dropped all four. Copy paths now go through `form_field_copy.copy_form_field()`; only create-from-payload paths (`routers/fields.py`, `docx_import_service.py`, `field_profile_service.py`) still construct `FormField(...)` directly.

#### 2. Signatures

```python
# backend/src/services/form_field_copy.py  (single copy contract)
CALLER_SUPPLIED_ATTRS = frozenset({"form_id", "field_definition_id", "order_index"})
NEVER_COPIED_ATTRS = frozenset({"id", "created_at", "updated_at"})
COPIED_ATTRS: tuple[str, ...]   # every other FormField column, derived from __table__.columns

def copy_form_field(
    src: FormField, *, form_id: int,
    field_definition_id: Optional[int], order_index: int,
) -> FormField: ...   # unsaved; all COPIED_ATTRS values taken from src

# backend/src/database.py
_FORM_FIELD_CANONICAL_COLUMNS = (
    ("id", None),
    ("form_id", None),
    # ... every persisted form_field column must appear here
)

def _rebuild_form_field_table(conn, *, log_message: str) -> None: ...
def _ensure_form_field_rowid_compatibility(engine) -> None: ...

# backend/src/services/project_import_service.py  (project .db import)
_REQUIRED_COLUMNS["form_field"] = frozenset({...})
def _patch_legacy_project_schema(file_path: str) -> None: ...

# backend/src/services/import_service.py  (template library; no ALTER TABLE on the source)
_TEMPLATE_REQUIRED_COLUMNS["form_field"] = [
    "order_index", "is_log_row", "inline_mark", "label_bold", "label_font_size",
]
```

#### 3. Contracts

- **Canonical rebuild contract**: every persisted `form_field` column must exist in both `_FORM_FIELD_CANONICAL_COLUMNS` and the `CREATE TABLE form_field_new` DDL inside `_rebuild_form_field_table()`. If old rows may not have the value, provide an explicit default expression or fail loudly.
- **Import contract**: `_REQUIRED_COLUMNS["form_field"]` is the accepted external schema for project DB import. If older `.db` files should remain importable, `_patch_legacy_project_schema()` must patch the temporary copy before `_validate_schema()` / ORM loading touches the table.
- **Template validator contract**: `ImportService._TEMPLATE_REQUIRED_COLUMNS["form_field"]` (current value: `order_index`, `is_log_row`, `inline_mark`, `label_bold`, `label_font_size`) is the column set every importable template must carry; `_check_template_compatibility` rejects a template missing one of them. Removing a name from that list is **not** compatibility support: the read path still selects `FormField` as a whole ORM row, so every model column is emitted and a legacy template missing an optional column fails with `OperationalError` before any in-memory fallback can run. Supporting an optional legacy column requires, on that read path, all three: a `PRAGMA table_info` probe (`_has_template_*`), a projection that avoids the full-row ORM SELECT (see `get_template_form_paper_orientation`, which reads only `paper_orientation` via `text()` for exactly this reason), and an in-memory default (`paper_orientation="auto"`, `SimpleNamespace.checkbox_label=None`). The external template is never `ALTER`ed, and `form_field_copy.copy_form_field` does not replace these boundary adaptations — it only copies what the loaded source row has.
- **Copy contract (shared)**: project clone (`ProjectCloneService.clone_from_graph`, also used by project `.db` import), template import (`ImportService`), and same-project form copy (`routers/forms.py::copy_form`) all call `copy_form_field()` and only decide `form_id`, the remapped `field_definition_id`, and ordering. A new column is copied **by default**; excluding it means adding its name to `NEVER_COPIED_ATTRS` or `CALLER_SUPPLIED_ATTRS` with a comment saying why, plus updating `backend/tests/test_form_copy.py`, which pins both sets.
- **Host legacy contract**: startup repair paths such as `_rebuild_form_field_table()` and `_ensure_form_field_rowid_compatibility()` must preserve the new column, its constraints, and its data.

#### 4. Validation & Error Matrix

| Condition | Expected behavior |
| --- | --- |
| New column missing from `_FORM_FIELD_CANONICAL_COLUMNS` or `form_field_new` DDL | Rebuild / startup heal is incomplete; the new value can be dropped or the rebuild can fail. Treat as a release blocker. |
| New column missing from `_REQUIRED_COLUMNS["form_field"]` | Import validation no longer reflects the real contract; compatibility becomes implicit instead of explicit. Update the validator together with the schema change. |
| Legacy `.db` files should still import, but `_patch_legacy_project_schema()` is not updated | Import fails on old files with `form_field 缺少列 ...` or equivalent schema incompatibility. |
| New column wrongly excluded via `NEVER_COPIED_ATTRS` / `CALLER_SUPPLIED_ATTRS` (or the helper misses it) | Every copy path silently drops it; `test_form_copy.py` fails on its set-equality assertion. |
| A new hand-written `FormField(...)` copy site bypasses `copy_form_field` | That path keeps a private attribute list and will drift again; grep construction sites when adding a copy path. |
| New column is non-nullable but no default/backfill exists | Existing DBs, rebuilds, or imports fail once legacy rows are touched. |

#### 5. Good / Base / Bad Cases

- **Good**: add the column to canonical rebuild DDL, both import validators, and the legacy patch/default path in one change; the three copy paths pick it up automatically via `copy_form_field`. Assert it survives create → form copy → project copy → project `.db` import → startup rebuild.
- **Base**: if the field is intentionally excluded from copies or defaulted on legacy inputs, document the exact default (`NULL`, `0`, `'auto'`, etc.) and add a regression test proving the value after import/rebuild.
- **Bad**: construct `FormField(...)` by hand in a copy path, or add a column to one of the two exclusion sets without a comment and a test. Both re-create the original drift bug.

#### 6. Tests Required

- **Copy list**: `backend/tests/test_form_copy.py::test_should_copy_every_payload_column_of_form_field` asserts `COPIED_ATTRS == all model columns − CALLER_SUPPLIED_ATTRS − NEVER_COPIED_ATTRS`, pins both exclusion sets, and round-trips a type-derived sample value through every copied column.
- **Form copy**: `backend/tests/test_form_copy.py::test_should_keep_field_styles_when_copying_form` — `POST /api/forms/{form_id}/copy` keeps `bg_color` / `text_color` / `label_bold` / `label_font_size`.
- **Project copy**: extend `backend/tests/test_project_copy.py::test_copy_project_clones_full_graph` to assert cloned `FormField` rows preserve the new value.
- **Migration / rebuild**: extend the `form_field` rebuild coverage in `backend/tests/test_project_import.py` so the new column survives `_rebuild_form_field_table()` with the expected PK/FK/NOT NULL/default semantics.
- **Project DB import / merge**: add or extend `backend/tests/test_project_import.py` to cover both current-schema round-trip import and the intended legacy behavior (patched default vs fail-closed rejection).
- **API round-trip**: if the field is user-writable or user-visible, extend `backend/tests/test_fields_router.py` so create / patch / put / list all expose the same value.

**Assertion points**:
- copied rows keep the exact value unless an intentional default is documented;
- legacy import either produces the documented default or fails with a targeted incompatibility message;
- startup rebuild preserves constraints and does not drop data;
- export/import round-trip does not null out the new column.

#### 7. Wrong vs Correct

**Wrong**

```python
# Only update the ORM / API layer
class FormField(Base):
    annotation_offset_x = mapped_column(Integer, default=0)

# Missing: canonical rebuild, import validators, legacy patch

# Wrong - a fourth copy site with its own hand-maintained attribute list
session.add(FormField(
    form_id=new_form.id,
    field_definition_id=ff.field_definition_id,
    order_index=idx,
    is_log_row=ff.is_log_row,
    required=ff.required,
    # ... every display attribute repeated, and eventually forgotten
))
```

**Correct**

```python
# Search all pass-through sites first
rg -n "_FORM_FIELD_CANONICAL_COLUMNS|_REQUIRED_COLUMNS|_TEMPLATE_REQUIRED_COLUMNS|_patch_legacy_project_schema|FormField\(" backend/

# Then update the schema change as one unit:
# 1. canonical rebuild DDL/defaults
# 2. import validators + legacy patch/default path
# 3. confirm copy_form_field carries the column by default (no per-path edit needed)
# 4. regression tests for rebuild / form copy / project copy / import

session.add(copy_form_field(
    ff, form_id=new_form.id, field_definition_id=remapped_id, order_index=idx,
))
```

---

## Query Patterns

### Using Repository Pattern

```python
# In service layer
class ProjectService:
    def __init__(self, session: Session):
        self.repo = ProjectRepository(Project, session)

    def get_project(self, project_id: int) -> Project | None:
        return self.repo.get_by_id(project_id)
```

### Direct SQLAlchemy (for complex queries)

```python
from sqlalchemy import select

def get_forms_with_fields(project_id: int, session: Session):
    stmt = (
        select(Form)
        .where(Form.project_id == project_id)
        .options(selectinload(Form.fields))
        .order_by(Form.order_index)
    )
    return session.scalars(stmt).all()
```

### Batch Operations

```python
def batch_delete(ids: list[int], session: Session):
    session.execute(delete(Field).where(Field.id.in_(ids)))
    session.commit()
```

### Project-Independent Template Read (Read-Only External `.db`)

Reading an external template `.db` (template import, template field search) must go through `ImportService._open_template_session` — it enforces the path whitelist, runs compatibility checks, and enables `PRAGMA query_only` so no statement can mutate the source. Never open a template path with a bare engine/session, and never migrate or add columns to a template library.

- Probe optional legacy columns (`project.deleted_at`, `form.code`, `form_field.label_override`, `field_definition.checkbox_label`) with `PRAGMA table_info(<table>)` and project `NULL` in their place when absent — do not fail and do not migrate.
- Prefer whole-table raw `text()` reads filtered/grouped in Python over ORM models and long `IN (...)` parameter lists; the template schema may lag the live models.
- Close the session in a `finally` block, and keep the filesystem path out of error messages (`routers/template_fields.py` maps failures to 400 未配置模板库 / 404 文件不存在 / 400 路径无效 / 400 `TEMPLATE_INCOMPATIBLE` / 500).
- Reference implementation: `backend/src/services/template_field_index_service.py`.

---

## Naming Conventions

| Type | Convention | Example |
|------|------------|---------|
| Tables | snake_case, plural | `users`, `projects`, `form_fields` |
| Columns | snake_case | `created_at`, `project_id` |
| Foreign Keys | `{table}_id` | `project_id`, `form_id` |
| Indexes | `ix_{table}_{column}` | `ix_fields_form_id` |

### Model Definition

```python
class Field(Base):
    __tablename__ = "fields"

    id: Mapped[int] = mapped_column(primary_key=True)
    form_id: Mapped[int] = mapped_column(ForeignKey("forms.id"))
    field_name: Mapped[str] = mapped_column(String(100))
    order_index: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(default=func.now())
```

---

## Common Mistakes

### 1. Forgetting to Commit

```python
# Wrong - no commit
session.add(item)
return item  # Data not persisted!

# Correct
session.add(item)
session.commit()
session.refresh(item)
return item
```

### 2. N+1 Query Problem

```python
# Wrong - N+1 queries
forms = session.scalars(select(Form)).all()
for form in forms:
    print(form.fields)  # Query per form!

# Correct - eager loading
forms = session.scalars(
    select(Form).options(selectinload(Form.fields))
).all()
```

### 3. Not Using Transactions for Multiple Writes

```python
# Wrong - partial failure leaves inconsistent state
session.add(item1)
session.commit()  # Success
session.add(item2)
session.commit()  # Fails - item1 already saved!

# Correct - atomic operation
try:
    session.add(item1)
    session.add(item2)
    session.commit()
except:
    session.rollback()
    raise
```

### 4. SQLite Lock Timeout

```python
# Wrong - long transaction blocks others
with session.begin():
    # ... many operations
    time.sleep(10)  # Holding lock!

# Correct - keep transactions short
with session.begin():
    session.add(item)
    # Commit immediately
```

### 5. Raw `text()` UPDATE on Datetime Columns

When writing raw SQL via `text()` to update a `DateTime`/`DateTime(timezone=True)` column, **always pass a `datetime` object** as the bind parameter — never a pre-serialized ISO string. SQLAlchemy's SQLite dialect serializes `datetime` objects with a **space** separator (`'2026-05-07 12:34:56'`), but `datetime.isoformat()` uses `'T'` (`'2026-05-07T12:34:56'`). Mixing both formats in the same column breaks `ORDER BY <col> DESC` because `'T'` (ASCII 84) > `' '` (ASCII 32) lexically — same-day records sort incorrectly.

```python
# Wrong - ISO string with 'T' separator, breaks chronological sort vs ORM-managed rows
conn.execute(
    text("UPDATE project SET deleted_at = :now WHERE ..."),
    {"now": datetime.now().isoformat()},
)

# Correct - pass datetime object; SQLAlchemy serializes consistently with ORM
conn.execute(
    text("UPDATE project SET deleted_at = :now WHERE ..."),
    {"now": datetime.now()},
)
```

Also prefer using the UPDATE's `result.rowcount` for affected-row logging instead of running a separate `SELECT COUNT(*)` with the same predicate — eliminates the duplicate query and the small race window between count and update.

## Scenario: C6 S1a Private Quick-History Storage

### 1. Scope / Trigger

S1a adds online-only schema and a bounded codec, not a snapshot producer, policy/job, reader API or restoration engine. Keep C2 formal-pair models/guards and its canonical schema1 serializer unchanged. No dependency, runtime configuration or file-storage change is implied. Lifecycle/retention/apply behavior belongs to the later C6 slices (cross-stack §18 C6 S2, S3a and S3b-2b), not to this storage layer; functional tests do not establish its F2 performance gate.

### 2. Signatures (Python / DB)

- `initialize_design_quick_history(engine: Engine) -> None`, called only by online `database.init_db()` after canonical migrations and the design/formal initializers. `Base.metadata.create_all()` alone does not install guards. Do not initialize imported/template/render databases.
- `encode_quick_design(design: FrozenProjectDesign) -> EncodedQuickDesign`; `decode_quick_design(record: EncodedQuickDesign) -> FrozenProjectDesign`; `restorable_design_hash(design: FrozenProjectDesign) -> str` in `design_quick_codec.py`.
- `insert_quick_snapshot(session, project_id, encoded, origin, *, source_revision, creator_user_id=None, creator_name='system', label='自动快照', remark='', created_at=None) -> QuickSnapshotIdentity`; `delete_quick_snapshots(session, project_id, ids) -> QuickDeletionResult(rows,stored_bytes)`; `take_deletion_batch(rows_in_seq_order: Iterable[QuickDeletionCandidate]) -> tuple[QuickDeletionCandidate,...]` in `design_quick_storage_service.py`. These are policy-free caller-transaction components, not public authorization or a producer. `encoded` must already be prepared/semantically validated by the codec for the target project outside the writer; insertion rechecks bounded stored integrity, not a full graph decode or current-design recheck.
- `design_quick_snapshot`: opaque lower-hex32 primary key, project CASCADE, unique `(project_id,capture_seq)` and `(project_id,id)`, immutable payload/provenance/codec/hash columns. Closed `data_only`, `scheduled|restore_protection`, `live_history` values. The BLOB is ORM-deferred and no Project relationship points into private history; final purge must use DB CASCADE rather than materialize retained payloads.
- `design_quick_review`: project CASCADE plus `(project_id,target_id)` CASCADE to the snapshot; immutable binding columns, only `consumed_at` may move once from NULL to a value.
- `design_restore_request`: project CASCADE, unique `(project_id,actor_user_id,request_id)`, immutable committed-success receipt, never a durable pending row. Target/protection references are scalar identities, not payload FKs; replay identity survives payload deletion.
- `design_quick_status`: unique project row keyed `project:<id>`, or one project-NULL `round` row. Persist deletion-independent `last_capture_seq`; project capture/cleanup results and global round result have separate nullable closed-code columns. Actor provenance is scalar, never an administrator-user FK.

### 3. Contracts

- `quick-zlib-v1` wraps exact canonical C2 UTF-8 JSON. Compressed and expanded sizes each have a32MiB bound, JSON containers depth64 and the unchanged cumulative C2 row cap50000. Store distinct SHA-256 values for compressed bytes, canonical content and version1 restorable projection; the latter omits **only** Project `order_index` and `asset_references`, not graph values or row identity. No Word/Logo/attachment bytes or file I/O.
- Decode verifies metadata, stored length/hash, bounded zlib stream/EOF/no suffix, expanded length/hash, depth and strict UTF-8 before semantic C2 decoding. Require exact canonical bytes and restorable hash; never repair, fall back or rewrite corrupt history. Error messages contain no payload.
- The caller's physical writer must select the persistent project highwater and insert `capture_seq=last_capture_seq+1`; create a missing status row at0 without replacement. BEFORE INSERT rejects duplicate snapshot identity and any other sequence; AFTER INSERT advances highwater inside the same transaction. No helper commit or deletion-based sequence reset. Snapshot deletion does not reclaim numbers; status decrease/rebind/replacement and deletion while its Project exists are rejected.
- Snapshot/receipt UPDATE always aborts, including no-op SQL. BEFORE INSERT also rejects replacement of existing immutable/review identity. Review binding cannot change, and consumed reviews cannot revive. Review instants must be naive UTC values bound through SQLAlchemy DateTime, never recycle-bin local time or preformatted ISO `T` strings; the DB pin compares against UTC `CURRENT_TIMESTAMP`. A live Project's unexpired/unconsumed review pins its target against separate payload deletion. Project CASCADE is permitted after its parent disappears, including pinned reviews/committed receipts/status; existing history leases still protect both actual final-purge callers.
- `take_deletion_batch` consumes the supplied ascending-sequence eligible prefix until the next row would exceed500 rows or64MiB stored; it never skips a large row. `delete_quick_snapshots` reselects exact project-scoped IDs and stored-byte totals in the caller's physical transaction, rejects a missing/foreign member or either budget before DML, and deletes in one statement. It neither chooses eligibility/latest/lifecycle policy nor commits, starts a writer, retries or autoflushes unrelated ORM work. An empty request is a write-free no-op; SQLite pin guards still apply to nonempty deletes. These limits are **per helper call**: an S2 transaction must issue at most one delete or enforce cumulative500-row/64MiB accounting across calls. S2/S3 and measurements must enter with `begin_snapshot(write=True)`; accepting a pre-existing deferred transaction is not IMMEDIATE admission. S3 protection inserts must explicitly supply actor/label instead of scheduled defaults. Sequence exhaustion fails413, never wraps.
- Receipt UTF-8 bytes≤4096, proposal counts0..5000; immutable target/protection identity persists even when both payloads are gone. No public restore authorization is supplied by these storage rows.
- Add the four original C6 tables and the H1 singleton below to the existing `HISTORY_PRIVATE_TABLES`, review before snapshot; never classify them as Agent tables. All three existing product exports exclude them and their attached guards through the product-only copy (cross-stack §18 rule 8) before pruning/VACUUM. Import/merge/clone ignore them; faithful SQLite backup retains exact rows and guards. Recycling retains state; final Project purge cascades only its live DB rows, preserving other projects/global status/sealed sets. Private writes do not advance browser design revision or Agent fingerprints.

### 4. Validation & Error Matrix

| Condition | Result |
|---|---|
| Unsupported codec/schema/restorable version | `SnapshotError`, `SNAPSHOT_SCHEMA_UNSUPPORTED`,409 |
| Stored/expanded/depth/row bound exceeded | `SnapshotError`, `SNAPSHOT_LIMIT_EXCEEDED`,413 |
| Corrupt hashes/length/stream/UTF-8/noncanonical or invalid schema | `SnapshotError`, `SNAPSHOT_INVALID`,422; no repair |
| Immutable UPDATE, duplicate replacement, reused sequence, highwater reset or pinned payload DELETE | SQLite `RAISE(ABORT,...)` / `IntegrityError`; caller rollback, no partial publication |
| Final Project purge commit fails | Existing caller rolls back project and all private rows; no pre-commit file cleanup |

### 5. Good / Base / Bad Cases

Good: insert scheduled1 and protection2 in one writer, explicitly remove payloads, then allocate3 from retained status. Base: mutable progress records `capture_status='checked'` and `cleanup_status='cleanup_suspended'` independently without changing the counter. Bad: use max(remaining payloads)+1, replace a committed receipt, reset status, export private history or infer a restore happened from synthetic bookkeeping.

### 6. Tests Required

`test_design_quick_codec.py` checks complete canonical roundtrip/projection and corruption/resource failures; `test_design_quick_models.py` checks schema/scoped outcomes and enumerates all hermetic inbound FKs to the nine design-child tables (only documented `agent_operation.definition_id` may remain). `test_design_quick_guards.py` checks every immutable column, insertion/replacement/highwater/rollback/pin behavior and unchanged browser revision/Agent fingerprint. `test_design_quick_exchange.py` asserts all three exported copies have no private tables/guards/marker bytes and leave source unchanged, while faithful images/import/merge/clone respect their opposite boundaries. `test_design_quick_purge.py` drives both real final-purge callers with commit failure/lease/recycle/isolation checks. Preserve original C2/Agent assertions. `test_design_quick_storage.py` checks caller rollback/no autoflush, fresh highwater despite cached ORM metadata, bounded exact-set delete/foreign-member refusal, pin rollback and500-row/64MiB oldest-prefix boundaries. `test_design_quick_scale.py` is explicitly gated by `CRF_C6_F2_SCALE=1` in existing pytest, with no runner/config/CI change. Its WSL2 component evidence is separate from S2/job/apply timing. Both baseline and retained-history observations must pass actual≤100ms sampling and observer-error checks; fixed sampling deadlines must not be postponed by continuous phase commands. A SQLite trace handshake must establish that the real competing UPDATE has begun while the measured writer still owns its lock, before the measured operation proceeds; starting a thread alone is not that proof. `test_design_quick_measurement.py` covers that starvation/probe-readiness regression, both observation gates and exact risk-stop boundaries in the normal suite, without timing/scale claims. Large temporary evidence remains outside pytest cleanup until removal is authorized. Comparable full coverage and independent review are required; no automatic S2 authorization.

### 7. Wrong vs Correct

Wrong: `INSERT OR REPLACE` resets status/receipt identity; use `MAX(capture_seq)` after deletion; widen the C2 formal pair or attach ordinary design invalidation triggers to quick tables.

Correct: retain independent private models and persistent highwater, allocate from it in the caller transaction, rely on guarded insert+advance atomically, and keep them out of product exports through the fixed history inventory in the exclusion registry. A faithful backup is not a product export, and schema/codec support is not an enabled five-minute backup or restore feature.

S1b consumes this storage through protected metadata/design reads and a pure cleanup preview; S1b-3 saves file-only policy, while S1b-4 explicitly deletes one quick payload under exclusive current-admin admission/pin checks, retaining highwater/receipts and avoiding decode/file work. S1b's original progress/highwater guards, public exchange boundary and C11 algorithm/API stay unchanged; H1's added usage projections/delta guards are specified below. C11 estimates exclude all C6 private state. The authoritative API/defaults/capability/publication/deletion/error/test contract is [cross-stack §18, C6 S1b extension](../guides/cross-stack-contracts.md#c6-s1b-read-extension); do not duplicate it here. No producer, automatic cleanup or restore follows from these controls; the separate S2 producer/cleanup round is owned by [C6 S2](../guides/cross-stack-contracts.md#c6-s2-automatic-quick-history), and restore by [C6 S3b-2b](../guides/cross-stack-contracts.md#c6-s3b-2b-restore-apply).

## Scenario: C6 H1 Private Usage Accounting

### 1. Scope / Trigger

H1 extends the existing online quick-history initializer, without a new endpoint, configuration setting, producer or quota decision. H1 cannot deploy independently. H2 (separately approved and implemented, `design_quick_safety_service.py`) adds the strict positive paired-budget API, in-writer stored-byte/physical-reserve admission, NULL/broken pause of new captures/automatic retention/new restores, replay-first restore admission, schema-compatible pause reporting and truthful cleanup preview; it still cannot deploy independently. The H2 executable contract lives under cross-stack §18 (C6 H1/H2 boundary); this file keeps only the storage/accounting body. No H3 purge threshold, pre-cleanup UI or H4 scheduling is implied.

### 2. Signatures (Python / DB)

- Keep `initialize_design_quick_history(engine: Engine) -> None`, called from online `init_db` after canonical migrations, design state and formal guards. It now owns physical `BEGIN IMMEDIATE`, one publication/audit transaction and one commit. Do not call it for an external product/import/template DB.
- `DesignQuickSafetyState` / `design_quick_safety_state`: singleton integer `id=1`, immutable integer `accounting_version=1`, nullable paired `scheduled_limit_bytes` / `protection_limit_bytes`, and `scheduled_stored_bytes`, `protection_stored_bytes`, `scheduled_snapshot_count`, `protection_snapshot_count`. Non-NULL limits are stored integer1..9007199254740991; usages/counts are stored integer0..9007199254740991. No Project/User FK. H1 initializes both limits NULL and exposes no setter.
- The same four usage/count columns extend `design_quick_status`, integer/NOT NULL/default0 with explicit typeof/range CHECKs. The `round` row keeps all four zero; project rows hold exact origin totals. Preserve the existing key/project/highwater/status contract.
- Guards use the existing history prefix plus `quick_safety_`; include the singleton in `HISTORY_PRIVATE_TABLES`. Existing storage helper/public signatures remain unchanged.

### 3. Contracts

- First supported bootstrap reads only snapshot project/origin/stored-byte/count/sequence metadata, never BLOBs or codecs. Count retained recycled/unowned/latest/pinned/protection data. Preserve greater highwater/progress; supported first bootstrap may create a missing projection at the metadata maximum, never reconstruct installed sequence authority after damage.
- Validate complete existing projection column definitions, not merely names/zero values: INTEGER, NOT NULL, zero default and each known integer/range CHECK. Singleton DDL and exact H1 guard definitions are version checked. Reentry audits global/project/round counters and paired limits against immutable metadata; any mismatch/unknown installed state refuses startup, not implicit repair.
- One physical writer publishes column/backfill/version/guards atomically; failure rolls back that H1 transaction. Earlier `Base.metadata.create_all` may already have created an empty table and prior canonical startup migrations are outside this rollback promise. H1 does not add design-trigger suspension; the legacy init_db canonical-upgrade path is separate.
- Snapshot BEFORE checks require the installed singleton and an ordinary live project's projection. AFTER INSERT/DELETE updates global and per-project counters inside the caller transaction. Underflow/overflow aborts the mutation; project purge always decrements the global singleton even if sibling status cascaded first. No payload materialization, file work, caller commit/retry, sequence/receipt reset or normal design/fingerprint change.
- Audited initial state plus supported immutable-row delta guards preserve totals; no full-history SUM per capture/apply/delete or every project-round. Startup does perform a metadata reconciliation scan. Do not claim detection of arbitrary concurrent out-of-band SQLite/catalogue tampering or production-scale startup timing.
- Product full/user/project exports remove all five quick tables/guards from the copy; imports/merge/clone preserve target accounting/limits rather than copying source state. Faithful SQLite images retain exact rows/guards. Final project purge retains the global singleton and other projects. H1 accounting alone is not quota admission or physical-space protection.

### 4. Validation & Error Matrix

| State | Outcome |
| --- | --- |
| Supported empty/legacy bootstrap | Exact counters/version/guards, both limits NULL; no capture invoked by initialization |
| Valid supported reentry | Audit without reset/backfill/reconfiguration |
| Partial columns, unsupported type/nullability/default/CHECK, drift/unknown version/DDL/guard or missing installed state | Fixed internal `RuntimeError` containing `quick history accounting`; startup refuses, no implicit repair |
| Missing ledger during snapshot INSERT/DELETE/project cascade | SQLite refusal and caller rollback; do not delete to force repair |
| Duplicate/replacement/deletion/version change of singleton, invalid counter or overflow | SQLite constraint/guard refusal; no partial snapshot/highwater/counter publication |
| Budget columns NULL or below usage in H1 | Counters only; no quota enforcement or pause claim; H2 must supply the approved UX/admission contract |

Storage type constraints do not validate original JSON input types after SQLite affinity conversion; H2's closed strict DTO must do that. H1 introduces no new public error code; preserve existing API boundaries and their rollback behavior.

### 5. Good / Base / Bad Cases

Good: keep a larger highwater while backfilling all origin/lifecycle totals, mutate snapshots and roll back both deltas with the caller, purge one project while retaining global/other state. Base: initialize zero totals and NULL limits without running a job. Bad: accept four REAL/default1/unconstrained columns simply because the status table is empty; treat an installed missing ledger as first boot; deploy H1 believing NULL budgets pause capture.

### 6. Tests Required

`tests/test_design_quick_safety.py` uses a genuine pre-H1 file/WAL status schema and covers empty/populated backfill/reentry, lifecycle/origin counts, all bounds, physical-writer failure injection/DDL rollback, missing/partial/unsupported installed definitions, drift/limit corruption, INSERT/DELETE/project-cascade rollback, highwater and no payload/revision effects. `test_design_quick_models.py` includes five tables with no FK on the singleton; `test_design_quick_exchange.py` includes exact singleton images and target-limit preservation; delete-API tests retain old design/progress/highwater assertions while separately proving new global/project deltas. Re-run affected capture/retention/purge/restore/C2/Agent/RWG tests and comparable full backend coverage, actual-diff/security review. Old pre-H133+3 synthetic baseline samples do not measure new trigger/audit overhead, choose H3 capacity or waive unchanged five-second gates.

### 7. Wrong vs Correct

Wrong: clear/rebuild installed state after a mismatch, compare `SELECT *` status before/after a deletion expecting new counters unchanged, or expose NULL budgets as a completed safety pause. Correct: refuse damaged installation; preserve original invariants and assert counter deltas separately; keep the non-deployable H1/H2 boundary until the remaining C6 gates are met.

## Scenario: C7 Full-System Backup External Control and Recovery Sets

### 1. Scope / Trigger

C7 (cross-stack §20) adds an external private control database and sealed recovery sets outside the business DB. It does not add a live business schema migration, change product exports/imports/copies or implement restore. Know the boundary before touching `system_backup_*`, config root, background jobs or archive routes. Normative contract: `.trellis/spec/guides/cross-stack-contracts.md` §20.

### 2. Signatures (Python / DB)

- `config.py`: `storage.system_backup_path` / `CRF_STORAGE_SYSTEM_BACKUP_PATH` / `AppConfig.system_backup_root` (default `Path(config.db_path).parent / "system_backups"`); no other new root/env settings.
- `system_backup_storage.py`: `backup_root(config)` validates private root/layout (`control.sqlite3`, `staging/`, `sets/`, `downloads/`, service-owned 0700, trusted ancestors, no links/FIFOs/hardlinks; refuses a root containing the DB path or overlapping configured uploads/design_history, repository `frontend/`, `assets/`, `backend/uploads/`, `backend/src/` and `agent_bridge/`, or optional CRF_STATIC_DIR (program-root overlap is symmetric: equality, descent and ancestry refuse); template targets are not separately compared); copy/read helpers verify exact size/hash/byte bounds; `set_read_lease`/`set_removal_lease` pins; exact known-tree unlink refuses unknown members/links/shared hardlinks.
- `system_backup_control.py`: `ControlStore(config)` opens the external control SQLite DB with WAL and `synchronous=FULL`; `get_policy`/`save_policy(*, expected_generation, policy)` (fresh generation 0, defaults enabled 02:00/age 30d/size off), `claim_manual(actor, *, request_id, input_hash)`, `claim_due(*, local_date, provenance)`, `transition`, `register_set`, paged runs/sets, pins/tombstones and owner slots (one active full/C8 restore owner). Principal stores user id/username/auth_version only, never bearer tokens.
- `system_backup_manifest.py`: closed canonical `system-full-v1` manifest (logical owned files, sizes/SHA256, database hashes, provenance/incarnation/schedule observations, bounded caps). `system_backup_service.py::run_full_backup(config, run_id, *, stop, control, authorize_manual=None, limits=None)` runs the claimed durable run; `system_backup_reader.py::open_package(directory, *, expected_manifest_sha256=...)` verifies manifest/members/pins and exposes `list_projects`/`record_page`/original streams/`compare` without SQL execution against package data.

### 3. Contracts

- The faithful business DB image is a SQLite backup of `AppConfig.db_path` (`database/main.sqlite3`) under B's managed-removal protection, keeping accounts/Agent/private C6/formal/revision state and captured owned files/originals; new frozen pairs are staged only in the staged recovery DB as C2-compatible rows for every active project (including unowned; zero active valid). Source is never mutated; recycled data is retained without re-rendering; legacy unrenderable `field` rows fail without repair.
- Control/sets/staging/downloads live under the external root and are never captured or exposed as product exchange. Captured `records/projects.json` name index includes recycled/no-record captured names with real lower-hex32 project incarnations; old sets lacking it return explicit `UNSUPPORTED` only for name listing.
- Published sets are immutable self-contained directories verified by canonical manifest hash/member hashes; readers never query live projects/design/Logo or re-render. Retention/cleanup previews are hash-bound, 10-minute TTL, capped 1000 rows/256 KiB; default age 30 days/size off; manual sets never auto-evicted; latest verified usable set, pins/reader leases/active operations and corrupt/unknown sets are protected (warnings, no deletion without a provable protection point); tombstone before unlink with truthful residual bytes; never pre-delete to fit capture and never alter the C6 quick ledger or YAML policy.
- Finite limits (`BackupLimits`): removal wait 2 s, capture 600 s, run 6 h, render slot wait 330 s/pair 300 s, DB 8 GiB, set 16 GiB, transport overhead 128 MiB, 100000 final files including manifest, 10000 active projects, manifest 16 MiB checked on the exact canonical bytes before write/publication and again on read/reconcile/retention; the sealing service has a separate private 100000 normalized-formal-record guard, policy body 64 KiB/other writes 256 KiB, query 4096 bytes, preview 1000 rows/256 KiB, same-device floor 1 GiB + 2× unused C6 protection headroom (unknown/broken C6 accounting fails closed). These are safety bounds, not capacity/latency guarantees; unsupported platforms fail closed without a new Linux-only contract.

### 4. Validation & Error Matrix

| Condition | Outcome |
|---|---|
| Untrusted/symlinked/overlapping root or unsafe control entry/companion | Fixed `SYSTEM_BACKUP_STORAGE_INVALID`/refusal before access; no implicit repair |
| Ledger/control schema or accounting mismatch | Fail closed; never treat unknown/missing as zero |
| Policy stale generation / preview expired or mismatched | 409 `STALE_STATE` / `PREVIEW_EXPIRED` / `PREVIEW_MISMATCH`; no save |
| Corrupt/missing set member, manifest/hash drift | 422 `INTEGRITY_FAILED`; not usable/latest-good, preserves old sets |
| Removal while pinned/active/capture held | 409 `PROTECTED` / cleanup-incomplete; no deletion under reader or capture |
| No provable safe protection point | Nothing removed; `SYSTEM_BACKUP_NO_SAFE_POINT` warning |
| Final file/normalized-record count or canonical manifest byte budget exceeded | 507 `SYSTEM_BACKUP_STORAGE_FULL` before manifest write/usable publication; no dropped members or old-set deletion |
| Comparison syntax / controlled filter / controlled comparison-report budget | 400 `INVALID_INPUT` / 422 `COMPARISON_FILTER_INVALID` / 413 `COMPARISON_LIMIT_EXCEEDED`; fixed safe details, no-store; exact §20 allowlist only |

### 5. Good / Base / Bad Cases

Good: external control + immutable set under private root, policy CAS from 0, capture under removal protection, verified reader survives live purge. Base: zero active projects valid; corrupt old sets kept with warning. Bad: store policy in live business YAML/schema, strip private tables from faithful image, delete corrupt sets to free space, treat live integer project IDs as incarnation, or claim same-UID/root concurrent tamper prevention.

### 6. Tests Required

`tests/test_system_backup_config.py`, `test_system_backup_storage_safety.py`, `test_system_backup_control.py`, `test_system_backup_manifest.py`, `test_system_backup_guard.py`, `test_system_backup_file_mutations.py`, `test_system_backup_file_publication.py`, `test_system_backup_inventory.py`, `test_system_backup_pairs.py`, `test_system_backup_capture.py`, `test_system_backup_publication.py`, `test_system_backup_concurrency.py`, `test_system_backup_reader.py`, `test_system_backup_transport.py`, `test_system_backup_api.py`, `test_system_backup_jobs.py`, `test_system_backup_scheduler.py`, `test_system_backup_retention.py`, `test_system_backup_integration.py` (5 synthetic engine/reader/API/retention flows including zero-active and fresh policy generation 0). Hermetic synthetic temp roots only; no production/real data or native/browser claims.

### 7. Wrong vs Correct

Wrong: reuse the live DB or product export as a full backup, alter C6 quick YAML/H2 budgets, or let ownership/pin policy live only in memory/process mutex. Correct: external control DB + durable owner/pins, external policy, immutable sealed sets, verified pure reader, bounded previews and truthful warnings; keep C8 restore separate.
